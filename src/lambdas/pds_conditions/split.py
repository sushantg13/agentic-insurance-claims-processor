"""Split each exclusion in a PDS's catalogue into the conditions it needs, once per PDS.

The exclusions agent judges a claim one condition at a time, each in a fresh call that never sees
the whole exclusion. This module writes those conditions. It runs when a PDS is added, never
during a claim, so the split cannot be shaped by any claim's facts.

For each exclusion Claude returns `groups`: the separate ways it can apply. It applies when any
one group applies; most exclusions have one. Each group has:
- `conditions`: what must be true, each with the exact `words` it comes from, whether those words
  are in the wording or its lead-in (`part`), and whether the condition is that something did not
  happen (`absence`, such as "not reported to the police");
- `combine`: "all" when every condition must hold, "any" when one is enough;
- `exceptions`: wording that gives the cover back even when the conditions hold, such as
  "other than in connection with an Insured Event".

The rules and worked examples are in split_prompt.md. Code then checks that every phrase in
`words` appears in the exclusion, so a condition cannot be invented. Used by the pds_conditions
Lambda, and locally by scripts/exclusion_conditions.py.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Callable

# The prompt lives in its own file so it can be read and edited like a document.
SYSTEM = (Path(__file__).parent / "split_prompt.md").read_text()

_WORDS = {
    "type": "array",
    "items": {"type": "string"},
    "description": "Phrases copied exactly from the wording or lead-in.",
}
_CONDITION = {
    "type": "object",
    "properties": {
        "says": {"type": "string", "description": "One plain sentence that makes sense on its own."},
        "words": _WORDS,
        "part": {"type": "string", "enum": ["wording", "lead_in"]},
        "absence": {"type": "boolean"},
    },
    "required": ["says", "words", "part", "absence"],
    "additionalProperties": False,
}
_EXCEPTION = {
    "type": "object",
    "properties": {"says": {"type": "string"}, "words": _WORDS},
    "required": ["says", "words"],
    "additionalProperties": False,
}
SCHEMA = {
    "type": "object",
    "properties": {
        "groups": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "conditions": {"type": "array", "items": _CONDITION},
                    "combine": {"type": "string", "enum": ["all", "any"]},
                    "exceptions": {"type": "array", "items": _EXCEPTION},
                },
                "required": ["conditions", "combine", "exceptions"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["groups"],
    "additionalProperties": False,
}


class NoSplit(Exception):
    """The model answered but gave no split, for example it refused or ran out of tokens."""


def build_message(entry: dict, definitions: dict[str, str]) -> str:
    """The exclusion's wording and its definitions. No claim, by design."""
    lines = []
    if entry.get("lead_in"):
        lines.append(f"<lead_in>{entry['lead_in']}</lead_in>")
    lines.append(f"<wording>{entry['text']}</wording>")
    for term in entry["terms"]:
        lines.append(f'<definition term="{term}">{definitions[term]}</definition>')
    return "\n".join(lines)


def ask_claude(client: Any, model: str, message: str) -> dict:
    """Return the split. API errors are raised."""
    response = client.messages.create(
        model=model,
        max_tokens=8000,
        system=SYSTEM,
        messages=[{"role": "user", "content": message}],
        output_config={"effort": "medium", "format": {"type": "json_schema", "schema": SCHEMA}},
    )
    if response.stop_reason != "end_turn":
        raise NoSplit(f"stop_reason {response.stop_reason}")
    text = "".join(b.text for b in response.content if b.type == "text").strip()
    if not text:
        raise NoSplit("no text in the reply")
    # The model sometimes wraps the JSON in a ```json fence, so that is taken off first.
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text)
    try:
        return json.loads(text)
    except json.JSONDecodeError as err:
        raise NoSplit(f"the reply is not JSON ({err}); it starts {text[:200]!r}") from None


# A `says` is judged without the exclusion, so it must not point back at it.
SELF_REFERENCE = re.compile(r"\bthis (exclusion|cover)\b|\bthe above\b", re.I)


def check_split(entry: dict, split: dict) -> list[str]:
    """Every problem with a split. No problems means every phrase is in the exclusion's wording and
    every sentence stands on its own.

    A phrase may come from the wording or the lead-in: one condition can join both, such as the
    lead-in's "caused by" and the bullet's "your Guest". `part` only records where it mainly comes from.
    """
    texts = [_plain(entry["text"]), _plain(entry.get("lead_in", ""))]
    problems = [] if split["groups"] else ["no groups"]
    for g, group in enumerate(split["groups"], start=1):
        if not group["conditions"]:
            problems.append(f"group {g}: no conditions")
        for kind in ("condition", "exception"):
            for n, said in enumerate(group[kind + "s"], start=1):
                where = f"group {g} {kind} {n}"
                problems += _missing(said["words"], texts, where)
                if SELF_REFERENCE.search(said["says"]):
                    problems.append(f"{where}: says {said['says']!r} refers to the exclusion itself")
    return problems


def _missing(words: list[str], texts: list[str], where: str) -> list[str]:
    if not words:
        return [f"{where}: no words"]
    return [
        f"{where}: {phrase!r} is not in the wording"
        for phrase in words
        if not any(_plain(phrase) in text for text in texts)
    ]


def split_catalogue(ask: Callable[[str], dict], catalogue: dict, only: set[str] | None = None) -> dict:
    """Each exclusion's split, keyed by its id, with any problems the check found."""
    splits = {}
    for entry in catalogue["exclusions"]:
        if only and entry["id"] not in only:
            continue
        split = ask(build_message(entry, catalogue["definitions"]))
        splits[entry["id"]] = {**split, "problems": check_split(entry, split)}
    return splits


def _plain(text: str) -> str:
    """Lower case with single spaces and no list markers, so a match ignores layout."""
    text = re.sub(r"(^|\s)-\s", " ", text)  # a "- " that starts a list item, not a hyphen in a word
    return re.sub(r"\s+", " ", text).strip().lower()
