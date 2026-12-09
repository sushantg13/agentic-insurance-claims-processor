"""Turn a PDS's Markdown into the verbatim layer of an OKF v0.3 bundle.

The PDS text is copied line for line. The only changes to the text are Markdown links (defined
terms and clause references) and one source footnote per concept, and `check` proves that by
stripping them again and comparing each concept with its source line range.

`cfg` says how a PDS is laid out and what each concept is called. Home and motor PDSs share a
house style but differ in places:
- `summary_heading`: the unnumbered ## heading of the summary table ("Summary of cover" by default);
- `front_split`: each unnumbered ## heading before section 1 is its own concept, not part of the front page;
- `split`: clauses whose #### children are each their own concept, such as motor's general
  exclusions under 3.2;
- `glossary`: a clause whose #### children are defined terms (motor's 11.2); home's glossary is
  `**Term** means` paragraphs instead;
- `term_ignore_case`: link defined terms whatever their case, for a PDS that writes them in lower case;
- `descriptions`: one sentence per concept, keyed as `description_keys` lists them. A concept with
  none gets the first sentence of its text;
- `generated_by`: who made the bundle, written into every concept's frontmatter.

Used by the pds_bundler Lambda, and from the command line by scripts/pds_to_okf.py.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

ACTOR = "claude-code/claude-opus-5-5"
SOURCE_ID = "pds"

H2_NUMBERED = re.compile(r"^## (\d+)\. (.+)$")
H2_UNNUMBERED = re.compile(r"^## (\D.*)$")
H3_NUMBERED = re.compile(r"^### (\d+(?:\.\d+)+) (.+)$")
H4_NUMBERED = re.compile(r"^#### (\d+(?:\.\d+)+) (.+)$")
HEADING = re.compile(r"^(#{1,6}) (.+)$")
NUMBERED_HEADING = re.compile(r"^(#{2,6}) (\d+(?:\.\d+)*)\.? (.+)$")
GLOSSARY_TERM = re.compile(r"^\*\*(.+?)\*\* (?:means|has the definition)")
CLAUSE_REF = re.compile(r"\b(clauses?) (\d+(?:\.\d+)*)((?:(?:, | and | to | or )\d+(?:\.\d+)*)*)")
TABLE_CLAUSE_CELL = re.compile(r"\| (\d+(?:\.\d+)*) \|\s*$")
LINK = re.compile(r"\[([^\]]*)\]\(([^)]*)\)")
FOOTNOTE_MARK = f"[^{SOURCE_ID}]"
# The two frontmatter fields check reads; both are written as `name: "value"`.
FRONTMATTER_FIELD = re.compile(r'^(x-claurich-source-(?:lines|sha256)): "([^"]*)"$', re.M)


@dataclass
class Concept:
    path: Path                      # relative to the PDS root directory
    kind: str                       # front | intro | summary | overview | clause | term
    title: str
    type: str
    description: str
    start: int                      # 1-based, inclusive
    end: int                        # 1-based, inclusive
    clause: str | None = None
    subclauses: list[str] = field(default_factory=list)
    term: str | None = None
    section: str | None = None
    tags: list[str] = field(default_factory=list)
    key: str | None = None          # its entry in cfg["descriptions"]; None when code writes it


# ---------------------------------------------------------------- helpers

def slugify(text: str, limit: int = 80) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    if len(slug) <= limit:
        return slug
    cut = slug[:limit]
    return cut[: cut.rfind("-")] if "-" in cut else cut


def github_anchor(heading_text: str) -> str:
    """The fragment GitHub generates for a heading."""
    text = heading_text.strip().lower()
    text = re.sub(r"[^\w\- ]", "", text)
    return text.replace(" ", "-")


def trim(lines: list[str], start: int, end: int) -> int:
    """Move `end` back past trailing blank lines and horizontal rules."""
    while end >= start and lines[end - 1].strip() in ("", "---"):
        end -= 1
    return end


def yaml_str(value: str) -> str:
    return json.dumps(value, ensure_ascii=False)


def rel(from_file: Path, to_file: Path) -> str:
    return os.path.relpath(to_file, from_file.parent).replace(os.sep, "/").replace(" ", "%20")


# ---------------------------------------------------------------- parsing

def parse(lines: list[str], cfg: dict) -> list[Concept]:
    sections = cfg["sections"]
    descriptions = cfg.get("descriptions", {})
    pds_tag = cfg["pds_id"].lower()
    base_tags = [pds_tag, cfg["product"]]
    summary_heading = cfg.get("summary_heading", "Summary of cover")
    concepts: list[Concept] = []

    def describe(key: str, start: int, end: int) -> str:
        return descriptions.get(key) or first_sentence(lines[start:end])

    def keyed(concept: Concept, key: str) -> Concept:
        concept.key = key
        return concept

    first_numbered = next(i + 1 for i, line in enumerate(lines) if H2_NUMBERED.match(line))
    h2 = []
    for i, line in enumerate(lines):
        unnumbered = H2_UNNUMBERED.match(line)
        if H2_NUMBERED.match(line) or (unnumbered and unnumbered.group(1) == summary_heading) \
                or (unnumbered and cfg.get("front_split") and i + 1 < first_numbered):
            h2.append((i + 1, line))
    first_h2 = h2[0][0]
    concepts.append(keyed(Concept(Path("overview.md"), "front", cfg["title"], "Product Disclosure Statement",
                                  describe("front", 1, first_h2 - 1), 1, trim(lines, 1, first_h2 - 1),
                                  tags=base_tags), "front"))

    for index, (line_no, heading) in enumerate(h2):
        section_end = (h2[index + 1][0] - 1) if index + 1 < len(h2) else len(lines)
        unnumbered = H2_UNNUMBERED.match(heading)
        if unnumbered:
            title = unnumbered.group(1)
            end = trim(lines, line_no, section_end)
            if title == summary_heading:
                concepts.append(keyed(Concept(Path("summary-of-cover.md"), "summary", title, "Summary of Cover",
                                              describe("summary", line_no, end), line_no, end, tags=base_tags),
                                      "summary"))
            else:
                slug = slugify(title)
                concepts.append(keyed(Concept(Path(f"{slug}.md"), "intro", title, "PDS Information",
                                              describe(slug, line_no, end), line_no, end, tags=base_tags), slug))
            continue

        number, title = H2_NUMBERED.match(heading).groups()
        meta = sections[number]
        folder = Path(meta["dir"])
        tags = [*base_tags, meta["dir"]]

        h3 = [i + 1 for i in range(line_no, section_end) if H3_NUMBERED.match(lines[i])]
        intro_end = (h3[0] - 1) if h3 else section_end
        body_terms = [i + 1 for i in range(line_no, section_end) if GLOSSARY_TERM.match(lines[i])]
        if body_terms:
            intro_end = body_terms[0] - 1
        if any(lines[i].strip() not in ("", "---") for i in range(line_no, intro_end)):
            concepts.append(keyed(Concept(folder / "overview.md", "overview", f"{number}. {title}", "PDS Section",
                                          describe(number, line_no, intro_end), line_no,
                                          trim(lines, line_no, intro_end), clause=number, section=number,
                                          tags=tags), number))

        for k, start in enumerate(h3):
            end = (h3[k + 1] - 1) if k + 1 < len(h3) else section_end
            clause, clause_title = H3_NUMBERED.match(lines[start - 1]).groups()
            children = []
            if clause in cfg.get("split", []) or clause == cfg.get("glossary"):
                children = [i + 1 for i in range(start, end) if (m := H4_NUMBERED.match(lines[i]))
                            and m.group(1).rpartition(".")[0] == clause]
            own_end = trim(lines, start, (children[0] - 1) if children else end)
            subs = [NUMBERED_HEADING.match(lines[i]).group(2) for i in range(start, own_end)
                    if NUMBERED_HEADING.match(lines[i])]
            name = f"{clause.replace('.', '-')}-{slugify(clause_title)}.md"
            concepts.append(keyed(Concept(folder / name, "clause", f"{clause} {clause_title}", meta["type"],
                                          describe(clause, start, own_end), start, own_end, clause=clause,
                                          subclauses=subs, section=number, tags=tags), clause))

            for j, child_start in enumerate(children):
                child_end = trim(lines, child_start, (children[j + 1] - 1) if j + 1 < len(children) else end)
                child, child_title = H4_NUMBERED.match(lines[child_start - 1]).groups()
                if clause == cfg.get("glossary"):
                    concepts.append(Concept(folder / f"{slugify(child_title)}.md", "term", child_title, "Defined Term",
                                            term_description(lines[child_start:child_end]), child_start, child_end,
                                            clause=child, term=child_title, section=number, tags=tags))
                    continue
                subs = [NUMBERED_HEADING.match(lines[i]).group(2) for i in range(child_start, child_end)
                        if NUMBERED_HEADING.match(lines[i])]
                name = f"{child.replace('.', '-')}-{slugify(child_title)}.md"
                concepts.append(keyed(Concept(folder / name, "clause", f"{child} {child_title}", meta["type"],
                                              describe(child, child_start, child_end), child_start, child_end,
                                              clause=child, subclauses=subs, section=number, tags=tags), child))

        for k, start in enumerate(body_terms):
            end = (body_terms[k + 1] - 1) if k + 1 < len(body_terms) else section_end
            end = trim(lines, start, end)
            term = GLOSSARY_TERM.match(lines[start - 1]).group(1)
            concepts.append(Concept(folder / f"{slugify(term)}.md", "term", term, meta["type"],
                                    term_description(lines[start - 1:end]), start, end,
                                    clause=number, term=term, section=number, tags=tags))
    return concepts


def first_sentence(block: list[str], limit: int = 240) -> str:
    """The first sentence of a concept's prose, for a concept the config gives no description."""
    prose = " ".join(line.strip() for line in block
                     if line.strip() and not HEADING.match(line) and not line.lstrip().startswith(("|", "---")))
    prose = re.sub(r"\s+", " ", re.sub(r"^[-*] ", "", prose)).replace("**", "").strip()
    found = re.search(r"[.;:](\s|$)", prose)
    if found and found.end() <= limit:
        return prose[:found.end()].strip()
    return prose if len(prose) <= limit else prose[:limit].rsplit(" ", 1)[0] + "…"


