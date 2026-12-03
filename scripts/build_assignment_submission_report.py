from __future__ import annotations

import html
import re
from pathlib import Path

from PIL import Image as PILImage
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    Flowable,
    Image,
    KeepTogether,
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)


ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "docs" / "ASSIGNMENT_SUBMISSION_REPORT.md"
OUTPUT = ROOT / "output" / "pdf" / "FlytBase_Drone_Security_Assignment_Report_DRAFT.pdf"

INK = colors.HexColor("#1D2822")
GREEN = colors.HexColor("#1D5B3D")
GREEN_DARK = colors.HexColor("#173F2D")
GREEN_MID = colors.HexColor("#276A49")
GREEN_PALE = colors.HexColor("#E5EDDF")
PAPER = colors.HexColor("#F5F1DF")
PAPER_LIGHT = colors.HexColor("#FFFCF2")
YELLOW = colors.HexColor("#F2CA24")
ORANGE = colors.HexColor("#E36C39")
MUTED = colors.HexColor("#667267")
LINE = colors.HexColor("#D7DDCF")
WARNING_BG = colors.HexColor("#FCE9DE")


def register_fonts() -> tuple[str, str, str]:
    font_dir = Path(r"C:\Windows\Fonts")
    regular = font_dir / "segoeui.ttf"
    bold = font_dir / "segoeuib.ttf"
    semi = font_dir / "seguisb.ttf"
    mono = font_dir / "consola.ttf"
    if regular.exists() and bold.exists():
        pdfmetrics.registerFont(TTFont("SegoeUI", str(regular)))
        pdfmetrics.registerFont(TTFont("SegoeUI-Bold", str(bold)))
        if semi.exists():
            pdfmetrics.registerFont(TTFont("SegoeUI-Semibold", str(semi)))
        if mono.exists():
            pdfmetrics.registerFont(TTFont("Consolas", str(mono)))
        return "SegoeUI", "SegoeUI-Bold", "Consolas" if mono.exists() else "Courier"
    return "Helvetica", "Helvetica-Bold", "Courier"


FONT, FONT_BOLD, FONT_MONO = register_fonts()


def norm(value: str) -> str:
    return value.replace("\u00a0", " ").replace("\u200b", "")


def inline_markup(value: str) -> str:
    value = norm(value.strip())
    tokens: list[str] = []

    def hold(markup: str) -> str:
        token = f"ZZLINK{len(tokens)}ZZ"
        tokens.append(markup)
        return token

    def link_replace(match: re.Match[str]) -> str:
        label, destination = match.group(1), match.group(2)
        escaped_label = html.escape(label, quote=False)
        if destination.startswith(("https://", "http://")):
            return hold(f'<link href="{html.escape(destination, quote=True)}" color="#1D5B3D"><u>{escaped_label}</u></link>')
        return hold(f'<font color="#1D5B3D">{escaped_label}</font>')

    value = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", link_replace, value)
    value = html.escape(value, quote=False)
    value = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", value)
    value = re.sub(r"(?<!\*)\*([^*]+)\*(?!\*)", r"<i>\1</i>", value)
    value = re.sub(
        r"`([^`]+)`",
        lambda m: f'<font name="{FONT_MONO}" color="#1D5B3D">{m.group(1)}</font>',
        value,
    )
    for index, markup in enumerate(tokens):
        value = value.replace(f"ZZLINK{index}ZZ", markup)
    return value


