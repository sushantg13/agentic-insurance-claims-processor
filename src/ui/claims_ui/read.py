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

from botocore.exceptions import ClientError

from claims_ui import system

# A claim in one of these has finished the pipeline.
FINAL = ("DECIDED", "ROUTED", "FINALISED", "FLAGGED", "INELIGIBLE")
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
    pds_table: str = ""
    pds_sources_bucket: str = ""
    inbox_bucket: str = ""
    intake_log_table: str = ""
    audit_table: str = ""
    log_groups: dict[str, str] = field(default_factory=dict)  # stage name -> log group
    dlq_urls: dict[str, str] = field(default_factory=dict)  # queue name -> url
    pipe_prefix: str = ""
    region: str = ""
    project: str = ""
    env: str = ""
    prefix: str = ""  # "<project>-<env>", the start of every resource name
    repo_url: str = ""  # where the code links on the developer pages go
    prices: dict = field(default_factory=dict)  # model -> US dollars per million tokens (system.py)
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
    def __init__(self, config: Config, s3: Any, dynamodb: Any, sqs: Any = None, logs: Any = None, pipes: Any = None,
                 tagging: Any = None):
        self.config = config
        self.s3 = s3
        self.claims = dynamodb.Table(config.claims_table)
        self.pds = dynamodb.Table(config.pds_table) if config.pds_table else None
        self.intake_log = dynamodb.Table(config.intake_log_table) if config.intake_log_table else None
        self.audit = dynamodb.Table(config.audit_table) if config.audit_table else None
        self.sqs = sqs
        self.logs = logs
        self.pipes = pipes
        self.tagging = tagging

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

    def list_pds(self) -> list[dict]:
        """One row per PDS the pipeline knows, newest first: its status and, if it failed, why."""
        rows = [_pds_row(plain(item)) for item in _scan(self.pds)]
        return sorted(rows, key=lambda row: row["received_at"] or "", reverse=True)

    def pds_markdown(self, pds_id: str) -> str:
        """The PDS's Markdown exactly as ingested: the uploaded version the pds table recorded."""
        item = self.pds.get_item(Key={"pds_id": pds_id}).get("Item") if self.pds else None
        if item is None:
            raise NotFound(pds_id)
        source = item.get("source") or {}
        # A PDS registered before ingestion existed has no recorded source; its file sits at the usual key.
        get = {"Bucket": source.get("bucket") or self.config.pds_sources_bucket,
               "Key": source.get("key") or f"{item.get('product', 'home')}/{pds_id}.md"}
        if source.get("version_id"):
            get["VersionId"] = source["version_id"]
        try:
            return self.s3.get_object(**get)["Body"].read().decode("utf-8")
        except ClientError:  # no such key or version
            raise NotFound(f"{pds_id} source") from None

    # --- uploads ---

    def intake_results(self, folder: str) -> list[dict]:
        """What intake decided about the files uploaded into one inbox folder."""
        prefix = f"s3://{self.config.inbox_bucket}/{folder}/"
        results = [plain(item) for item in _scan(self.intake_log) if str(item.get("source", "")).startswith(prefix)]
        return sorted(results, key=lambda item: item.get("recorded_at", ""))

    # --- business metrics ---

    def metrics(self) -> dict:
        """Claurich's two measures, from the claims as they stand.

        - Auto-decision rate: claims the agent decided without an assessor, of all claims that have
          finished the pipeline (decided, routed, finalised, flagged or ineligible).
        - Agreement rate: reviews where the assessor agreed with the agent, of all reviews.
        """
        items = _scan(self.claims)
        status = [item.get("status") for item in items]
        finished = sum(s in ("DECIDED", "ROUTED", "FINALISED", "FLAGGED", "INELIGIBLE") for s in status)
        auto = status.count("DECIDED")
        actions = [item["review"]["action"] for item in items if item.get("review")]
        agreed = actions.count("agree")
        return {
            "auto_decision": {"count": auto, "of": finished, "rate": auto / finished if finished else None, "target": 0.8},
            "agreement": {"count": agreed, "of": len(actions), "rate": agreed / len(actions) if actions else None, "target": 0.75},
            "awaiting_review": status.count("ROUTED"),
            "reviews": {action: actions.count(action) for action in ("agree", "override", "challenge")},
        }

    # --- the system itself (developer view) ---

    def system(self) -> dict:
        """The steps, with where each one's code, Lambda, queue and logs are, and the prices costs use."""
        steps = []
        for step in system.STEPS:
            log_group = self.config.log_groups.get(step["stage"])
            steps.append({
                **{key: value for key, value in step.items() if key not in ("done", "usage", "model_at")},
                "uses_model": "usage" in step,
                "lambda": f"{self.config.prefix}-{step['slug']}",
                "queue": f"{self.config.prefix}-{step.get('queue', step['slug'])}" if step["id"] != "intake" else None,
                "pipe": f"{self.config.prefix}-claims-to-{step.get('pipe', step['slug'])}" if step["id"] != "intake" else None,
                "dlq": step.get("dlq", step["stage"]) if step.get("dlq", step["stage"]) in self.config.dlq_urls else None,
                "log_group": log_group,
                "logs": system.log_link(self.config.region, log_group) if log_group else None,
            })
        return {"steps": steps, "prices": self.config.prices, "repo_url": self.config.repo_url,
                "region": self.config.region, "prefix": self.config.prefix}

    def overview(self) -> dict:
        return system.overview([plain(item) for item in _scan(self.claims)], self.config.prices)

    def trace(self, claim_id: str) -> dict:
        steps = system.trace(self.claim(claim_id), self.config.prices)
        return {"steps": steps, "cost": system.claim_cost(steps)}

    def resources(self) -> list[dict]:
        if self.tagging is None:
            return []
        return system.resources(self.tagging, self.config.project, self.config.env, self.config.prefix)

    # --- audit trail ---

    def audit_records(self, claim_id: str) -> list[dict]:
        """Every audit record for a claim, oldest first."""
        if self.audit is None:
            return []
        from boto3.dynamodb.conditions import Key

        items, kwargs = [], {"KeyConditionExpression": Key("claim_id").eq(claim_id)}
        while True:
            page = self.audit.query(**kwargs)
            items += page["Items"]
            if "LastEvaluatedKey" not in page:
                break
            kwargs["ExclusiveStartKey"] = page["LastEvaluatedKey"]
        return [_audit_row(plain(item)) for item in items]

    def search_audit(self, policyholder: str = "", date: str = "", outcome: str = "", limit: int = 200) -> list[dict]:
        """Audit records by policyholder, by day (YYYY-MM-DD) or by outcome, newest first."""
        from boto3.dynamodb.conditions import Key

        if policyholder:
            index, key = "by_policyholder", Key("policyholder_id").eq(policyholder)
        elif date:
            index, key = "by_date", Key("event_date").eq(date)
        elif outcome:
            index, key = "by_outcome", Key("outcome").eq(outcome)
        else:
            raise NotFound("give a policyholder, a date or an outcome")
        page = self.audit.query(IndexName=index, KeyConditionExpression=key, ScanIndexForward=False, Limit=limit)
        return [_audit_row(plain(item)) for item in page["Items"]]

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


