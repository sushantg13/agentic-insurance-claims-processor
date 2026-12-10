"""Write a claim's audit records: one per event, once, never changed.

Triggered from the claims stream when a claim becomes DECIDED, ROUTED or FINALISED. The claim is
read fresh and every event it has reached is recorded if it isn't already, so a late or repeated
message records nothing twice and a missed one is caught up by the next.

Each record goes to two places:
- the evidence bucket (Object Lock), as JSON under claims/<claim_id>/audit/: the copy no one can
  change or delete while it is locked;
- the audit table, for queries by claim, policyholder, date and outcome. Its writes are
  conditional ("only if new"), and no role is allowed to update or delete its items.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable

from botocore.exceptions import ClientError

from audit.record import build, events, to_json
from shared.log import log


@dataclass
class AuditDeps:
    claims: Any
    audit: Any
    pds: Any
    s3: Any
    evidence_bucket: str
    versions: dict = field(default_factory=dict)  # commit, prompts and model, from the deployment
    now: Callable[[], datetime] = lambda: datetime.now(timezone.utc)


def record_claim(claim_id: str, deps: AuditDeps) -> list[str]:
    """Records every audit event the claim has reached and isn't yet recorded. Returns the new ones."""
    item = deps.claims.get_item(Key={"claim_id": claim_id}, ConsistentRead=True).get("Item")
    if item is None:
        log("audit.claim_not_found", claim_id=claim_id)
        return []
    written = []
    for event, at in events(item):
        event_key = f"{at}#{event}"
        if deps.audit.get_item(Key={"claim_id": claim_id, "event_key": event_key}, ConsistentRead=True).get("Item"):
            continue
        record = build(item, event, at, {**deps.versions, "pds_corpus_version": _pds_version(item, deps)})
        body = to_json(record)
        evidence_key = f"claims/{claim_id}/audit/{event_key.replace(':', '').replace('+', '_')}.json"
        _put_once(deps, evidence_key, body)
        final = record["final_determination"]
        try:
            deps.audit.put_item(
                Item={
                    "claim_id": claim_id,
                    "event_key": event_key,
                    "event": event,
                    "recorded_at": deps.now().isoformat(),
                    "event_date": at[:10],
                    "event_at": at,
                    "policyholder_id": record["policyholder_id"] or "unknown",
                    "outcome": final["outcome"] if final else "awaiting_review",
                    "record": record,
                    "record_sha256": hashlib.sha256(body).hexdigest(),
                    "evidence_key": f"s3://{deps.evidence_bucket}/{evidence_key}",
                },
                ConditionExpression="attribute_not_exists(event_key)",
            )
        except ClientError as err:
            if err.response["Error"]["Code"] != "ConditionalCheckFailedException":
                raise
            continue  # another delivery recorded it first
        written.append(event_key)
        log("audit.recorded", claim_id=claim_id, audit_event=event, at=at)
    return written


def _put_once(deps: AuditDeps, key: str, body: bytes) -> None:
    """Stores the record's JSON unless it is already there (a retry after the table write failed)."""
    try:
        deps.s3.put_object(Bucket=deps.evidence_bucket, Key=key, Body=body, ContentType="application/json",
                           ChecksumAlgorithm="SHA256", IfNoneMatch="*")
    except ClientError as err:
        if err.response["Error"]["Code"] not in ("PreconditionFailed", "ConditionalRequestConflict"):
            raise


def _pds_version(item: dict, deps: AuditDeps) -> str | None:
    """The PDS the claim was assessed against, pinned to the exact source ingestion read."""
    pds_id = item.get("pds_id")
    if not pds_id:
        return None
    pds = deps.pds.get_item(Key={"pds_id": pds_id}).get("Item") or {}
    sha = pds.get("source_sha256")
    return f"{pds_id}@sha256:{sha[:12]}" if sha else pds_id