def make_styles() -> dict[str, ParagraphStyle]:
    sample = getSampleStyleSheet()
    return {
        "title": ParagraphStyle(
            "ReportTitle", parent=sample["Title"], fontName=FONT_BOLD, fontSize=29,
            leading=34, textColor=GREEN_DARK, alignment=TA_LEFT, spaceAfter=7,
        ),
        "subtitle": ParagraphStyle(
            "ReportSubTitle", parent=sample["BodyText"], fontName=FONT_MONO,
            fontSize=8.5, leading=12, textColor=GREEN, spaceAfter=8,
        ),
        "h2": ParagraphStyle(
            "SectionTitle", parent=sample["Heading2"], fontName=FONT_BOLD,
            fontSize=17, leading=21, textColor=GREEN_DARK, spaceBefore=16,
            spaceAfter=7, keepWithNext=True,
        ),
        "h3": ParagraphStyle(
            "SubTitle", parent=sample["Heading3"], fontName=FONT_BOLD,
            fontSize=11, leading=14, textColor=GREEN, spaceBefore=10,
            spaceAfter=4, keepWithNext=True,
        ),
        "body": ParagraphStyle(
            "BodyTextCustom", parent=sample["BodyText"], fontName=FONT,
            fontSize=9.1, leading=13.4, textColor=INK, alignment=TA_LEFT,
            spaceAfter=6,
        ),
        "bullet": ParagraphStyle(
            "BulletCustom", parent=sample["BodyText"], fontName=FONT,
            fontSize=8.9, leading=12.7, textColor=INK, leftIndent=15,
            firstLineIndent=-10, spaceAfter=4,
        ),
        "table": ParagraphStyle(
            "TableText", parent=sample["BodyText"], fontName=FONT,
            fontSize=7.5, leading=9.7, textColor=INK, spaceAfter=0,
        ),
        "table_header": ParagraphStyle(
            "TableHeader", parent=sample["BodyText"], fontName=FONT_BOLD,
            fontSize=7.4, leading=9.3, textColor=colors.white, spaceAfter=0,
        ),
        "callout": ParagraphStyle(
            "Callout", parent=sample["BodyText"], fontName=FONT_BOLD,
            fontSize=9, leading=13.2, textColor=GREEN_DARK,
            borderColor=GREEN, borderWidth=1, borderPadding=9,
            backColor=GREEN_PALE, spaceBefore=4, spaceAfter=11,
        ),
        "warning": ParagraphStyle(
            "WarningCallout", parent=sample["BodyText"], fontName=FONT_BOLD,
            fontSize=8.8, leading=12.8, textColor=GREEN_DARK,
            borderColor=ORANGE, borderWidth=1, borderPadding=8,
            backColor=WARNING_BG, spaceBefore=4, spaceAfter=10,
        ),
        "caption": ParagraphStyle(
            "ImageCaption", parent=sample["BodyText"], fontName=FONT,
            fontSize=7.8, leading=10.3, textColor=MUTED,
            leftIndent=4, rightIndent=4, spaceBefore=2, spaceAfter=7,
        ),
        "code": ParagraphStyle(
            "CodeBlock", parent=sample["Code"], fontName=FONT_MONO,
            fontSize=7.4, leading=10.2, textColor=GREEN_DARK,
            leftIndent=6, rightIndent=6, spaceAfter=0,
        ),
    }


STYLES = make_styles()