def _scan(table: Any) -> list[dict]:
    if table is None:
        return []
    items, kwargs = [], {}
    while True:
        page = table.scan(**kwargs)
        items += page["Items"]
        if "LastEvaluatedKey" not in page:
            return items
        kwargs["ExclusiveStartKey"] = page["LastEvaluatedKey"]


def _audit_row(item: dict) -> dict:
    return {key: item.get(key) for key in ("claim_id", "event_key", "event", "event_at", "recorded_at", "policyholder_id",
                                           "outcome", "record", "record_sha256", "evidence_key")}


def _pds_row(item: dict) -> dict:
    bundle = item.get("bundle") or {}
    return {
        "pds_id": item["pds_id"],
        "product": item.get("product"),
        "status": item.get("status"),
        "received_at": item.get("received_at"),
        "ready_at": item.get("ready_at"),
        "failed_at": item.get("failed_at"),
        "exclusions": bundle.get("exclusions"),
        "problems": item.get("problems", []),
        "uploaded_by": (item.get("source") or {}).get("uploaded_by"),
        "adopted": bool(item.get("adopted")),
    }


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
        "rules": decision.get("routing_decision", {}).get("always_route_rules_triggered", []),
        "final_outcome": item.get("final_determination", {}).get("outcome"),
        "review_action": item.get("review", {}).get("action"),
        "policyholder_id": item.get("policyholder_id"),
        "decided_at": decision.get("decided_at"),
        "confidence": decision.get("confidence"),
        "submitted_at": item.get("submitted_at"),
        "updated_at": updated,
        "stuck": stuck,
    }
