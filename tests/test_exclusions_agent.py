import json
from datetime import datetime, timezone

import pytest
from conftest import EVIDENCE, REGION

from exclusions_agent import handler
from exclusions_agent.judge import fact_ids
from exclusions_agent.process import AgentDeps, NoConditions, RunOutcome, judge_claim
from exclusions_agent.verdict import assess_exclusion, cover_fact

AT = datetime(2026, 12, 8, 1, 2, 3, tzinfo=timezone.utc)
CLAIM_ID = "CLM-2026-000103"
KNOWLEDGE = "test-knowledge"
COVERAGE = {"pds_id": "CLA-HOME-2024", "clause": "4.1", "title": "Fire", "reason": "A fire.", "citations": []}
FACTS = fact_ids([{"fact": "A cigarette scorched the carpet."}, {"fact": "There was no fire."}])
COVER = cover_fact(COVERAGE)


def condition(says, absence=False):
    return {"says": says, "words": ["x"], "part": "wording", "absence": absence}


def split(conditions, exceptions=()):
    return {"groups": [{"conditions": conditions, "combine": "all", "exceptions": list(exceptions)}]}


def exception(says):
    return {"says": says, "words": ["x"]}


def answers(by_statement):
    """A fake model that answers by the statement and records each message it was sent."""
    sent = []

    def ask(message):
        sent.append(message)
        says = message.split("<statement>")[1].split("</statement>")[0]
        supports, opposes = by_statement[says]
        return {"supports": supports, "opposes": opposes, "reason": "because"}

    ask.sent = sent
    return ask


SCORCH = "Scorching caused the damage."
NO_FIRE = "There was no fire."
INSURED_EVENT = "It caused an Insured Event."


def test_met_conditions_with_no_exception_apply():
    ask = answers({SCORCH: (["F1"], []), NO_FIRE: (["F2"], [])})

    result = assess_exclusion(ask, FACTS, COVER, split([condition(SCORCH), condition(NO_FIRE)]), {}, {})

    assert result["verdict"] == "applies"
    assert result["groups"][0]["verdict"] == "applies"


def test_an_exception_that_holds_saves_the_group_and_is_judged_with_the_cover():
    ask = answers({SCORCH: (["F1"], []), INSURED_EVENT: (["COVER"], [])})

    result = assess_exclusion(ask, FACTS, COVER, split([condition(SCORCH)], [exception(INSURED_EVENT)]), {}, {})

    assert result["verdict"] == "does_not_apply"
    assert result["groups"][0]["verdict"] == "saved"
    assert "COVER: This PDS states cover for this loss: it falls under cover 4.1 Fire" in ask.sent[1]
    assert "COVER" not in ask.sent[0]


def test_an_exception_not_met_leaves_the_exclusion_applying():
    ask = answers({SCORCH: (["F1"], []), INSURED_EVENT: ([], ["F1"])})

    result = assess_exclusion(ask, FACTS, COVER, split([condition(SCORCH)], [exception(INSURED_EVENT)]), {}, {})

    assert result["verdict"] == "applies"


def test_an_unknown_exception_leaves_the_exclusion_unresolved():
    ask = answers({SCORCH: (["F1"], []), INSURED_EVENT: ([], [])})

    result = assess_exclusion(ask, FACTS, COVER, split([condition(SCORCH)], [exception(INSURED_EVENT)]), {}, {})

    assert result["verdict"] == "unresolved"


def test_exceptions_are_not_judged_for_a_group_that_is_not_met():
    ask = answers({SCORCH: ([], ["F2"])})

    result = assess_exclusion(ask, FACTS, COVER, split([condition(SCORCH)], [exception(INSURED_EVENT)]), {}, {})

    assert result["verdict"] == "does_not_apply"
    assert len(ask.sent) == 1


def test_one_group_applying_is_enough_even_when_another_is_unresolved():
    two = {
        "groups": [
            split([condition("It was not reported.", absence=True)])["groups"][0],
            split([condition(SCORCH)])["groups"][0],
        ]
    }
    ask = answers({"It was not reported.": ([], []), SCORCH: (["F1"], [])})

    assert assess_exclusion(ask, FACTS, COVER, two, {}, {})["verdict"] == "applies"


# --- the stage ---

CATALOGUE = {
    "exclusions": [
        {"id": "4.1.2-b1", "cover": "4.1", "text": "caused by scorching;", "terms": [], "path": "fire.md", "lines": "30"},
        {"id": "8.12", "cover": "general", "text": "computers", "terms": [], "path": "general.md", "lines": "9"},
        {"id": "8.32", "cover": "general", "text": "control", "terms": [], "path": "general.md", "lines": "40"},
    ],
    "definitions": {},
}
CONDITIONS = {"4.1.2-b1": split([condition(SCORCH), condition(NO_FIRE)]), "8.32": split([condition("Control.")])}
SCREEN = {
    "results": [
        {"id": "4.1.2-b1", "band": "LIKELY", "noul": "0.98"},
        {"id": "8.12", "band": "UNSURE", "noul": "0.4"},
        {"id": "8.32", "band": "DISMISSED", "noul": "0.1"},
    ]
}