class CoverPage(Flowable):
    def __init__(self, title: str, subtitle: str):
        super().__init__()
        self.title = title
        self.subtitle = subtitle
        self.width = A4[0] - 1.12 * inch
        # Platypus' default frame padding consumes about 12 pt on top/bottom.
        self.height = A4[1] - 1.32 * inch - 0.28 * inch

    def draw(self) -> None:
        c = self.canv
        w, h = self.width, self.height
        c.saveState()
        c.setFillColor(PAPER_LIGHT)
        c.roundRect(0, 0, w, h, 8, stroke=0, fill=1)
        c.setFillColor(GREEN_DARK)
        c.roundRect(0, h - 0.48 * inch, w, 0.48 * inch, 8, stroke=0, fill=1)
        c.rect(0, h - 0.48 * inch, w, 0.12 * inch, stroke=0, fill=1)
        c.setFillColor(YELLOW)
        c.rect(0, h - 0.51 * inch, w, 0.035 * inch, stroke=0, fill=1)
        c.setFillColor(colors.white)
        c.setFont(FONT_BOLD, 8.5)
        c.drawString(0.25 * inch, h - 0.30 * inch, "SKYWARD  /  DRONE EVIDENCE")
        c.setFont(FONT_MONO, 7)
        c.drawRightString(w - 0.25 * inch, h - 0.30 * inch, "AI ENGINEER ASSIGNMENT")

        c.setFillColor(GREEN)
        c.setFont(FONT_MONO, 8)
        c.drawString(0.28 * inch, h - 1.25 * inch, "EVIDENCE-LED PROTOTYPE  ·  LOCAL CPU BUILD")
        title = Paragraph(self.title, ParagraphStyle(
            "CoverTitle", fontName=FONT_BOLD, fontSize=34, leading=39,
            textColor=INK, alignment=TA_LEFT,
        ))
        title.wrapOn(c, w - 0.56 * inch, 1.65 * inch)
        title.drawOn(c, 0.26 * inch, h - 3.25 * inch)

        subtitle = Paragraph(self.subtitle, ParagraphStyle(
            "CoverSubtitle", fontName=FONT_MONO, fontSize=9, leading=14,
            textColor=GREEN,
        ))
        subtitle.wrapOn(c, w - 0.7 * inch, 0.7 * inch)
        subtitle.drawOn(c, 0.28 * inch, h - 3.7 * inch)

        # Clear, visible status label: this is deliberately a draft.
        box_y = h - 5.00 * inch
        c.setFillColor(WARNING_BG)
        c.setStrokeColor(ORANGE)
        c.roundRect(0.22 * inch, box_y, w - 0.44 * inch, 0.84 * inch, 5, stroke=1, fill=1)
        c.setFillColor(ORANGE)
        c.setFont(FONT_BOLD, 8)
        c.drawString(0.40 * inch, box_y + 0.57 * inch, "SUBMISSION REPORT DRAFT")
        status = Paragraph(
            "A working local prototype with measured limits. Voiceover videos, a fresh visual walkthrough of the latest run, and full-agent compliance are still open.",
            ParagraphStyle("coverstatus", fontName=FONT, fontSize=8.3, leading=11.5, textColor=INK),
        )
        status.wrapOn(c, w - 0.92 * inch, 0.36 * inch)
        status.drawOn(c, 0.40 * inch, box_y + 0.14 * inch)

        cards = [
            ("956 FRAMES", "YOLOS baseline", "F1  0.275", GREEN_DARK),
            ("955 PAIRED", "Aerial checkpoint", "F1  0.541*", GREEN),
            ("32 TESTS", "Python suite", "passing", YELLOW),
        ]
        gap = 0.12 * inch
        card_w = (w - 0.56 * inch - 2 * gap) / 3
        card_y = h - 6.55 * inch
        card_h = 1.08 * inch
        for idx, (label, title_text, value, fill) in enumerate(cards):
            x = 0.28 * inch + idx * (card_w + gap)
            c.setFillColor(fill)
            c.setStrokeColor(GREEN_DARK)
            c.rect(x, card_y, card_w, card_h, stroke=1, fill=1)
            dark_card = fill != YELLOW
            text_color = colors.white if dark_card else INK
            c.setFillColor(text_color)
            c.setFont(FONT_MONO, 6.8)
            c.drawString(x + 0.10 * inch, card_y + 0.82 * inch, label)
            c.setFont(FONT, 7.1)
            c.drawString(x + 0.10 * inch, card_y + 0.59 * inch, title_text)
            c.setFont(FONT_BOLD, 15)
            c.drawString(x + 0.10 * inch, card_y + 0.20 * inch, value)

        note = Paragraph(
            "* Paired result is on the same local VisDrone frames; checkpoint training provenance is not established. It is not independent validation. The baseline is weak and neither score is a field-accuracy claim.",
            ParagraphStyle("covernote", fontName=FONT, fontSize=7.2, leading=10, textColor=MUTED),
        )
        note.wrapOn(c, w - 0.60 * inch, 0.52 * inch)
        note.drawOn(c, 0.30 * inch, card_y - 0.65 * inch)

        c.setStrokeColor(LINE)
        c.line(0.28 * inch, 1.00 * inch, w - 0.28 * inch, 1.00 * inch)
        c.setFillColor(GREEN_DARK)
        c.setFont(FONT_BOLD, 9)
        c.drawString(0.28 * inch, 0.75 * inch, "FlytBase AI Engineer Assignment")
        c.setFillColor(MUTED)
        c.setFont(FONT, 8)
        c.drawRightString(w - 0.28 * inch, 0.75 * inch, "03 December 2026  ·  Private working copy")
        c.restoreState()


