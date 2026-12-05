"""The citation check: every snippet must come, word for word, from a file the agent read.

Defined terms linked inside a snippet but never read are only warned about: an answer still
stands without them, but the trace shows the gap.
"""

from __future__ import annotations

import posixpath
import re

from coverage.knowledge import Knowledge, OutsidePds, inside_pds

# Markdown the model sees in the file but would not repeat in a quote.
LINK = re.compile(r"\[([^\]]*)\]\([^)]*\)")  # [Theft](../glossary/theft.md) -> Theft
FOOTNOTE = re.compile(r"\[\^[^\]]*\]")  # [^pds]
BOLD = re.compile(r"\*\*")
LINK_TARGET = re.compile(r"\]\(([^)#\s]+)")  # [Home](home.md#anchor) -> home.md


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


def unread_terms(answer: dict, knowledge: Knowledge) -> list[str]:
    """A warning for each file a cited snippet links to that the agent never read."""
    warnings = []
    for n, citation in enumerate(answer.get("citations", []), start=1):
        path = inside_pds(citation["path"])  # already checked by check_citations
        for linked in unread_links(path, citation["snippet"], knowledge):
            warnings.append(f"citation {n} links to {linked}, which was not read")
    return warnings


def unread_links(path: str, snippet: str, knowledge: Knowledge) -> list[str]:
    """Files the snippet links to that the agent never read. Links are relative to the cited file."""
    unread = []
    for target in LINK_TARGET.findall(snippet):
        try:
            linked = inside_pds(posixpath.join(posixpath.dirname(path), target))
        except OutsidePds:
            continue  # not a file in this PDS, such as a web link
        if linked != path and linked not in knowledge.files and linked not in unread:
            unread.append(linked)
    return unread
