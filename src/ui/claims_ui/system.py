"""What the developer view shows about the system itself: its steps, what they cost, and what is deployed.

- `STEPS`: the eight steps a claim goes through, each with where its code, prompt, queue and Lambda are.
- `trace(item, prices)`: one claim's steps with when each finished, how long it took and what it cost.
- `overview(items, prices)`: the numbers on the Start page.
- `resources(...)`: every resource the deployment tagged, found live, with a console link for each.

Token counts come from each model stage's `usage` (shared/usage.py); claims processed before that
was recorded have none, and show as "not recorded".
"""

from __future__ import annotations

from datetime import datetime
from statistics import median
from typing import Any
from urllib.parse import quote

# Each step: what it does in a sentence, and where it lives. `slug` names its Lambda, queue and pipe
# ("<prefix>-<slug>", "<prefix>-claims-to-<slug>"), `stage` its log group and dead-letter queue in
# the portal's config; `done` is where the claim records it finished.
STEPS: list[dict] = [
    {"id": "intake", "stage": "intake", "name": "Intake", "slug": "intake", "code": "src/lambdas/intake",
     "does": "Reads a claim dropped in the inbox, checks its shape and stores its evidence.",
     "done": ["submitted_at"], "trigger": "S3 inbox"},
    {"id": "precheck", "stage": "precheck", "name": "Precheck", "slug": "precheck", "code": "src/lambdas/precheck",
     "does": "Looks up the policy and checks it was active, and covers this product, on the day.",
     "done": ["precheck", "checked_at"]},
    {"id": "screen", "stage": "screen", "name": "Screen", "slug": "screen", "code": "src/lambdas/screen", "prompt": "src/lambdas/screen/llm.py",
     "does": "Looks for text in the claim that tries to instruct the AI, by rule and by model.",
     "done": ["screen", "screened_at"], "usage": ["screen", "usage"]},
    {"id": "facts", "stage": "fact_extractor", "name": "Facts", "slug": "fact-extractor", "code": "src/lambdas/fact_extractor",
     "prompt": "src/lambdas/fact_extractor/system_prompt.md",
     "does": "Turns the claim form and documents into short, numbered facts.",
     "done": ["facts", "extracted_at"], "usage": ["facts", "usage"]},
    {"id": "coverage", "stage": "coverage", "name": "Coverage", "slug": "coverage", "code": "src/lambdas/coverage",
     "prompt": "src/lambdas/coverage/system_prompt.md",
     "does": "Reads the PDS like a book and finds the clause that insures this loss.",
     "done": ["coverage", "assessed_at"], "usage": ["coverage", "usage"]},
    {"id": "exclusions", "stage": "exclusions", "name": "Exclusion screen", "slug": "exclusions", "code": "src/lambdas/exclusions",
     "does": "Scores every exclusion in the PDS against the facts with Jev, highest first.",
     "done": ["exclusions", "screened_at"], "usage": ["exclusions", "screen", "usage"],
     "model_at": ["exclusions", "screen", "model"]},
    {"id": "judge", "stage": "exclusions_agent", "name": "Exclusion judge", "slug": "exclusions-agent", "code": "src/lambdas/exclusions_agent",
     "prompt": "src/lambdas/exclusions_agent/judge_prompt.md",
     "does": "Judges the likely exclusions condition by condition, citing facts.",
     "done": ["exclusion_verdicts", "judged_at"], "usage": ["exclusion_verdicts", "usage"]},
    {"id": "decide", "stage": "worker", "name": "Decide", "slug": "worker", "queue": "assessment", "pipe": "assessment", "dlq": "assessment", "code": "src/lambdas/worker",
     "does": "Combines it all into an outcome and confidence, and routes it to an assessor or not.",
     "done": ["decision", "decided_at"]},
]

# A step can't run longer than a Lambda can (15 minutes), so a longer gap since the step before means
# the claim waited (for a PDS to be ready, say) or the step was re-run later. Medians leave those out.
LONGEST_RUN_SECONDS = 900

# US dollars per million tokens, Anthropic's list prices. Bedrock's are set per region: override
# them with MODEL_PRICES. Keys match a model id by substring, longest first.
DEFAULT_PRICES: dict[str, dict[str, float]] = {
    "claude-sonnet-5": {"input": 2.0, "output": 10.0, "cache_read": 0.2, "cache_write": 2.5},
    "claude-opus-5": {"input": 5.0, "output": 25.0, "cache_read": 0.5, "cache_write": 6.25},
}


def _at(item: dict, path: list[str]) -> Any:
    for key in path:
        if not isinstance(item, dict):
            return None
        item = item.get(key)
    return item


def price_for(model: str | None, prices: dict) -> dict | None:
    for key in sorted(prices, key=len, reverse=True):
        if model and key in model:
            return prices[key]
    return None


def cost(usage: dict | None, prices: dict) -> float | None:
    """US dollars for one stage's usage, or None when there's no usage or no price for its model."""
    price = price_for((usage or {}).get("model"), prices) if usage else None
    if not price:
        return None
    return (usage.get("input_tokens", 0) * price["input"]
            + usage.get("output_tokens", 0) * price["output"]
            + usage.get("cache_read_input_tokens", 0) * price.get("cache_read", price["input"])
            + usage.get("cache_creation_input_tokens", 0) * price.get("cache_write", price["input"])) / 1_000_000


