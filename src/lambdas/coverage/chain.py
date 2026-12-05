"""The cause chain: what caused the damage, in order, written down before the agent reads the PDS.

Each link points at the facts it rests on, and names the fact that says it was caused
by the link before, or says the agent inferred it. Code checks every fact id is real,
so the chain can be traced back to what the claimant said.
"""

from __future__ import annotations

INFERRED = "inferred"
FACT_IDS = {"type": "array", "items": {"type": "string"}, "description": 'Such as ["F1", "F2"].'}

TOOL = {
    "name": "chain",
    "description": (
        "Record the cause chain from the facts, before reading the PDS: the first cause, then what it "
        "did, then the damage. Cause-and-effect steps only: leave out what happened after the damage, "
        "such as the fire being put out or repairs. Call it again to correct it; the last one counts."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "links": {
                "type": "array",
                "description": "Cause-and-effect steps in order, from the first cause to the damage.",
                "items": {
                    "type": "object",
                    "properties": {
                        "says": {"type": "string", "description": "One step, in your words."},
                        "fact_ids": FACT_IDS,
                        "linked_by": {
                            "type": "string",
                            "description": "A fact that says this step was caused by the step before, such as "
                            f'"F7", or "{INFERRED}" if no fact says so. A fact that only shows the result, such as '
                            "a photo of the damage, does not say what caused it. It can be one of this step's own "
                            "facts only when that fact names the cause too. Leave out for the first step.",
                        },
                    },
                    "required": ["says", "fact_ids"],
                },
            },
            "other_causes": {
                "type": "array",
                "description": "Any other cause the facts put forward. Recorded, not weighed.",
                "items": {
                    "type": "object",
                    "properties": {"says": {"type": "string"}, "fact_ids": FACT_IDS},
                    "required": ["says", "fact_ids"],
                },
            },
            "items": {
                "type": "array",
                "description": "Each damaged or lost item.",
                "items": {
                    "type": "object",
                    "properties": {
                        "item": {"type": "string"},
                        "where": {"type": "string", "description": 'Where the facts say it was, or "not stated".'},
                        "fact_ids": FACT_IDS,
                    },
                    "required": ["item", "where", "fact_ids"],
                },
            },
        },
        "required": ["links", "other_causes", "items"],
    },
}


PARTS = ("links", "other_causes", "items")


def check_chain(chain: dict, fact_count: int) -> list[str]:
    """Every problem with the chain. No problems means it is recorded."""
    shape = check_shape(chain)
    if shape:
        return shape
    known = {f"F{n}" for n in range(1, fact_count + 1)}
    links = chain.get("links", [])
    problems = [] if links else ["give at least one link, starting with the first cause"]

    for part in PARTS:
        for n, entry in enumerate(chain.get(part, []), start=1):
            ids = entry.get("fact_ids", [])
            if not ids:
                problems.append(f"{part} {n}: give the facts it rests on")
            unknown = [i for i in ids if not (isinstance(i, str) and i in known)]
            if unknown:
                listed = ", ".join(map(str, unknown))
                problems.append(f"{part} {n}: {listed} is not a fact; the facts are F1-F{fact_count}")

    for n, link in enumerate(links[1:], start=2):
        linked_by = link.get("linked_by")
        if linked_by != INFERRED and not (isinstance(linked_by, str) and linked_by in known):
            problems.append(f'links {n}: linked_by must be a fact that says the step before caused it, or "{INFERRED}"')
    return problems


def check_shape(chain: dict) -> list[str]:
    """Problems with the chain's shape, such as an entry sent as text instead of an object.

    The model sometimes sends a list as one string, or an entry as plain text. These are sent
    back to be fixed rather than crashing the checks that follow.
    """
    problems = []
    for part in PARTS:
        entries = chain.get(part, [])
        if not isinstance(entries, list):
            problems.append(f"{part} must be a list of objects, not {type(entries).__name__}")
            continue
        for n, entry in enumerate(entries, start=1):
            if not isinstance(entry, dict):
                problems.append(f"{part} {n} must be an object with its fields, not {type(entry).__name__}")
            elif not isinstance(entry.get("fact_ids", []), list):
                problems.append(f'{part} {n}: fact_ids must be a list, such as ["F1", "F2"]')
    return problems


def self_links(chain: dict) -> list[str]:
    """A warning for each link whose linked_by is one of its own facts.

    Not an error: one fact can say both what happened and what caused it ("the flames spread
    to the cabinetry"). But it is often the step's own evidence repeated, so a person should look.
    """
    warnings = []
    for n, link in enumerate(chain.get("links", [])[1:], start=2):
        if link.get("linked_by") in link.get("fact_ids", []):
            own = link["linked_by"]
            warnings.append(f"chain link {n} is linked by its own fact {own}; check {own} says what caused it")
    return warnings
