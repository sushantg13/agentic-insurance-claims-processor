"""The citation check: every snippet must come, word for word, from a file the agent read."""

from __future__ import annotations

import re

from coverage.knowledge import Knowledge, OutsidePds, inside_pds

# Markdown the model sees in the file but would not repeat in a quote.
LINK = re.compile(r"\[([^\]]*)\]\([^)]*\)")  # [Theft](../glossary/theft.md) -> Theft
FOOTNOTE = re.compile(r"\[\^[^\]]*\]")  # [^pds]
BOLD = re.compile(r"\*\*")


def plain(text: str) -> str:
    """The text as a reader sees it: no link targets, footnote marks or bold, single spaces."""
    text = FOOTNOTE.sub("", LINK.sub(r"\1", text))
    return re.sub(r"\s+", " ", BOLD.sub("", text)).strip()


def check_citations(answer: dict, knowledge: Knowledge) -> list[str]:
    """Return every problem with the answer's citations. An empty list means they all hold."""
    citations = answer.get("citations", [])
    if answer.get("clause", "none") != "none" and not citations:
        return ["a cover was chosen but nothing was cited"]

    problems = []
    for n, citation in enumerate(citations, start=1):
        try:
            path = inside_pds(citation.get("path", ""))
        except OutsidePds:
            problems.append(f"citation {n}: {citation.get('path')!r} is not a path in this PDS")
            continue
        snippet = plain(citation.get("snippet", ""))
        if path not in knowledge.files:
            problems.append(f"citation {n}: {path} was never read")
        elif not snippet:
            problems.append(f"citation {n}: the snippet is empty")
        elif snippet not in plain(knowledge.files[path]):
            problems.append(f"citation {n}: the snippet is not word for word in {path}")
    return problems
