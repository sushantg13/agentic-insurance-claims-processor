import json
from datetime import datetime, timezone

import pytest
from conftest import EVIDENCE

from coverage import handler
from coverage.agent import NoAnswer, Result, Step
from coverage.citations import Cited, CitedItem
from coverage.knowledge import Read
from coverage.process import CoverageDeps, RunOutcome, assess_coverage

AT = datetime(2026, 12, 8, 1, 2, 3, tzinfo=timezone.utc)
CLAIM_ID = "CLM-2026-000102"
POLICY = {
    "policy_id": "POL-HOME-101540",
    "policyholder_id": "MEM-445566",
    "product": "home",
    "cover": "building_and_contents",
    "pds_id": "CLA-HOME-2024",
    "start_date": "2025-11-20",
}
CHAIN = {
    "links": [{"says": "A heater set the curtains alight", "fact_ids": ["F1"]}],
    "other_causes": [],
    "items": [{"item": "Curtains", "where": "lounge", "fact_ids": ["F2"]}],
}
FIRE = Cited(path="insured-events/4-1-fire.md", lines="22", text="Cover for loss or damage by fire.")
CURTAINS = CitedItem(
    item=1, insured=True, claimed=True, words="curtains", citation=Cited("what/contents.md", "9", "curtains")
)


def result(clause="4.1", title="Fire (including bushfire)"):
    return Result(
        answer={"clause": clause, "title": title, "reason": "A heater fire burnt the curtains.", "citations": []},
        steps=[Step(turn=1, reasoning="Reading the fire cover.", tool="read", detail=["insured-events/4-1-fire.md"])],
        citations=[FIRE] if clause != "none" else [],
        items=[CURTAINS] if clause != "none" else [],
        warnings=["glossary/fire.md was not read"],
        chain=CHAIN,
    )


@pytest.fixture
def extracted(aws):
    aws.claims.put_item(
        Item={
            "claim_id": CLAIM_ID,
            "status": "EXTRACTED",
            "precheck": {"policy_as_seen": POLICY},
            "facts": {"facts": [{"fact": "A heater set the curtains alight."}, {"fact": "The curtains burnt."}]},
        }
    )
    return aws


def deps(aws, find_cover):
    return CoverageDeps(
        s3=aws.s3,
        claims=aws.claims,
        evidence_bucket=EVIDENCE,
        knowledge_bucket="test-knowledge",
        find_cover=find_cover,
        now=lambda: AT,
    )


def item(aws):
    return aws.claims.get_item(Key={"claim_id": CLAIM_ID})["Item"]


def trace(aws, record):
    bucket, key = record["trace"].removeprefix("s3://").split("/", 1)
    return json.loads(aws.s3.get_object(Bucket=bucket, Key=key)["Body"].read())


def test_the_agent_gets_the_facts_and_only_the_policy_fields_it_was_tuned_on(extracted):
    seen = {}

    def find_cover(knowledge, facts, policy):
        seen.update(pds_id=knowledge.pds_id, bucket=knowledge.bucket, facts=facts, policy=policy)
        return result()

    assess_coverage(CLAIM_ID, deps(extracted, find_cover))

    assert seen == {
        "pds_id": "CLA-HOME-2024",
        "bucket": "test-knowledge",
        "facts": ["A heater set the curtains alight.", "The curtains burnt."],
        "policy": {
            "policy_id": "POL-HOME-101540",
            "product": "home",
            "cover": "building_and_contents",
            "pds_id": "CLA-HOME-2024",
        },
    }


def test_a_cover_found_moves_the_claim_to_covered_with_the_summary(extracted):
    assert assess_coverage(CLAIM_ID, deps(extracted, lambda *args: result())) is RunOutcome.DONE

    stored = item(extracted)
    assert stored["status"] == "COVERED"
    coverage = stored["coverage"]
    assert coverage["clause"] == "4.1"
    assert coverage["title"] == "Fire (including bushfire)"
    assert coverage["reason"] == "A heater fire burnt the curtains."
    assert coverage["citations"] == [{"path": FIRE.path, "lines": "22", "text": FIRE.text}]
    assert coverage["chain"] == CHAIN
    assert coverage["items"][0]["item"] == 1
    assert coverage["items"][0]["claimed"] is True
    assert coverage["items"][0]["citation"] == {"path": "what/contents.md", "lines": "9", "text": "curtains"}
    assert coverage["warnings"] == ["glossary/fire.md was not read"]
    assert coverage["pds_id"] == "CLA-HOME-2024"
    assert coverage["assessed_at"] == AT.isoformat()