def term_description(block: list[str]) -> str:
    """The definition itself, flattened to one line (not truncated)."""
    parts = []
    for line in block:
        text = line.strip()
        if not text:
            continue
        text = re.sub(r"^[-*] ", "", text)
        parts.append(text)
    return re.sub(r"\s+", " ", " ".join(parts)).replace("**", "")


# ---------------------------------------------------------------- targets

def clause_targets(lines: list[str], concepts: list[Concept]) -> dict[str, tuple[Path, str]]:
    """Map every clause number to (concept path, fragment)."""
    targets: dict[str, tuple[Path, str]] = {}
    for c in concepts:
        if c.kind == "overview":
            targets[c.clause] = (c.path, "")
        if c.kind == "clause" or (c.kind == "term" and "." in c.clause):
            targets[c.clause] = (c.path, "")
            for i in range(c.start, c.end):
                m = NUMBERED_HEADING.match(lines[i])
                if m:
                    targets[m.group(2)] = (c.path, github_anchor(f"{m.group(2)} {m.group(3)}"))
    # Section numbers without an overview concept point at the section's index.md.
    for c in concepts:
        if c.section and c.section not in targets:
            targets[c.section] = (c.path.parent / "index.md", "")
    return targets


def term_targets(concepts: list[Concept], cfg: dict) -> list[tuple[str, Path]]:
    by_term = {c.term: c.path for c in concepts if c.kind == "term"}
    surfaces: dict[str, Path] = {}
    for term, path in by_term.items():
        if term in cfg.get("skip_terms", []):
            continue
        surfaces[term] = path
    for alias, term in cfg.get("term_aliases", {}).items():
        if term in by_term:  # a product's alias for a term this PDS does not define links nowhere
            surfaces[alias] = by_term[term]
    return sorted(surfaces.items(), key=lambda kv: -len(kv[0]))


