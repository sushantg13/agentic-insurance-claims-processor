"""The claims portal's API. Every route needs a signed-in user.

Every route reads, except two kinds: the review route records an assessor's Agree or Override on
a routed claim (review.py), and the upload routes sign links (uploads.py) for the browser to send
files to S3 with; they write nothing themselves.

In AWS it runs in a Lambda behind API Gateway (see lambda_handler.py), with the names it needs in
its environment. Locally, scripts/ui.sh looks up the same names from Terraform's outputs and starts
this API and the web page together on 127.0.0.1, using your own AWS credentials.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import boto3
from botocore.config import Config as BotoConfig
from fastapi import Depends, FastAPI, HTTPException, Request, Response
from pydantic import BaseModel

from claims_ui.auth import AuthConfig, Forbidden, Unauthenticated, caller
from claims_ui.pdf import markdown_to_pdf
from claims_ui.read import Config, NotFound, Reader
from claims_ui.review import Conflict, Reviewer, ReviewRefused
from claims_ui.system import DEFAULT_PRICES
from claims_ui.uploads import Refused, Uploader


def config_from_env() -> Config:
    expected = os.environ.get("EXPECTED_DIR")
    return Config(
        claims_table=os.environ["CLAIMS_TABLE"],
        evidence_bucket=os.environ["EVIDENCE_BUCKET"],
        knowledge_bucket=os.environ["KNOWLEDGE_BUCKET"],
        log_groups=json.loads(os.environ.get("LOG_GROUPS", "{}")),
        dlq_urls=json.loads(os.environ.get("DLQ_URLS", "{}")),
        pipe_prefix=os.environ.get("PIPE_PREFIX", ""),
        pds_table=os.environ.get("PDS_TABLE", ""),
        pds_sources_bucket=os.environ.get("PDS_SOURCES_BUCKET", ""),
        inbox_bucket=os.environ.get("INBOX_BUCKET", ""),
        intake_log_table=os.environ.get("INTAKE_LOG_TABLE", ""),
        audit_table=os.environ.get("AUDIT_TABLE", ""),
        region=os.environ.get("AWS_REGION", ""),
        project=os.environ.get("PROJECT", ""),
        env=os.environ.get("ENV", ""),
        prefix=os.environ.get("RESOURCE_PREFIX", ""),
        repo_url=os.environ.get("REPO_URL", ""),
        prices=json.loads(os.environ.get("MODEL_PRICES") or "null") or DEFAULT_PRICES,
        expected_dir=Path(expected) if expected else None,
    )


def auth_from_env() -> AuthConfig:
    return AuthConfig(
        allowed_domain=os.environ.get("ALLOWED_EMAIL_DOMAIN", "v2.ai"),
        local_user=os.environ.get("PORTAL_LOCAL_USER") or None,
    )


def reader_from_env() -> Reader:
    return Reader(
        config_from_env(),
        s3=boto3.client("s3"),
        dynamodb=boto3.resource("dynamodb"),
        sqs=boto3.client("sqs"),
        logs=boto3.client("logs"),
        pipes=boto3.client("pipes"),
        tagging=boto3.client("resourcegroupstaggingapi"),
    )


def uploader_from_env() -> Uploader:
    region = os.environ.get("AWS_REGION", "ap-southeast-2")
    # Links must name the bucket's own region: the browser cannot follow S3's cross-region redirect.
    s3 = boto3.client("s3", region_name=region, endpoint_url=f"https://s3.{region}.amazonaws.com",
                      config=BotoConfig(signature_version="s3v4", s3={"addressing_style": "virtual"}))
    return Uploader(s3, boto3.resource("dynamodb").Table(os.environ["PDS_TABLE"]),
                    os.environ["PDS_SOURCES_BUCKET"], os.environ["INBOX_BUCKET"])


def reviewer_from_env() -> Reviewer:
    return Reviewer(boto3.resource("dynamodb").Table(os.environ["CLAIMS_TABLE"]))


class Review(BaseModel):
    action: str  # agree or override; challenge is not built yet
    decided_at: str  # the recommendation the assessor was shown
    comment: str | None = None
    outcome: str | None = None
    reason: str | None = None
    letter: str | None = None


class PdsUpload(BaseModel):
    product: str
    pds_id: str
    size: int


class ClaimFile(BaseModel):
    name: str
    size: int


class ClaimUpload(BaseModel):
    claim_id: str
    files: list[ClaimFile]


def create_app(reader: Reader, auth: AuthConfig = AuthConfig(), uploader: Uploader | None = None,
               reviewer: Reviewer | None = None) -> FastAPI:
    def signed_in(request: Request) -> str:
        try:
            return caller(request.scope, auth)
        except Unauthenticated as err:
            raise HTTPException(status_code=401, detail=str(err)) from None
        except Forbidden as err:
            raise HTTPException(status_code=403, detail=str(err)) from None

    # Every route depends on signed_in, so none can be reached without a user.
    app = FastAPI(title="Claims portal", docs_url=None, redoc_url=None, openapi_url=None,
                  dependencies=[Depends(signed_in)])

    def found(call, *args):
        try:
            return call(*args)
        except NotFound as err:
            raise HTTPException(status_code=404, detail=f"not found: {err}") from None

    @app.get("/api/me")
    def me(request: Request):
        return {"email": signed_in(request)}

    @app.get("/api/claims")
    def claims():
        return reader.list_claims()

    @app.get("/api/claims/{claim_id}")
    def claim(claim_id: str):
        return found(reader.claim, claim_id)

    @app.get("/api/claims/{claim_id}/files")
    def files(claim_id: str):
        return reader.files(claim_id)

    @app.get("/api/claims/{claim_id}/files/{name:path}")
    def file(claim_id: str, name: str):
        return found(reader.file, claim_id, name)

    @app.get("/api/claims/{claim_id}/logs")
    def logs(claim_id: str):
        return found(reader.claim_logs, claim_id)

    @app.get("/api/claims/{claim_id}/expected")
    def expected(claim_id: str):
        return reader.expected(claim_id)

    @app.get("/api/health")
    def health():
        return reader.health()

    @app.get("/api/system")
    def system():
        return reader.system()

    @app.get("/api/system/overview")
    def overview():
        return reader.overview()

    @app.get("/api/system/resources")
    def resources():
        return reader.resources()

    @app.get("/api/claims/{claim_id}/trace")
    def claim_trace(claim_id: str):
        return found(reader.trace, claim_id)

    @app.get("/api/metrics")
    def metrics():
        return reader.metrics()

    @app.get("/api/claims/{claim_id}/audit")
    def claim_audit(claim_id: str):
        return reader.audit_records(claim_id)

    @app.get("/api/audit")
    def audit_search(policyholder: str = "", date: str = "", outcome: str = ""):
        return found(reader.search_audit, policyholder, date, outcome)

    @app.post("/api/claims/{claim_id}/review")
    def review(claim_id: str, body: Review, request: Request):
        if reviewer is None:
            raise HTTPException(status_code=503, detail="reviews are not configured here")
        who = signed_in(request)
        try:
            if body.action == "agree":
                return reviewer.agree(claim_id, body.decided_at, who, body.comment)
            if body.action == "override":
                return reviewer.override(claim_id, body.decided_at, who, body.outcome or "", body.reason, body.letter)
            raise ReviewRefused("Challenge isn't available yet. Agree, or override with a reason.")
        except Conflict as err:
            raise HTTPException(status_code=409, detail=str(err)) from None
        except ReviewRefused as err:
            raise HTTPException(status_code=422, detail=str(err)) from None

    @app.get("/api/pds")
    def pds_list():
        return reader.list_pds()

    @app.get("/api/pds/{pds_id}/pdf")
    def pds_pdf(pds_id: str):
        markdown = found(reader.pds_markdown, pds_id)
        headers = {"Content-Disposition": f'inline; filename="{pds_id}.pdf"', "Cache-Control": "private, max-age=300"}
        return Response(markdown_to_pdf(markdown, pds_id), media_type="application/pdf", headers=headers)

    def refused(call, *args):
        if uploader is None:
            raise HTTPException(status_code=503, detail="uploads are not configured here")
        try:
            return call(*args)
        except Refused as err:
            raise HTTPException(status_code=422, detail=str(err)) from None

    @app.post("/api/uploads/pds")
    def upload_pds(body: PdsUpload, request: Request):
        return refused(uploader.pds, body.product, body.pds_id, body.size, signed_in(request)).as_dict()

    @app.post("/api/uploads/claim")
    def upload_claim(body: ClaimUpload, request: Request):
        return refused(uploader.claim, body.claim_id, [f.model_dump() for f in body.files], signed_in(request))

    @app.get("/api/uploads/claim/{folder:path}")
    def upload_result(folder: str):
        return reader.intake_results(folder)

    @app.get("/api/pds/{pds_id}/lines")
    def pds_lines(pds_id: str, path: str, lines: str = ""):
        return found(reader.pds_lines, pds_id, path, lines)

    return app


def app() -> FastAPI:
    """For uvicorn's --factory: the app with real AWS clients."""
    return create_app(reader_from_env(), auth_from_env(), uploader_from_env(), reviewer_from_env())
