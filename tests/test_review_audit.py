"""The assessor's review (Agree, Override), the audit record and the business metrics.

B4.3 the three review actions (Challenge is not built yet: its test is skipped, with the reason);
B4.4 the letter rule on both paths; B4.5 every claim readable with its reasoning; D3.2 the audit
record: minimum fields, written once, queryable; B2.2 the system version on every record;
D3.3 the business metrics.
"""

import json
from datetime import datetime, timezone
from decimal import Decimal

import boto3
import pytest
from conftest import CLAIMS_TABLE, EVIDENCE, PDS_TABLE, REGION
from fastapi.testclient import TestClient

from audit.process import AuditDeps, record_claim
from audit.record import build, events
from claims_ui.app import create_app
from claims_ui.auth import AuthConfig
from claims_ui.read import Config, Reader
from claims_ui.review import Conflict, Reviewer, ReviewRefused
from worker.decision import DecideOutcome, decide_claim

AUDIT_TABLE = "test-audit"
ASSESSOR = "assessor@v2.ai"
NOW = datetime(2026, 12, 11, 2, 0, tzinfo=timezone.utc)
DECIDED_AT = "2026-12-11T01:00:00+00:00"
VERSIONS = {"agent_orchestration": "abc1234", "prompts": "prompts@0f0f0f0f0f0f", "model": "au.anthropic.claude-sonnet-5"}

MINIMUM_FIELDS = {
    "claim_id", "policy_id", "policyholder_id", "submitted_at", "assessed_at", "system_version", "input_documents",
    "agent_determination", "reasoning", "tool_calls", "routing_decision", "assessor_review", "communication",
}


def claim(claim_id="CLM-2026-000201", status="ROUTED", outcome="approved", confidence="0.6", path="assessor", rules=()):
    return {
        "claim_id": claim_id,
        "status": status,
        "policy_id": "POL-HOME-101540",
        "policyholder_id": "MEM-445566",
        "pds_id": "CLA-HOME-2024",
        "event_type": "storm",
        "claimed_amount_aud": Decimal("12000"),
        "submitted_at": "2026-12-11T00:00:00+00:00",
        "updated_at": DECIDED_AT,
        "evidence": [{"kind": "claim", "name": f"claim-{claim_id}.json", "sha256": "a" * 64,
                      "stored_at": f"s3://{EVIDENCE}/claims/{claim_id}/x/claim-{claim_id}.json"}],
        "precheck": {"policy_as_seen": {"policy_id": "POL-HOME-101540", "holder_name": "A. Holder"}},
        "coverage": {"pds_id": "CLA-HOME-2024", "clause": "4.6", "title": "Storm", "reason": "A storm (F1).",
                     "citations": [{"path": "insured-events/4-6.md", "lines": "21-23", "text": "Cover for storm."}],
                     "trace": f"s3://{EVIDENCE}/claims/{claim_id}/assessment/coverage-1.json"},
        "decision": {
            "outcome": outcome,
            "confidence": Decimal(confidence),
            "summary": "Covered under 4.6 Storm.",
            "cited_clauses": [{"pds_id": "CLA-HOME-2024", "clause": "4.6", "snippet": "Cover for storm.", "relevance": "The insuring clause."}],
            "exclusions_considered": ["8.19: unresolved"],
            "decided_at": DECIDED_AT,
            "routing_decision": {"path": path, "confidence_threshold": Decimal("0.95"), "always_route_rules_triggered": list(rules)},
        },
    }


@pytest.fixture
def tables(aws):
    dynamodb = boto3.resource("dynamodb", region_name=REGION)
    keys = [("claim_id", "S"), ("event_key", "S"), ("policyholder_id", "S"), ("event_date", "S"), ("outcome", "S"), ("event_at", "S")]
    audit = dynamodb.create_table(
        TableName=AUDIT_TABLE,
        KeySchema=[{"AttributeName": "claim_id", "KeyType": "HASH"}, {"AttributeName": "event_key", "KeyType": "RANGE"}],
        AttributeDefinitions=[{"AttributeName": name, "AttributeType": kind} for name, kind in keys],
        GlobalSecondaryIndexes=[
            {"IndexName": index, "KeySchema": [{"AttributeName": hash_key, "KeyType": "HASH"}, {"AttributeName": "event_at", "KeyType": "RANGE"}],
             "Projection": {"ProjectionType": "ALL"}}
            for index, hash_key in (("by_policyholder", "policyholder_id"), ("by_date", "event_date"), ("by_outcome", "outcome"))
        ],
        BillingMode="PAY_PER_REQUEST",
    )
    aws.pds.put_item(Item={"pds_id": "CLA-HOME-2024", "status": "READY", "source_sha256": "b" * 64})
    aws.audit = audit
    return aws


