"""Decide a claim from what the stages before found, in code, and choose its path.

Three statuses arrive here: EXCLUSIONS_JUDGED (a cover was found and the flagged exclusions have
verdicts), NO_COVER and NEEDS_REVIEW (from coverage). No model is called.

The outcome:
- rejected: no cover; or the incident is inside the cover's waiting period; or an exclusion applies.
- approved: a cover was found and nothing above holds. An unresolved exclusion is not a rejection,
  since an exclusion has to be shown to apply, but it lowers the confidence so a person checks it.
- undetermined: coverage gave no answer.

The confidence is the lowest of these, starting at 1.0:
- 0.0  coverage gave no answer (NEEDS_REVIEW);
- 0.6  an exclusion is unresolved (a condition or exception is disputed, or something is missing)
        and nothing else rejects the claim: an open question cannot change a rejection already shown;
- 0.9  no cover was found (a decline on no cover is checked by a person);
- 0.9  the waiting period could not be checked.

The path: the assessor when the confidence is below 0.95 or an always-route rule fires, otherwise
the agent. The rules are checked whatever the confidence: a claim above $50,000 (exactly $50,000
does not fire it), and an environmental disaster (storm, flood or earthquake), from the claim's event
type or the cover's title.

The claim moves to DECIDED (agent path) or ROUTED (assessor path) in one conditional write, with
the decision under `decision`.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from decimal import Decimal
from enum import Enum
from typing import Any, Callable

from botocore.exceptions import ClientError

from shared.log import log

STATUS_EXCLUSIONS_JUDGED = "EXCLUSIONS_JUDGED"
STATUS_NO_COVER = "NO_COVER"
STATUS_NEEDS_REVIEW = "NEEDS_REVIEW"
STATUS_DECIDED = "DECIDED"
STATUS_ROUTED = "ROUTED"
READY = (STATUS_EXCLUSIONS_JUDGED, STATUS_NO_COVER, STATUS_NEEDS_REVIEW)

APPROVED, REJECTED, UNDETERMINED = "approved", "rejected", "undetermined"
THRESHOLD = Decimal("0.95")
AMOUNT_LIMIT = 50_000
DISASTERS = ("storm", "flood", "earthquake")


class DecideOutcome(str, Enum):
    DECIDED = "DECIDED"
    ALREADY_DECIDED = "ALREADY_DECIDED"
    NOT_FOUND = "NOT_FOUND"


def decide(item: dict) -> dict:
    """The decision for a claim item. Pure: reads the item, writes nothing."""
    status = item["status"]
    coverage = item.get("coverage", {})
    reasons, citations, considered = [], [], []
    confidence = Decimal("1.0")

    if status == STATUS_NEEDS_REVIEW:
        outcome, confidence = UNDETERMINED, Decimal("0.0")
        reasons.append(f"Coverage gave no answer: {coverage.get('review_reason', 'no reason recorded')}.")
    elif status == STATUS_NO_COVER:
        outcome, confidence = REJECTED, Decimal("0.9")
        reasons.append(f"No cover in the PDS fits this claim: {coverage.get('reason', '')}")
    else:
        outcome = APPROVED
        reasons.append(f"Covered under {coverage['clause']} {coverage['title']}: {coverage['reason']}")
        citations += [_cite_cover(coverage, cited) for cited in coverage.get("citations", [])]

        waiting = item["exclusions"]["waiting_period"]
        if waiting["result"] == "WITHIN":
            outcome = REJECTED
            reasons.append(f"The incident is inside the waiting period ({waiting['detail']}).")
            citations.append(_cite(coverage["pds_id"], waiting["id"], waiting["text"], "The cover's waiting period."))
        elif waiting["result"] == "UNKNOWN":
            confidence = min(confidence, Decimal("0.9"))
            reasons.append("The waiting period could not be checked.")

        unresolved = False
        for verdict in item["exclusion_verdicts"]["verdicts"]:
            considered.append(f"{verdict['id']}: {verdict['verdict']}")
            if verdict["verdict"] == "applies":
                outcome = REJECTED
                reasons.append(f"Exclusion {verdict['id']} applies. {_why(verdict)}")
                citations.append(_cite(coverage["pds_id"], verdict["id"], verdict["wording"], _why(verdict)))
            elif verdict["verdict"] == "unresolved":
                unresolved = True
                reasons.append(f"Exclusion {verdict['id']} is unresolved and needs a person. {_why(verdict)}")
                citations.append(_cite(coverage["pds_id"], verdict["id"], verdict["wording"], _why(verdict)))

        if unresolved and outcome == APPROVED:
            confidence = min(confidence, Decimal("0.6"))

    rules = always_route_rules(item)
    path = "assessor" if confidence < THRESHOLD or rules else "agent"
    return {
        "outcome": outcome,
        "confidence": confidence,
        "summary": " ".join(reasons),
        "cited_clauses": citations,
        "exclusions_considered": considered,
        "warnings": coverage.get("warnings", []),
        "routing_decision": {
            "path": path,
            "confidence_threshold": THRESHOLD,
            "always_route_rules_triggered": rules,
        },
    }


def always_route_rules(item: dict) -> list[str]:
    rules = []
    if Decimal(str(item.get("claimed_amount_aud", 0))) > AMOUNT_LIMIT:
        rules.append("claim_above_50000")
    title = item.get("coverage", {}).get("title", "").lower()
    if item.get("event_type", "").lower() in DISASTERS or any(word in title for word in DISASTERS):
        rules.append("environmental_disaster")
    return rules


def decide_claim(
    claim_id: str,
    claims: Any,
    now: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
) -> DecideOutcome:
    item = claims.get_item(Key={"claim_id": claim_id}, ConsistentRead=True).get("Item")
    if item is None:
        log("decision.claim_not_found", claim_id=claim_id)
        return DecideOutcome.NOT_FOUND
    if item.get("status") not in READY:
        log("decision.already_decided", claim_id=claim_id, status=item.get("status"))
        return DecideOutcome.ALREADY_DECIDED

    decision = {**decide(item), "decided_at": now().isoformat()}
    status = STATUS_DECIDED if decision["routing_decision"]["path"] == "agent" else STATUS_ROUTED
    try:
        claims.update_item(
            Key={"claim_id": claim_id},
            UpdateExpression="SET #status = :next, decision = :decision, updated_at = :ts",
            ConditionExpression="#status = :was",
            ExpressionAttributeNames={"#status": "status"},
            ExpressionAttributeValues={
                ":next": status,
                ":decision": decision,
                ":was": item["status"],
                ":ts": decision["decided_at"],
            },
        )
    except ClientError as err:
        if err.response["Error"]["Code"] != "ConditionalCheckFailedException":
            raise
        log("decision.already_decided", claim_id=claim_id)
        return DecideOutcome.ALREADY_DECIDED

    log(
        "decision." + status.lower(),
        claim_id=claim_id,
        outcome=decision["outcome"],
        confidence=str(decision["confidence"]),
        rules=decision["routing_decision"]["always_route_rules_triggered"],
    )
    return DecideOutcome.DECIDED


def _why(verdict: dict) -> str:
    """The judged lines behind a verdict, each with the facts it cites."""
    if not verdict["groups"]:
        return verdict.get("reason", "")
    lines = []
    for group in verdict["groups"]:
        if group["verdict"] == "not_met":
            continue
        for judged in group["conditions"] + group["exceptions"]:
            if judged.get("label") in ("met", "disputed", "unknown"):
                lines.append(f"{judged['says']} ({judged['label']}: {judged['reason']})")
    return " ".join(lines)


def _cite_cover(coverage: dict, cited: dict) -> dict:
    return _cite(coverage["pds_id"], coverage["clause"], cited["text"], "The insuring clause the claim rests on.")


def _cite(pds_id: str, clause: str, text: str, relevance: str) -> dict:
    return {"pds_id": pds_id, "clause": clause, "snippet": _snippet(text), "relevance": relevance}


def _snippet(text: str) -> str:
    """The wording without markdown links, headings or footnotes, cut to 300 characters."""
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"\[\^[^\]]+\]|^#+\s*", "", text, flags=re.M)
    text = re.sub(r"\s+", " ", text).strip()
    return text[:300]
