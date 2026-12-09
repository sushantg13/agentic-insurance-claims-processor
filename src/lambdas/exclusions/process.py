"""Check one covered claim against its exclusions: the waiting period in code, the rest with Jev.

The PDS's exclusion catalogue is read from the derived bucket, where PDS ingestion put it
(<pds_id>/exclusions.json, made by the pds_bundler Lambda).
The waiting period of the cover coverage found is checked in code. Then Jev screens the cover's
own exclusions and the general ones in one request (screen.py). The result moves the claim from
COVERED to EXCLUSIONS_SCREENED in one conditional write, stored under `exclusions`:

- `waiting_period`: the check's result and the wording it used;
- `screen`: every exclusion's score and band, highest first, and the Jev model and usage.

LIKELY and UNSURE exclusions are the ones the exclusions agent will read; it is not built yet.
Jev's exact request and response go to the evidence bucket under claims/<claim_id>/assessment/,
and `exclusions.trace` points to them.

If Jev cannot be reached, or the catalogue is missing, the error is raised, SQS retries, and after
the last attempt the claim waits in the dead-letter queue, still COVERED. It never moves on
unscreened.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal
from enum import Enum
from typing import Any, Callable

from botocore.exceptions import ClientError

from exclusions import screen
from exclusions.checks import waiting_period
from shared.evidence import load_claim
from shared.log import log

STATUS_COVERED = "COVERED"
STATUS_EXCLUSIONS_SCREENED = "EXCLUSIONS_SCREENED"
CATALOGUE = "exclusions.json"


class RunOutcome(str, Enum):
    DONE = "DONE"
    ALREADY_DONE = "ALREADY_DONE"
    NOT_FOUND = "NOT_FOUND"


@dataclass
class ExclusionsDeps:
    """Everything the exclusions stage touches, passed in so tests can supply fakes."""

    s3: Any
    claims: Any
    evidence_bucket: str
    derived_bucket: str
    ask_jev: Callable[[dict], dict]
    now: Callable[[], datetime] = field(default=lambda: datetime.now(timezone.utc))


def check_exclusions(claim_id: str, deps: ExclusionsDeps) -> RunOutcome:
    item = deps.claims.get_item(Key={"claim_id": claim_id}, ConsistentRead=True).get("Item")
    if item is None:
        log("exclusions.claim_not_found", claim_id=claim_id)
        return RunOutcome.NOT_FOUND
    if item.get("status") != STATUS_COVERED:
        log("exclusions.already_done", claim_id=claim_id, status=item.get("status"))
        return RunOutcome.ALREADY_DONE

    coverage, policy = item["coverage"], item["precheck"]["policy_as_seen"]
    claim = load_claim(deps.s3, item)
    catalogue = _catalogue(deps, coverage["pds_id"])
    waiting = waiting_period(catalogue, coverage["clause"], policy["start_date"], claim["incident"]["date_time"])

    facts = [entry["fact"] for entry in item["facts"]["facts"]]
    entries = screen.exclusions_for(catalogue, coverage["clause"])
    claim_state = screen.state(facts, coverage, claim["incident"]["location"])
    body = screen.request_body(claim_state, entries, catalogue["definitions"])
    response = deps.ask_jev(body)
    results = screen.results(entries, response)

    screened_at = deps.now()
    record = {
        "pds_id": coverage["pds_id"],
        "waiting_period": waiting,
        "screen": {"model": response.get("model"), "usage": response.get("usage"), "results": results},
        "screened_at": screened_at.isoformat(),
        "trace": _store_trace(deps, claim_id, screened_at, {"request": body, "response": response}),
    }
    try:
        deps.claims.update_item(
            Key={"claim_id": claim_id},
            UpdateExpression="SET #status = :next, exclusions = :exclusions, updated_at = :ts",
            ConditionExpression="#status = :covered",
            ExpressionAttributeNames={"#status": "status"},
            ExpressionAttributeValues={
                ":next": STATUS_EXCLUSIONS_SCREENED,
                # DynamoDB takes no floats, so Jev's scores are stored as decimals.
                ":exclusions": json.loads(json.dumps(record), parse_float=Decimal),
                ":covered": STATUS_COVERED,
                ":ts": record["screened_at"],
            },
        )
    except ClientError as err:
        if err.response["Error"]["Code"] != "ConditionalCheckFailedException":
            raise
        log("exclusions.already_done", claim_id=claim_id)
        return RunOutcome.ALREADY_DONE

    flagged = [result["id"] for result in results if result["band"] != screen.DISMISSED]
    log("exclusions.screened", claim_id=claim_id, waiting_period=waiting["result"], flagged=flagged)
    return RunOutcome.DONE


def _catalogue(deps: ExclusionsDeps, pds_id: str) -> dict:
    obj = deps.s3.get_object(Bucket=deps.derived_bucket, Key=f"{pds_id}/{CATALOGUE}")
    return json.loads(obj["Body"].read())


def _store_trace(deps: ExclusionsDeps, claim_id: str, at: datetime, trace: dict) -> str:
    key = f"claims/{claim_id}/assessment/exclusions-screen-{at:%Y%m%dT%H%M%S%fZ}.json"
    deps.s3.put_object(
        Bucket=deps.evidence_bucket,
        Key=key,
        Body=json.dumps(trace, indent=2).encode("utf-8"),
        ContentType="application/json",
        ChecksumAlgorithm="SHA256",
    )
    return f"s3://{deps.evidence_bucket}/{key}"
