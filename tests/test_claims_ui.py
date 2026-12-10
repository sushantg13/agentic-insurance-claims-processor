import json
from datetime import datetime, timezone
from decimal import Decimal

import boto3
import pytest
from conftest import CLAIMS_TABLE, EVIDENCE, REGION
from fastapi.testclient import TestClient

from claims_ui.app import create_app
from claims_ui.auth import AuthConfig
from claims_ui.read import Config, NotFound, Reader, plain

KNOWLEDGE = "test-knowledge"
NOW = datetime(2026, 12, 8, 6, 0, tzinfo=timezone.utc)
DECIDED = {
    "claim_id": "CLM-2026-000101",
    "status": "DECIDED",
    "product": "home",
    "event_type": "theft",
    "claimed_amount_aud": Decimal("4300"),
    "submitted_at": "2026-12-08T05:00:00+00:00",
    "updated_at": "2026-12-08T05:30:00+00:00",
    "coverage": {"clause": "4.3"},
    "decision": {"outcome": "approved", "confidence": Decimal("1.0"), "routing_decision": {"path": "agent"}},
}
STUCK = {"claim_id": "CLM-2026-000104", "status": "EXTRACTED", "updated_at": "2026-12-08T05:00:00+00:00"}


@pytest.fixture
def reader(aws, tmp_path):
    aws.s3.create_bucket(Bucket=KNOWLEDGE, CreateBucketConfiguration={"LocationConstraint": REGION})
    aws.s3.put_object(Bucket=KNOWLEDGE, Key="CLA-HOME-2024/fire.md", Body="line 1\nline 2\nline 3\n")
    for item in (DECIDED, STUCK):
        aws.claims.put_item(Item=item)
    put = {"Bucket": EVIDENCE, "ChecksumAlgorithm": "SHA256"}
    aws.s3.put_object(Key="claims/CLM-2026-000101/abc/claim-CLM-2026-000101.json", Body=b'{"a": 1}', **put)
    aws.s3.put_object(Key="claims/CLM-2026-000101/abc/docs/photo-1.txt", Body=b"a photo", **put)
    aws.s3.put_object(Key="claims/CLM-2026-000101/assessment/coverage-1.json", Body=b'{"steps": []}', **put)
    aws.s3.put_object(Key="claims/CLM-2026-000999/secret.json", Body=b"{}", **put)

    sqs = boto3.client("sqs", region_name=REGION)
    dlq = sqs.create_queue(QueueName="coverage-dlq")["QueueUrl"]
    sqs.send_message(QueueUrl=dlq, MessageBody="{}")

    logs = boto3.client("logs", region_name=REGION)
    logs.create_log_group(logGroupName="/aws/lambda/coverage")
    logs.create_log_stream(logGroupName="/aws/lambda/coverage", logStreamName="s")
    at = int(datetime(2026, 12, 8, 5, 10, tzinfo=timezone.utc).timestamp() * 1000)
    logs.put_log_events(
        logGroupName="/aws/lambda/coverage",
        logStreamName="s",
        logEvents=[
            {"timestamp": at, "message": '{"event": "coverage.covered", "claim_id": "CLM-2026-000101"}'},
            {"timestamp": at + 1, "message": '{"event": "coverage.covered", "claim_id": "CLM-2026-000102"}'},
        ],
    )

    samples = tmp_path / "claims"
    (samples / "home-burglary").mkdir(parents=True)
    (samples / "home-burglary" / "claim-CLM-2026-000101.json").write_text("{}")
    (samples / "home-burglary" / "expected.json").write_text(json.dumps({"outcome": "approved"}))

    config = Config(
        claims_table=CLAIMS_TABLE,
        evidence_bucket=EVIDENCE,
        knowledge_bucket=KNOWLEDGE,
        log_groups={"coverage": "/aws/lambda/coverage", "gone": "/aws/lambda/gone"},
        dlq_urls={"coverage": dlq},
        expected_dir=samples,
    )
    return Reader(config, s3=aws.s3, dynamodb=boto3.resource("dynamodb", region_name=REGION), sqs=sqs, logs=logs)


def test_decimals_become_plain_numbers():
    assert plain({"a": [Decimal("4300"), Decimal("0.6")]}) == {"a": [4300, 0.6]}


