"""The coverage agent: Claude reads the claim's PDS with one tool, then answers.

The loop is written out by hand so every step is visible:

    send the facts and the policy
    repeat, at most MAX_TURNS times:
        Claude replies
        if it called read   -> fetch the files, send their text back
        if it called answer -> check the citations; if they hold, stop
                               if not, send the problems back once

Each turn is recorded in `steps` with its reasoning: the `why` the read tool
asks for, or the text Claude wrote before calling answer.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from coverage.citations import check_citations, unread_terms
from coverage.knowledge import MAX_FILES_PER_CALL, Knowledge

SYSTEM = (Path(__file__).parent / "system_prompt.md").read_text()
MAX_TURNS = 20

TOOLS = [
    {
        "name": "read",
        "description": (
            "Read Markdown files from the PDS folder. Paths are from the folder's root, "
            f"such as index.md or some-folder/file.md. Up to {MAX_FILES_PER_CALL} files per call."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "why": {"type": "string", "description": "One sentence: what you are looking for and why."},
                "paths": {"type": "array", "items": {"type": "string"}},
            },
            "required": ["why", "paths"],
        },
    },
    {
        "name": "answer",
        "description": "Give the final answer: the cover the loss falls under, with citations.",
        "input_schema": {
            "type": "object",
            "properties": {
                "clause": {"type": "string", "description": 'The cover\'s clause number, such as "4.3", or "none".'},
                "title": {"type": "string"},
                "reason": {"type": "string"},
                "citations": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "path": {"type": "string"},
                            "snippet": {"type": "string", "description": "Copied word for word from that file."},
                        },
                        "required": ["path", "snippet"],
                    },
                },
            },
            "required": ["clause", "title", "reason", "citations"],
        },
    },
]


class NoAnswer(Exception):
    """The agent stopped, ran out of turns, or its citations failed twice."""


@dataclass
class Step:
    turn: int
    reasoning: str
    tool: str
    detail: Any


@dataclass
class Result:
    answer: dict
    steps: list[Step] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)  # gaps that do not stop the answer


def build_message(facts: list[str], policy: dict) -> str:
    """The policy outside the wrapper, the claimant's facts inside it, numbered F1, F2, ..."""
    numbered = "\n".join(f"F{n}. {fact}" for n, fact in enumerate(facts, start=1))
    return f"<policy>\n{json.dumps(policy, indent=2)}\n</policy>\n<facts>\n{numbered}\n</facts>"


def find_cover(client: Any, model: str, knowledge: Knowledge, message: str) -> Result:
    messages = [{"role": "user", "content": message}]
    steps: list[Step] = []
    citation_retry_used = False

    for turn in range(1, MAX_TURNS + 1):
        response = client.messages.create(
            model=model,
            max_tokens=4000,
            system=SYSTEM,
            tools=TOOLS,
            messages=messages,
        )
        messages.append({"role": "assistant", "content": response.content})
        if response.stop_reason != "tool_use":
            raise NoAnswer(f"the agent stopped without answering (stop_reason {response.stop_reason})")

        reasoning = " ".join(b.text for b in response.content if b.type == "text").strip()
        results = []
        for call in (b for b in response.content if b.type == "tool_use"):
            if call.name == "read":
                paths = call.input.get("paths", [])
                steps.append(Step(turn, call.input.get("why") or reasoning, "read", paths))
                results.append(_result(call.id, knowledge.read(paths)))
            elif call.name == "answer":
                problems = check_citations(call.input, knowledge)
                steps.append(Step(turn, reasoning, "answer", problems or "citations hold"))
                if not problems:
                    return Result(answer=call.input, steps=steps, warnings=unread_terms(call.input, knowledge))
                if citation_retry_used:
                    raise NoAnswer("citations failed twice: " + "; ".join(problems))
                citation_retry_used = True
                fix = "Fix these and call answer again:\n" + "\n".join(problems)
                results.append(_result(call.id, fix, is_error=True))
            else:
                results.append(_result(call.id, f"ERROR: there is no tool called {call.name}", is_error=True))
        messages.append({"role": "user", "content": results})

    raise NoAnswer(f"no answer after {MAX_TURNS} turns")


def _result(tool_use_id: str, content: str, is_error: bool = False) -> dict:
    return {"type": "tool_result", "tool_use_id": tool_use_id, "content": content, "is_error": is_error}