@pytest.fixture
def reviewer(tables):
    return Reviewer(tables.claims, now=lambda: NOW)


@pytest.fixture
def audit_deps(tables):
    return AuditDeps(claims=tables.claims, audit=tables.audit, pds=tables.pds, s3=tables.s3, evidence_bucket=EVIDENCE,
                     versions=dict(VERSIONS), now=lambda: NOW)


@pytest.fixture
def reader(tables):
    config = Config(claims_table=CLAIMS_TABLE, evidence_bucket=EVIDENCE, knowledge_bucket="unused", pds_table=PDS_TABLE,
                    audit_table=AUDIT_TABLE)
    return Reader(config, s3=tables.s3, dynamodb=boto3.resource("dynamodb", region_name=REGION))


def stored(tables, claim_id="CLM-2026-000201"):
    return tables.claims.get_item(Key={"claim_id": claim_id})["Item"]


# --- B4.3 Agree ---

def test_b4_3_agree_needs_no_comment_and_finalises_with_the_agents_outcome(tables, reviewer):
    tables.claims.put_item(Item=claim())
    reviewer.agree("CLM-2026-000201", DECIDED_AT, ASSESSOR)

    item = stored(tables)
    assert item["status"] == "FINALISED"
    assert item["final_determination"] == {"outcome": "approved", "decided_by": "agent", "finalised_at": NOW.isoformat()}
    assert item["review"]["action"] == "agree" and item["review"]["comment"] == "" and item["review"]["reviewer_id"] == ASSESSOR
    assert item["communication"]["dispatched_by"] == "agent"


def test_b4_3_agreeing_with_a_rejection_leaves_the_claim_rejected(tables, reviewer):
    tables.claims.put_item(Item=claim(outcome="rejected"))
    reviewer.agree("CLM-2026-000201", DECIDED_AT, ASSESSOR, comment="Exclusion 8.19 clearly applies.")

    item = stored(tables)
    assert item["final_determination"]["outcome"] == "rejected"
    assert item["review"]["comment"] == "Exclusion 8.19 clearly applies."


# --- B4.3 Override ---

@pytest.mark.parametrize("reason", [None, "", "   \n "])
def test_b4_3_an_override_without_a_reason_is_refused(tables, reviewer, reason):
    tables.claims.put_item(Item=claim())
    with pytest.raises(ReviewRefused, match="reason"):
        reviewer.override("CLM-2026-000201", DECIDED_AT, ASSESSOR, "rejected", reason, "Dear policyholder…")
    assert stored(tables)["status"] == "ROUTED"


def test_b4_3_the_assessor_authors_the_determination_and_the_letter(tables, reviewer):
    tables.claims.put_item(Item=claim(outcome="approved"))
    reviewer.override("CLM-2026-000201", DECIDED_AT, ASSESSOR, "rejected", "Damage predates the policy.", "Dear A. Holder, …")

    item = stored(tables)
    assert item["status"] == "FINALISED"
    assert item["final_determination"]["outcome"] == "rejected" and item["final_determination"]["decided_by"] == "assessor"
    assert item["communication"] == {"status": "pending", "dispatched_by": "assessor", "content": "Dear A. Holder, …"}
    assert item["review"]["edits"] == {"outcome": "rejected", "communication": "Dear A. Holder, …"}
    assert item["review"]["agent_outcome"] == "approved"


@pytest.mark.parametrize(("outcome", "letter", "why"), [("maybe", "Dear…", "approved or rejected"), ("rejected", " ", "letter")])
def test_b4_3_an_override_needs_a_valid_outcome_and_a_letter(tables, reviewer, outcome, letter, why):
    tables.claims.put_item(Item=claim())
    with pytest.raises(ReviewRefused, match=why):
        reviewer.override("CLM-2026-000201", DECIDED_AT, ASSESSOR, outcome, "A reason.", letter)


def test_b4_3_the_agent_does_not_run_again_after_an_override(tables, reviewer):
    tables.claims.put_item(Item=claim())
    reviewer.override("CLM-2026-000201", DECIDED_AT, ASSESSOR, "rejected", "A reason.", "Dear…")
    before = stored(tables)

    # A late or repeated message for the decision stage changes nothing on a finalised claim.
    assert decide_claim("CLM-2026-000201", tables.claims) == DecideOutcome.ALREADY_DECIDED
    assert stored(tables) == before


@pytest.mark.skip(reason="Challenge (the agent re-runs with the assessor's instructions) is not built yet; see README")
def test_b4_3_a_challenge_re_runs_the_agent_and_holds_the_new_draft_for_review():
    pass


# --- reviews are safe to race ---

@pytest.mark.parametrize("status", ["DECIDED", "FINALISED", "EXTRACTED"])
def test_only_a_routed_claim_can_be_reviewed(tables, reviewer, status):
    tables.claims.put_item(Item=claim(status=status))
    with pytest.raises(Conflict):
        reviewer.agree("CLM-2026-000201", DECIDED_AT, ASSESSOR)