def trace(item: dict, prices: dict) -> list[dict]:
    """The claim's steps in order: when each finished, seconds since the one before, tokens and cost.

    `waited` marks a gap too long to be the step running (see LONGEST_RUN_SECONDS).
    """
    steps, previous = [], None
    for step in STEPS:
        done = _at(item, step["done"])
        usage = _at(item, step["usage"]) if "usage" in step else None
        if usage is not None and "model" not in usage and "model_at" in step:
            usage = {**usage, "model": _at(item, step["model_at"])}
        seconds = None
        if done and previous:
            seconds = (datetime.fromisoformat(done) - datetime.fromisoformat(previous)).total_seconds()
        steps.append({
            "id": step["id"],
            "finished_at": done,
            "seconds": seconds,
            "waited": seconds is not None and seconds > LONGEST_RUN_SECONDS,
            "uses_model": "usage" in step,
            "usage": usage,
            "cost": cost(usage, prices),
        })
        previous = done or previous
    return steps


def claim_cost(steps: list[dict]) -> float | None:
    costs = [step["cost"] for step in steps if step["cost"] is not None]
    return sum(costs) if costs else None


def overview(items: list[dict], prices: dict) -> dict:
    """Claims seen, how many were decided, a typical run's time, and cost per claim.

    A typical run is the sum of each step's median time: claims re-run long after they were
    submitted would make "submitted to decided" meaningless.
    """
    traces = [trace(item, prices) for item in items]
    finished = [item for item in items if _at(item, ["decision", "decided_at"])]
    costs = [c for c in (claim_cost(steps) for steps in traces) if c is not None]
    tokens = sum((s["usage"] or {}).get(k, 0) for steps in traces for s in steps
                 for k in ("input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"))
    by_step = {}
    for step in STEPS:
        found = [s for steps in traces for s in steps if s["id"] == step["id"]]
        timed = [s["seconds"] for s in found if s["seconds"] is not None and not s["waited"]]
        costed = [s["cost"] for s in found if s["cost"] is not None]
        used = [s["usage"] for s in found if s["usage"]]
        by_step[step["id"]] = {
            "median_seconds": median(timed) if timed else None,
            "average_cost": sum(costed) / len(costed) if costed else None,
            "average_tokens": sum(u.get("input_tokens", 0) + u.get("output_tokens", 0) for u in used) / len(used) if used else None,
            "model": used[-1].get("model") if used else None,
        }
    medians = [stats["median_seconds"] for stats in by_step.values() if stats["median_seconds"] is not None]
    return {
        "claims": len(items),
        "decided": len(finished),
        "median_seconds": sum(medians) if medians else None,
        "average_cost": sum(costs) / len(costs) if costs else None,
        "costed_claims": len(costs),
        "tokens": tokens,
        "steps": by_step,
    }


# --- what is deployed ---

KINDS = {
    "lambda:function": "Lambda",
    "sqs": "Queue",
    "dynamodb:table": "Table",
    "s3": "Bucket",
    "pipes:pipe": "Pipe",
    "cognito-idp:userpool": "User pool",
    "apigateway:/apis": "HTTP API",
}


def resources(tagging: Any, project: str, env: str, prefix: str) -> list[dict]:
    """Every resource the deployment tagged with its project and env, as kind, name, ARN and console link."""
    found, token = [], ""
    while True:
        page = tagging.get_resources(TagFilters=[{"Key": "Project", "Values": [project]}, {"Key": "Env", "Values": [env]}],
                                     **({"PaginationToken": token} if token else {}))
        found += [mapping["ResourceARN"] for mapping in page.get("ResourceTagMappingList", [])]
        token = page.get("PaginationToken")
        if not token:
            break
    rows = [row for row in (_resource(arn, prefix) for arn in found) if row]
    return sorted(rows, key=lambda row: (row["kind"], row["name"]))


def _resource(arn: str, prefix: str) -> dict | None:
    parts = arn.split(":", 5)
    service, region, account, rest = parts[2], parts[3], parts[4], parts[5]
    kind = next((label for key, label in KINDS.items() if f"{service}:{rest}".startswith(key)), None)
    if kind is None or "/stages/" in rest:
        return None
    name = rest.split("/")[-1].split(":")[-1]
    short = name.removeprefix(f"{prefix}-")
    if kind == "Bucket":
        short = short.removesuffix(f"-{account}") if account else short.rsplit("-", 1)[0]
    return {"kind": kind, "name": name, "short": short, "arn": arn, "console": _console(kind, name, region or "", account)}


def _console(kind: str, name: str, region: str, account: str) -> str:
    home = f"https://{region}.console.aws.amazon.com"
    if kind == "Lambda":
        return f"{home}/lambda/home?region={region}#/functions/{name}"
    if kind == "Queue":
        return f"{home}/sqs/v3/home?region={region}#/queues/{quote(f'https://sqs.{region}.amazonaws.com/{account}/{name}', safe='')}"
    if kind == "Table":
        return f"{home}/dynamodbv2/home?region={region}#table?name={name}"
    if kind == "Bucket":
        return f"https://s3.console.aws.amazon.com/s3/buckets/{name}"
    if kind == "Pipe":
        return f"{home}/events/home?region={region}#/pipes/{name}"
    if kind == "User pool":
        return f"{home}/cognito/v2/idp/user-pools/{name}/overview?region={region}"
    return f"{home}/apigateway/main/api-detail?api={name}&region={region}"


def log_link(region: str, log_group: str) -> str:
    """The CloudWatch console page for a log group (its slashes encoded the way the console wants)."""
    encoded = quote(log_group, safe="").replace("%", "$25")
    return f"https://{region}.console.aws.amazon.com/cloudwatch/home?region={region}#logsV2:log-groups/log-group/{encoded}"