def test_the_full_working_goes_to_the_evidence_bucket(extracted):
    assess_coverage(CLAIM_ID, deps(extracted, lambda *args: result()))

    coverage = item(extracted)["coverage"]
    assert coverage["trace"] == f"s3://{EVIDENCE}/claims/{CLAIM_ID}/assessment/coverage-20261208T010203000000Z.json"
    assert trace(extracted, coverage)["steps"] == [
        {"turn": 1, "reasoning": "Reading the fire cover.", "tool": "read", "detail": ["insured-events/4-1-fire.md"]}
    ]


def test_the_files_the_agent_read_are_in_the_trace(extracted):
    def find_cover(knowledge, facts, policy):
        knowledge.reads.append(Read(path="index.md", etag="abc"))
        return result()

    assess_coverage(CLAIM_ID, deps(extracted, find_cover))

    assert trace(extracted, item(extracted)["coverage"])["files_read"] == [{"path": "index.md", "etag": "abc"}]


def test_no_cover_moves_the_claim_to_no_cover(extracted):
    assess_coverage(CLAIM_ID, deps(extracted, lambda *args: result(clause="none", title="none")))

    stored = item(extracted)
    assert stored["status"] == "NO_COVER"
    assert stored["coverage"]["clause"] == "none"


def test_no_answer_moves_the_claim_to_review_and_keeps_the_error(extracted):
    def find_cover(*args):
        raise NoAnswer("no answer after 20 turns")

    assess_coverage(CLAIM_ID, deps(extracted, find_cover))

    stored = item(extracted)
    assert stored["status"] == "NEEDS_REVIEW"
    assert stored["coverage"]["review_reason"] == "coverage gave no answer (no answer after 20 turns)"
    assert trace(extracted, stored["coverage"])["error"] == "no answer after 20 turns"


def test_a_model_error_is_raised_so_the_queue_retries_and_the_claim_stays_extracted(extracted):
    def find_cover(*args):
        raise ConnectionError("gateway down")

    with pytest.raises(ConnectionError):
        assess_coverage(CLAIM_ID, deps(extracted, find_cover))
    assert item(extracted)["status"] == "EXTRACTED"


def test_a_claim_past_extracted_is_left_alone(extracted):
    extracted.claims.update_item(
        Key={"claim_id": CLAIM_ID},
        UpdateExpression="SET #s = :s",
        ExpressionAttributeNames={"#s": "status"},
        ExpressionAttributeValues={":s": "COVERED"},
    )

    def find_cover(*args):
        raise AssertionError("must not run")

    assert assess_coverage(CLAIM_ID, deps(extracted, find_cover)) is RunOutcome.ALREADY_DONE


def test_an_unknown_claim_is_not_found(aws):
    assert assess_coverage("CLM-0", deps(aws, lambda *args: result())) is RunOutcome.NOT_FOUND


def test_the_handler_returns_a_failed_message_to_the_queue(extracted, monkeypatch):
    def find_cover(*args):
        raise ConnectionError("gateway down")

    monkeypatch.setattr(handler, "_deps", deps(extracted, find_cover))
    event = {"Records": [{"messageId": "m1", "body": json.dumps({"claim_id": CLAIM_ID})}]}

    assert handler.handler(event, None) == {"batchItemFailures": [{"itemIdentifier": "m1"}]}


def test_the_time_recorded_is_when_the_agent_finished(extracted):
    finished = datetime(2026, 12, 8, 1, 5, 0, tzinfo=timezone.utc)
    clock = [AT]

    def find_cover(*args):
        clock[0] = finished  # the agent takes a while
        return result()

    coverage_deps = deps(extracted, find_cover)
    coverage_deps.now = lambda: clock[0]
    assess_coverage(CLAIM_ID, coverage_deps)

    stored = item(extracted)
    assert stored["coverage"]["assessed_at"] == stored["updated_at"] == finished.isoformat()