class EvidenceFlow(Flowable):
    def __init__(self, source: str, width: float):
        super().__init__()
        self.source = source
        self.width = width
        self.height = 2.35 * inch

    def draw(self) -> None:
        c = self.canv
        w = self.width
        c.saveState()
        c.setFillColor(PAPER)
        c.roundRect(0, 0, w, self.height, 5, stroke=0, fill=1)
        c.setFillColor(GREEN)
        c.setFont(FONT_MONO, 7)
        c.drawString(12, self.height - 17, "EVIDENCE PATH  /  SOURCE → PROCESS → STORE → REVIEW")

        if "VisDrone JPG" in self.source or "normalized sample" in self.source:
            boxes = [
                ("01  INPUT", "184 ordered JPGs\n+ annotations", GREEN_DARK),
                ("02  SAMPLE", "step 3\n62 source frames", GREEN),
                ("03  PROCESS", "YOLOS candidates\nannotations stay separate", YELLOW),
                ("04  CONTEXT", "optional simulated\ntelemetry only", ORANGE),
                ("05  STORE", "SQLite rows\nsource + run IDs", GREEN_DARK),
            ]
            y, bh = 76, 72
            n = len(boxes)
            gap = 10
            bw = (w - 28 - gap * (n - 1)) / n
            for i, (tag, body, fill) in enumerate(boxes):
                x = 14 + i * (bw + gap)
                c.setFillColor(fill)
                c.setStrokeColor(GREEN_DARK)
                c.roundRect(x, y, bw, bh, 4, stroke=1, fill=1)
                txt = INK if fill == YELLOW else colors.white
                c.setFillColor(txt)
                c.setFont(FONT_MONO, 6.3)
                c.drawString(x + 6, y + bh - 15, tag)
                p = Paragraph(body.replace("\n", "<br/>"), ParagraphStyle(
                    "flowtext", fontName=FONT, fontSize=6.6, leading=9,
                    textColor=txt,
                ))
                p.wrapOn(c, bw - 12, 42)
                p.drawOn(c, x + 6, y + 9)
                if i < n - 1:
                    mid_y = y + bh / 2
                    c.setStrokeColor(ORANGE)
                    c.setFillColor(ORANGE)
                    c.setLineWidth(1.4)
                    c.line(x + bw + 1, mid_y, x + bw + gap - 2, mid_y)
                    c.line(x + bw + gap - 6, mid_y + 4, x + bw + gap - 2, mid_y)
                    c.line(x + bw + gap - 6, mid_y - 4, x + bw + gap - 2, mid_y)
            c.setFillColor(GREEN_DARK)
            c.setFont(FONT, 7)
            c.drawString(14, 37, "No GPS / site calibration → observations stay unlocated; no property-entry alert is inferred.")
            c.setFillColor(MUTED)
            c.setFont(FONT, 6.6)
            c.drawString(14, 22, "Replay timestamp = processing order, not camera capture time. Telemetry alignment = normalized sample position, not clock sync.")
        else:
            columns = [
                ("INPUTS", "Scenario JSON\nVisDrone JPGs\nannotation rows", GREEN_DARK),
                ("PROCESS", "Parser + rules\nYOLOS + tracker\nIoU evaluator", GREEN),
                ("EVIDENCE STORE", "SQLite / FTS5\nrun + frame identity\nJSONL audit", YELLOW),
                ("OPERATOR", "Multi-page UI\nbounded query tools\nreview evidence", ORANGE),
            ]
            y, bh = 74, 82
            gap = 14
            bw = (w - 28 - gap * 3) / 4
            for i, (tag, body, fill) in enumerate(columns):
                x = 14 + i * (bw + gap)
                c.setFillColor(fill)
                c.setStrokeColor(GREEN_DARK)
                c.roundRect(x, y, bw, bh, 4, stroke=1, fill=1)
                txt = INK if fill == YELLOW else colors.white
                c.setFillColor(txt)
                c.setFont(FONT_MONO, 7)
                c.drawString(x + 8, y + bh - 17, tag)
                p = Paragraph(body.replace("\n", "<br/>"), ParagraphStyle(
                    "flowtext2", fontName=FONT, fontSize=7.4, leading=10.5,
                    textColor=txt,
                ))
                p.wrapOn(c, bw - 16, 50)
                p.drawOn(c, x + 8, y + 15)
                if i < len(columns) - 1:
                    mid_y = y + bh / 2
                    c.setStrokeColor(ORANGE)
                    c.setFillColor(ORANGE)
                    c.setLineWidth(1.5)
                    c.line(x + bw + 2, mid_y, x + bw + gap - 3, mid_y)
                    c.line(x + bw + gap - 7, mid_y + 4, x + bw + gap - 3, mid_y)
                    c.line(x + bw + gap - 7, mid_y - 4, x + bw + gap - 3, mid_y)
            c.setFillColor(MUTED)
            c.setFont(FONT, 6.8)
            c.drawString(14, 48, "Annotations join only for scoring by exact source frame; they do not feed detections or alerts.")
            c.drawString(14, 31, "Scenario zones enable fixture rules. Image detections remain unlocated without site geometry.")
        c.restoreState()


