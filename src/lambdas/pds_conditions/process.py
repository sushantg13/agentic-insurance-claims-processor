"""Split every exclusion of a bundled PDS into its conditions, check each split, and publish them.

The pds table's stream sends this stage each PDS that reaches BUNDLED. The stage then:

1. reads the PDS's exclusion catalogue from the derived bucket, <pds_id>/exclusions.json;
2. splits each exclusion with the model (split.py), several at a time, and checks each split in
   code: every phrase it quotes is in the exclusion, and no sentence points back at the exclusion.
   A split that fails is asked for again, up to three times in all;
3. saves each clean split as it arrives, <pds_id>/splits/<id>.json, so a retry picks up where the
   last attempt stopped rather than paying for the same calls again;
4. when every exclusion has a clean split, publishes them together as <pds_id>/conditions.json and
   marks the PDS READY.

Every file is written once. An exclusion still failing its check after three tries marks the PDS
FAILED, with each problem, for a person to look at; nothing is published. Errors a retry may fix,
such as the model or S3 failing, or running short of time, are raised so SQS tries again.
"""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Callable

from botocore.exceptions import ClientError

from pds_conditions.split import NoSplit, build_message, check_split
from shared.log import log

BUNDLED, READY, FAILED = "BUNDLED", "READY", "FAILED"
CATALOGUE = "exclusions.json"
CONDITIONS = "conditions.json"
SPLITS = "splits/"
ATTEMPTS = 3
# Stop starting new splits when less time than this is left, so the invocation ends cleanly.
RESERVE_MS = 180_000


class RunOutcome(str, Enum):
    READY = "READY"
    ALREADY_DONE = "ALREADY_DONE"
    FAILED = "FAILED"
    NOT_READY = "NOT_READY"


class OutOfTime(Exception):
    """The invocation ran short of time. The splits saved so far are kept; the retry does the rest."""


@dataclass
class ConditionsDeps:
    s3: Any
    pds: Any  # the pds table
    derived_bucket: str
    ask: Callable[[str], dict]  # one exclusion's message -> its split
    model: str
    workers: int = 8
    time_left_ms: Callable[[], int] = field(default=lambda: 10**9)
    now: Callable[[], datetime] = field(default=lambda: datetime.now(timezone.utc))


def condition_pds(pds_id: str, deps: ConditionsDeps) -> RunOutcome:
    item = deps.pds.get_item(Key={"pds_id": pds_id}, ConsistentRead=True).get("Item")
    if item is None or item["status"] != BUNDLED:
        status = item["status"] if item else None
        log("pds_conditions.skipped", pds_id=pds_id, status=status)
        return RunOutcome.ALREADY_DONE if status == READY else RunOutcome.NOT_READY

    catalogue = _read(deps, f"{pds_id}/{CATALOGUE}")
    splits = _saved_splits(deps, pds_id)
    todo = [entry for entry in catalogue["exclusions"] if entry["id"] not in splits]
    log("pds_conditions.started", pds_id=pds_id, exclusions=len(catalogue["exclusions"]), saved=len(splits))

    problems: dict[str, list[str]] = {}
    out_of_time = False

    def split_one(entry: dict) -> None:
        nonlocal out_of_time
        if deps.time_left_ms() < RESERVE_MS:
            out_of_time = True
            return
        found: list[str] = []
        for attempt in range(1, ATTEMPTS + 1):
            try:
                split = deps.ask(build_message(entry, catalogue["definitions"]))
                found = check_split(entry, split)
            except NoSplit as err:
                found = [f"no split: {err}"]
            if not found:
                body = {"groups": split["groups"], "model": deps.model, "attempts": attempt}
                _put_once(deps, f"{pds_id}/{SPLITS}{entry['id']}.json", body)
                splits[entry["id"]] = body
                return
            log("pds_conditions.split_refused", pds_id=pds_id, exclusion=entry["id"], attempt=attempt, problems=found)
        problems[entry["id"]] = found

    with ThreadPoolExecutor(max_workers=deps.workers) as pool:
        # list() so an exception in any split, such as the model failing, is raised here.
        list(pool.map(split_one, todo))

    if out_of_time:
        raise OutOfTime(f"{pds_id}: {len(splits)} of {len(catalogue['exclusions'])} exclusions split")
    if problems:
        flat = [f"{exclusion_id}: {p}" for exclusion_id, found in sorted(problems.items()) for p in found]
        deps.pds.update_item(
            Key={"pds_id": pds_id},
            UpdateExpression="SET #s = :failed, problems = :problems, failed_at = :at",
            ExpressionAttributeNames={"#s": "status"},
            ExpressionAttributeValues={":failed": FAILED, ":problems": flat[:50], ":at": deps.now().isoformat()},
        )
        log("pds_conditions.failed", pds_id=pds_id, exclusions=sorted(problems))
        return RunOutcome.FAILED

    conditions = {exclusion_id: {"groups": split["groups"]} for exclusion_id, split in sorted(splits.items())}
    _put_once(deps, f"{pds_id}/{CONDITIONS}", conditions)
    deps.pds.update_item(
        Key={"pds_id": pds_id},
        UpdateExpression="SET #s = :ready, conditions = :conditions, ready_at = :at",
        ExpressionAttributeNames={"#s": "status"},
        ExpressionAttributeValues={
            ":ready": READY,
            ":conditions": {
                "key": f"{pds_id}/{CONDITIONS}",
                "exclusions": len(conditions),
                "model": deps.model,
                "retried": sorted(k for k, s in splits.items() if s.get("attempts", 1) > 1),
            },
            ":at": deps.now().isoformat(),
        },
    )
    log("pds_conditions.ready", pds_id=pds_id, exclusions=len(conditions))
    return RunOutcome.READY


def _read(deps: ConditionsDeps, key: str) -> dict:
    return json.loads(deps.s3.get_object(Bucket=deps.derived_bucket, Key=key)["Body"].read())


def _saved_splits(deps: ConditionsDeps, pds_id: str) -> dict[str, dict]:
    prefix = f"{pds_id}/{SPLITS}"
    keys = [
        found["Key"]
        for page in deps.s3.get_paginator("list_objects_v2").paginate(Bucket=deps.derived_bucket, Prefix=prefix)
        for found in page.get("Contents", [])
    ]
    return {key.removeprefix(prefix).removesuffix(".json"): _read(deps, key) for key in keys}


def _put_once(deps: ConditionsDeps, key: str, body: dict) -> None:
    try:
        deps.s3.put_object(
            Bucket=deps.derived_bucket,
            Key=key,
            Body=json.dumps(body, indent=2).encode("utf-8"),
            ContentType="application/json",
            IfNoneMatch="*",  # only if no file has this name yet; S3 refuses otherwise
        )
    except ClientError as err:
        # Already there: a duplicate message raced this one. What is there stands.
        if err.response["Error"]["Code"] != "PreconditionFailed":
            raise
