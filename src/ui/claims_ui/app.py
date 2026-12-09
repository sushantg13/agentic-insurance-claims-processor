"""The claims UI's local API. Every route only reads.

Run it with scripts/ui.sh, which looks up the table, buckets, log groups and queues from Terraform's
outputs and starts this API and the web page together. It listens on 127.0.0.1 only and uses your
own AWS credentials.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import boto3
from fastapi import FastAPI, HTTPException

from claims_ui.read import Config, NotFound, Reader


def config_from_env() -> Config:
    expected = os.environ.get("EXPECTED_DIR")
    return Config(
        claims_table=os.environ["CLAIMS_TABLE"],
        evidence_bucket=os.environ["EVIDENCE_BUCKET"],
        knowledge_bucket=os.environ["KNOWLEDGE_BUCKET"],
        log_groups=json.loads(os.environ.get("LOG_GROUPS", "{}")),
        dlq_urls=json.loads(os.environ.get("DLQ_URLS", "{}")),
        pipe_prefix=os.environ.get("PIPE_PREFIX", ""),
        expected_dir=Path(expected) if expected else None,
    )


def reader_from_env() -> Reader:
    return Reader(
        config_from_env(),
        s3=boto3.client("s3"),
        dynamodb=boto3.resource("dynamodb"),
        sqs=boto3.client("sqs"),
        logs=boto3.client("logs"),
        pipes=boto3.client("pipes"),
    )


def create_app(reader: Reader) -> FastAPI:
    app = FastAPI(title="Claims UI", docs_url=None, redoc_url=None)

    def found(call, *args):
        try:
            return call(*args)
        except NotFound as err:
            raise HTTPException(status_code=404, detail=f"not found: {err}") from None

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

    @app.get("/api/pds/{pds_id}/lines")
    def pds_lines(pds_id: str, path: str, lines: str = ""):
        return found(reader.pds_lines, pds_id, path, lines)

    return app


def app() -> FastAPI:
    """For uvicorn's --factory: the app with real AWS clients."""
    return create_app(reader_from_env())