def table_widths(count: int, available: float) -> list[float]:
    ratios = {
        2: [0.25, 0.75],
        3: [0.25, 0.49, 0.26],
        4: [0.23, 0.22, 0.28, 0.27],
        5: [0.22, 0.18, 0.18, 0.18, 0.24],
        6: [0.34, 0.11, 0.11, 0.11, 0.11, 0.22],
        7: [0.30, 0.095, 0.095, 0.095, 0.14, 0.14, 0.14],
    }.get(count, [1 / count] * count)
    scale = available / sum(ratios)
    return [r * scale for r in ratios]


def make_table(lines: list[str], available_width: float):
    parsed: list[list[str]] = []
    for line in lines:
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if not cells or all(re.fullmatch(r"[-:\s]+", cell or "-") for cell in cells):
            continue
        parsed.append(cells)
    if not parsed:
        return None
    ncols = max(map(len, parsed))
    rows = []
    for idx, row in enumerate(parsed):
        row = row + [""] * (ncols - len(row))
        style = STYLES["table_header"] if idx == 0 else STYLES["table"]
        rows.append([Paragraph(inline_markup(cell), style) for cell in row])
    table = Table(rows, colWidths=table_widths(ncols, available_width), repeatRows=1, hAlign="LEFT", splitByRow=1)
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), GREEN_DARK),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [PAPER_LIGHT, PAPER]),
        ("GRID", (0, 0), (-1, -1), 0.35, LINE),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 5.5),
        ("RIGHTPADDING", (0, 0), (-1, -1), 5.5),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
    ]))
    return table


