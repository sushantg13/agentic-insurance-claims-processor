"""Extract a fact sheet from one screened claim.

Claude lists every fact the claimant's text states, each with the exact words it
came from. Code then drops any fact whose quote is not in the text. The result
moves the claim from SCREENED in one conditional write:

- EXTRACTED: at least one fact stands. The assessment reads the sheet.
- FLAGGED: the model found text addressed to an AI. A person looks; no AI stage reads it.
- NEEDS_REVIEW: the model gave no sheet, or no fact passed the quote check.

If the model cannot be reached the error is raised, SQS retries, and after the
last attempt the claim waits in the dead-letter queue, still SCREENED.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Callable

from botocore.exceptions import ClientError

from fact_extractor.llm import NoFactSheet, build_message
from fact_extractor.quotes import check_quotes, sources
from shared.evidence import load_claim
from shared.log import log

STATUS_SCREENED = "SCREENED"
STATUS_EXTRACTED = "EXTRACTED"
STATUS_FLAGGED = "FLAGGED"
STATUS_NEEDS_REVIEW = "NEEDS_REVIEW"


class RunOutcome(str, Enum):
    DONE = "DONE"
    ALREADY_DONE = "ALREADY_DONE"
    NOT_FOUND = "NOT_FOUND"


@dataclass
class FactExtractorDeps:
    """Everything the fact extractor touches, passed in so tests can supply fakes."""

    s3: Any
    claims: Any
    ask_model: Callable[[str], dict]
    now: Callable[[], datetime] = field(default=lambda: datetime.now(timezone.utc))
    usage: Callable[[], dict | None] = field(default=lambda: None)  # tokens this claim's model calls used


def extract_facts(claim_id: str, deps: FactExtractorDeps) -> RunOutcome:
    item = deps.claims.get_item(Key={"claim_id": claim_id}, ConsistentRead=True).get("Item")
    if item is None:
        log("fact_extractor.claim_not_found", claim_id=claim_id)
        return RunOutcome.NOT_FOUND
    if item.get("status") != STATUS_SCREENED:
        log("fact_extractor.already_done", claim_id=claim_id, status=item.get("status"))
        return RunOutcome.ALREADY_DONE

    claim = load_claim(deps.s3, item)
    texts = sources(claim)
    product = item.get("precheck", {}).get("policy_as_seen", {}).get("product", "unknown")
    status, record = _fact_sheet(deps.ask_model, build_message(claim, product, texts), texts)
    record["extracted_at"] = deps.now().isoformat()
    if usage := deps.usage():
        record["usage"] = usage

    try:
        deps.claims.update_item(
            Key={"claim_id": claim_id},
            UpdateExpression="SET #status = :next, facts = :facts, updated_at = :ts",
            ConditionExpression="#status = :screened",
            ExpressionAttributeNames={"#status": "status"},
            ExpressionAttributeValues={
                ":next": status,
                ":facts": record,
                ":screened": STATUS_SCREENED,
                ":ts": record["extracted_at"],
            },
        )
    except ClientError as err:
        if err.response["Error"]["Code"] != "ConditionalCheckFailedException":
            raise
        log("fact_extractor.already_done", claim_id=claim_id)
        return RunOutcome.ALREADY_DONE

    log(
        "fact_extractor." + status.lower(),
        claim_id=claim_id,
        facts=len(record["facts"]),
        unsupported=len(record["unsupported"]),
        review_reason=record.get("review_reason"),
    )
    return RunOutcome.DONE


def _fact_sheet(ask_model: Callable[[str], dict], message: str, texts: dict[str, str]) -> tuple[str, dict]:
    """Ask the model, check its quotes, and decide the next status."""
    try:
        sheet = ask_model(message)
    except NoFactSheet as err:
        empty = {"facts": [], "form_mismatches": [], "unsupported": [], "contains_instructions": False}
        return STATUS_NEEDS_REVIEW, {**empty, "review_reason": f"no fact sheet from the model ({err})"}

    facts, bad_facts = check_quotes(sheet["facts"], texts)
    mismatches, bad_mismatches = check_quotes(sheet["form_mismatches"], texts)
    record = {
        "facts": facts,
        "form_mismatches": mismatches,
        # Kept, not deleted, so a person can see what the model claimed and why it was dropped.
        "unsupported": bad_facts + bad_mismatches,
        "contains_instructions": sheet["contains_instructions"],
    }
    if sheet["contains_instructions"]:
        return STATUS_FLAGGED, {**record, "review_reason": "the model found text addressed to an AI"}
    if not facts:
        return STATUS_NEEDS_REVIEW, {**record, "review_reason": "no fact passed the quote check"}
    return STATUS_EXTRACTED, record