# ---------------------------------------------------------------- linking

def split_protected(line: str, protect: list[str]) -> list[tuple[bool, str]]:
    """Split a line into (protected, text) pieces. Links and names are protected."""
    patterns = [LINK.pattern] + [re.escape(p) for p in protect]
    combined = re.compile("|".join(f"(?:{p})" for p in patterns))
    pieces, pos = [], 0
    for m in combined.finditer(line):
        if m.start() > pos:
            pieces.append((False, line[pos:m.start()]))
        pieces.append((True, m.group(0)))
        pos = m.end()
    if pos < len(line):
        pieces.append((False, line[pos:]))
    return pieces


def link_clauses(line: str, here: Path, targets: dict, unresolved: set, is_summary: bool) -> str:
    def target_for(number: str) -> str | None:
        if number not in targets:
            unresolved.add(number)
            return None
        path, frag = targets[number]
        href = rel(here, path) if path != here else ""
        return href + (f"#{frag}" if frag else "") or "#"

    def replace_ref(m: re.Match) -> str:
        word, first, rest = m.group(1), m.group(2), m.group(3)
        out = f"{word} " + linked(first)
        for sep, num in re.findall(r"(, | and | to | or )(\d+(?:\.\d+)*)", rest):
            out += sep + linked(num)
        return out

    def linked(number: str) -> str:
        href = target_for(number)
        return f"[{number}]({href})" if href else number

    pieces = split_protected(line, [])
    out = "".join(text if prot else CLAUSE_REF.sub(replace_ref, text) for prot, text in pieces)
    if is_summary:
        out = TABLE_CLAUSE_CELL.sub(lambda m: f"| {linked(m.group(1))} |", out)
    return out