def page_header(canvas, doc):
    canvas.saveState()
    width, height = A4
    canvas.setFillColor(PAPER)
    canvas.rect(0, 0, width, height, stroke=0, fill=1)
    canvas.setFillColor(GREEN_DARK)
    canvas.rect(0, height - 0.38 * inch, width, 0.38 * inch, stroke=0, fill=1)
    canvas.setFillColor(YELLOW)
    canvas.rect(0, height - 0.405 * inch, width, 0.028 * inch, stroke=0, fill=1)
    canvas.setFillColor(colors.white)
    canvas.setFont(FONT_BOLD, 7.1)
    canvas.drawString(0.56 * inch, height - 0.245 * inch, "SKYWARD  /  DRONE SECURITY ANALYST")
    canvas.setFont(FONT_MONO, 6.5)
    canvas.drawRightString(width - 0.56 * inch, height - 0.245 * inch, "ASSIGNMENT REPORT · DRAFT")
    canvas.setStrokeColor(LINE)
    canvas.line(0.56 * inch, 0.48 * inch, width - 0.56 * inch, 0.48 * inch)
    canvas.setFillColor(MUTED)
    canvas.setFont(FONT, 6.8)
    canvas.drawString(0.56 * inch, 0.29 * inch, "Evidence scope: local prototype  ·  03 December 2026")
    canvas.drawRightString(width - 0.56 * inch, 0.29 * inch, f"{doc.page}")
    canvas.restoreState()


def cover_header(canvas, doc):
    canvas.saveState()
    canvas.setFillColor(PAPER)
    canvas.rect(0, 0, A4[0], A4[1], stroke=0, fill=1)
    canvas.setFillColor(GREEN_DARK)
    canvas.rect(0, 0, 0.17 * inch, A4[1], stroke=0, fill=1)
    canvas.setFillColor(YELLOW)
    canvas.rect(0.17 * inch, 0, 0.035 * inch, A4[1], stroke=0, fill=1)
    canvas.restoreState()


