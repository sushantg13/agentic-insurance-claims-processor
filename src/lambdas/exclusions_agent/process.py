"""Give a verdict on each exclusion Jev flagged for one claim.

Jev screened every exclusion of the claim's cover in one request and stored a band for each. The
ones it banded LIKELY or UNSURE are judged here; DISMISSED ones are not. Each is split into
conditions once per PDS (scripts/exclusion_conditions.py, uploaded as derived/conditions/vN.json;
the highest N is read, and the version used is recorded);
judge.py judges the conditions one call each, and verdict.py the exceptions and the verdict.

The result moves the claim from EXCLUSIONS_SCREENED to EXCLUSIONS_JUDGED in one conditional write,
stored under `exclusion_verdicts`: each flagged exclusion's verdict (applies, does_not_apply or
unresolved), every condition and exception with the facts it cites, and the PDS wording, for the
decision to cite, and the COVER line the exceptions were judged with. Every message sent to the model and its answer go to the evidence bucket under
claims/<claim_id>/assessment/, and `exclusion_verdicts.trace` points to them.

An exclusion with no conditions in the file is unresolved, so a person looks at it. If the model
cannot be reached, or the files are missing, the error is raised, SQS retries, and after the last
attempt the claim waits in the dead-letter queue, still EXCLUSIONS_SCREENED.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Callable

from botocore.exceptions import ClientError

from exclusions_agent.judge import UNRESOLVED, fact_ids
from exclusions_agent.verdict import assess_exclusion, cover_fact
from shared.log import log

STATUS_EXCLUSIONS_SCREENED = "EXCLUSIONS_SCREENED"
STATUS_EXCLUSIONS_JUDGED = "EXCLUSIONS_JUDGED"
CATALOGUE = "derived/exclusions.json"
CONDITIONS = "derived/conditions/"
VERSION = re.compile(r"v(\d+)\.json")
DISMISSED = "DISMISSED"


class NoConditions(Exception):
    """No version of the PDS's conditions has been uploaded."""


class RunOutcome(str, Enum):
    DONE = "DONE"
    ALREADY_DONE = "ALREADY_DONE"
    NOT_FOUND = "NOT_FOUND"


@dataclass
class AgentDeps:
    """Everything the exclusions agent touches, passed in so tests can supply fakes."""

    s3: Any
    claims: Any
    evidence_bucket: str
    knowledge_bucket: str
    ask: Callable[[str], dict]
    model: str
    now: Callable[[], datetime] = field(default=lambda: datetime.now(timezone.utc))


def judge_claim(claim_id: str, deps: AgentDeps) -> RunOutcome:
    item = deps.claims.get_item(Key={"claim_id": claim_id}, ConsistentRead=True).get("Item")
    if item is None:
        log("exclusions_agent.claim_not_found", claim_id=claim_id)
        return RunOutcome.NOT_FOUND
    if item.get("status") != STATUS_EXCLUSIONS_SCREENED:
        log("exclusions_agent.already_done", claim_id=claim_id, status=item.get("status"))
        return RunOutcome.ALREADY_DONE

    pds_id = item["coverage"]["pds_id"]
    catalogue = _read_json(deps, f"{pds_id}/{CATALOGUE}")
    conditions_key = _newest_conditions(deps, pds_id)
    conditions = _read_json(deps, conditions_key)
    entries = {entry["id"]: entry for entry in catalogue["exclusions"]}
    facts = fact_ids(item["facts"]["facts"])
    cover = cover_fact(item["coverage"])

    calls = []

    def ask(message: str) -> dict:
        answer = deps.ask(message)
        calls.append({"message": message, "answer": answer})
        return answer

    cache: dict[str, dict] = {}
    verdicts = []
    for screened in item["exclusions"]["screen"]["results"]:
        if screened["band"] == DISMISSED:
            continue
        entry = entries[screened["id"]]
        found = {
            "id": entry["id"],
            "band": screened["band"],
            "wording": entry["text"],
            "path": entry["path"],
            "lines": entry["lines"],
        }
        if entry["id"] not in conditions:
            verdicts.append({**found, "verdict": UNRESOLVED, "reason": "no conditions for this exclusion", "groups": []})
            continue
        definitions = {term: catalogue["definitions"][term] for term in entry["terms"]}
        judged = assess_exclusion(ask, facts, cover, conditions[entry["id"]], definitions, cache)
        verdicts.append({**found, "verdict": judged["verdict"], "groups": judged["groups"]})

    judged_at = deps.now()
    record = {
        "pds_id": pds_id,
        "model": deps.model,
        "conditions": conditions_key,
        "cover": cover["fact"],  # the line exceptions were judged with, as COVER
        "calls": len(calls),
        "verdicts": verdicts,
        "judged_at": judged_at.isoformat(),
        "trace": _store_trace(deps, claim_id, judged_at, {"facts": facts, "cover": cover, "calls": calls}),
    }
    try:
        deps.claims.update_item(
            Key={"claim_id": claim_id},
            UpdateExpression="SET #status = :next, exclusion_verdicts = :verdicts, updated_at = :ts",
            ConditionExpression="#status = :screened",
            ExpressionAttributeNames={"#status": "status"},
            ExpressionAttributeValues={
                ":next": STATUS_EXCLUSIONS_JUDGED,
                ":verdicts": record,
                ":screened": STATUS_EXCLUSIONS_SCREENED,
                ":ts": record["judged_at"],
            },
        )
    except ClientError as err:
        if err.response["Error"]["Code"] != "ConditionalCheckFailedException":
            raise
        log("exclusions_agent.already_done", claim_id=claim_id)
        return RunOutcome.ALREADY_DONE

    log(
        "exclusions_agent.judged",
        claim_id=claim_id,
        calls=len(calls),
        verdicts={verdict["id"]: verdict["verdict"] for verdict in verdicts},
    )
    return RunOutcome.DONE


def _newest_conditions(deps: AgentDeps, pds_id: str) -> str:
    """The key of the highest version: a published version never changes, a fix is uploaded as the next."""
    prefix = f"{pds_id}/{CONDITIONS}"
    versions = []
    for page in deps.s3.get_paginator("list_objects_v2").paginate(Bucket=deps.knowledge_bucket, Prefix=prefix):
        for found in page.get("Contents", []):
            match = VERSION.fullmatch(found["Key"].removeprefix(prefix))
            if match:
                versions.append((int(match.group(1)), found["Key"]))
    if not versions:
        raise NoConditions(f"no {prefix}vN.json in {deps.knowledge_bucket}")
    return max(versions)[1]


def _read_json(deps: AgentDeps, key: str) -> dict:
    return json.loads(deps.s3.get_object(Bucket=deps.knowledge_bucket, Key=key)["Body"].read())


def _store_trace(deps: AgentDeps, claim_id: str, at: datetime, trace: dict) -> str:
    key = f"claims/{claim_id}/assessment/exclusions-agent-{at:%Y%m%dT%H%M%S%fZ}.json"
    deps.s3.put_object(
        Bucket=deps.evidence_bucket,
        Key=key,
        Body=json.dumps(trace, indent=2).encode("utf-8"),
        ContentType="application/json",
        ChecksumAlgorithm="SHA256",
    )
    return f"s3://{deps.evidence_bucket}/{key}"
