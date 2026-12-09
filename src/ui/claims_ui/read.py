"""Everything the claims UI shows, read from AWS. Nothing here writes.

The pipeline already keeps what the UI needs:
- the claim item holds each stage's record, each with its own timestamp;
- the evidence bucket holds the submitted documents under claims/<claim_id>/<sha256>/, and one
  trace per stage run under claims/<claim_id>/assessment/ (a rerun keeps its own);
- each Lambda logs JSON lines that name the claim;
- the knowledge bucket holds each PDS's files, for the lines a citation points to.

The Reader takes its clients and names in, so tests can give it moto's.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any

# A claim in one of these has finished the pipeline.
FINAL = ("DECIDED", "ROUTED", "FLAGGED", "INELIGIBLE")
# A claim not in a final status and not updated for this long is shown as stuck.
STUCK_AFTER = timedelta(minutes=15)
# Logs are searched from this long before the claim was submitted.
LOG_LEAD = timedelta(hours=1)


class NotFound(Exception):
    """The claim or file does not exist, or the name asks for something outside the claim."""


@dataclass
class Config:
    claims_table: str
    evidence_bucket: str
    knowledge_bucket: str
    log_groups: dict[str, str] = field(default_factory=dict)  # stage name -> log group
    dlq_urls: dict[str, str] = field(default_factory=dict)  # queue name -> url
    pipe_prefix: str = ""
    expected_dir: Path | None = None  # a folder of <name>/claim-<id>.json and <name>/expected.json


def plain(value: Any) -> Any:
    """The value with DynamoDB's Decimals turned into ints and floats, so it is JSON."""
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    if isinstance(value, dict):
        return {key: plain(item) for key, item in value.items()}
    if isinstance(value, list):
        return [plain(item) for item in value]
    return value


