"""The coverage agent: Claude writes the cause chain, reads the claim's PDS, then answers.

The loop is written out by hand so every step is visible:

    send the facts, the policy and the PDS's index.md
    repeat, at most MAX_TURNS times:
        Claude replies
        if it called chain  -> check its fact ids; keep it, or send the problems back
        if it called read or answer before chain -> refuse, and ask for the chain first
        if it called read   -> fetch the files, send their numbered lines back
        if it called answer -> copy out the cited lines; if they all hold, stop
                               if not, send the problems back once

Each turn is recorded in `steps` with its reasoning: the `why` the read tool
asks for, or the text Claude wrote before calling chain or answer.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from coverage import chain as cause_chain
from coverage.citations import Cited, check_citations, unread_terms
from coverage.knowledge import MAX_FILES_PER_CALL, Knowledge

SYSTEM = (Path(__file__).parent / "system_prompt.md").read_text()
MAX_TURNS = 20
# Sonnet 5 thinks by default, and thinking counts towards max_tokens, so leave room for it.
EFFORT = "high"
MAX_TOKENS = 16000

CHAIN_FIRST = "ERROR: call chain first, to write the cause chain before reading or answering."

TOOLS = [
    cause_chain.TOOL,
    {
        "name": "read",
        "description": (
            "Read Markdown files from the PDS folder. Paths are from the folder's root, "
            f"such as index.md or some-folder/file.md. Up to {MAX_FILES_PER_CALL} files per call. "
            'Each line comes back numbered, like "12| text"; the number is not part of the text.'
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
        "description": "Give the final answer: the cover the loss falls under, citing lines of files you read.",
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
                            "lines": {
                                "type": "string",
                                "description": 'Line numbers from the read output: one line, such as "12", '
                                'or a range, such as "12-15".',
                            },
                        },
                        "required": ["path", "lines"],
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
    citations: list[Cited] = field(default_factory=list)  # the cited lines, copied by code
    warnings: list[str] = field(default_factory=list)  # gaps that do not stop the answer
    chain: dict | None = None  # the last cause chain recorded


def build_message(facts: list[str], policy: dict, index: str) -> str:
    """The policy and the PDS index outside the wrapper, the claimant's facts inside it, numbered F1, F2, ..."""
    numbered = "\n".join(f"F{n}. {fact}" for n, fact in enumerate(facts, start=1))
    return (
        f"<policy>\n{json.dumps(policy, indent=2)}\n</policy>\n<facts>\n{numbered}\n</facts>\n"
        f"<pds_index>\n{index}\n</pds_index>"
    )


def find_cover(client: Any, model: str, knowledge: Knowledge, facts: list[str], policy: dict) -> Result:
    # index.md is read here, not by the agent: every PDS starts there, so it saves a turn.
    # It is recorded like any other read, so its lines can be cited.
    messages = [{"role": "user", "content": build_message(facts, policy, knowledge.read(["index.md"]))}]
    steps: list[Step] = []
    chain: dict | None = None
    citation_retry_used = False

    for turn in range(1, MAX_TURNS + 1):
        response = client.messages.create(
            model=model,
            max_tokens=MAX_TOKENS,
            output_config={"effort": EFFORT},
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
            if call.name == "chain":
                problems = cause_chain.check_chain(call.input, len(facts))
                steps.append(Step(turn, reasoning, "chain", problems or call.input))
                if problems:
                    fix = "Fix these and call chain again:\n" + "\n".join(problems)
                    results.append(_result(call.id, fix, is_error=True))
                else:
                    chain = call.input
                    results.append(_result(call.id, "Chain recorded."))
            elif call.name in ("read", "answer") and chain is None:
                steps.append(Step(turn, reasoning, call.name, "refused: no chain yet"))
                results.append(_result(call.id, CHAIN_FIRST, is_error=True))
            elif call.name == "read":
                paths = call.input.get("paths", [])
                steps.append(Step(turn, call.input.get("why") or reasoning, "read", paths))
                results.append(_result(call.id, knowledge.read(paths)))
            elif call.name == "answer":
                cited, problems = check_citations(call.input, knowledge)
                steps.append(Step(turn, reasoning, "answer", problems or "citations hold"))
                if not problems:
                    warnings = cause_chain.self_links(chain) + unread_terms(call.input["clause"], cited, knowledge)
                    return Result(answer=call.input, steps=steps, citations=cited, warnings=warnings, chain=chain)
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
