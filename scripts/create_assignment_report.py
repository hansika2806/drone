from __future__ import annotations

import html
import re
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle


ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "docs" / "FINAL_REPORT_DRAFT.md"
OUTPUT = ROOT / "output" / "pdf" / "FlytBase_Drone_Security_Implementation_Report_DRAFT.pdf"

INK = colors.HexColor("#1d2822")
GREEN = colors.HexColor("#1d5b3d")
GREEN_DARK = colors.HexColor("#173f2d")
GREEN_PALE = colors.HexColor("#e8efe0")
PAPER = colors.HexColor("#f5f1df")
ORANGE = colors.HexColor("#e36c39")
MUTED = colors.HexColor("#687366")
LINE = colors.HexColor("#d7ddcf")


def normalize_text(value: str) -> str:
    table = str.maketrans({
        "\u2010": "-", "\u2011": "-", "\u2012": "-", "\u2013": "-", "\u2014": "-",
        "\u2212": "-", "\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"',
        "\u2192": "->", "\u2265": ">=", "\u2264": "<=", "\u00a0": " ",
    })
    return value.translate(table)


def inline_markup(value: str) -> str:
    value = normalize_text(value.strip())
    links = re.findall(r"\[([^\]]+)\]\(([^)]+)\)", value)
    for label, destination in links:
        value = value.replace(f"[{label}]({destination})", label)
    value = html.escape(value, quote=False)
    value = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", value)
    value = re.sub(r"`([^`]+)`", r'<font name="Courier">\1</font>', value)
    return value


def make_styles():
    sample = getSampleStyleSheet()
    return {
        "h1": ParagraphStyle("ReportTitle", parent=sample["Title"], fontName="Helvetica-Bold", fontSize=26, leading=31, textColor=GREEN_DARK, alignment=TA_LEFT, spaceAfter=13),
        "h2": ParagraphStyle("SectionTitle", parent=sample["Heading2"], fontName="Helvetica-Bold", fontSize=15, leading=19, textColor=GREEN_DARK, spaceBefore=17, spaceAfter=8, keepWithNext=True),
        "h3": ParagraphStyle("SubTitle", parent=sample["Heading3"], fontName="Helvetica-Bold", fontSize=11, leading=14, textColor=GREEN, spaceBefore=10, spaceAfter=5, keepWithNext=True),
        "body": ParagraphStyle("BodyTextCustom", parent=sample["BodyText"], fontName="Helvetica", fontSize=9, leading=13, textColor=INK, alignment=TA_LEFT, spaceAfter=7),
        "bullet": ParagraphStyle("BulletCustom", parent=sample["BodyText"], fontName="Helvetica", fontSize=8.6, leading=12.2, textColor=INK, leftIndent=12, firstLineIndent=-8, bulletIndent=0, spaceAfter=4),
        "table": ParagraphStyle("TableText", parent=sample["BodyText"], fontName="Helvetica", fontSize=7.4, leading=10, textColor=INK, spaceAfter=1),
        "table_header": ParagraphStyle("TableHeader", parent=sample["BodyText"], fontName="Helvetica-Bold", fontSize=7.5, leading=10, textColor=colors.white, spaceAfter=1),
        "subtitle": ParagraphStyle("ReportSubtitle", parent=sample["BodyText"], fontName="Helvetica", fontSize=11, leading=15, textColor=MUTED, spaceAfter=13),
        "callout": ParagraphStyle("StatusCallout", parent=sample["BodyText"], fontName="Helvetica-Bold", fontSize=9, leading=13, textColor=GREEN_DARK, backColor=GREEN_PALE, borderColor=GREEN, borderWidth=1, borderPadding=9, spaceBefore=5, spaceAfter=14),
    }


def page_decorations(canvas, doc):
    canvas.saveState()
    width, height = doc.pagesize
    canvas.setFillColor(GREEN_DARK)
    canvas.rect(0, height - 0.48 * inch, width, 0.48 * inch, stroke=0, fill=1)
    canvas.setFillColor(colors.HexColor("#f2ca24"))
    canvas.rect(0, height - 0.51 * inch, width, 0.035 * inch, stroke=0, fill=1)
    canvas.setFillColor(colors.HexColor("#fff9e6"))
    canvas.setFont("Helvetica-Bold", 8)
    canvas.drawString(0.65 * inch, height - 0.30 * inch, "SKYWARD  /  DRONE SECURITY ANALYST")
    canvas.setFont("Helvetica", 7)
    canvas.drawRightString(width - 0.65 * inch, height - 0.30 * inch, "IMPLEMENTATION REPORT DRAFT")
    canvas.setStrokeColor(LINE)
    canvas.line(0.65 * inch, 0.55 * inch, width - 0.65 * inch, 0.55 * inch)
    canvas.setFillColor(MUTED)
    canvas.setFont("Helvetica", 7)
    canvas.drawString(0.65 * inch, 0.37 * inch, "Validation incomplete - not a final submission report")
    canvas.drawRightString(width - 0.65 * inch, 0.37 * inch, f"Page {doc.page}")
    canvas.restoreState()


