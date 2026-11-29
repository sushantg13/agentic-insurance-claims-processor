"""Lambda entry point: messages from the screen queue, one claim id each."""

from __future__ import annotations

import json
import os
from functools import partial
from typing import Any

import anthropic
import boto3

from screen.llm import ask_claude
from screen.process import ScreenDeps, screen_claim
from shared.log import log

_deps: ScreenDeps | None = None


def _get_deps() -> ScreenDeps:
    global _deps
    if _deps is None:
        # The secret holds {"api_key": ..., "base_url": ...} for the gateway that
        # forwards to Claude on Bedrock. Read once per cold start, never logged.
        secret = boto3.client("secretsmanager").get_secret_value(SecretId=os.environ["ANTHROPIC_SECRET_ARN"])
        gateway = json.loads(secret["SecretString"])
        client = anthropic.Anthropic(api_key=gateway["api_key"], base_url=gateway["base_url"])
        _deps = ScreenDeps(
            s3=boto3.client("s3"),
            claims=boto3.resource("dynamodb").Table(os.environ["CLAIMS_TABLE"]),
            ask_model=partial(ask_claude, client, os.environ["ANTHROPIC_MODEL_ID"]),
        )
    return _deps


def handler(event: dict, context: Any) -> dict:
    deps = _get_deps()
    failures = []
    for record in event.get("Records", []):
        try:
            claim_id = json.loads(record["body"])["claim_id"]
            screen_claim(claim_id, deps)
        except Exception as err:  # noqa: BLE001 - report the message as failed so SQS retries it
            log("screen.message_failed", message_id=record.get("messageId"), error=repr(err))
            failures.append({"itemIdentifier": record["messageId"]})
    # Only failed messages return to the queue; after enough attempts they move to the DLQ.
    return {"batchItemFailures": failures}
