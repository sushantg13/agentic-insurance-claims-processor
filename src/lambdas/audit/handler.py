"""Lambda entry point: messages from the audit queue, one claim id each, recorded in the audit trail."""

from __future__ import annotations

import json
import os
from typing import Any

import boto3

from audit.process import AuditDeps, record_claim
from shared.log import log

_deps = None


def _get_deps() -> AuditDeps:
    global _deps
    if _deps is None:
        dynamodb = boto3.resource("dynamodb")
        _deps = AuditDeps(
            claims=dynamodb.Table(os.environ["CLAIMS_TABLE"]),
            audit=dynamodb.Table(os.environ["AUDIT_TABLE"]),
            pds=dynamodb.Table(os.environ["PDS_TABLE"]),
            s3=boto3.client("s3"),
            evidence_bucket=os.environ["EVIDENCE_BUCKET"],
            versions={
                "agent_orchestration": os.environ.get("GIT_COMMIT", "unknown"),
                "prompts": os.environ.get("PROMPTS_VERSION", "unknown"),
                "model": os.environ.get("MODEL_ID", "unknown"),
                "ingestion_model": os.environ.get("PDS_MODEL_ID", "unknown"),
            },
        )
    return _deps


def handler(event: dict, context: Any) -> dict:
    deps = _get_deps()
    failures = []
    for record in event.get("Records", []):
        try:
            record_claim(json.loads(record["body"])["claim_id"], deps)
        except Exception as err:  # noqa: BLE001 - report the message as failed so SQS retries it
            log("audit.message_failed", message_id=record.get("messageId"), error=repr(err))
            failures.append({"itemIdentifier": record["messageId"]})
    # Only failed messages return to the queue; after enough attempts they move to the DLQ.
    return {"batchItemFailures": failures}