def link_terms(line: str, here: Path, surfaces: list[tuple[str, Path]], seen: set,
               own: Path, protect: list[str], ignore_case: bool = False) -> str:
    alternation = "|".join(re.escape(s) for s, _ in surfaces)
    pattern = re.compile(rf"(?<![\w-])({alternation})(s|es)?(?![\w-])", re.I if ignore_case else 0)
    lookup = {s.lower() if ignore_case else s: path for s, path in surfaces}

    def replace(m: re.Match) -> str:
        surface, suffix = m.group(1), m.group(2) or ""
        target = lookup[surface.lower() if ignore_case else surface]
        if target == own or target in seen:
            return m.group(0)
        seen.add(target)
        return f"[{surface}{suffix}]({rel(here, target)})"

    return "".join(text if prot else pattern.sub(replace, text)
                   for prot, text in split_protected(line, protect))


def render_body(c: Concept, lines: list[str], targets: dict, surfaces: list, cfg: dict,
                unresolved: set) -> str:
    protect = cfg.get("protect_phrases", [])
    seen: set = set()
    out: list[str] = []
    marked = False
    block = lines[c.start - 1:c.end]
    for i, line in enumerate(block):
        if HEADING.match(line):
            seen = set()            # link each term once per (sub)section
            out.append(line)
            continue
        text = link_clauses(line, c.path, targets, unresolved, c.kind == "summary")
        text = link_terms(text, c.path, surfaces, seen, c.path, protect, cfg.get("term_ignore_case", False))
        # Footnote on the last line of the first prose paragraph.
        nxt = block[i + 1] if i + 1 < len(block) else ""
        if not marked and text.strip() and not text.lstrip().startswith(("|", "-", "*", ">")) \
                and (not nxt.strip() or HEADING.match(nxt)):
            text += FOOTNOTE_MARK
            marked = True
        out.append(text)
    if not marked:
        for i, text in enumerate(out):
            if text.strip() and not HEADING.match(text):
                out[i] = text + FOOTNOTE_MARK
                break
    out += ["", f"{FOOTNOTE_MARK}: {cfg['source_title']}, lines {c.start}–{c.end}."]
    return "\n".join(out) + "\n"


def frontmatter(c: Concept, cfg: dict, generated_at: str, sha256: str) -> str:
    fm = [
        "---",
        f"type: {yaml_str(c.type)}",
        f"title: {yaml_str(c.title)}",
        f"description: {yaml_str(c.description)}",
        f"tags: [{', '.join(c.tags)}]",
        f'generated: {{ by: "{cfg.get('generated_by', ACTOR)}", at: "{generated_at}" }}',
        "sources:",
        f"  - id: {SOURCE_ID}",
        f"    resource: {yaml_str('urn:claurich:pds:' + cfg['pds_id'])}",
        f"    title: {yaml_str(cfg['source_title'])}",
        f"x-claurich-pds-id: {yaml_str(cfg['pds_id'])}",
        f"x-claurich-effective-date: {yaml_str(cfg['effective_date'])}",
    ]
    if c.clause:
        fm.append(f"x-claurich-clause: {yaml_str(c.clause)}")
    if c.subclauses:
        fm.append(f"x-claurich-subclauses: [{', '.join(yaml_str(s) for s in c.subclauses)}]")
    if c.term:
        fm.append(f"x-claurich-defined-term: {yaml_str(c.term)}")
    fm.append(f"x-claurich-source-lines: {yaml_str(f'{c.start}-{c.end}')}")
    fm.append(f"x-claurich-source-sha256: {yaml_str(sha256)}")
    if c.kind == "front":
        fm.append(f"x-claurich-source-path: {yaml_str(cfg['source_path'])}")
    fm.append("---")
    return "\n".join(fm) + "\n\n"


# ---------------------------------------------------------------- indexes

def entry(here: Path, c: Concept) -> str:
    return f"* [{c.title}]({rel(here, c.path)}) - {c.description}"