def test_a_review_of_a_recommendation_that_has_since_changed_is_refused(tables, reviewer):
    tables.claims.put_item(Item=claim())
    with pytest.raises(Conflict, match="changed"):
        reviewer.agree("CLM-2026-000201", "2026-12-10T00:00:00+00:00", ASSESSOR)


def test_a_second_review_of_the_same_claim_is_refused(tables, reviewer):
    tables.claims.put_item(Item=claim())
    reviewer.agree("CLM-2026-000201", DECIDED_AT, ASSESSOR)
    with pytest.raises(Conflict):
        reviewer.override("CLM-2026-000201", DECIDED_AT, "other@v2.ai", "rejected", "A reason.", "Dear…")
    assert stored(tables)["review"]["reviewer_id"] == ASSESSOR


# --- the review API ---

def test_b4_3_the_api_takes_the_reviewer_from_the_sign_in_and_reports_refusals(tables, reader):
    tables.claims.put_item(Item=claim())
    client = TestClient(create_app(reader, AuthConfig(local_user=ASSESSOR), reviewer=Reviewer(tables.claims, now=lambda: NOW)))
    url = "/api/claims/CLM-2026-000201/review"

    assert client.post(url, json={"action": "override", "decided_at": DECIDED_AT, "outcome": "rejected", "reason": "", "letter": "x"}).status_code == 422
    assert client.post(url, json={"action": "challenge", "decided_at": DECIDED_AT}).status_code == 422
    done = client.post(url, json={"action": "agree", "decided_at": DECIDED_AT, "reviewer_id": "someone@else.com"})
    assert done.status_code == 200 and done.json()["review"]["reviewer_id"] == ASSESSOR
    assert client.post(url, json={"action": "agree", "decided_at": DECIDED_AT}).status_code == 409


# --- B4.5 every claim readable, read-only ---

def test_b4_5_awaiting_and_finalised_claims_show_reasoning_citations_confidence_routing_and_letter(tables, reader, reviewer):
    tables.claims.put_item(Item=claim("CLM-2026-000201"))
    tables.claims.put_item(Item=claim("CLM-2026-000202"))
    reviewer.override("CLM-2026-000202", DECIDED_AT, ASSESSOR, "rejected", "A reason.", "Dear…")
    client = TestClient(create_app(reader, AuthConfig(local_user=ASSESSOR)))

    for claim_id in ("CLM-2026-000201", "CLM-2026-000202"):
        body = client.get(f"/api/claims/{claim_id}").json()
        decision = body["decision"]
        assert decision["summary"] and decision["cited_clauses"] and decision["confidence"] == 0.6
        assert decision["routing_decision"]["path"] == "assessor"
    assert client.get("/api/claims/CLM-2026-000202").json()["communication"]["content"] == "Dear…"


# --- D3.2 the audit record ---

def test_d3_2_a_routed_claim_gets_one_record_with_every_minimum_field(tables, audit_deps):
    tables.claims.put_item(Item=claim())
    written = record_claim("CLM-2026-000201", audit_deps)

    assert written == [f"{DECIDED_AT}#routed"]
    row = tables.audit.get_item(Key={"claim_id": "CLM-2026-000201", "event_key": written[0]})["Item"]
    record = row["record"]
    assert MINIMUM_FIELDS <= set(record)
    assert record["agent_determination"]["outcome"] == "approved"
    assert record["reasoning"]["cited_clauses"][0]["clause"] == "4.6"
    assert record["input_documents"][0]["sha256"] == "a" * 64
    assert {call["tool"] for call in record["tool_calls"]} >= {"lookup_policy", "coverage_agent"}
    assert row["outcome"] == "awaiting_review" and row["policyholder_id"] == "MEM-445566"


def test_d3_2_the_record_is_written_once_and_its_locked_copy_matches(tables, audit_deps):
    tables.claims.put_item(Item=claim())
    record_claim("CLM-2026-000201", audit_deps)
    assert record_claim("CLM-2026-000201", audit_deps) == []  # a repeated message adds nothing

    rows = tables.audit.scan()["Items"]
    assert len(rows) == 1
    key = rows[0]["evidence_key"].split(f"s3://{EVIDENCE}/")[1]
    body = tables.s3.get_object(Bucket=EVIDENCE, Key=key)["Body"].read()
    import hashlib

    assert hashlib.sha256(body).hexdigest() == rows[0]["record_sha256"]
    assert json.loads(body)["claim_id"] == "CLM-2026-000201"


