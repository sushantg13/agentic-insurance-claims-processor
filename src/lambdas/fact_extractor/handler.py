"""Lambda entry point: messages from the fact extractor queue, one claim id each."""

from __future__ import annotations

import json
import os
from functools import partial
from typing import Any

import boto3

from fact_extractor.llm import ask_claude
from fact_extractor.process import FactExtractorDeps, extract_facts
from shared.gateway import gateway_client
from shared.usage import Meter
from shared.log import log

_deps: FactExtractorDeps | None = None

_meter: Meter | None = None  # counts each claim's tokens; reset before every claim


def _get_deps() -> FactExtractorDeps:
    global _deps, _meter
    if _deps is None:
        _meter = Meter(gateway_client())
        _deps = FactExtractorDeps(
            s3=boto3.client("s3"),
            claims=boto3.resource("dynamodb").Table(os.environ["CLAIMS_TABLE"]),
            ask_model=partial(ask_claude, _meter, os.environ["ANTHROPIC_MODEL_ID"]),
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
            extract_facts(claim_id, deps)
        except Exception as err:  # noqa: BLE001 - report the message as failed so SQS retries it
            log("fact_extractor.message_failed", message_id=record.get("messageId"), error=repr(err))
            failures.append({"itemIdentifier": record["messageId"]})
    # Only failed messages return to the queue; after enough attempts they move to the DLQ.
    return {"batchItemFailures": failures}