def write_indexes(root: Path, concepts: list[Concept], cfg: dict, titles: dict[str, str]) -> None:
    sections = cfg["sections"]
    top = Path("index.md")
    front = next(c for c in concepts if c.kind == "front")
    summary = next(c for c in concepts if c.kind == "summary")
    index_concept = Concept(Path("clause-index.md"), "index", "Clause index", "Clause Index", "", 0, 0)

    lines = [f"# {cfg['title']} ({cfg['pds_id']})", "",
             f"Verbatim text of {cfg['pds_id']}, effective {cfg['effective_date']}, one concept per numbered "
             "section and one per defined term. Capitalised defined terms link to the glossary, and clause "
             "references link to the clause.", "",
             "## Start here", "",
             entry(top, front), *[entry(top, c) for c in concepts if c.kind == "intro"], entry(top, summary),
             f"* [Clause index](clause-index.md) - Every clause number in {cfg['pds_id']} with a link to the "
             "concept and heading that holds it, plus the numbering gaps.", "",
             "## Sections", ""]
    for number, meta in sorted(sections.items(), key=lambda kv: int(kv[0])):
        lines.append(f"* [{number}. {titles[number]}]({meta['dir']}/index.md) - {meta['description']}")
    (root / "index.md").write_text("\n".join(lines) + "\n", encoding="utf-8")

    for number, meta in sections.items():
        folder = Path(meta["dir"])
        members = [c for c in concepts if c.section == number]
        out = [f"# {number}. {titles[number]}", "", meta["description"], ""]
        for c in members:
            out.append(entry(folder / "index.md", c))
        (root / folder / "index.md").write_text("\n".join(out) + "\n", encoding="utf-8")


def clause_index(lines: list[str], concepts: list[Concept], cfg: dict, generated_at: str, sha256: str):
    rows, numbers = [], []
    for c in concepts:
        if c.kind not in ("clause", "overview", "term"):
            continue
        for i in range(c.start - 1, c.end):
            m = NUMBERED_HEADING.match(lines[i])
            if m:
                number, title = m.group(2), m.group(3)
                frag = "" if i == c.start - 1 else "#" + github_anchor(f"{number} {title}")
                rows.append(f"| {number} | {title} | [{c.path}]({c.path.as_posix()}{frag}) |")
                numbers.append(number)
    gaps = numbering_gaps(numbers)
    description = (f"Every clause number in {cfg['pds_id']} with a link to the concept and heading "
                   "that holds it, plus the numbering gaps.")
    body = [
        "---",
        f"type: {yaml_str('Clause Index')}",
        f"title: {yaml_str('Clause index')}",
        f"description: {yaml_str(description)}",
        f"tags: [{cfg['pds_id'].lower()}, {cfg['product']}]",
        f'generated: {{ by: "{cfg.get('generated_by', ACTOR)}", at: "{generated_at}" }}',
        "sources:",
        f"  - id: {SOURCE_ID}",
        f"    resource: {yaml_str('urn:claurich:pds:' + cfg['pds_id'])}",
        f"    title: {yaml_str(cfg['source_title'])}",
        f"x-claurich-pds-id: {yaml_str(cfg['pds_id'])}",
        f"x-claurich-source-sha256: {yaml_str(sha256)}",
        "---", "",
        f"This index is generated from the numbered headings of {cfg['pds_id']}.{FOOTNOTE_MARK} Use it to resolve "
        "a citation such as `4.6.2` to the concept and heading that holds it. A citation to a number that is "
        "not in this table does not exist in this PDS.", "",
        "# Clauses", "",
        "| Clause | Heading | Concept |", "|---|---|---|", *rows, "",
        "# Numbering gaps", "",
        "These clause numbers are skipped in the PDS itself. They are not missing from this bundle.", "",
        *[f"* {g}" for g in gaps], "",
        f"{FOOTNOTE_MARK}: {cfg['source_title']}.",
    ]
    return "\n".join(body) + "\n", gaps


def numbering_gaps(numbers: list[str]) -> list[str]:
    present = set(numbers)
    children: dict[str, list[int]] = {}
    for n in numbers:
        parent, _, last = n.rpartition(".")
        children.setdefault(parent, []).append(int(last))
    gaps = []
    for parent, kids in children.items():
        if not parent:
            continue
        for k in range(1, max(kids) + 1):
            candidate = f"{parent}.{k}"
            if candidate not in present:
                gaps.append(candidate)
    return sorted(gaps, key=lambda s: [int(x) for x in s.split(".")])




# ---------------------------------------------------------------- build and check

