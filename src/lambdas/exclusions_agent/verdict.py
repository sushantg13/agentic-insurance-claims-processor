"""Steps 3 to 5: judge the exceptions of each group whose conditions are met, then give the verdict.

judge.py has walked an exclusion's groups. A group that is met applies unless one of its exceptions
holds. Each exception is judged like a condition, by a fresh call that sees only its sentence, but
with one more line next to the facts: COVER, the cover the coverage stage found. Exceptions such as
"unless those circumstances cause an Insured Event" or "unless specifically stated elsewhere in this
PDS" are about the policy as much as the claim, and cannot be judged from the facts alone.

A group's verdict:
- applies: met, and no exception holds (every exception is not met, or it has none);
- saved: met, and an exception holds;
- not_met: its conditions are not met;
- unresolved: a condition, or an exception, is disputed or unknown, so a person must weigh it.

An exclusion applies when any group applies. Otherwise it is unresolved when any group is, and
does not apply when none is.
"""

from __future__ import annotations

from typing import Callable

from exclusions_agent.judge import MET, NOT_MET, UNRESOLVED, definitions_used, judge_condition, judge_exclusion

APPLIES, SAVED, DOES_NOT_APPLY = "applies", "saved", "does_not_apply"


def cover_fact(coverage: dict) -> dict:
    """The line the exception judge sees as COVER."""
    return {
        "fact": f"This PDS states cover for this loss: it falls under cover {coverage['clause']} "
        f"{coverage['title']}, one of the PDS's Insured Events.",
        "hedged": False,
    }


def assess_exclusion(
    ask: Callable[[str], dict],
    facts: dict[str, dict],
    cover: dict,
    split: dict,
    definitions: dict[str, str],
    cache: dict[str, dict],
) -> dict:
    """Judge one exclusion's conditions, then its exceptions, and give its verdict.

    `cache` holds every judgment made for this claim, so a sentence is judged once. Exceptions are
    kept apart from conditions in it, since they are judged with COVER as well.
    """
    judged = judge_exclusion(ask, facts, split, definitions, cache)
    with_cover = {**facts, "COVER": cover}
    for group in judged["groups"]:
        group["verdict"] = _group_verdict(ask, with_cover, group, definitions, cache)
    verdicts = [group["verdict"] for group in judged["groups"]]
    if APPLIES in verdicts:
        verdict = APPLIES
    elif UNRESOLVED in verdicts:
        verdict = UNRESOLVED
    else:
        verdict = DOES_NOT_APPLY
    return {**judged, "verdict": verdict}


def _group_verdict(ask, facts: dict[str, dict], group: dict, definitions: dict[str, str], cache: dict) -> str:
    if group["result"] != MET:
        return group["result"]  # not_met or unresolved
    exceptions = []
    for exception in group["exceptions"]:
        key = f"exception: {exception['says']}"
        if key not in cache:
            cache[key] = judge_condition(ask, facts, exception["says"], definitions_used(exception["says"], definitions))
        exceptions.append({**exception, **cache[key]})
    group["exceptions"] = exceptions
    labels = [exception["label"] for exception in exceptions]
    if MET in labels:
        return SAVED
    if all(label == NOT_MET for label in labels):
        return APPLIES  # also when there are no exceptions
    return UNRESOLVED
