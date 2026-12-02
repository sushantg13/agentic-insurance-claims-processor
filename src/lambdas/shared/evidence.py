"""Reading the claim copy intake stored in the evidence bucket."""

from __future__ import annotations

import json
from typing import Any


def load_claim(s3: Any, item: dict) -> dict:
    """Read the exact claim version intake stored. The precheck has already verified its hash."""
    record = next(e for e in item["evidence"] if e["kind"] == "claim")
    bucket, key = record["stored_at"].removeprefix("s3://").split("/", 1)
    request = {"Bucket": bucket, "Key": key}
    if record.get("version_id"):
        request["VersionId"] = record["version_id"]
    return json.loads(s3.get_object(**request)["Body"].read())
