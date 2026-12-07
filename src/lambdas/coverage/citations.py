"""Citations: the agent points at lines in a file it read, and code copies the text.

The agent never writes a quote itself, so a citation cannot misquote the PDS. The check
only makes sure each citation points at real PDS text: a file that was read, a range of
lines inside it, and not the front matter (a generated summary, not PDS wording).

Each damaged item in the chain gets its own entry: the lines that make it Insured Property
and the words in them that do, or insured false with a reason and nothing cited. Code checks
the words are in those lines, so a person can see at once which words were relied on for which
item, and that the lines are not under a heading about limits or exclusions. Nothing can
check a "not insured", so each one is warned about with its reason. Each item also says
whether it is claimed: an insured item the claimant did not claim for is warned about too.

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

HEADING = re.compile(r"^#+\s+(.*)$")
# A section about limits or exclusions says how much is paid, or what is left out: never that an item is insured.
NOT_INSURING = re.compile(r"limit|exclu", re.IGNORECASE)


class BadCitation(ValueError):
    """The citation does not point at PDS text the agent read."""


@dataclass
class Cited:
    path: str
    lines: str  # as the agent gave them, such as "12-15"
    text: str  # those lines, exactly as they are in the file


@dataclass
class CitedItem:
    item: int  # its number in the chain's items, from 1
    insured: bool
    claimed: bool  # whether the claimant is claiming for it; an insured item can be left unclaimed
    words: str = ""  # the words in the cited lines that cover it
    citation: Cited | None = None  # None when it is not insured
    why: str = ""  # why it is not insured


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


def check_items(answer: dict, chain_items: list[dict], knowledge: Knowledge) -> tuple[list[CitedItem], list[str]]:
    """Each damaged item's entry, and every problem. Not checked when the answer is "none"."""
    entries = answer.get("items", [])
    if not isinstance(entries, list):
        return [], ["items must be a list of objects, one for each damaged item in the chain"]
    if answer.get("clause", "none") == "none":
        return [], []

    cited, problems, seen = [], [], set()
    for n, entry in enumerate(entries, start=1):
        if not isinstance(entry, dict):
            problems.append(f"items {n} must be an object with item and insured")
            continue
        number = entry.get("item")
        if not (type(number) is int and 1 <= number <= len(chain_items)):
            problems.append(f"items {n}: item must be the number of a damaged item in the chain, 1-{len(chain_items)}")
            continue
        if number in seen:
            problems.append(f"items {n}: item {number} is given twice")
            continue
        seen.add(number)
        claimed = entry.get("claimed")
        if not isinstance(claimed, bool):
            problems.append(f"items {n}: claimed must be true or false")
            continue

        if entry.get("insured") is False:
            why = entry.get("why")
            if isinstance(why, str) and why.strip():
                cited.append(CitedItem(number, insured=False, claimed=claimed, why=why))
            else:
                problems.append(f"items {n}: give a why: one sentence on why it is not Insured Property")
            continue
        if entry.get("insured") is not True:
            problems.append(f"items {n}: insured must be true or false")
            continue
        try:
            citation = cite(entry, knowledge, too_long=NARROW)
        except BadCitation as err:
            problems.append(f"items {n}: {err}")
            continue
        words = entry.get("words")
        if not (isinstance(words, str) and words.strip()):
            problems.append(f"items {n}: give the words in the cited lines that cover the item")
        elif plain(words).lower() not in plain(citation.text).lower():
            problems.append(f'items {n}: "{words}" is not in {citation.path} lines {citation.lines}')
        elif wrong := [h for h in sections(citation, knowledge) if NOT_INSURING.search(h)]:
            problems.append(
                f"items {n}: {citation.path} lines {citation.lines} are under '{wrong[0]}': a limit or exclusion "
                "does not show an item is insured; cite the clause that lists what is insured"
            )
        else:
            cited.append(CitedItem(number, insured=True, claimed=claimed, words=words, citation=citation))

    for number, item in enumerate(chain_items, start=1):
        if number not in seen:
            problems.append(f"item {number} ({item.get('item')}) has no entry in items")
    if not problems and not any(c.insured for c in cited):
        problems.append('a cover was chosen but no damaged item is insured: answer "none", or show which item is')
    return cited, problems


def sections(citation: Cited, knowledge: Knowledge) -> list[str]:
    """The headings the cited lines sit under: the nearest one above them, and any inside them."""
    match = LINES.match(citation.lines)
    first, last = int(match[1]), int(match[2] or match[1])
    lines = knowledge.files[citation.path].splitlines()
    above = next((m[1] for line in reversed(lines[:first]) if (m := HEADING.match(line))), None)
    inside = [m[1] for line in lines[first:last] if (m := HEADING.match(line))]
    return ([above] if above else []) + inside


def item_warnings(items: list[CitedItem], chain_items: list[dict]) -> list[str]:
    """A warning for each item a person should look at.

    Not insured: no citation backs it. Insured but not claimed: the claimant may not know
    they could claim for it.
    """
    warnings = []
    for i in items:
        name = chain_items[i.item - 1].get("item")
        if not i.insured:
            warnings.append(f"item {i.item} ({name}) marked not insured: {i.why}")
        elif not i.claimed:
            warnings.append(f"item {i.item} ({name}) is insured but not claimed")
    return warnings


# What to do about too many lines. An item has one citation, so it cannot be split.
SPLIT = "only the lines with the words you rely on, or split it into two citations"
NARROW = "only the lines with the words that cover this item"


def cite(citation: dict, knowledge: Knowledge, too_long: str = SPLIT) -> Cited:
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
        raise BadCitation(
            f"{path} lines {first}-{last} is {last - first + 1} lines; cite at most {MAX_CITED_LINES}: {too_long}"
        )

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
