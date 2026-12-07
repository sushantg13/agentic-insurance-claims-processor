"""The exclusion screen: Jev judges, in one request, whether each exclusion could apply to the claim.

This is version v5 from the experiments (docs/exclusion-screening.md). Each exclusion is asked as
one question in the PDS's own words: a bullet without its lead-in, with the definitions of the
terms it links to. The task, the rules for judging and the criteria are the same for every
exclusion and every PDS, so code builds the whole request from the exclusion catalogue.

The state is what coverage found: the cover, the cause chain, any other cause the facts put
forward, the damaged items and the facts. Dates are left out; code checks them.

Each exclusion's answer lands in a band:
- LIKELY (YES and above) and UNSURE (NO up to YES) go to the exclusions agent;
- DISMISSED (below NO) do not.
"""

from __future__ import annotations

MODEL = "jev-1.14.0"
YES, NO = 0.7, 0.3
LIKELY, UNSURE, DISMISSED = "LIKELY", "UNSURE", "DISMISSED"

TASK = (
    "Decide whether the situation this insurance policy exclusion describes is present in the claim in the state."
)
HOW_TO_JUDGE = [
    "Read the exclusion's wording literally, and use the definitions given for its capitalised terms.",
    "Work out each condition the exclusion names, such as the kind of property, the cause, the people "
    "involved and the circumstances. The situation is present only when every one of them is present.",
    "When the exclusion lists alternatives joined by 'or', such as several causes or several kinds of property, "
    "one of them being present is enough.",
    "Use the claim's cause chain, damaged items and facts. Something the claim does not mention is not present.",
    "If any fact or report in the claim says a condition is present, count it as present, even if another "
    "fact or report disagrees.",
    "Leave aside exceptions to the exclusion, such as 'unless' or 'other than'. They are checked later.",
    "Many exclusions are one bullet from a list. The list starts with a lead-in sentence, such as "
    "'This cover does not apply to loss or damage:', and each bullet finishes that sentence. You are given "
    "the bullet alone.",
    "Read the bullet as the end of a sentence saying the policy does not cover some loss or damage, and judge "
    "only the conditions the bullet itself names.",
    "A lead-in can add a condition for every bullet in its list, such as what the policyholder knew before the "
    "loss. Leave such conditions aside; they are checked later.",
    "Example: the bullet 'to letterboxes;' finishes 'This cover does not apply to loss or damage:'. It is "
    "present when a letterbox is among the damaged items.",
    "Example: the bullet 'caused by hail;' finishes the same lead-in. It is present when hail caused the damage, "
    "or a fact or report in the claim says it did.",
    "Example: the bullet 'by a contractor working on the home;' finishes 'This cover does not apply to loss or "
    "damage caused by theft:'. It is present when a fact says a contractor working on the home took the "
    "property. That it was a theft is already settled by the cover the claim falls under.",
]
CRITERIA = {
    "true": "Every condition the exclusion names is present in the claim, or a fact or report in the claim says "
    "so, even if another disagrees.",
    "false": "At least one condition the exclusion names is missing from the claim, or the claim does not say "
    "either way.",
}


def state(facts: list[str], coverage: dict, location: str) -> dict:
    """What Jev reads about the claim, from the fact sheet and coverage's result."""
    chain = coverage["chain"]
    claimed = {entry["item"]: entry["claimed"] for entry in coverage["items"]}
    found = {
        "cover_found": f"{coverage['clause']} {coverage['title']}",
        "location": location,
        "cause_chain": [link["says"] for link in chain["links"]],
        "damaged_items": [
            {"item": item["item"], "claimed": claimed.get(n, True)} for n, item in enumerate(chain["items"], start=1)
        ],
        "facts": {f"F{n}": fact for n, fact in enumerate(facts, start=1)},
    }
    if chain["other_causes"]:
        found["other_causes"] = [cause["says"] for cause in chain["other_causes"]]
    return found


def exclusions_for(catalogue: dict, cover: str) -> list[dict]:
    """The cover's own exclusions, then the general ones."""
    return [entry for entry in catalogue["exclusions"] if entry["cover"] in (cover, "general")]


def question(entry: dict, definitions: dict[str, str]) -> dict:
    exclusion = {"text": entry["text"], "definitions": {term: definitions[term] for term in entry["terms"]}}
    instructions = {"task": TASK, "exclusion": exclusion, "how_to_judge": HOW_TO_JUDGE}
    return {"type": "noul", "instructions": instructions, "criteria": CRITERIA}


def request_body(claim_state: dict, entries: list[dict], definitions: dict[str, str]) -> dict:
    questions = {entry["id"]: question(entry, definitions) for entry in entries}
    return {"model": MODEL, "state": claim_state, "questions": questions}


def band(noul: float) -> str:
    return LIKELY if noul >= YES else UNSURE if noul >= NO else DISMISSED


def results(entries: list[dict], response: dict) -> list[dict]:
    """Each exclusion's score and band, highest first. A missing answer is an error, never a dismissal."""
    answers = response["answers"]
    missing = [entry["id"] for entry in entries if entry["id"] not in answers]
    if missing:
        raise ValueError(f"Jev gave no answer for {', '.join(missing)}")
    scored = [{"id": entry["id"], "noul": answers[entry["id"]]["noul"]} for entry in entries]
    for result in scored:
        result["band"] = band(result["noul"])
    return sorted(scored, key=lambda result: -result["noul"])