def source_lines(raw: bytes) -> list[str]:
    lines = raw.decode("utf-8").split("\n")
    return lines[:-1] if lines and lines[-1] == "" else lines


def description_keys(lines: list[str], cfg: dict) -> list[tuple[str, str, int, int]]:
    """Every concept whose description is written for it, not by code: (key, title, first line, last line)."""
    return [(c.key, c.title, c.start, c.end) for c in parse(lines, {**cfg, "descriptions": {}}) if c.key]


def build(raw: bytes, cfg: dict, root: Path, generated_at: str) -> list[str]:
    """Write the bundle under root, which must not exist yet. Returns the clause numbers that a
    reference names but no concept holds; a bundle with any is not fit to publish."""
    lines, sha256 = source_lines(raw), hashlib.sha256(raw).hexdigest()
    titles = {m.group(1): m.group(2) for m in map(H2_NUMBERED.match, lines) if m}
    concepts = parse(lines, cfg)
    targets = clause_targets(lines, concepts)
    surfaces = term_targets(concepts, cfg)
    unresolved: set = set()
    for c in concepts:
        dest = root / c.path
        dest.parent.mkdir(parents=True, exist_ok=True)
        body = render_body(c, lines, targets, surfaces, cfg, unresolved)
        dest.write_text(frontmatter(c, cfg, generated_at, sha256) + body, encoding="utf-8")
    text, _ = clause_index(lines, concepts, cfg, generated_at, sha256)
    (root / "clause-index.md").write_text(text, encoding="utf-8")
    write_indexes(root, concepts, cfg, titles)
    return sorted(unresolved)


def numbering_gaps_of(raw: bytes, cfg: dict) -> list[str]:
    lines = source_lines(raw)
    return clause_index(lines, parse(lines, cfg), cfg, "", "")[1]


def check(raw: bytes, root: Path) -> list[str]:
    """Every problem with the bundle under root: text that is not the PDS's, a source hash that is not
    this PDS's, a link or anchor that leads nowhere, or a PDS line no concept holds."""
    lines, sha256 = source_lines(raw), hashlib.sha256(raw).hexdigest()
    problems: list[str] = []
    covered: set[int] = set()
    anchors: dict[Path, set[str]] = {}

    def headings_of(path: Path) -> set[str]:
        if path not in anchors:
            text = path.read_text(encoding="utf-8")
            anchors[path] = {github_anchor(m.group(2)) for m in
                             (HEADING.match(l) for l in text.split("\n")) if m}
        return anchors[path]

    for f in sorted(root.rglob("*.md")):
        name = f.relative_to(root).as_posix()
        text = f.read_text(encoding="utf-8")
        if text.startswith("---\n"):
            _, fm, body = text.split("---\n", 2)
            meta = dict(FRONTMATTER_FIELD.findall(fm))
        else:
            meta, body = {}, text
        span = meta.get("x-claurich-source-lines")
        if span:
            if meta.get("x-claurich-source-sha256") != sha256:
                problems.append(f"HASH {name}: source hash differs from the PDS")
            a, b = map(int, span.split("-"))
            expected = lines[a - 1:b]
            actual = strip_body(body.lstrip("\n"))
            if actual != expected:
                for k, (x, y) in enumerate(zip(actual, expected)):
                    if x != y:
                        problems.append(f"TEXT {name}: line {a + k} differs from the PDS")
                        break
                else:
                    problems.append(f"TEXT {name}: {len(actual)} lines, the PDS has {len(expected)}")
            covered.update(range(a, b + 1))
        for _, target in LINK.findall(text):
            if re.match(r"^[a-z]+:", target):
                continue
            path_part, _, frag = target.partition("#")
            dest = (f.parent / path_part).resolve() if path_part else f
            if not dest.exists():
                problems.append(f"LINK {name}: {target} does not exist")
            elif frag and frag not in headings_of(dest):
                problems.append(f"ANCHOR {name}: #{frag} is not a heading in {dest.name}")

    for n, line in enumerate(lines, start=1):
        if line.strip() not in ("", "---") and n not in covered and not H2_NUMBERED.match(line):
            problems.append(f"GAP PDS line {n} is in no concept: {line!r}")
    return problems


def strip_body(body: str) -> list[str]:
    out = []
    for line in body.split("\n"):
        if line.startswith(f"{FOOTNOTE_MARK}:"):
            continue
        line = line.replace(FOOTNOTE_MARK, "")
        out.append(LINK.sub(r"\1", line))
    while out and out[-1] == "":
        out.pop()
    return out
