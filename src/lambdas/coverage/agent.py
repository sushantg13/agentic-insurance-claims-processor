"""The coverage agent: Claude writes the cause chain, reads the claim's PDS, then answers.

The loop is written out by hand so every step is visible:

    send the facts, the policy and the PDS's index.md
    repeat, at most MAX_TURNS times:
        Claude replies
        if it called chain  -> check its fact ids; keep it, or send the problems back
        if it called read or answer before chain -> refuse, and ask for the chain first
        if it called read   -> fetch the files, send their numbered lines back
        if it called answer -> copy out the cited lines, for the cover and for each item;
                               if they all hold, stop
                               if not, send the problems back, at most twice
        if it replied with text and no tool call -> remind it once to call answer

Each turn is recorded in `steps` with its reasoning: the `why` the read tool
asks for, or the text Claude wrote before calling chain or answer.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from coverage import chain as cause_chain
from coverage.citations import Cited, CitedItem, check_citations, check_items, item_warnings, unread_terms
from coverage.knowledge import MAX_FILES_PER_CALL, Knowledge

SYSTEM = (Path(__file__).parent / "system_prompt.md").read_text()
MAX_TURNS = 20
# Sonnet 5 thinks by default, and thinking counts towards max_tokens, so leave room for it.
EFFORT = "high"
MAX_TOKENS = 16000

LINES = {
    "type": "string",
    "description": 'Line numbers from the read output: one line, such as "12", or a range, such as "12-15".',
}

MAX_CITATION_RETRIES = 2

CALL_ANSWER = 'Call the answer tool to give your answer, with clause "none" if no cover fits.'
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
                            "lines": LINES,
                        },
                        "required": ["path", "lines"],
                    },
                },
                "items": {
                    "type": "array",
                    "description": "One entry for each damaged item in the chain, by its number there.",
                    "items": {
                        "type": "object",
                        "properties": {
                            "item": {"type": "integer", "description": "The item's number in the chain, from 1."},
                            "insured": {"type": "boolean", "description": "Whether it is Insured Property."},
                            "claimed": {"type": "boolean", "description": "Whether the claimant is claiming for it."},
                            "path": {"type": "string", "description": "Leave out when insured is false."},
                            "why": {
                                "type": "string",
                                "description": "Only when insured is false: one sentence on why it is not "
                                "Insured Property.",
                            },
                            "lines": LINES,
                            "words": {
                                "type": "string",
                                "description": "The words in those lines that cover this item, copied exactly.",
                            },
                        },
                        "required": ["item", "insured", "claimed"],
                    },
                },
            },
            "required": ["clause", "title", "reason", "citations", "items"],
        },
    },
]


class NoAnswer(Exception):
    """The agent stopped, ran out of turns, or its citations failed after every retry."""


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
    items: list[CitedItem] = field(default_factory=list)  # each damaged item and the lines that insure it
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
    citation_retries = 0
    reminded = False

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
        # A reply cut short (max_tokens) or refused cannot be trusted, even if it holds tool calls.
        if response.stop_reason not in ("tool_use", "end_turn"):
            raise NoAnswer(f"the agent stopped without answering (stop_reason {response.stop_reason})")
        # The gateway can mark a reply with tool calls as end_turn, so the calls decide, not stop_reason.
        calls = [b for b in response.content if b.type == "tool_use"]
        if not calls:
            if reminded:
                raise NoAnswer("the agent stopped without answering, twice")
            # Sometimes the model writes its answer as text instead of calling answer: remind it once.
            reminded = True
            steps.append(Step(turn, _text(response), "none", "reminded to call answer"))
            messages.append({"role": "user", "content": CALL_ANSWER})
            continue

        reasoning = _text(response)
        results = []
        for call in calls:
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
                items, item_problems = check_items(call.input, chain["items"], knowledge)
                problems += item_problems
                steps.append(Step(turn, reasoning, "answer", problems or "citations hold"))
                if not problems:
                    warnings = cause_chain.self_links(chain) + unread_terms(call.input["clause"], cited, knowledge)
                    warnings += item_warnings(items, chain["items"])
                    return Result(
                        answer=call.input, steps=steps, citations=cited, items=items, warnings=warnings, chain=chain
                    )
                if citation_retries == MAX_CITATION_RETRIES:
                    raise NoAnswer(f"citations failed {citation_retries + 1} times: " + "; ".join(problems))
                citation_retries += 1
                fix = "Fix these and call answer again:\n" + "\n".join(problems)
                results.append(_result(call.id, fix, is_error=True))
            else:
                results.append(_result(call.id, f"ERROR: there is no tool called {call.name}", is_error=True))
        messages.append({"role": "user", "content": results})

    raise NoAnswer(f"no answer after {MAX_TURNS} turns")


def _text(response: Any) -> str:
    return " ".join(b.text for b in response.content if b.type == "text").strip()


def _result(tool_use_id: str, content: str, is_error: bool = False) -> dict:
    return {"type": "tool_result", "tool_use_id": tool_use_id, "content": content, "is_error": is_error}
