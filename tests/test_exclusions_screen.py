import json
from io import BytesIO

import boto3
import pytest
from conftest import REGION
from moto import mock_aws

from exclusions import screen
from shared import jev

CATALOGUE = {
    "exclusions": [
        {"id": "4.1.2-b1", "cover": "4.1", "text": "caused by scorching;", "terms": []},
        {"id": "4.6.2-b3", "cover": "4.6", "text": "caused by underground water;", "terms": []},
        {"id": "8.16", "cover": "general", "text": "We will not Cover you for erosion.", "terms": ["cover-you"]},
    ],
    "definitions": {"cover-you": "Cover you means pay a claim."},
}

COVERAGE = {
    "clause": "4.6",
    "title": "Storm and Rainwater Runoff",
    "chain": {
        "links": [{"says": "A storm brought heavy rain", "fact_ids": ["F1"]}, {"says": "The footing dropped"}],
        "other_causes": [{"says": "The water table rose", "fact_ids": ["F2"]}],
        "items": [{"item": "Brickwork", "where": "east"}, {"item": "Back door lock", "where": "rear"}],
    },
    "items": [{"item": 1, "insured": True, "claimed": True}, {"item": 2, "insured": True, "claimed": False}],
}


def test_the_state_holds_what_coverage_found_and_the_facts():
    state = screen.state(["A storm hit.", "The water table rose."], COVERAGE, "Insured home, Bendigo VIC")

    assert state == {
        "cover_found": "4.6 Storm and Rainwater Runoff",
        "location": "Insured home, Bendigo VIC",
        "cause_chain": ["A storm brought heavy rain", "The footing dropped"],
        "damaged_items": [{"item": "Brickwork", "claimed": True}, {"item": "Back door lock", "claimed": False}],
        "facts": {"F1": "A storm hit.", "F2": "The water table rose."},
        "other_causes": ["The water table rose"],
    }


def test_other_causes_are_left_out_when_there_are_none():
    coverage = {**COVERAGE, "chain": {**COVERAGE["chain"], "other_causes": []}}

    assert "other_causes" not in screen.state([], coverage, "home")


def test_the_cover_s_own_exclusions_and_the_general_ones_are_asked():
    assert [entry["id"] for entry in screen.exclusions_for(CATALOGUE, "4.6")] == ["4.6.2-b3", "8.16"]


def test_each_question_carries_the_wording_its_definitions_and_the_same_rules():
    entries = screen.exclusions_for(CATALOGUE, "4.6")
    body = screen.request_body({"facts": {}}, entries, CATALOGUE["definitions"])

    assert body["model"] == screen.MODEL
    assert body["state"] == {"facts": {}}
    assert body["questions"]["8.16"] == {
        "type": "noul",
        "instructions": {
            "task": screen.TASK,
            "exclusion": {
                "text": "We will not Cover you for erosion.",
                "definitions": {"cover-you": "Cover you means pay a claim."},
            },
            "how_to_judge": screen.HOW_TO_JUDGE,
        },
        "criteria": screen.CRITERIA,
    }
    assert body["questions"]["4.6.2-b3"]["instructions"]["exclusion"]["definitions"] == {}


@pytest.mark.parametrize(
    "noul, band", [(0.93, "LIKELY"), (0.7, "LIKELY"), (0.69, "UNSURE"), (0.3, "UNSURE"), (0.29, "DISMISSED")]
)
def test_bands(noul, band):
    assert screen.band(noul) == band


def test_results_are_scored_and_banded_highest_first():
    entries = screen.exclusions_for(CATALOGUE, "4.6")
    response = {"answers": {"4.6.2-b3": {"noul": 0.12}, "8.16": {"noul": 0.93}}}

    assert screen.results(entries, response) == [
        {"id": "8.16", "noul": 0.93, "band": "LIKELY"},
        {"id": "4.6.2-b3", "noul": 0.12, "band": "DISMISSED"},
    ]


def test_a_missing_answer_is_an_error_not_a_dismissal():
    entries = screen.exclusions_for(CATALOGUE, "4.6")

    with pytest.raises(ValueError, match="no answer for 4.6.2-b3"):
        screen.results(entries, {"answers": {"8.16": {"noul": 0.93}}})


# --- The Jev client ---


def test_the_client_sends_the_body_with_the_key_from_the_secret(monkeypatch):
    sent = {}

    def fake_urlopen(request, timeout):
        sent.update(url=request.full_url, auth=request.get_header("Authorization"), body=json.loads(request.data))
        return BytesIO(b'{"answers": {}}')

    monkeypatch.setattr(jev.urllib.request, "urlopen", fake_urlopen)
    with mock_aws():
        arn = boto3.client("secretsmanager", region_name=REGION).create_secret(
            Name="jev", SecretString=json.dumps({"app/typesafe-jev": "test-key"})
        )["ARN"]
        monkeypatch.setenv("JEV_SECRET_ARN", arn)
        monkeypatch.setenv("JEV_SECRET_FIELD", "app/typesafe-jev")
        monkeypatch.setenv("AWS_DEFAULT_REGION", REGION)
        ask = jev.jev_client()

    assert ask({"model": "m"}) == {"answers": {}}
    assert sent == {"url": jev.URL, "auth": "Bearer test-key", "body": {"model": "m"}}
