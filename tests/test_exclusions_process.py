import json
from datetime import datetime, timezone
from decimal import Decimal

import pytest
from conftest import EVIDENCE, REGION

from exclusions import handler
from exclusions.checks import waiting_period
from exclusions.process import ExclusionsDeps, RunOutcome, check_exclusions

AT = datetime(2026, 12, 8, 1, 2, 3, tzinfo=timezone.utc)
CLAIM_ID = "CLM-2025-000108"
KNOWLEDGE = "test-knowledge"
CATALOGUE = {
    "exclusions": [
        {"id": "4.1.2-b1", "cover": "4.1", "text": "caused by scorching;", "terms": []},
        {"id": "4.6.2-b3", "cover": "4.6", "text": "caused by underground water;", "terms": []},
        {"id": "8.16", "cover": "general", "text": "We will not Cover you for erosion.", "terms": ["cover-you"]},
    ],
    "waiting_periods": {
        "4.6": {"id": "4.6.3", "text": "48 hours after the Inception Date.", "hours": 48, "path": "storm.md"}
    },
    "definitions": {"cover-you": "Cover you means pay a claim."},
    "covers_without_exclusions": [],
}
CLAIM = {"claim_id": CLAIM_ID, "incident": {"date_time": "2025-12-26T16:00:00+11:00", "location": "Bendigo VIC"}}
COVERAGE = {
    "pds_id": "CLA-HOME-2024",
    "clause": "4.6",
    "title": "Storm and Rainwater Runoff",
    "chain": {
        "links": [{"says": "A storm brought heavy rain", "fact_ids": ["F1"]}],
        "other_causes": [{"says": "The water table rose", "fact_ids": ["F2"]}],
        "items": [{"item": "Brickwork", "where": "east", "fact_ids": ["F1"]}],
    },
    "items": [{"item": 1, "insured": True, "claimed": True}],
}
ANSWERS = {
    "model": "jev-1.14.0",
    "usage": {"input_tokens": 900},
    "answers": {"4.6.2-b3": {"noul": 0.93}, "8.16": {"noul": 0.12}},
}


@pytest.fixture
def covered(aws):
    aws.s3.create_bucket(Bucket=KNOWLEDGE, CreateBucketConfiguration={"LocationConstraint": REGION})
    aws.s3.put_object(Bucket=KNOWLEDGE, Key="CLA-HOME-2024/derived/exclusions.json", Body=json.dumps(CATALOGUE))
    aws.s3.put_object(
        Bucket=EVIDENCE, Key=f"claims/{CLAIM_ID}/claim.json", Body=json.dumps(CLAIM), ChecksumAlgorithm="SHA256"
    )
    aws.claims.put_item(
        Item={
            "claim_id": CLAIM_ID,
            "status": "COVERED",
            "evidence": [{"kind": "claim", "stored_at": f"s3://{EVIDENCE}/claims/{CLAIM_ID}/claim.json"}],
            "precheck": {"policy_as_seen": {"start_date": "2025-10-15", "pds_id": "CLA-HOME-2024"}},
            "facts": {"facts": [{"fact": "A storm hit."}, {"fact": "The water table rose."}]},
            "coverage": COVERAGE,
        }
    )
    return aws


def deps(aws, ask_jev):
    return ExclusionsDeps(
        s3=aws.s3,
        claims=aws.claims,
        evidence_bucket=EVIDENCE,
        knowledge_bucket=KNOWLEDGE,
        ask_jev=ask_jev,
        now=lambda: AT,
    )


def item(aws):
    return aws.claims.get_item(Key={"claim_id": CLAIM_ID})["Item"]


# --- The waiting period ---


@pytest.mark.parametrize(
    "incident, result",
    [
        ("2025-10-17T00:00:00+11:00", "PASS"),  # 48 hours to the minute
        ("2025-10-16T23:59:00+11:00", "WITHIN"),
        ("2025-12-26T16:00:00+11:00", "PASS"),
    ],
)
def test_the_waiting_period_counts_hours_from_midnight_on_the_start_date(incident, result):
    assert waiting_period(CATALOGUE, "4.6", "2025-10-15", incident)["result"] == result


def test_a_cover_without_a_waiting_period_passes_as_none():
    assert waiting_period(CATALOGUE, "4.1", "2025-10-15", "2025-10-15T10:00:00+11:00")["result"] == "NONE"


