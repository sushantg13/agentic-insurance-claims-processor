"""Lambda entry point: messages from the exclusions agent queue, one claim id each."""

from __future__ import annotations

import json
import os
from typing import Any

import boto3

from exclusions_agent.judge import ask_claude
from exclusions_agent.process import AgentDeps, judge_claim
from shared.gateway import gateway_client
from shared.log import log

_deps: AgentDeps | None = None


def _get_deps() -> AgentDeps:
    global _deps
    if _deps is None:
        client, model = gateway_client(), os.environ["ANTHROPIC_MODEL_ID"]
        _deps = AgentDeps(
            s3=boto3.client("s3"),
            claims=boto3.resource("dynamodb").Table(os.environ["CLAIMS_TABLE"]),
            evidence_bucket=os.environ["EVIDENCE_BUCKET"],
            knowledge_bucket=os.environ["KNOWLEDGE_BUCKET"],
            ask=lambda message: ask_claude(client, model, message),
            model=model,
        )
    return _deps


def handler(event: dict, context: Any) -> dict:
    deps = _get_deps()
    failures = []
    for record in event.get("Records", []):
        try:
            claim_id = json.loads(record["body"])["claim_id"]
            judge_claim(claim_id, deps)
        except Exception as err:  # noqa: BLE001 - report the message as failed so SQS retries it
            log("exclusions_agent.message_failed", message_id=record.get("messageId"), error=repr(err))
            failures.append({"itemIdentifier": record["messageId"]})
    # Only failed messages return to the queue; after enough attempts they move to the DLQ.
    return {"batchItemFailures": failures}
