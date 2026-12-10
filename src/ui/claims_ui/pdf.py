"""A PDS's Markdown as a PDF, built when asked.

The PDF is a reading copy for people: headings, clause numbers, lists and tables laid out on A4,
with the section outline as PDF bookmarks so an 80-120 page document can be navigated. The text is
the Markdown's own; nothing is reworded. The Markdown stays the source of truth.

markdown-it-py (MIT) parses the Markdown; ReportLab (BSD) lays it out.
"""

from __future__ import annotations

from io import BytesIO
from typing import Any
from xml.sax.saxutils import escape

from markdown_it import MarkdownIt
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (
    HRFlowable,
    ListFlowable,
    ListItem,
    Paragraph,
    Preformatted,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

INK = colors.HexColor("#1f1f1d")
MUTED = colors.HexColor("#5f5e5a")
RULE = colors.HexColor("#c9c7bf")
SHADE = colors.HexColor("#f0efeb")
ACCENT = colors.HexColor("#185fa5")

# Headings down to this level become PDF bookmarks.
OUTLINE_DEPTH = 3


def _styles() -> dict[str, ParagraphStyle]:
    base = getSampleStyleSheet()["BodyText"]
    body = ParagraphStyle("body", parent=base, fontName="Helvetica", fontSize=9.5, leading=13, textColor=INK,
                          spaceAfter=5, alignment=TA_LEFT)
    sizes = {1: 18, 2: 14, 3: 12, 4: 10.5, 5: 10, 6: 9.5}
    styles = {"body": body, "cell": ParagraphStyle("cell", parent=body, fontSize=8.5, leading=11, spaceAfter=0),
              "code": ParagraphStyle("code", parent=body, fontName="Courier", fontSize=8, leading=10)}
    for level, size in sizes.items():
        styles[f"h{level}"] = ParagraphStyle(
            f"h{level}", parent=body, fontName="Helvetica-Bold", fontSize=size, leading=size * 1.25,
            textColor=ACCENT if level <= 2 else INK, spaceBefore=size * 0.9, spaceAfter=size * 0.35, keepWithNext=1,
        )
    return styles


class _Heading(Paragraph):
    """A heading that adds itself to the PDF outline once it is placed on a page."""

    def __init__(self, text: str, style: ParagraphStyle, level: int, key: str):
        super().__init__(text, style)
        self.outline = (level, key)


class _Doc(SimpleDocTemplate):
    def afterFlowable(self, flowable: Any) -> None:  # noqa: N802 - ReportLab's hook name
        outline = getattr(flowable, "outline", None)
        if outline:
            level, key = outline
            self.canv.bookmarkPage(key)
            self.canv.addOutlineEntry(flowable.getPlainText(), key, level=level - 1, closed=level > 1)


def _inline(children: list[Any]) -> str:
    """One paragraph's inline tokens as ReportLab's mini-markup."""
    out = []
    for token in children or []:
        kind = token.type
        if kind == "text":
            out.append(escape(token.content))
        elif kind == "strong_open":
            out.append("<b>")
        elif kind == "strong_close":
            out.append("</b>")
        elif kind == "em_open":
            out.append("<i>")
        elif kind == "em_close":
            out.append("</i>")
        elif kind == "code_inline":
            out.append(f'<font face="Courier">{escape(token.content)}</font>')
        elif kind == "softbreak":
            out.append(" ")
        elif kind == "hardbreak":
            out.append("<br/>")
        elif kind in ("html_inline", "image"):
            out.append(escape(token.content))
        # Links keep their text only: PDS links point into the bundle, not the web.
    return "".join(out)


class _Builder:
    def __init__(self, width: float):
        self.styles = _styles()
        self.width = width
        self.headings = 0

    def blocks(self, tokens: list[Any], i: int, stop: str | None) -> tuple[list[Any], int]:
        """Flowables from tokens[i] up to the closing token `stop` (or the end)."""
        flow: list[Any] = []
        while i < len(tokens):
            token = tokens[i]
            kind = token.type
            if stop and kind == stop:
                return flow, i + 1
            if kind == "heading_open":
                level = int(token.tag[1])
                text = _inline(tokens[i + 1].children)
                if level <= OUTLINE_DEPTH:
                    self.headings += 1
                    flow.append(_Heading(text, self.styles[f"h{level}"], level, f"h{self.headings}"))
                else:
                    flow.append(Paragraph(text, self.styles[f"h{level}"]))
                i += 3
            elif kind == "paragraph_open":
                flow.append(Paragraph(_inline(tokens[i + 1].children), self.styles["body"]))
                i += 3
            elif kind in ("bullet_list_open", "ordered_list_open"):
                ordered = kind == "ordered_list_open"
                items, i = self._list(tokens, i + 1, "ordered_list_close" if ordered else "bullet_list_close")
                start = int(token.attrGet("start") or 1)
                flow.append(ListFlowable(items, bulletType="1" if ordered else "bullet", start=start if ordered else None,
                                         leftIndent=14, bulletFontSize=7 if not ordered else 9.5, bulletOffsetY=-1))
            elif kind == "table_open":
                table, i = self._table(tokens, i + 1)
                if table is not None:
                    flow += [table, Spacer(1, 6)]
            elif kind == "hr":
                flow.append(HRFlowable(width="100%", thickness=0.6, color=RULE, spaceBefore=6, spaceAfter=8))
                i += 1
            elif kind == "blockquote_open":
                inner, i = self.blocks(tokens, i + 1, "blockquote_close")
                quote = Table([[inner]], colWidths=[self.width - 12])
                quote.setStyle(TableStyle([("LINEBEFORE", (0, 0), (0, 0), 2, RULE), ("LEFTPADDING", (0, 0), (0, 0), 10)]))
                flow.append(quote)
            elif kind in ("fence", "code_block"):
                flow.append(Preformatted(token.content.rstrip("\n"), self.styles["code"]))
                i += 1
            else:
                i += 1  # html blocks and anything else: skipped
        return flow, i

    def _list(self, tokens: list[Any], i: int, stop: str) -> tuple[list[Any], int]:
        items = []
        while tokens[i].type != stop:
            assert tokens[i].type == "list_item_open"
            # A tight list's paragraphs are hidden tokens but still paragraphs: same handling.
            inner, i = self.blocks(tokens, i + 1, "list_item_close")
            items.append(ListItem(inner or [Paragraph("", self.styles["body"])]))
        return items, i + 1

    def _table(self, tokens: list[Any], i: int) -> tuple[Any, int]:
        rows: list[list[str]] = []
        header_rows = 0
        row: list[str] = []
        while tokens[i].type != "table_close":
            kind = tokens[i].type
            if kind == "tr_open":
                row = []
            elif kind in ("th_open", "td_open"):
                row.append(_inline(tokens[i + 1].children))
                i += 2
            elif kind == "tr_close":
                rows.append(row)
            elif kind == "thead_close":
                header_rows = len(rows)
            i += 1
        # A header row of empty cells ("| | |") is only there to make the Markdown a table.
        if header_rows and all(not cell.strip() for cell in rows[0]):
            rows, header_rows = rows[1:], 0
        if not rows:
            return None, i + 1
        columns = max(len(r) for r in rows)
        cell = self.styles["cell"]
        data = [[Paragraph(text, cell) for text in r + [""] * (columns - len(r))] for r in rows]
        table = Table(data, colWidths=[self.width / columns] * columns, repeatRows=header_rows, hAlign="LEFT")
        style = [
            ("GRID", (0, 0), (-1, -1), 0.4, RULE),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("TOPPADDING", (0, 0), (-1, -1), 3),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ]
        if header_rows:
            style.append(("BACKGROUND", (0, 0), (-1, header_rows - 1), SHADE))
        table.setStyle(TableStyle(style))
        return table, i + 1


def markdown_to_pdf(markdown: str, title: str) -> bytes:
    """The Markdown as an A4 PDF, titled and footed with `title` (the PDS id)."""
    buffer = BytesIO()
    margin = 18 * mm
    doc = _Doc(buffer, pagesize=A4, leftMargin=margin, rightMargin=margin, topMargin=margin, bottomMargin=margin + 4,
               title=title, author="Claurich Insurance Group", subject=f"{title} Product Disclosure Statement")

    def footer(canvas: Any, document: Any) -> None:
        canvas.saveState()
        canvas.setFont("Helvetica", 7.5)
        canvas.setFillColor(MUTED)
        canvas.drawString(margin, margin - 2, title)
        canvas.drawRightString(A4[0] - margin, margin - 2, f"Page {document.page}")
        canvas.restoreState()

    parser = MarkdownIt("commonmark", {"html": False}).enable("table")
    flow, _ = _Builder(doc.width).blocks(parser.parse(markdown), 0, None)
    if not flow:
        flow = [Paragraph("This PDS is empty.", _styles()["body"])]
    doc.build(flow, onFirstPage=footer, onLaterPages=footer)
    return buffer.getvalue()
