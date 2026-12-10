"""The developer view's system pages: token counting, step timings and costs, and the resource list."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from claims_ui import system
from shared.usage import Meter

PRICES = {"claude-sonnet-5": {"input": 2.0, "output": 10.0, "cache_read": 0.2, "cache_write": 2.5}}


def claim(**extra) -> dict:
    return {
        "claim_id": "CLM-1",
        "submitted_at": "2026-12-10T10:00:00+00:00",
        "precheck": {"checked_at": "2026-12-10T10:00:02+00:00"},
        "screen": {"screened_at": "2026-12-10T10:00:10+00:00",
                   "usage": {"model": "au.anthropic.claude-sonnet-5", "calls": 1, "input_tokens": 1_000_000, "output_tokens": 100_000}},
        "facts": {"extracted_at": "2026-12-10T10:00:30+00:00"},
        "exclusions": {"screened_at": "2026-12-10T10:00:40+00:00",
                       "screen": {"model": "jev-1.14.0", "usage": {"input_tokens": 500, "output_tokens": 50}}},
        **extra,
    }


class FakeClient:
    def __init__(self, *usages):
        self.usages = list(usages)
        self.messages = self

    def create(self, **kwargs):
        return SimpleNamespace(usage=SimpleNamespace(**self.usages.pop(0)))


def test_the_meter_adds_up_every_call_until_reset():
    meter = Meter(FakeClient({"input_tokens": 10, "output_tokens": 2, "cache_read_input_tokens": 5},
                             {"input_tokens": 7, "output_tokens": 1, "cache_read_input_tokens": None}))
    assert meter.take() is None  # no calls yet
    meter.messages.create(model="m", messages=[])
    meter.messages.create(model="m", messages=[])
    assert meter.take() == {"model": "m", "calls": 2, "input_tokens": 17, "output_tokens": 3,
                            "cache_read_input_tokens": 5, "cache_creation_input_tokens": 0}
    meter.reset()
    assert meter.take() is None


def test_cost_prices_each_kind_of_token_and_matches_models_by_substring():
    usage = {"model": "au.anthropic.claude-sonnet-5", "input_tokens": 1_000_000, "output_tokens": 100_000,
             "cache_read_input_tokens": 1_000_000, "cache_creation_input_tokens": 0}
    assert system.cost(usage, PRICES) == pytest.approx(2.0 + 1.0 + 0.2)
    assert system.cost({**usage, "model": "jev-1.14.0"}, PRICES) is None  # no price, no cost
    assert system.cost(None, PRICES) is None


def test_the_longest_matching_price_wins():
    prices = {"claude-opus-5": {"input": 5}, "claude-opus-5-5": {"input": 4}}
    assert system.price_for("anthropic.claude-opus-5-5", prices) == {"input": 4}
    assert system.price_for("anthropic.claude-opus-5", prices) == {"input": 5}


def test_the_trace_times_each_step_from_the_one_before_and_skips_steps_not_reached():
    steps = {step["id"]: step for step in system.trace(claim(), PRICES)}
    assert steps["intake"]["seconds"] is None  # nothing before it
    assert steps["precheck"]["seconds"] == 2
    assert steps["screen"]["seconds"] == 8
    assert steps["screen"]["cost"] == pytest.approx(3.0)
    assert steps["facts"]["usage"] is None  # processed before tokens were recorded
    assert steps["coverage"]["finished_at"] is None and steps["coverage"]["seconds"] is None
    assert steps["exclusions"]["seconds"] == 10  # from facts, the last step that finished
    assert steps["exclusions"]["usage"]["model"] == "jev-1.14.0"  # Jev names its model beside its usage
    assert not any(step["waited"] for step in steps.values())


def test_a_gap_longer_than_a_lambda_can_run_is_a_wait_and_stays_out_of_the_medians():
    rerun = claim(exclusion_verdicts={"judged_at": "2026-12-11T10:00:40+00:00"})
    steps = {step["id"]: step for step in system.trace(rerun, PRICES)}
    assert steps["judge"]["seconds"] == 86400 and steps["judge"]["waited"]
    assert system.overview([rerun], PRICES)["steps"]["judge"]["median_seconds"] is None


def test_the_overview_counts_costs_and_typical_times():
    decided = claim(decision={"decided_at": "2026-12-10T10:01:00+00:00"})
    result = system.overview([decided, {"claim_id": "CLM-2", "submitted_at": "2026-12-10T10:00:00+00:00"}], PRICES)
    assert result["claims"] == 2 and result["decided"] == 1
    assert result["median_seconds"] == 60  # 2 + 8 + 20 + 10 + 20: each step's median, added up
    assert result["average_cost"] == pytest.approx(3.0) and result["costed_claims"] == 1
    assert result["steps"]["screen"]["model"] == "au.anthropic.claude-sonnet-5"


class FakeTagging:
    def __init__(self, *pages):
        self.pages = list(pages)
        self.calls = []

    def get_resources(self, **kwargs):
        self.calls.append(kwargs)
        return self.pages.pop(0)


def test_resources_lists_what_the_deployment_tagged_with_console_links():
    arns = [
        "arn:aws:lambda:ap-southeast-2:111:function:proj-dev-screen",
        "arn:aws:sqs:ap-southeast-2:111:proj-dev-screen-dlq",
        "arn:aws:s3:::proj-dev-evidence-111",
        "arn:aws:dynamodb:ap-southeast-2:111:table/proj-dev-claims",
        "arn:aws:pipes:ap-southeast-2:111:pipe/proj-dev-claims-to-screen",
        "arn:aws:lambda:ap-southeast-2:111:event-source-mapping:abc",  # not shown
        "arn:aws:logs:ap-southeast-2:111:log-group:/aws/lambda/proj-dev-screen",  # not shown
        "arn:aws:apigateway:ap-southeast-2::/apis/xyz/stages/$default",  # not shown
    ]
    tagging = FakeTagging(
        {"ResourceTagMappingList": [{"ResourceARN": arn} for arn in arns[:4]], "PaginationToken": "next"},
        {"ResourceTagMappingList": [{"ResourceARN": arn} for arn in arns[4:]], "PaginationToken": ""},
    )
    rows = system.resources(tagging, "proj", "dev", "proj-dev")
    assert [(row["kind"], row["short"]) for row in rows] == [
        ("Bucket", "evidence"), ("Lambda", "screen"), ("Pipe", "claims-to-screen"), ("Queue", "screen-dlq"), ("Table", "claims")]
    assert tagging.calls[1]["PaginationToken"] == "next"
    assert tagging.calls[0]["TagFilters"] == [{"Key": "Project", "Values": ["proj"]}, {"Key": "Env", "Values": ["dev"]}]
    lam = next(row for row in rows if row["kind"] == "Lambda")
    assert lam["console"] == "https://ap-southeast-2.console.aws.amazon.com/lambda/home?region=ap-southeast-2#/functions/proj-dev-screen"


def test_log_links_encode_the_group_the_way_the_console_wants():
    assert system.log_link("ap-southeast-2", "/aws/lambda/x").endswith("#logsV2:log-groups/log-group/$252Faws$252Flambda$252Fx")