def test_the_list_has_one_row_per_claim_newest_update_first_and_marks_stuck_ones(reader):
    rows = reader.list_claims(now=NOW)

    assert [row["claim_id"] for row in rows] == ["CLM-2026-000101", "CLM-2026-000104"]
    assert rows[0] == {
        "claim_id": "CLM-2026-000101",
        "product": "home",
        "event_type": "theft",
        "amount": 4300,
        "status": "DECIDED",
        "cover": "4.3",
        "outcome": "approved",
        "path": "agent",
        "rules": [],
        "final_outcome": None,
        "review_action": None,
        "policyholder_id": None,
        "decided_at": None,
        "confidence": 1,
        "submitted_at": "2026-12-08T05:00:00+00:00",
        "updated_at": "2026-12-08T05:30:00+00:00",
        "stuck": False,
    }
    assert rows[1]["stuck"] is True  # not final, and an hour since its last update


def test_a_missing_claim_is_not_found(reader):
    with pytest.raises(NotFound):
        reader.claim("CLM-0000-000000")


def test_files_are_named_under_the_claim_and_split_into_documents_and_traces(reader):
    files = reader.files("CLM-2026-000101")

    assert [(f["kind"], f["name"]) for f in files] == [
        ("document", "abc/claim-CLM-2026-000101.json"),
        ("document", "abc/docs/photo-1.txt"),
        ("trace", "assessment/coverage-1.json"),
    ]


def test_a_file_comes_back_parsed_when_it_is_json_and_as_text_otherwise(reader):
    assert reader.file("CLM-2026-000101", "assessment/coverage-1.json") == {
        "name": "assessment/coverage-1.json",
        "json": {"steps": []},
    }
    assert reader.file("CLM-2026-000101", "abc/docs/photo-1.txt")["text"] == "a photo"


@pytest.mark.parametrize("name", ["../CLM-2026-000999/secret.json", "/etc/passwd", "", "nope.json"])
def test_a_file_outside_the_claim_or_missing_is_not_found(reader, name):
    with pytest.raises(NotFound):
        reader.file("CLM-2026-000101", name)


def test_logs_are_only_the_lines_that_name_the_claim(reader):
    lines = reader.claim_logs("CLM-2026-000101")

    assert [(line["stage"], json.loads(line["message"])["claim_id"]) for line in lines] == [
        ("coverage", "CLM-2026-000101")
    ]


def test_health_counts_each_dead_letter_queue(reader):
    assert reader.health() == {"dlqs": {"coverage": 1}, "pipes": {}}


def test_pds_lines_are_cut_to_the_cited_range(reader):
    assert reader.pds_lines("CLA-HOME-2024", "fire.md", "2-3")["text"] == "line 2\nline 3"
    assert reader.pds_lines("CLA-HOME-2024", "fire.md", "2")["text"] == "line 2"
    with pytest.raises(NotFound):
        reader.pds_lines("CLA-HOME-2024", "../other/fire.md")


def test_the_answer_key_is_found_by_the_sample_claim_file(reader):
    assert reader.expected("CLM-2026-000101") == {"sample": "home-burglary", "outcome": "approved"}
    assert reader.expected("CLM-2026-000104") is None


def test_the_api_serves_the_reader_and_404s_what_is_not_there(reader):
    client = TestClient(create_app(reader, AuthConfig(local_user="tester@v2.ai")))

    assert client.get("/api/claims").status_code == 200
    assert client.get("/api/claims/CLM-2026-000101").json()["claimed_amount_aud"] == 4300
    assert client.get("/api/claims/CLM-0000-000000").status_code == 404
    assert client.get("/api/claims/CLM-2026-000101/files/assessment/coverage-1.json").json()["json"] == {"steps": []}
    assert client.get("/api/claims/CLM-2026-000101/files/nope.json").status_code == 404
    assert client.get("/api/pds/CLA-HOME-2024/lines", params={"path": "fire.md", "lines": "1"}).json()["text"] == "line 1"
    assert client.get("/api/claims/CLM-2026-000101/expected").json()["sample"] == "home-burglary"


def test_the_api_reads_everything_except_the_upload_and_review_routes(reader):
    routes = create_app(reader).routes
    methods = {method for route in routes
               if route.path.startswith("/api") and "uploads" not in route.path and not route.path.endswith("/review")
               for method in route.methods}

    assert methods == {"GET"}
