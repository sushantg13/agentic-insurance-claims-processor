"""One model call writes a description for every concept the template does not describe by code.

The model is given each concept's text, exactly as in the PDS, under its key. Code then checks the
reply: one non-empty, single-line description for every key and no others. Anything else is
raised, so the Lambda retries rather than publishing a bundle with gaps.
"""

from __future__ import annotations

import json
import re
from typing import Any, Callable

SCHEMA = {
    "type": "object",
    "properties": {
        "descriptions": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"key": {"type": "string"}, "description": {"type": "string"}},
                "required": ["key", "description"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["descriptions"],
    "additionalProperties": False,
}
LONGEST = 600  # a guard against runaway text; the prompt asks for at most 40 words


class NoDescriptions(Exception):
    """The model gave no usable set of descriptions."""


def build_message(lines: list[str], keys: list[tuple[str, str, int, int]]) -> str:
    return "\n\n".join(
        f'<concept key="{key}" title="{title}">\n' + "\n".join(lines[start - 1:end]) + "\n</concept>"
        for key, title, start, end in keys
    )


def ask_claude(client: Any, model: str, system: str, message: str) -> dict:
    """Return the reply as JSON, with the usage. API errors are raised."""
    with client.messages.stream(
        model=model,
        max_tokens=32000,
        system=system,
        messages=[{"role": "user", "content": message}],
        output_config={"effort": "medium", "format": {"type": "json_schema", "schema": SCHEMA}},
    ) as stream:
        response = stream.get_final_message()
    if response.stop_reason != "end_turn":
        raise NoDescriptions(f"stop_reason {response.stop_reason}")
    text = "".join(b.text for b in response.content if b.type == "text").strip()
    # The model sometimes wraps the JSON in a ```json fence, so that is taken off first.
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text)
    try:
        reply = json.loads(text)
    except json.JSONDecodeError as err:
        raise NoDescriptions(f"the reply is not JSON ({err}); it starts {text[:200]!r}") from None
    usage = {"input_tokens": response.usage.input_tokens, "output_tokens": response.usage.output_tokens}
    return {**reply, "usage": usage}


def problems(reply: dict, keys: list[str]) -> list[str]:
    found = [entry["key"] for entry in reply.get("descriptions", [])]
    out = [f"{key}: no description" for key in keys if key not in found]
    out += [f"{key}: not a concept" for key in found if key not in keys]
    out += [f"{key}: described twice" for key in sorted({k for k in found if found.count(k) > 1})]
    for entry in reply.get("descriptions", []):
        text = entry["description"].strip()
        if not text:
            out.append(f"{entry['key']}: the description is empty")
        elif "\n" in text:
            out.append(f"{entry['key']}: the description has a line break")
        elif len(text) > LONGEST:
            out.append(f"{entry['key']}: the description is {len(text)} characters; at most {LONGEST}")
    return out


def describe(ask: Callable[[str], dict], lines: list[str], keys: list[tuple[str, str, int, int]]) -> tuple[dict, dict]:
    """Return ({key: description}, usage), or raise NoDescriptions with every problem."""
    reply = ask(build_message(lines, keys))
    found = problems(reply, [key for key, *_ in keys])
    if found:
        raise NoDescriptions("; ".join(found))
    return {entry["key"]: entry["description"].strip() for entry in reply["descriptions"]}, reply.get("usage", {})