def test_a_waiting_period_with_no_hours_is_unknown():
    catalogue = {"waiting_periods": {"4.6": {**CATALOGUE["waiting_periods"]["4.6"], "hours": None}}}

    assert waiting_period(catalogue, "4.6", "2025-10-15", "2025-12-26T16:00:00+11:00")["result"] == "UNKNOWN"


# --- The stage ---


def test_jev_gets_the_cover_s_exclusions_and_the_general_ones_over_the_claim(covered):
    sent = []
    check_exclusions(CLAIM_ID, deps(covered, lambda body: sent.append(body) or ANSWERS))

    body = sent[0]
    assert list(body["questions"]) == ["4.6.2-b3", "8.16"]
    assert body["state"]["location"] == "Bendigo VIC"
    assert body["state"]["cause_chain"] == ["A storm brought heavy rain"]
    assert body["state"]["other_causes"] == ["The water table rose"]
    assert body["state"]["facts"] == {"F1": "A storm hit.", "F2": "The water table rose."}


def test_the_result_is_stored_and_the_claim_moves_on(covered):
    assert check_exclusions(CLAIM_ID, deps(covered, lambda body: ANSWERS)) is RunOutcome.DONE

    stored = item(covered)
    assert stored["status"] == "EXCLUSIONS_SCREENED"
    exclusions = stored["exclusions"]
    assert exclusions["waiting_period"]["result"] == "PASS"
    assert exclusions["screen"]["results"] == [
        {"id": "4.6.2-b3", "noul": Decimal("0.93"), "band": "LIKELY"},
        {"id": "8.16", "noul": Decimal("0.12"), "band": "DISMISSED"},
    ]
    assert exclusions["screen"]["model"] == "jev-1.14.0"
    assert exclusions["screened_at"] == AT.isoformat()


def test_jev_s_exact_request_and_response_go_to_the_evidence_bucket(covered):
    check_exclusions(CLAIM_ID, deps(covered, lambda body: ANSWERS))

    bucket, key = item(covered)["exclusions"]["trace"].removeprefix("s3://").split("/", 1)
    assert key == f"claims/{CLAIM_ID}/assessment/exclusions-screen-20261208T010203000000Z.json"
    saved = json.loads(covered.s3.get_object(Bucket=bucket, Key=key)["Body"].read())
    assert saved["response"] == ANSWERS
    assert list(saved["request"]["questions"]) == ["4.6.2-b3", "8.16"]


def test_a_jev_error_is_raised_so_the_queue_retries_and_the_claim_stays_covered(covered):
    def ask_jev(body):
        raise ConnectionError("Jev down")

    with pytest.raises(ConnectionError):
        check_exclusions(CLAIM_ID, deps(covered, ask_jev))
    assert item(covered)["status"] == "COVERED"


def test_a_missing_answer_stops_the_claim_rather_than_dismissing_the_exclusion(covered):
    partial = {**ANSWERS, "answers": {"8.16": {"noul": 0.12}}}

    with pytest.raises(ValueError):
        check_exclusions(CLAIM_ID, deps(covered, lambda body: partial))
    assert item(covered)["status"] == "COVERED"


def test_a_claim_not_covered_is_left_alone(covered):
    covered.claims.update_item(
        Key={"claim_id": CLAIM_ID},
        UpdateExpression="SET #s = :s",
        ExpressionAttributeNames={"#s": "status"},
        ExpressionAttributeValues={":s": "NO_COVER"},
    )

    def ask_jev(body):
        raise AssertionError("must not run")

    assert check_exclusions(CLAIM_ID, deps(covered, ask_jev)) is RunOutcome.ALREADY_DONE


def test_an_unknown_claim_is_not_found(aws):
    assert check_exclusions("CLM-0", deps(aws, lambda body: ANSWERS)) is RunOutcome.NOT_FOUND


def test_the_handler_returns_a_failed_message_to_the_queue(covered, monkeypatch):
    def ask_jev(body):
        raise ConnectionError("Jev down")

    monkeypatch.setattr(handler, "_deps", deps(covered, ask_jev))
    event = {"Records": [{"messageId": "m1", "body": json.dumps({"claim_id": CLAIM_ID})}]}

    assert handler.handler(event, None) == {"batchItemFailures": [{"itemIdentifier": "m1"}]}
