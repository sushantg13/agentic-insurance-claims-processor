"""Lambda entry point: S3 ObjectCreated events from the PDS sources bucket."""

from __future__ import annotations

import os
from typing import Any
from urllib.parse import unquote_plus

import boto3

from pds_bundler import products
from pds_bundler.descriptions import ask_claude
from pds_bundler.process import BundlerDeps, bundle_pds
from shared.gateway import gateway_client

_deps: BundlerDeps | None = None


def _get_deps() -> BundlerDeps:
    global _deps
    if _deps is None:
        client, model = gateway_client(), os.environ["ANTHROPIC_MODEL_ID"]
        _deps = BundlerDeps(
            s3=boto3.client("s3"),
            pds=boto3.resource("dynamodb").Table(os.environ["PDS_TABLE"]),
            knowledge_bucket=os.environ["KNOWLEDGE_BUCKET"],
            derived_bucket=os.environ["DERIVED_BUCKET"],
            ask=lambda product, message: ask_claude(client, model, products.prompt(product), message),
            model=model,
        )
    return _deps


def handler(event: dict, context: Any) -> dict:
    deps = _get_deps()
    results = []
    for record in event.get("Records", []):
        s3_info = record["s3"]
        # S3 URL-encodes object keys in event notifications.
        key = unquote_plus(s3_info["object"]["key"])
        outcome = bundle_pds(s3_info["bucket"]["name"], key, deps)
        results.append({"key": key, "outcome": outcome.value})
    # Unexpected errors propagate, so Lambda retries and then sends the event to the failure queue.
    return {"results": results}
