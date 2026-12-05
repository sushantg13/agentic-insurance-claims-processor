"""Citations: the agent points at lines in a file it read, and code copies the text.

The agent never writes a quote itself, so a citation cannot misquote the PDS. The check
only makes sure each citation points at real PDS text: a file that was read, a range of
lines inside it, and not the front matter (a generated summary, not PDS wording).

Defined terms linked from the cover's own cited lines but never read are only warned about:
an answer still stands without them, but the trace shows the gap. Terms linked from other
lines, such as the certificate or the policy, are left out: they rarely change the answer.
"""

from __future__ import annotations

import posixpath
import re
from dataclasses import dataclass

from coverage.knowledge import Knowledge, OutsidePds, front_matter_lines, inside_pds

MAX_CITED_LINES = 4
LINES = re.compile(r"^\s*(\d+)\s*(?:-\s*(\d+))?\s*$")  # "12" or "12-15"

# Markdown a reader does not see, removed when the cited text is shown.
LINK = re.compile(r"\[([^\]]*)\]\([^)]*\)")  # [Theft](../glossary/theft.md) -> Theft
FOOTNOTE = re.compile(r"\[\^[^\]]*\]")  # [^pds]
BOLD = re.compile(r"\*\*")
LINK_TARGET = re.compile(r"\]\(([^)#\s]+)")  # [Home](home.md#anchor) -> home.md


class BadCitation(ValueError):
    """The citation does not point at PDS text the agent read."""


@dataclass
class Cited:
    path: str
    lines: str  # as the agent gave them, such as "12-15"
    text: str  # those lines, exactly as they are in the file


def plain(text: str) -> str:
    """The text as a reader sees it: no link targets, footnote marks or bold, single spaces."""
    text = FOOTNOTE.sub("", LINK.sub(r"\1", text))
    return re.sub(r"\s+", " ", BOLD.sub("", text)).strip()


def check_citations(answer: dict, knowledge: Knowledge) -> tuple[list[Cited], list[str]]:
    """The cited text for each citation, and every problem. No problems means they all hold."""
    citations = answer.get("citations", [])
    if not isinstance(citations, list):
        return [], ["citations must be a list of objects, each with a path and lines"]
    if answer.get("clause", "none") != "none" and not citations:
        return [], ["a cover was chosen but nothing was cited"]

    cited, problems = [], []
    for n, citation in enumerate(citations, start=1):
        if not isinstance(citation, dict):
            problems.append(f"citation {n} must be an object with a path and lines")
            continue
        try:
            cited.append(cite(citation, knowledge))
        except BadCitation as err:
            problems.append(f"citation {n}: {err}")
    return cited, problems


def cite(citation: dict, knowledge: Knowledge) -> Cited:
    """Copy the cited lines out of the file, or say why they cannot be cited."""
    try:
        path = inside_pds(citation.get("path", ""))
    except OutsidePds:
        raise BadCitation(f"{citation.get('path')!r} is not a path in this PDS") from None
    if path not in knowledge.files:
        raise BadCitation(f"{path} was never read")

    match = LINES.match(str(citation.get("lines", "")))
    if not match:
        raise BadCitation('give lines as one number, such as "12", or a range, such as "12-15"')
    first, last = int(match[1]), int(match[2] or match[1])

    lines = knowledge.files[path].splitlines()
    header = front_matter_lines(knowledge.files[path])
    if not 1 <= first <= last <= len(lines):
        raise BadCitation(f"{path} has lines 1-{len(lines)}, so {first}-{last} is not a range in it")
    if first <= header:
        raise BadCitation(f"lines 1-{header} of {path} are its front matter, a summary rather than PDS text")
    if last - first + 1 > MAX_CITED_LINES:
        raise BadCitation(f"cite at most {MAX_CITED_LINES} lines at a time")

    text = "\n".join(lines[first - 1 : last])
    if not text.strip():
        raise BadCitation(f"lines {first}-{last} of {path} are blank")
    return Cited(path=path, lines=citation["lines"], text=text)


def unread_terms(clause: str, cited: list[Cited], knowledge: Knowledge) -> list[str]:
    """A warning for each file the cover's own cited lines link to that the agent never read."""
    cover = cover_file(clause, knowledge)
    warnings = []
    for n, citation in enumerate(cited, start=1):
        if citation.path != cover:
            continue
        for linked in unread_links(citation.path, citation.text, knowledge):
            warnings.append(f"citation {n} links to {linked}, which was not read")
    return warnings


def cover_file(clause: str, knowledge: Knowledge) -> str | None:
    """The file read whose heading is the clause, such as "### 4.6 Storm and Rainwater Runoff"."""
    heading = re.compile(rf"^#+\s+{re.escape(clause)}\s", re.MULTILINE)
    return next((path for path, text in knowledge.files.items() if heading.search(text)), None)


def unread_links(path: str, text: str, knowledge: Knowledge) -> list[str]:
    """Files the text links to that the agent never read. Links are relative to the cited file."""
    unread = []
    for target in LINK_TARGET.findall(text):
        try:
            linked = inside_pds(posixpath.join(posixpath.dirname(path), target))
        except OutsidePds:
            continue  # not a file in this PDS, such as a web link
        if linked != path and linked not in knowledge.files and linked not in unread:
            unread.append(linked)
    return unread
