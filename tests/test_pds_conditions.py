import json
from datetime import datetime, timezone
from types import SimpleNamespace

import boto3
import pytest
from conftest import REGION
from moto import mock_aws

from pds_conditions import handler
from pds_conditions.process import FAILED, READY, ConditionsDeps, OutOfTime, RunOutcome, condition_pds
from pds_conditions.split import NoSplit

DERIVED, PDS_TABLE, PDS_ID = "test-derived", "test-pds", "CLA-HOME-2027"
AT = datetime(2026, 12, 10, 1, 2, 3, tzinfo=timezone.utc)
CATALOGUE = {
    "exclusions": [
        {"id": "4.1.2-b1", "text": "caused by a candle left burning;", "lead_in": "", "terms": []},
        {"id": "8.1", "text": "Loss or damage caused by war.", "lead_in": "", "terms": []},
    ],
    "definitions": {},
}


def good(words):
    return {"groups": [{"conditions": [{"says": "A candle caused it.", "words": [words], "part": "wording",
                                        "absence": False}], "combine": "all", "exceptions": []}]}


class Model:
    """Splits each exclusion with a phrase from its own wording, after `bad` refused replies for an id."""

    def __init__(self, bad=None):
        self.bad, self.calls = dict(bad or {}), []

    def __call__(self, message):
        exclusion_id = "8.1" if "war" in message else "4.1.2-b1"
        self.calls.append(exclusion_id)
        if self.bad.get(exclusion_id, 0) > 0:
            self.bad[exclusion_id] -= 1
            return good("words that are not in the exclusion")
        return good("caused by war" if exclusion_id == "8.1" else "a candle left burning")


@pytest.fixture
def aws():
    with mock_aws():
        s3 = boto3.client("s3", region_name=REGION)
        s3.create_bucket(Bucket=DERIVED, CreateBucketConfiguration={"LocationConstraint": REGION})
        s3.put_object(Bucket=DERIVED, Key=f"{PDS_ID}/exclusions.json", Body=json.dumps(CATALOGUE).encode())
        table = boto3.resource("dynamodb", region_name=REGION).create_table(
            TableName=PDS_TABLE,
            KeySchema=[{"AttributeName": "pds_id", "KeyType": "HASH"}],
            AttributeDefinitions=[{"AttributeName": "pds_id", "AttributeType": "S"}],
            BillingMode="PAY_PER_REQUEST",
        )
        table.put_item(Item={"pds_id": PDS_ID, "status": "BUNDLED"})
        yield s3, table


def deps_for(aws, model, **kwargs):
    s3, table = aws
    return ConditionsDeps(s3=s3, pds=table, derived_bucket=DERIVED, ask=model, model="test-model",
                          now=lambda: AT, **{"workers": 2, **kwargs})


def read(s3, key):
    return json.loads(s3.get_object(Bucket=DERIVED, Key=key)["Body"].read())


def status(aws):
    return aws[1].get_item(Key={"pds_id": PDS_ID})["Item"]


def test_every_exclusion_is_split_published_together_and_the_pds_is_ready(aws):
    assert condition_pds(PDS_ID, deps_for(aws, Model())) == RunOutcome.READY
    conditions = read(aws[0], f"{PDS_ID}/conditions.json")
    assert list(conditions) == ["4.1.2-b1", "8.1"]
    assert conditions["8.1"] == {"groups": good("caused by war")["groups"]}
    item = status(aws)
    assert item["status"] == READY
    assert item["conditions"] == {"key": f"{PDS_ID}/conditions.json", "exclusions": 2, "model": "test-model",
                                  "retried": []}


def test_a_split_that_fails_its_check_is_asked_for_again(aws):
    model = Model(bad={"8.1": 2})
    assert condition_pds(PDS_ID, deps_for(aws, model)) == RunOutcome.READY
    assert model.calls.count("8.1") == 3
    assert read(aws[0], f"{PDS_ID}/splits/8.1.json")["attempts"] == 3
    assert status(aws)["conditions"]["retried"] == ["8.1"]


def test_an_exclusion_still_failing_after_three_tries_fails_the_pds_and_nothing_is_published(aws):
    assert condition_pds(PDS_ID, deps_for(aws, Model(bad={"8.1": 3}))) == RunOutcome.FAILED
    item = status(aws)
    assert item["status"] == FAILED
    assert item["problems"] == ["8.1: group 1 condition 1: 'words that are not in the exclusion' is not in the wording"]
    keys = [o["Key"] for o in aws[0].list_objects_v2(Bucket=DERIVED)["Contents"]]
    assert f"{PDS_ID}/conditions.json" not in keys and f"{PDS_ID}/splits/4.1.2-b1.json" in keys


def test_a_reply_with_no_split_counts_as_a_failed_try(aws):
    calls = []

    def ask(message):
        calls.append(message)
        if len(calls) == 1:
            raise NoSplit("stop_reason max_tokens")
        return Model()(message)

    assert condition_pds(PDS_ID, deps_for(aws, ask, workers=1)) == RunOutcome.READY
    assert len(calls) == 3


def test_a_retry_only_splits_what_the_last_attempt_did_not_save(aws):
    aws[0].put_object(Bucket=DERIVED, Key=f"{PDS_ID}/splits/8.1.json",
                      Body=json.dumps({"groups": good("caused by war")["groups"]}).encode())
    model = Model()
    assert condition_pds(PDS_ID, deps_for(aws, model)) == RunOutcome.READY
    assert model.calls == ["4.1.2-b1"]


def test_running_short_of_time_keeps_what_is_saved_and_raises_for_a_retry(aws):
    left = iter([10**9, 0])
    with pytest.raises(OutOfTime):
        condition_pds(PDS_ID, deps_for(aws, Model(), workers=1, time_left_ms=lambda: next(left)))
    keys = [o["Key"] for o in aws[0].list_objects_v2(Bucket=DERIVED)["Contents"]]
    assert sum(k.startswith(f"{PDS_ID}/splits/") for k in keys) == 1
    assert status(aws)["status"] == "BUNDLED"


@pytest.mark.parametrize("item_status, outcome", [("READY", RunOutcome.ALREADY_DONE), ("RECEIVED", RunOutcome.NOT_READY),
                                                  ("FAILED", RunOutcome.NOT_READY)])
def test_only_a_bundled_pds_is_split(aws, item_status, outcome):
    aws[1].put_item(Item={"pds_id": PDS_ID, "status": item_status})
    model = Model()
    assert condition_pds(PDS_ID, deps_for(aws, model)) == outcome
    assert model.calls == []


def test_the_handler_reports_a_failed_message_so_sqs_retries_it(aws, monkeypatch):
    def broken(message):
        raise RuntimeError("gateway down")

    monkeypatch.setattr(handler, "_deps", deps_for(aws, broken))
    event = {"Records": [{"messageId": "m1", "body": json.dumps({"pds_id": PDS_ID})}]}
    context = SimpleNamespace(get_remaining_time_in_millis=lambda: 10**6)
    assert handler.handler(event, context) == {"batchItemFailures": [{"itemIdentifier": "m1"}]}
