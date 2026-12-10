"""Lambda entry point: messages from the coverage queue, one claim id each."""

from __future__ import annotations

import json
import os
from functools import partial
from typing import Any

import boto3

from coverage.agent import find_cover
from coverage.process import CoverageDeps, assess_coverage
from shared.gateway import gateway_client
from shared.usage import Meter
from shared.log import log

_deps: CoverageDeps | None = None

_meter: Meter | None = None  # counts each claim's tokens; reset before every claim


def _get_deps() -> CoverageDeps:
    global _deps, _meter
    if _deps is None:
        _meter = Meter(gateway_client())
        _deps = CoverageDeps(
            s3=boto3.client("s3"),
            claims=boto3.resource("dynamodb").Table(os.environ["CLAIMS_TABLE"]),
            evidence_bucket=os.environ["EVIDENCE_BUCKET"],
            knowledge_bucket=os.environ["KNOWLEDGE_BUCKET"],
            find_cover=partial(find_cover, _meter, os.environ["ANTHROPIC_MODEL_ID"]),
            usage=_meter.take,
        )
    return _deps


def handler(event: dict, context: Any) -> dict:
    deps = _get_deps()
    failures = []
    for record in event.get("Records", []):
        try:
            claim_id = json.loads(record["body"])["claim_id"]
            if _meter:
                _meter.reset()
            assess_coverage(claim_id, deps)
        except Exception as err:  # noqa: BLE001 - report the message as failed so SQS retries it
            log("coverage.message_failed", message_id=record.get("messageId"), error=repr(err))
            failures.append({"itemIdentifier": record["messageId"]})
    # Only failed messages return to the queue; after enough attempts they move to the DLQ.
    return {"batchItemFailures": failures}