@pytest.fixture
def screened(aws):
    aws.s3.create_bucket(Bucket=KNOWLEDGE, CreateBucketConfiguration={"LocationConstraint": REGION})
    aws.s3.put_object(Bucket=KNOWLEDGE, Key="CLA-HOME-2024/derived/exclusions.json", Body=json.dumps(CATALOGUE))
    # v1 is an older version: the agent reads the highest, v2.
    aws.s3.put_object(Bucket=KNOWLEDGE, Key="CLA-HOME-2024/derived/conditions/v1.json", Body=json.dumps({}))
    aws.s3.put_object(Bucket=KNOWLEDGE, Key="CLA-HOME-2024/derived/conditions/v2.json", Body=json.dumps(CONDITIONS))
    aws.claims.put_item(
        Item={
            "claim_id": CLAIM_ID,
            "status": "EXCLUSIONS_SCREENED",
            "facts": {"facts": [{"fact": "A cigarette scorched the carpet."}, {"fact": "There was no fire."}]},
            "coverage": COVERAGE,
            "exclusions": {"screen": SCREEN},
        }
    )
    return aws


def deps(aws, ask):
    return AgentDeps(
        s3=aws.s3,
        claims=aws.claims,
        evidence_bucket=EVIDENCE,
        knowledge_bucket=KNOWLEDGE,
        ask=ask,
        model="model",
        now=lambda: AT,
    )


def item(aws):
    return aws.claims.get_item(Key={"claim_id": CLAIM_ID})["Item"]


def test_the_flagged_exclusions_are_judged_and_the_claim_moves_on(screened):
    ask = answers({SCORCH: (["F1"], []), NO_FIRE: (["F2"], [])})

    assert judge_claim(CLAIM_ID, deps(screened, ask)) is RunOutcome.DONE

    stored = item(screened)
    assert stored["status"] == "EXCLUSIONS_JUDGED"
    verdicts = {v["id"]: v for v in stored["exclusion_verdicts"]["verdicts"]}
    assert list(verdicts) == ["4.1.2-b1", "8.12"]  # 8.32 was dismissed by Jev
    assert verdicts["4.1.2-b1"]["verdict"] == "applies"
    assert verdicts["4.1.2-b1"]["wording"] == "caused by scorching;"
    # 8.12 has no conditions in the file, so a person looks at it.
    assert verdicts["8.12"]["verdict"] == "unresolved"
    assert stored["exclusion_verdicts"]["calls"] == 2
    assert stored["exclusion_verdicts"]["conditions"] == "CLA-HOME-2024/derived/conditions/v2.json"
    assert stored["exclusion_verdicts"]["cover"] == cover_fact(COVERAGE)["fact"]


def test_every_call_goes_to_the_evidence_bucket(screened):
    ask = answers({SCORCH: (["F1"], []), NO_FIRE: (["F2"], [])})

    judge_claim(CLAIM_ID, deps(screened, ask))

    key = item(screened)["exclusion_verdicts"]["trace"].removeprefix(f"s3://{EVIDENCE}/")
    trace = json.loads(screened.s3.get_object(Bucket=EVIDENCE, Key=key)["Body"].read())
    assert [call["message"] for call in trace["calls"]] == ask.sent
    assert key == f"claims/{CLAIM_ID}/assessment/exclusions-agent-20261208T010203000000Z.json"


def test_with_no_conditions_uploaded_the_error_is_raised_and_the_claim_stays_screened(screened):
    for version in ("v1.json", "v2.json"):
        screened.s3.delete_object(Bucket=KNOWLEDGE, Key=f"CLA-HOME-2024/derived/conditions/{version}")

    with pytest.raises(NoConditions):
        judge_claim(CLAIM_ID, deps(screened, answers({})))
    assert item(screened)["status"] == "EXCLUSIONS_SCREENED"


def test_a_claim_not_screened_is_left_alone(screened):
    screened.claims.update_item(
        Key={"claim_id": CLAIM_ID},
        UpdateExpression="SET #s = :s",
        ExpressionAttributeNames={"#s": "status"},
        ExpressionAttributeValues={":s": "EXCLUSIONS_JUDGED"},
    )

    assert judge_claim(CLAIM_ID, deps(screened, answers({}))) is RunOutcome.ALREADY_DONE


def test_a_model_error_is_raised_and_the_claim_stays_screened(screened):
    def down(message):
        raise ConnectionError("gateway down")

    with pytest.raises(ConnectionError):
        judge_claim(CLAIM_ID, deps(screened, down))
    assert item(screened)["status"] == "EXCLUSIONS_SCREENED"


def test_the_handler_reports_only_failed_messages(screened, monkeypatch):
    ask = answers({SCORCH: (["F1"], []), NO_FIRE: (["F2"], [])})
    monkeypatch.setattr(handler, "_deps", deps(screened, ask))
    event = {
        "Records": [
            {"messageId": "good", "body": json.dumps({"claim_id": CLAIM_ID})},
            {"messageId": "bad", "body": "not json"},
        ]
    }

    assert handler.handler(event, None) == {"batchItemFailures": [{"itemIdentifier": "bad"}]}