def story_from_markdown(markdown: str, content_width: float) -> list:
    lines = markdown.splitlines()
    story: list = [CoverPage("Drone Security<br/>Analyst", "ASSIGNMENT REPORT  /  EVIDENCE-LED LOCAL PROTOTYPE"), PageBreak()]
    paragraph_lines: list[str] = []
    table_lines: list[str] = []
    code_lines: list[str] | None = None
    code_kind = ""
    first_h1_skipped = False
    seen_subtitle = False

    def flush_paragraph():
        nonlocal paragraph_lines
        if not paragraph_lines:
            return
        raw = " ".join(part.strip() for part in paragraph_lines).strip()
        if raw:
            if raw.startswith("> "):
                raw = raw[2:].strip()
            is_callout = raw.startswith("**Submission status") or raw.startswith("**Overall alignment")
            style = STYLES["warning"] if "Submission status" in raw else (STYLES["callout"] if is_callout else STYLES["body"])
            story.append(Paragraph(inline_markup(raw), style))
        paragraph_lines = []

    def flush_table():
        nonlocal table_lines
        if table_lines:
            table = make_table(table_lines, content_width)
            if table:
                story.extend([Spacer(1, 4), table, Spacer(1, 7)])
            table_lines = []

    def flush_code():
        nonlocal code_lines, code_kind
        if code_lines is None:
            return
        content = "\n".join(code_lines).strip()
        if code_kind == "mermaid":
            diagram = EvidenceFlow(content, content_width)
            story.extend([Spacer(1, 4), diagram, Spacer(1, 8)])
        else:
            safe = html.escape(norm(content)).replace("\n", "<br/>")
            p = Paragraph(safe, STYLES["code"])
            box = Table([[p]], colWidths=[content_width])
            box.setStyle(TableStyle([
                ("BACKGROUND", (0, 0), (-1, -1), GREEN_PALE),
                ("BOX", (0, 0), (-1, -1), 0.5, LINE),
                ("LEFTPADDING", (0, 0), (-1, -1), 8),
                ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                ("TOPPADDING", (0, 0), (-1, -1), 7),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
            ]))
            story.extend([Spacer(1, 3), box, Spacer(1, 7)])
        code_lines = None
        code_kind = ""

    i = 0
    while i < len(lines):
        line = lines[i]
        stripped = line.strip()
        if code_lines is not None:
            if stripped.startswith("```"):
                flush_code()
            else:
                code_lines.append(line)
            i += 1
            continue
        if stripped.startswith("```"):
            flush_paragraph(); flush_table()
            code_kind = stripped[3:].strip().lower()
            code_lines = []
            i += 1
            continue
        if stripped.startswith("|"):
            flush_paragraph()
            table_lines.append(stripped)
            i += 1
            continue
        flush_table()
        if not stripped:
            flush_paragraph()
            i += 1
            continue
        if stripped == "---":
            flush_paragraph()
            story.extend([Spacer(1, 5), Table([['']], colWidths=[content_width], rowHeights=[1], style=TableStyle([("BACKGROUND", (0, 0), (-1, -1), YELLOW)])), Spacer(1, 6)])
            i += 1
            continue
        if stripped.startswith("# "):
            flush_paragraph()
            if not first_h1_skipped:
                first_h1_skipped = True
            else:
                story.append(Paragraph(inline_markup(stripped[2:]), STYLES["title"]))
            i += 1
            continue
        if stripped.startswith("## "):
            flush_paragraph()
            heading = stripped[3:].strip()
            if not seen_subtitle and heading.startswith("Assignment report"):
                seen_subtitle = True
            else:
                story.append(Paragraph(inline_markup(heading), STYLES["h2"]))
            i += 1
            continue
        if stripped.startswith("### "):
            flush_paragraph()
            story.append(Paragraph(inline_markup(stripped[4:]), STYLES["h3"]))
            i += 1
            continue
        if stripped.startswith("!["):
            flush_paragraph()
            match = re.match(r"!\[([^\]]*)\]\(([^)]+)\)", stripped)
            if match:
                alt, path = match.group(1), match.group(2)
                image_path = (SOURCE.parent / path).resolve()
                if image_path.exists():
                    with PILImage.open(image_path) as img:
                        px_w, px_h = img.size
                    max_w = content_width
                    max_h = 4.55 * inch
                    scale = min(max_w / px_w, max_h / px_h)
                    image = Image(str(image_path), width=px_w * scale, height=px_h * scale, kind="proportional")
                    story.append(KeepTogether([Spacer(1, 5), image]))
                else:
                    story.append(Paragraph(f"<i>Image unavailable: {html.escape(alt)}</i>", STYLES["caption"]))
            i += 1
            continue
        if stripped.startswith("- "):
            flush_paragraph()
            story.append(Paragraph("• " + inline_markup(stripped[2:]), STYLES["bullet"]))
            i += 1
            continue
        numbered = re.match(r"^(\d+)\.\s+(.+)$", stripped)
        if numbered:
            flush_paragraph()
            story.append(Paragraph(f"<b>{numbered.group(1)}.</b>  {inline_markup(numbered.group(2))}", STYLES["bullet"]))
            i += 1
            continue
        paragraph_lines.append(stripped)
        i += 1
    flush_paragraph()
    flush_table()
    flush_code()
    return story


def main() -> None:
    if not SOURCE.exists():
        raise SystemExit(f"Missing report source: {SOURCE}")
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    content_width = A4[0] - 1.12 * inch
    doc = SimpleDocTemplate(
        str(OUTPUT), pagesize=A4,
        rightMargin=0.56 * inch, leftMargin=0.56 * inch,
        topMargin=0.62 * inch, bottomMargin=0.58 * inch,
        title="Drone Security Analyst — Assignment Report Draft",
        author="Skyward · Drone Evidence",
        subject="Evidence-led prototype report for the FlytBase AI Engineer Assignment",
    )
    source = SOURCE.read_text(encoding="utf-8")
    story = story_from_markdown(source, content_width)
    doc.build(story, onFirstPage=cover_header, onLaterPages=page_header)
    print(f"PDF: {OUTPUT}")
    print(f"Source: {SOURCE}")


if __name__ == "__main__":
    main()
