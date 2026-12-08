import copy
from datetime import datetime, timezone
from decimal import Decimal

import pytest

from worker.decision import DecideOutcome, always_route_rules, decide, decide_claim

AT = datetime(2026, 12, 8, 1, 2, 3, tzinfo=timezone.utc)
COVERAGE = {
    "pds_id": "CLA-HOME-2024",
    "clause": "4.3",
    "title": "Burglary, Theft or attempted Theft",
    "reason": "A forced entry and theft.",
    "citations": [{"path": "theft.md", "lines": "23", "text": "Cover for loss as a result of [Theft](../glossary/theft.md).[^pds]"}],
    "warnings": [],
}
PASS = {"result": "PASS", "id": "4.3.3", "text": "48 hours.", "detail": "incident 1214 hours after cover started"}


def verdict(exclusion_id, result):
    said = {"says": "A laptop is a computer.", "label": "met", "reason": "F7 says a laptop was taken."}
    group = {"verdict": "unresolved" if result == "unresolved" else "applies", "conditions": [said], "exceptions": []}
    return {"id": exclusion_id, "verdict": result, "wording": "We will not Cover you.", "groups": [group]}


def judged(verdicts=(), waiting=PASS, amount=4300, event_type="theft"):
    return {
        "claim_id": "CLM-2026-000101",
        "status": "EXCLUSIONS_JUDGED",
        "claimed_amount_aud": Decimal(amount),
        "event_type": event_type,
        "coverage": COVERAGE,
        "exclusions": {"waiting_period": waiting},
        "exclusion_verdicts": {"verdicts": list(verdicts)},
    }


def test_a_covered_claim_with_no_exclusion_applying_is_approved_on_the_agent_path():
    decision = decide(judged([verdict("8.12", "does_not_apply")]))

    assert decision["outcome"] == "approved"
    assert decision["confidence"] == Decimal("1.0")
    assert decision["routing_decision"] == {
        "path": "agent",
        "confidence_threshold": Decimal("0.95"),
        "always_route_rules_triggered": [],
    }
    assert decision["exclusions_considered"] == ["8.12: does_not_apply"]
    assert decision["cited_clauses"][0]["snippet"] == "Cover for loss as a result of Theft."


def test_an_exclusion_that_applies_rejects_the_claim_and_is_cited():
    decision = decide(judged([verdict("4.1.2-b1", "applies")]))

    assert decision["outcome"] == "rejected"
    assert decision["routing_decision"]["path"] == "agent"
    assert decision["cited_clauses"][-1]["clause"] == "4.1.2-b1"
    assert "F7 says a laptop was taken." in decision["cited_clauses"][-1]["relevance"]


def test_an_unresolved_exclusion_keeps_the_best_effort_approval_but_routes():
    decision = decide(judged([verdict("8.19", "unresolved")]))

    assert decision["outcome"] == "approved"
    assert decision["confidence"] == Decimal("0.6")
    assert decision["routing_decision"]["path"] == "assessor"


def test_an_unresolved_exclusion_does_not_lower_a_rejection_already_shown():
    decision = decide(judged([verdict("4.1.2-b1", "applies"), verdict("8.32", "unresolved")]))

    assert (decision["outcome"], decision["confidence"]) == ("rejected", Decimal("1.0"))
    assert decision["routing_decision"]["path"] == "agent"


def test_an_incident_inside_the_waiting_period_is_rejected():
    waiting = {**PASS, "result": "WITHIN", "detail": "incident 10 hours after cover started"}

    decision = decide(judged(waiting=waiting))

    assert decision["outcome"] == "rejected"
    assert decision["cited_clauses"][-1]["clause"] == "4.3.3"


def test_no_cover_is_rejected_and_routed():
    item = {"status": "NO_COVER", "claimed_amount_aud": 100, "coverage": {"reason": "Nothing fits."}}

    decision = decide(item)

    assert (decision["outcome"], decision["confidence"]) == ("rejected", Decimal("0.9"))
    assert decision["routing_decision"]["path"] == "assessor"


def test_coverage_with_no_answer_is_undetermined_and_routed():
    item = {"status": "NEEDS_REVIEW", "claimed_amount_aud": 100, "coverage": {"review_reason": "no answer"}}

    decision = decide(item)

    assert (decision["outcome"], decision["confidence"]) == ("undetermined", Decimal("0.0"))
    assert decision["routing_decision"]["path"] == "assessor"


@pytest.mark.parametrize(
    "amount, event_type, rules",
    [
        (50_000, "theft", []),
        (50_001, "theft", ["claim_above_50000"]),
        (46_500, "storm", ["environmental_disaster"]),
        (60_000, "flood", ["claim_above_50000", "environmental_disaster"]),
    ],
)
def test_always_route_rules(amount, event_type, rules):
    assert always_route_rules(judged(amount=amount, event_type=event_type)) == rules


def test_a_disaster_cover_routes_even_when_the_event_type_does_not_say_so():
    item = judged(event_type="other")
    item["coverage"] = {**COVERAGE, "title": "Storm and Rainwater Runoff"}

    assert always_route_rules(item) == ["environmental_disaster"]


def test_a_rule_routes_a_claim_at_full_confidence():
    decision = decide(judged(event_type="storm"))

    assert decision["confidence"] == Decimal("1.0")
    assert decision["routing_decision"]["path"] == "assessor"


# --- the stage ---


def test_decide_claim_moves_a_judged_claim_to_decided(aws):
    aws.claims.put_item(Item=judged())

    assert decide_claim("CLM-2026-000101", aws.claims, now=lambda: AT) is DecideOutcome.DECIDED

    stored = aws.claims.get_item(Key={"claim_id": "CLM-2026-000101"})["Item"]
    assert stored["status"] == "DECIDED"
    assert stored["decision"]["outcome"] == "approved"
    assert stored["decision"]["decided_at"] == AT.isoformat()


def test_a_routed_claim_moves_to_routed(aws):
    aws.claims.put_item(Item=judged(event_type="storm"))

    decide_claim("CLM-2026-000101", aws.claims, now=lambda: AT)

    assert aws.claims.get_item(Key={"claim_id": "CLM-2026-000101"})["Item"]["status"] == "ROUTED"


def test_a_decided_claim_is_not_decided_again(aws):
    aws.claims.put_item(Item=judged())
    decide_claim("CLM-2026-000101", aws.claims, now=lambda: AT)
    first = copy.deepcopy(aws.claims.get_item(Key={"claim_id": "CLM-2026-000101"})["Item"])

    assert decide_claim("CLM-2026-000101", aws.claims) is DecideOutcome.ALREADY_DECIDED
    assert aws.claims.get_item(Key={"claim_id": "CLM-2026-000101"})["Item"] == first


def test_a_flagged_claim_is_never_decided(aws):
    aws.claims.put_item(Item={"claim_id": "CLM-2026-000101", "status": "FLAGGED"})

    assert decide_claim("CLM-2026-000101", aws.claims) is DecideOutcome.ALREADY_DECIDED


def test_a_message_for_an_unknown_claim_is_dropped_without_creating_it(aws):
    assert decide_claim("CLM-0000-000000", aws.claims) is DecideOutcome.NOT_FOUND
    assert "Item" not in aws.claims.get_item(Key={"claim_id": "CLM-0000-000000"})