class Reader:
    def __init__(self, config: Config, s3: Any, dynamodb: Any, sqs: Any = None, logs: Any = None, pipes: Any = None):
        self.config = config
        self.s3 = s3
        self.claims = dynamodb.Table(config.claims_table)
        self.sqs = sqs
        self.logs = logs
        self.pipes = pipes

    # --- claims ---

    def list_claims(self, now: datetime | None = None) -> list[dict]:
        """One row per claim, newest update first."""
        now = now or datetime.now(timezone.utc)
        items, kwargs = [], {}
        while True:
            page = self.claims.scan(**kwargs)
            items += page["Items"]
            if "LastEvaluatedKey" not in page:
                break
            kwargs["ExclusiveStartKey"] = page["LastEvaluatedKey"]
        rows = [_row(plain(item), now) for item in items]
        return sorted(rows, key=lambda row: row["updated_at"] or "", reverse=True)

    def claim(self, claim_id: str) -> dict:
        item = self.claims.get_item(Key={"claim_id": claim_id}).get("Item")
        if item is None:
            raise NotFound(claim_id)
        return plain(item)

    # --- evidence ---

    def files(self, claim_id: str) -> list[dict]:
        """Every file the evidence bucket holds for the claim, by its name under claims/<claim_id>/."""
        prefix = f"claims/{claim_id}/"
        found = []
        for page in self.s3.get_paginator("list_objects_v2").paginate(Bucket=self.config.evidence_bucket, Prefix=prefix):
            for obj in page.get("Contents", []):
                name = obj["Key"][len(prefix):]
                found.append({
                    "name": name,
                    "kind": "trace" if name.startswith("assessment/") else "document",
                    "size": obj["Size"],
                    "modified": obj["LastModified"].isoformat(),
                })
        return sorted(found, key=lambda f: (f["kind"], f["modified"]))

    def file(self, claim_id: str, name: str) -> dict:
        """One evidence file. JSON comes back parsed; anything else as text."""
        if not name or ".." in name.split("/") or name.startswith("/"):
            raise NotFound(name)
        try:
            body = self.s3.get_object(Bucket=self.config.evidence_bucket, Key=f"claims/{claim_id}/{name}")["Body"].read()
        except self.s3.exceptions.NoSuchKey:
            raise NotFound(name) from None
        text = body.decode("utf-8", errors="replace")
        try:
            return {"name": name, "json": json.loads(text)}
        except json.JSONDecodeError:
            return {"name": name, "text": text}

    # --- logs ---

    def claim_logs(self, claim_id: str, limit: int = 500) -> list[dict]:
        """Every log line that names the claim, from every stage, oldest first."""
        claim = self.claim(claim_id)
        since = datetime.fromisoformat(claim.get("submitted_at") or "1970-01-01T00:00:00+00:00") - LOG_LEAD
        lines = []
        for stage, group in self.config.log_groups.items():
            kwargs = {
                "logGroupName": group,
                "filterPattern": f'"{claim_id}"',
                "startTime": int(since.timestamp() * 1000),
            }
            try:
                for page in self.logs.get_paginator("filter_log_events").paginate(**kwargs):
                    for event in page["events"]:
                        lines.append({"at": event["timestamp"], "stage": stage, "message": event["message"].strip()})
            except self.logs.exceptions.ResourceNotFoundException:
                continue
        return sorted(lines, key=lambda line: line["at"])[:limit]

    # --- health ---

    def health(self) -> dict:
        """How many messages wait in each dead-letter queue, and each pipe's state."""
        dlqs = {}
        for name, url in self.config.dlq_urls.items():
            attributes = self.sqs.get_queue_attributes(QueueUrl=url, AttributeNames=["ApproximateNumberOfMessages"])
            dlqs[name] = int(attributes["Attributes"]["ApproximateNumberOfMessages"])
        pipes = {}
        if self.pipes is not None:
            for pipe in self.pipes.list_pipes(NamePrefix=self.config.pipe_prefix).get("Pipes", []):
                pipes[pipe["Name"].removeprefix(self.config.pipe_prefix)] = pipe["CurrentState"]
        return {"dlqs": dlqs, "pipes": pipes}

    # --- PDS ---

    def pds_lines(self, pds_id: str, path: str, lines: str = "") -> dict:
        """A PDS file, or the lines a citation names ("23" or "23-24"), from the knowledge bucket."""
        if not path or ".." in path.split("/") or path.startswith("/"):
            raise NotFound(path)
        try:
            body = self.s3.get_object(Bucket=self.config.knowledge_bucket, Key=f"{pds_id}/{path}")["Body"].read()
        except self.s3.exceptions.NoSuchKey:
            raise NotFound(path) from None
        all_lines = body.decode("utf-8").splitlines()
        if lines:
            first, _, last = lines.partition("-")
            start, end = int(first), int(last or first)
            all_lines = all_lines[start - 1:end]
        return {"pds_id": pds_id, "path": path, "lines": lines, "text": "\n".join(all_lines)}

    # --- answer key ---

    def expected(self, claim_id: str) -> dict | None:
        """The sample claim's answer key, when the claim is one of the samples."""
        folder = self.config.expected_dir
        if folder is None:
            return None
        for claim_file in folder.glob(f"*/claim-{claim_id}.json"):
            key = claim_file.parent / "expected.json"
            if key.exists():
                return {"sample": claim_file.parent.name, **json.loads(key.read_text())}
        return None


def _row(item: dict, now: datetime) -> dict:
    decision = item.get("decision", {})
    updated = item.get("updated_at") or item.get("submitted_at")
    stuck = item.get("status") not in FINAL and updated is not None and now - datetime.fromisoformat(updated) > STUCK_AFTER
    return {
        "claim_id": item["claim_id"],
        "product": item.get("product"),
        "event_type": item.get("event_type"),
        "amount": item.get("claimed_amount_aud"),
        "status": item.get("status"),
        "cover": item.get("coverage", {}).get("clause"),
        "outcome": decision.get("outcome"),
        "path": decision.get("routing_decision", {}).get("path"),
        "confidence": decision.get("confidence"),
        "submitted_at": item.get("submitted_at"),
        "updated_at": updated,
        "stuck": stuck,
    }
