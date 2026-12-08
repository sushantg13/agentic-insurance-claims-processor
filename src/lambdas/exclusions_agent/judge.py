"""Judge an exclusion's conditions against a claim, one condition per call.

Step 1 (scripts/exclusion_conditions.py) split each exclusion into groups of conditions, once per
PDS. Here each condition is judged on its own: a fresh call gets the claim's facts and the
condition's one sentence, never the whole exclusion, so it cannot reason back from what the
exclusion would mean for the claim. The rules are in judge_prompt.md.

The model only points at evidence: the facts that support the condition and the facts that oppose
it. Code turns that into a label:

    supports  opposes  label
    yes       no       met
    no        yes      not met
    yes       yes      disputed
    no        no       unknown

An unknown condition that is not an absence counts as not met when the group is walked: the claim
does not show it, and an exclusion has to be shown to apply. An unknown absence condition (such as
"not reported to the police") stays open: silence there means someone should ask.

Code then walks each group. With combine "all" it stops at the first condition that counts as not
met, since the group cannot apply; with "any" it stops at the first met. A group is met, not met, or unresolved
(something disputed or unknown decided it). The exclusion's conditions are met when any group is
met, not met when every group is not met, and unresolved otherwise. Exceptions are not judged
here; they are the next step's, and only for groups that are met.

A condition said word for word in two groups is judged once per claim, through `cache`.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Callable

SYSTEM = (Path(__file__).parent / "judge_prompt.md").read_text()

MET, NOT_MET, DISPUTED, UNKNOWN, NOT_ASKED = "met", "not_met", "disputed", "unknown", "not_asked"
UNRESOLVED = "unresolved"

_IDS = {"type": "array", "items": {"type": "string"}}
SCHEMA = {
    "type": "object",
    "properties": {"supports": _IDS, "opposes": _IDS, "reason": {"type": "string"}},
    "required": ["supports", "opposes", "reason"],
    "additionalProperties": False,
}


class NoJudgment(Exception):
    """The model answered but gave no usable judgment, for example it cited a fact that does not exist."""


def fact_ids(facts: list[dict]) -> dict[str, dict]:
    """The claim's facts by id, F1 first, in the order the fact sheet has them."""
    return {f"F{n}": fact for n, fact in enumerate(facts, start=1)}


def build_message(facts: dict[str, dict], says: str, definitions: dict[str, str]) -> str:
    """The facts, one condition and the definitions it uses. Nothing about the exclusion."""
    lines = ["<facts>"]
    for fid, fact in facts.items():
        unsure = " (unsure)" if fact.get("hedged") else ""
        lines.append(f"{fid}:{unsure} {fact['fact']}")
    lines += ["</facts>", f"<statement>{says}</statement>"]
    for term, text in definitions.items():
        lines.append(f'<definition term="{term}">{text}</definition>')
    return "\n".join(lines)


def definitions_used(says: str, definitions: dict[str, str]) -> dict[str, str]:
    """The exclusion's defined terms that the condition names, such as "insured-event" for "an Insured Event"."""
    return {term: text for term, text in definitions.items() if term.replace("-", " ") in says.lower()}


def ask_claude(client: Any, model: str, message: str) -> dict:
    """Return the judgment. API errors are raised."""
    response = client.messages.create(
        model=model,
        max_tokens=2000,
        system=SYSTEM,
        messages=[{"role": "user", "content": message}],
        output_config={"effort": "medium", "format": {"type": "json_schema", "schema": SCHEMA}},
    )
    if response.stop_reason != "end_turn":
        raise NoJudgment(f"stop_reason {response.stop_reason}")
    text = "".join(b.text for b in response.content if b.type == "text").strip()
    # The model sometimes wraps the JSON in a ```json fence, so that is taken off first.
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text)
    try:
        return json.loads(text)
    except json.JSONDecodeError as err:
        raise NoJudgment(f"the reply is not JSON ({err}); it starts {text[:200]!r}") from None


def label(answer: dict) -> str:
    if answer["supports"] and answer["opposes"]:
        return DISPUTED
    if answer["supports"]:
        return MET
    if answer["opposes"]:
        return NOT_MET
    return UNKNOWN


def judge_condition(ask: Callable[[str], dict], facts: dict[str, dict], says: str, definitions: dict[str, str]) -> dict:
    answer = ask(build_message(facts, says, definitions))
    invented = [fid for fid in answer["supports"] + answer["opposes"] if fid not in facts]
    if invented:
        raise NoJudgment(f"cited facts that do not exist: {invented}")
    return {**answer, "label": label(answer)}


def judge_exclusion(
    ask: Callable[[str], dict],
    facts: dict[str, dict],
    split: dict,
    definitions: dict[str, str],
    cache: dict[str, dict],
) -> dict:
    """Walk every group of one exclusion.

    `definitions` are the exclusion's own defined terms; `cache` maps a condition's sentence to its judgment.
    """
    groups = []
    for group in split["groups"]:
        conditions, stop = [], None
        for condition in group["conditions"]:
            if stop:
                conditions.append({**condition, "label": NOT_ASKED})
                continue
            says = condition["says"]
            if says not in cache:
                cache[says] = judge_condition(ask, facts, says, definitions_used(says, definitions))
            judged = {**condition, **cache[says]}
            conditions.append(judged)
            # One condition not met settles an "all" group; one met settles an "any" group.
            if counts_as(judged) == (NOT_MET if group["combine"] == "all" else MET):
                stop = judged["label"]
        groups.append({
            "combine": group["combine"],
            "result": _group_result(group["combine"], [counts_as(c) for c in conditions]),
            "conditions": conditions,
            "exceptions": group["exceptions"],
        })
    results = [g["result"] for g in groups]
    result = MET if MET in results else NOT_MET if all(r == NOT_MET for r in results) else UNRESOLVED
    return {"result": result, "groups": groups}


def counts_as(condition: dict) -> str:
    """The label the walk uses: an unknown condition that is not an absence was not shown, so not met."""
    if condition["label"] == UNKNOWN and not condition["absence"]:
        return NOT_MET
    return condition["label"]


def _group_result(combine: str, labels: list[str]) -> str:
    if combine == "all":
        if NOT_MET in labels:
            return NOT_MET
        return MET if all(lab == MET for lab in labels) else UNRESOLVED
    if MET in labels:
        return MET
    return NOT_MET if all(lab == NOT_MET for lab in labels) else UNRESOLVED
