"""Build a PDS's exclusion catalogue: every exclusion and waiting period, copied from its bundle by code.

The exclusions stage screens a claim against this catalogue, so nothing is written by hand or by
a model for each PDS. It relies on the bundle's layout:

- an Insured Event file (frontmatter type "Insured Event", clause in x-claurich-clause) holds its
  exclusions under a #### heading containing "Exclusion", and its waiting period under one
  containing "Waiting Period";
- a General Exclusion file (type "General Exclusion") is one exclusion;
- a linked file of type "Defined Term" is a definition.

An exclusions section that is a list becomes one exclusion per bullet, id "4.6.2-b3" for the third,
with the sentence before the list kept as its `lead_in`. A paragraph after the list is "4.7.2-p1".
A section with no list is one exclusion under its own clause number. A cover with no exclusions
heading is listed under `covers_without_exclusions`, so a PDS laid out differently is noticed.
Line numbers count from the top of the file, front matter included, as the read tool numbers them.
"""

from __future__ import annotations

import re
from pathlib import Path

FRONTMATTER = re.compile(r"\A---\n(.*?)\n---\n", re.S)
FIELD = re.compile(r'^([\w-]+):\s*"?(.*?)"?\s*$', re.M)
LINK = re.compile(r"\[([^\]]+)\]\(([^)\s]+)\)")
FOOTNOTE = re.compile(r"\[\^\w+\]")
HOURS = re.compile(r"(\d+)\s*hours?", re.I)


def frontmatter(text: str) -> dict[str, str]:
    found = FRONTMATTER.match(text)
    return dict(FIELD.findall(found.group(1))) if found else {}


def plain(text: str) -> str:
    """Markdown to plain text: links become their words, footnote marks and bold go, spaces collapse."""
    text = FOOTNOTE.sub("", LINK.sub(r"\1", text)).replace("**", "")
    return re.sub(r"\s+", " ", text).strip()


def sections(lines: list[str]) -> dict[str, tuple[int, list[str]]]:
    """Each #### heading's text, with the index of its first line and its lines up to the next heading."""
    found: dict[str, tuple[int, list[str]]] = {}
    current = None
    for n, line in enumerate(lines):
        if line.startswith("#"):
            current = line.lstrip("#").strip() if line.startswith("#### ") else None
            if current:
                found[current] = (n + 1, [])
        elif current and not line.startswith("[^"):
            found[current][1].append(line)
    return found


def blocks(start: int, lines: list[str]) -> tuple[list[tuple[int, int, str]], list[tuple[int, int, str]], str]:
    """A section split into (bullets, paragraphs after them, lead-in). Bullets and paragraphs are
    (first line, last line, text), with line numbers counted from 1 at the top of the file."""
    lead, bullets, after = [], [], []
    for n, line in enumerate(lines, start=start + 1):
        if line.startswith("- "):
            bullets.append([n, n, line[2:]])
        elif bullets and not after and line.startswith("  ") and line.strip():
            bullets[-1][1] = n
            bullets[-1][2] += " " + line.strip()
        elif not line.strip():
            if after and after[-1][2]:
                after.append([n, n, ""])
        elif bullets:
            if not after or not after[-1][2]:
                after[-1:] = [[n, n, line]]
            else:
                after[-1][1] = n
                after[-1][2] += " " + line
        else:
            lead.append(line)
    return (
        [(a, b, t) for a, b, t in bullets],
        [(a, b, t) for a, b, t in after if t],
        " ".join(lead),
    )


def linked_terms(text: str, path: Path, terms: dict[str, Path]) -> list[str]:
    """The Defined Terms the text links to, by file name, such as "storm"."""
    found = set()
    for _, target in LINK.findall(text):
        linked = (path.parent / target.split("#", 1)[0]).resolve()
        if linked in terms:
            found.add(linked.stem)
    return sorted(found)


def build(folder: Path) -> dict:
    """The catalogue for one bundle: its exclusions, waiting periods and the definitions they use."""
    files = {path.resolve(): path.read_text(encoding="utf-8") for path in sorted(folder.rglob("*.md"))}
    meta = {path: frontmatter(text) for path, text in files.items()}
    terms = {path: path for path, fields in meta.items() if fields.get("type") == "Defined Term"}
    root = folder.resolve()

    exclusions: list[dict] = []
    waiting_periods: dict[str, dict] = {}
    without: list[str] = []

    def add(id_: str, cover: str, path: Path, first: int, last: int, raw: str, lead_in: str = "") -> None:
        entry = {"id": id_, "cover": cover, "text": plain(raw)}
        if lead_in:
            entry["lead_in"] = plain(lead_in)
        entry["terms"] = linked_terms(f"{lead_in} {raw}", path, terms)
        entry["path"] = path.relative_to(root).as_posix()
        entry["lines"] = f"{first}" if first == last else f"{first}-{last}"
        exclusions.append(entry)

    for path, text in files.items():
        fields, lines = meta[path], text.splitlines()
        clause = fields.get("x-claurich-clause", "")
        if fields.get("type") == "General Exclusion":
            skip = len(FRONTMATTER.match(text).group(0).splitlines())
            kept = [
                (n, line)
                for n, line in enumerate(lines[skip:], start=skip + 1)
                if line.strip() and not line.startswith(("#", "[^"))
            ]
            add(clause, "general", path, kept[0][0], kept[-1][0], "\n".join(line for _, line in kept))
        elif fields.get("type") == "Insured Event":
            found = sections(lines)
            heading = next((h for h in found if "exclusion" in h.lower()), None)
            if heading is None:
                without.append(clause)
            else:
                start, section = found[heading]
                subclause = heading.split()[0]
                bullets, paragraphs, lead_in = blocks(start, section)
                for n, (first, last, raw) in enumerate(bullets, start=1):
                    add(f"{subclause}-b{n}", clause, path, first, last, raw, lead_in)
                for n, (first, last, raw) in enumerate(paragraphs, start=1):
                    add(f"{subclause}-p{n}", clause, path, first, last, raw)
                if not bullets:
                    kept = [(n, line) for n, line in enumerate(section, start=start + 1) if line.strip()]
                    add(subclause, clause, path, kept[0][0], kept[-1][0], lead_in)
            waiting = next((h for h in found if "waiting period" in h.lower()), None)
            if waiting:
                wording = plain(" ".join(found[waiting][1]))
                hours = HOURS.search(wording)
                waiting_periods[clause] = {
                    "id": waiting.split()[0],
                    "text": wording,
                    "hours": int(hours.group(1)) if hours else None,
                    "path": path.relative_to(root).as_posix(),
                }

    used = {term for entry in exclusions for term in entry["terms"]}
    definitions = {}
    for path in terms:
        if path.stem in used:
            body = FRONTMATTER.sub("", files[path]).splitlines()
            definitions[path.stem] = plain(" ".join(line for line in body if not line.startswith(("#", "[^"))))
    return {
        "exclusions": sorted(exclusions, key=lambda e: _order(e["id"])),
        "waiting_periods": dict(sorted(waiting_periods.items(), key=lambda kv: _order(kv[0]))),
        "definitions": dict(sorted(definitions.items())),
        "covers_without_exclusions": sorted(without, key=_order),
    }


def _order(id_: str) -> list[int]:
    """Sort "4.10.2" after "4.9.2" by the clause number. The sort is stable, so a clause's bullets
    and paragraphs stay in the order they appear."""
    return [int(n) for n in id_.split("-")[0].split(".")]