def test_d3_2_a_review_adds_a_record_and_keeps_the_earlier_one(tables, audit_deps, reviewer):
    tables.claims.put_item(Item=claim())
    record_claim("CLM-2026-000201", audit_deps)
    reviewer.agree("CLM-2026-000201", DECIDED_AT, ASSESSOR, comment="Fine.")
    record_claim("CLM-2026-000201", audit_deps)

    rows = sorted(tables.audit.scan()["Items"], key=lambda row: row["event_key"])
    assert [row["event"] for row in rows] == ["routed", "reviewed"]
    assert rows[0]["record"]["assessor_review"] is None  # the earlier record is unchanged
    assert rows[1]["record"]["assessor_review"]["reviewer_id"] == ASSESSOR
    assert rows[1]["outcome"] == "approved"


def test_d3_2_records_are_queryable_by_claim_policyholder_date_and_outcome(tables, audit_deps, reader):
    tables.claims.put_item(Item=claim("CLM-2026-000201"))
    tables.claims.put_item(Item=claim("CLM-2026-000203", status="DECIDED", confidence="1.0", path="agent", outcome="rejected"))
    for claim_id in ("CLM-2026-000201", "CLM-2026-000203"):
        record_claim(claim_id, audit_deps)

    assert [r["event"] for r in reader.audit_records("CLM-2026-000203")] == ["decided"]
    assert {r["claim_id"] for r in reader.search_audit(policyholder="MEM-445566")} == {"CLM-2026-000201", "CLM-2026-000203"}
    assert len(reader.search_audit(date="2026-12-11")) == 2
    assert [r["claim_id"] for r in reader.search_audit(outcome="rejected")] == ["CLM-2026-000203"]


# --- B2.2 the system version ---

def test_b2_2_every_record_names_the_commit_prompts_model_and_pds_version(tables, audit_deps):
    tables.claims.put_item(Item=claim())
    record_claim("CLM-2026-000201", audit_deps)

    versions = tables.audit.scan()["Items"][0]["record"]["system_version"]
    assert versions["agent_orchestration"] == "abc1234"
    assert versions["prompts"] == "prompts@0f0f0f0f0f0f"
    assert versions["model"] == "au.anthropic.claude-sonnet-5"
    assert versions["pds_corpus_version"] == "CLA-HOME-2024@sha256:bbbbbbbbbbbb"


# --- B4.4 the letter rule ---

def test_b4_4_the_agent_path_sends_its_letter_without_an_assessor():
    item = claim(status="DECIDED", confidence="1.0", path="agent")
    (event, at), = events(item)
    record = build(item, event, at, VERSIONS)

    assert event == "decided"
    assert record["communication"]["status"] == "pending" and record["communication"]["dispatched_by"] == "agent"
    assert record["final_determination"]["decided_by"] == "agent"


def test_b4_4_the_routed_path_holds_its_letter_until_an_assessor_signs_off():
    item = claim()
    (event, at), = events(item)
    record = build(item, event, at, VERSIONS)

    assert event == "routed"
    assert record["communication"]["status"] == "held_for_review" and record["communication"]["dispatched_by"] is None
    assert record["final_determination"] is None


def test_b4_4_an_overridden_letter_is_fingerprinted_in_the_record(tables, reviewer):
    tables.claims.put_item(Item=claim())
    reviewer.override("CLM-2026-000201", DECIDED_AT, ASSESSOR, "rejected", "A reason.", "Dear A. Holder")
    item = stored(tables)
    event, at = events(item)[-1]
    import hashlib

    letter = build(item, event, at, VERSIONS)["communication"]
    assert letter["dispatched_by"] == "assessor"
    assert letter["content_hash"] == hashlib.sha256(b"Dear A. Holder").hexdigest()


# --- D3.3 business metrics ---

def test_d3_3_auto_decision_and_agreement_rates(tables, reader, reviewer):
    tables.claims.put_item(Item=claim("CLM-1", status="DECIDED", path="agent"))
    tables.claims.put_item(Item=claim("CLM-2", status="DECIDED", path="agent"))
    tables.claims.put_item(Item=claim("CLM-3"))
    tables.claims.put_item(Item=claim("CLM-4"))
    tables.claims.put_item(Item={"claim_id": "CLM-5", "status": "FLAGGED"})
    tables.claims.put_item(Item={"claim_id": "CLM-6", "status": "EXTRACTED"})  # still running: not counted
    reviewer.agree("CLM-3", DECIDED_AT, ASSESSOR)
    reviewer.override("CLM-4", DECIDED_AT, ASSESSOR, "rejected", "A reason.", "Dear…")

    metrics = reader.metrics()
    assert metrics["auto_decision"] == {"count": 2, "of": 5, "rate": 0.4, "target": 0.8}
    assert metrics["agreement"] == {"count": 1, "of": 2, "rate": 0.5, "target": 0.75}
    assert metrics["awaiting_review"] == 0
