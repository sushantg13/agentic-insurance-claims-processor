"""Find the cover for one extracted claim.

The coverage agent reads the fact sheet, writes the cause chain, reads the claim's PDS and names
the cover, citing its lines. The result moves the claim from EXTRACTED in one conditional write:

- COVERED: a cover was found. The exclusions stage reads `coverage`.
- NO_COVER: no cover fits. The claim goes to the decision as a decline.
- NEEDS_REVIEW: the agent gave no answer, or its citations failed every retry. A person looks.

The claim item holds a summary under `coverage`: what later stages read. The agent's full working
(every step, its reasoning and the files it read) can be large, so it goes to the evidence bucket
under claims/<claim_id>/assessment/, write-once like the rest of the evidence, and the summary
points to it.

If the model cannot be reached the error is raised, SQS retries, and after the last attempt the
claim waits in the dead-letter queue, still EXTRACTED.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Callable

from botocore.exceptions import ClientError

from coverage.agent import NoAnswer, Result
from coverage.knowledge import Knowledge
from shared.log import log

STATUS_EXTRACTED = "EXTRACTED"
STATUS_COVERED = "COVERED"
STATUS_NO_COVER = "NO_COVER"
STATUS_NEEDS_REVIEW = "NEEDS_REVIEW"

# The policy fields the agent sees, as the <policy> block. Only these, as in the runs it was tuned on.
POLICY_FIELDS = ("policy_id", "product", "cover", "pds_id")


class RunOutcome(str, Enum):
    DONE = "DONE"
    ALREADY_DONE = "ALREADY_DONE"
    NOT_FOUND = "NOT_FOUND"


@dataclass
class CoverageDeps:
    """Everything the coverage stage touches, passed in so tests can supply fakes."""

    s3: Any
    claims: Any
    evidence_bucket: str
    knowledge_bucket: str
    find_cover: Callable[[Knowledge, list[str], dict], Result]
    now: Callable[[], datetime] = field(default=lambda: datetime.now(timezone.utc))
    usage: Callable[[], dict | None] = field(default=lambda: None)  # tokens this claim's model calls used


def assess_coverage(claim_id: str, deps: CoverageDeps) -> RunOutcome:
    item = deps.claims.get_item(Key={"claim_id": claim_id}, ConsistentRead=True).get("Item")
    if item is None:
        log("coverage.claim_not_found", claim_id=claim_id)
        return RunOutcome.NOT_FOUND
    if item.get("status") != STATUS_EXTRACTED:
        log("coverage.already_done", claim_id=claim_id, status=item.get("status"))
        return RunOutcome.ALREADY_DONE

    facts = [entry["fact"] for entry in item["facts"]["facts"]]
    policy = {name: item["precheck"]["policy_as_seen"][name] for name in POLICY_FIELDS}
    knowledge = Knowledge(s3=deps.s3, bucket=deps.knowledge_bucket, pds_id=policy["pds_id"])
    try:
        result = deps.find_cover(knowledge, facts, policy)
        status, record = _summary(result)
        trace = {"steps": [asdict(step) for step in result.steps]}
    except NoAnswer as err:
        status, record = STATUS_NEEDS_REVIEW, {"review_reason": f"coverage gave no answer ({err})"}
        trace = {"error": str(err)}
    # Taken once the agent has finished, so the claim's updated_at is when coverage was decided.
    assessed_at = deps.now()
    trace["files_read"] = [asdict(read) for read in knowledge.reads]
    record["pds_id"] = policy["pds_id"]
    record["assessed_at"] = assessed_at.isoformat()
    if usage := deps.usage():
        record["usage"] = usage
    record["trace"] = _store_trace(deps, claim_id, assessed_at, trace)

    try:
        deps.claims.update_item(
            Key={"claim_id": claim_id},
            UpdateExpression="SET #status = :next, coverage = :coverage, updated_at = :ts",
            ConditionExpression="#status = :extracted",
            ExpressionAttributeNames={"#status": "status"},
            ExpressionAttributeValues={
                ":next": status,
                ":coverage": record,
                ":extracted": STATUS_EXTRACTED,
                ":ts": record["assessed_at"],
            },
        )
    except ClientError as err:
        if err.response["Error"]["Code"] != "ConditionalCheckFailedException":
            raise
        log("coverage.already_done", claim_id=claim_id)
        return RunOutcome.ALREADY_DONE

    log(
        "coverage." + status.lower(),
        claim_id=claim_id,
        clause=record.get("clause"),
        warnings=len(record.get("warnings", [])),
        review_reason=record.get("review_reason"),
    )
    return RunOutcome.DONE


def _summary(result: Result) -> tuple[str, dict]:
    """What later stages read: the cover, why, its cited lines, the chain and each item."""
    answer = result.answer
    record = {
        "clause": answer["clause"],
        "title": answer["title"],
        "reason": answer["reason"],
        "citations": [asdict(cited) for cited in result.citations],
        "chain": result.chain,
        "items": [asdict(item) for item in result.items],
        "warnings": result.warnings,
    }
    return (STATUS_NO_COVER if answer["clause"] == "none" else STATUS_COVERED), record


def _store_trace(deps: CoverageDeps, claim_id: str, at: datetime, trace: dict) -> str:
    key = f"claims/{claim_id}/assessment/coverage-{at:%Y%m%dT%H%M%S%fZ}.json"
    body = json.dumps(trace, indent=2, default=str).encode("utf-8")
    deps.s3.put_object(
        Bucket=deps.evidence_bucket, Key=key, Body=body, ContentType="application/json", ChecksumAlgorithm="SHA256"
    )
    return f"s3://{deps.evidence_bucket}/{key}"