def parse_markdown(source: str, styles: dict[str, ParagraphStyle]):
    lines = source.splitlines()
    story = []
    paragraph_lines: list[str] = []
    table_lines: list[str] = []
    title_seen = False

    def flush_paragraph():
        nonlocal paragraph_lines
        if not paragraph_lines:
            return
        content = " ".join(line.strip() for line in paragraph_lines).strip()
        if content:
            if content.startswith("**Project status:**"):
                story.append(Paragraph(inline_markup(content), styles["callout"]))
            elif paragraph_lines[0].startswith("- "):
                story.append(Paragraph("- " + inline_markup(content[2:]), styles["bullet"]))
            else:
                story.append(Paragraph(inline_markup(content), styles["body"]))
        paragraph_lines = []

    def flush_table():
        nonlocal table_lines
        if not table_lines:
            return
        rows = []
        for line in table_lines:
            cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
            if not cells or all(re.fullmatch(r"[-:\s]+", cell or "-") for cell in cells):
                continue
            row_index = len(rows)
            style = styles["table_header"] if row_index == 0 else styles["table"]
            rows.append([Paragraph(inline_markup(cell), style) for cell in cells])
        if rows:
            column_count = max(len(row) for row in rows)
            widths = {
                2: [2.2 * inch, 4.9 * inch],
                3: [1.45 * inch, 2.15 * inch, 3.5 * inch],
            }.get(column_count)
            if widths is None:
                widths = [7.1 * inch / column_count] * column_count
            for row in rows:
                if len(row) < column_count:
                    row.extend([Paragraph("", styles["table"])] * (column_count - len(row)))
            table = Table(rows, colWidths=widths, repeatRows=1, hAlign="LEFT", splitByRow=1)
            table.setStyle(TableStyle([
                ("BACKGROUND", (0, 0), (-1, 0), GREEN),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("BACKGROUND", (0, 1), (-1, -1), colors.white),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, PAPER]),
                ("GRID", (0, 0), (-1, -1), 0.35, LINE),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 6),
                ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                ("TOPPADDING", (0, 0), (-1, -1), 5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
            ]))
            # A trailing spacer can spill onto an otherwise blank final page
            # when the last table fills the remaining page height.
            story.extend([Spacer(1, 3), table])
        table_lines = []

    for line in lines:
        stripped = line.strip()
        if stripped.startswith("|"):
            flush_paragraph()
            table_lines.append(stripped)
            continue
        flush_table()
        if not stripped:
            flush_paragraph()
            continue
        if stripped.startswith("# "):
            flush_paragraph()
            title_seen = True
            story.append(Spacer(1, 0.26 * inch))
            story.append(Paragraph(inline_markup(stripped[2:]), styles["h1"]))
            continue
        if stripped.startswith("## "):
            flush_paragraph()
            story.append(Paragraph(inline_markup(stripped[3:]), styles["h2"]))
            continue
        if stripped.startswith("### "):
            flush_paragraph()
            story.append(Paragraph(inline_markup(stripped[4:]), styles["h3"]))
            continue
        if stripped.startswith("- "):
            flush_paragraph()
            paragraph_lines = [stripped]
            flush_paragraph()
            continue
        paragraph_lines.append(stripped)
    flush_paragraph()
    flush_table()
    return story


def main():
    source_text = SOURCE.read_text(encoding="utf-8")
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    doc = SimpleDocTemplate(
        str(OUTPUT), pagesize=A4,
        rightMargin=0.55 * inch, leftMargin=0.55 * inch,
        topMargin=0.68 * inch, bottomMargin=0.68 * inch,
        title="Drone Security Analyst - Implementation Report Draft",
        author="FlytBase AI Engineer Assignment",
    )
    story = parse_markdown(source_text, make_styles())
    doc.build(story, onFirstPage=page_decorations, onLaterPages=page_decorations)
    print(OUTPUT)


if __name__ == "__main__":
    main()
