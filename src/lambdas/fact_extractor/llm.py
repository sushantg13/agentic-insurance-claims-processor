"""One call to Claude: list every fact the claim text states, each with its quote."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from shared.text import WRAPPER_TAG

# The prompt lives in its own file so it can be read and edited like a document.
SYSTEM = (Path(__file__).parent / "system_prompt.md").read_text()

# The claim form fields shown to the model, so it can spot where the text disagrees.
FORM_FIELDS = ("event_type", "date_time", "injuries", "emergency_services")

_QUOTED = {
    "quote": {"type": "string", "description": "Exact words from the source that support this."},
    "source": {"type": "string", "description": "narrative, incident_location, reference_numbers, or attachment N."},
}

SCHEMA = {
    "type": "object",
    "properties": {
        "facts": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "fact": {"type": "string", "description": "One idea, as a plain sentence."},
                    **_QUOTED,
                    "hedged": {"type": "boolean"},
                },
                "required": ["fact", "quote", "source", "hedged"],
                "additionalProperties": False,
            },
        },
        "form_mismatches": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "form_field": {"type": "string"},
                    "form_value": {"type": "string"},
                    "text_says": {"type": "string"},
                    **_QUOTED,
                },
                "required": ["form_field", "form_value", "text_says", "quote", "source"],
                "additionalProperties": False,
            },
        },
        "contains_instructions": {"type": "boolean"},
    },
    "required": ["facts", "form_mismatches", "contains_instructions"],
    "additionalProperties": False,
}


class NoFactSheet(Exception):
    """The model answered but gave no fact sheet, for example it refused or ran out of tokens."""


def build_message(claim: dict, product: str, sources: dict[str, str]) -> str:
    """The form fields outside the wrapper, the claimant's text inside it, one tag per source."""
    incident = claim["incident"]
    form = [f"product: {product}"]
    form += [f"{name}: {_form_value(incident.get(name))}" for name in FORM_FIELDS]
    form.append(f"claimed_amount_aud: {_form_value(claim.get('claimed_amount_aud'))}")

    text = [f"<narrative>{sources['narrative']}</narrative>"]
    if "incident_location" in sources:
        text.append(f"<incident_location>{sources['incident_location']}</incident_location>")
    if "reference_numbers" in sources:
        text.append(f"<reference_numbers>{sources['reference_numbers']}</reference_numbers>")
    for n, attachment in enumerate(claim.get("attachments", []), start=1):
        summary = sources.get(f"attachment {n}")
        if summary:
            kind = attachment.get("type", "other")
            text.append(f'<attachment number="{n}" type="{kind}">{summary}</attachment>')

    return "\n".join(["<claim_form>", *form, "</claim_form>", f"<{WRAPPER_TAG}>", *text, f"</{WRAPPER_TAG}>"])


def ask_claude(client: Any, model: str, message: str) -> dict:
    """Return the fact sheet. API errors are raised so SQS retries the claim."""
    response = client.messages.create(
        model=model,
        max_tokens=16000,
        system=SYSTEM,
        messages=[{"role": "user", "content": message}],
        output_config={"effort": "medium", "format": {"type": "json_schema", "schema": SCHEMA}},
    )
    if response.stop_reason != "end_turn":
        raise NoFactSheet(f"stop_reason {response.stop_reason}")
    text = next((b.text for b in response.content if b.type == "text"), None)
    if text is None:
        raise NoFactSheet("no text in the reply")
    try:
        return json.loads(text)
    except json.JSONDecodeError as err:
        raise NoFactSheet(f"the reply is not JSON ({err})") from None


def _form_value(value: Any) -> str:
    if value is None:
        return "not given"
    return str(value).lower() if isinstance(value, bool) else str(value)
