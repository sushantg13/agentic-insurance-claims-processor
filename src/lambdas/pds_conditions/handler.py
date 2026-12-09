"""Lambda entry point: messages from the PDS conditions queue, one pds id each."""

from __future__ import annotations

import json
import os
from typing import Any

import boto3

from pds_conditions.process import ConditionsDeps, condition_pds
from pds_conditions.split import ask_claude
from shared.gateway import gateway_client
from shared.log import log

_deps: ConditionsDeps | None = None


def _get_deps() -> ConditionsDeps:
    global _deps
    if _deps is None:
        client, model = gateway_client(), os.environ["ANTHROPIC_MODEL_ID"]
        _deps = ConditionsDeps(
            s3=boto3.client("s3"),
            pds=boto3.resource("dynamodb").Table(os.environ["PDS_TABLE"]),
            derived_bucket=os.environ["DERIVED_BUCKET"],
            ask=lambda message: ask_claude(client, model, message),
            model=model,
            workers=int(os.environ.get("SPLIT_WORKERS", "8")),
        )
    return _deps


def handler(event: dict, context: Any) -> dict:
    deps = _get_deps()
    deps.time_left_ms = context.get_remaining_time_in_millis
    failures = []
    for record in event.get("Records", []):
        try:
            condition_pds(json.loads(record["body"])["pds_id"], deps)
        except Exception as err:  # noqa: BLE001 - report the message as failed so SQS retries it
            log("pds_conditions.message_failed", message_id=record.get("messageId"), error=repr(err))
            failures.append({"itemIdentifier": record["messageId"]})
    # Only failed messages return to the queue; after enough attempts they move to the DLQ.
    return {"batchItemFailures": failures}
