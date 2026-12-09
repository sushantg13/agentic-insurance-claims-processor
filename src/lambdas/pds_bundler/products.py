"""The products a PDS can be uploaded as, and what each needs: a layout template, a prompt for its
descriptions, and checks that the PDS is laid out the way the template expects.

The sensei picks the product by the folder they upload into: home/CLA-HOME-2027.md. Only home is
built so far; motor is known but refused until it has its own template and prompt.
"""

from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path

from pds_bundler.okf import GLOSSARY_TERM, H2_NUMBERED, H2_UNNUMBERED, H3_NUMBERED

HERE = Path(__file__).parent
SUPPORTED = {"home"}
KNOWN = {"home", "motor"}

TITLE = re.compile(r"^# (.+?) — Product Disclosure Statement$")
EFFECTIVE = re.compile(r"\bEffective(?: date)? (\d{1,2} [A-Z][a-z]+ \d{4})\b")


def template(product: str) -> dict:
    return json.loads((HERE / f"{product}.json").read_text(encoding="utf-8"))


def prompt(product: str) -> str:
    return (HERE / f"{product}_prompt.md").read_text(encoding="utf-8")


def layout_problems(lines: list[str], tmpl: dict) -> list[str]:
    """Every way this PDS differs from the layout the home template expects. None means it can be built."""
    problems = []
    if not lines or not TITLE.match(lines[0]):
        problems.append("line 1 is not '# <name> — Product Disclosure Statement'")
    first = next((n for n, line in enumerate(lines) if H2_NUMBERED.match(line)), len(lines))
    if not any(EFFECTIVE.search(line) for line in lines[:first]):
        problems.append("no 'Effective date <day month year>' before section 1")
    summary = tmpl.get("summary_heading", "Summary of cover")
    if not any((m := H2_UNNUMBERED.match(line)) and m.group(1) == summary for line in lines):
        problems.append(f"no '## {summary}' heading")

    numbers = [m.group(1) for m in map(H2_NUMBERED.match, lines) if m]
    expected = sorted(tmpl["sections"], key=int)
    if numbers != expected:
        problems.append(f"sections are {', '.join(numbers) or 'none'}; the {tmpl['product']} layout has "
                        f"{', '.join(expected)} in that order")

    seen, section = set(), None
    for n, line in enumerate(lines, start=1):
        if m := H2_NUMBERED.match(line):
            section = m.group(1)
        elif m := H3_NUMBERED.match(line):
            clause = m.group(1)
            if clause in seen:
                problems.append(f"line {n}: clause {clause} appears twice")
            seen.add(clause)
            if section is None or clause.split(".")[0] != section:
                problems.append(f"line {n}: clause {clause} is not under section {clause.split('.')[0]}")

    glossary = next((number for number, meta in tmpl["sections"].items() if meta["dir"] == "glossary"), None)
    if glossary and not any(GLOSSARY_TERM.match(line) for line in lines):
        problems.append(f"section {glossary}'s glossary has no '**Term** means' definitions")
    return problems


def settings(lines: list[str], pds_id: str) -> dict:
    """What the template leaves to each PDS, read from its front page. Call only after layout_problems is empty."""
    name = TITLE.match(lines[0]).group(1)
    effective = next(m.group(1) for line in lines if (m := EFFECTIVE.search(line)))
    return {
        "pds_id": pds_id,
        "title": f"{name} PDS",
        "effective_date": datetime.strptime(effective, "%d %B %Y").date().isoformat(),
        "source_title": f"{name} PDS ({pds_id}), effective {effective}",
    }
