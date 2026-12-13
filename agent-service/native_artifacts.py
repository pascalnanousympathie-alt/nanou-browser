"""Bounded, plain-content synthetic Office/PDF generation; no external I/O.

This optional renderer imports fixed, locally installed libraries. It accepts
no template, formula, macro, attachment, script, URL-fetch or host path.
The public integration must enforce tenant authorization and storage quotas.
"""
from __future__ import annotations

from io import BytesIO
import math
import unicodedata

MAX_OUTPUT = 256 * 1024
MAX_TEXT = 12000
FORMATS = {"document_create": ".docx", "spreadsheet_create": ".xlsx",
           "presentation_create": ".pptx", "pdf_create": ".pdf"}


def _plain(value, limit, *, multiline=False):
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise ValueError("Invalid bounded plain text.")
    if any((unicodedata.category(c).startswith("C") and not (multiline and c == "\n"))
           or c in "\u2028\u2029" for c in value):
        raise ValueError("Unsupported control character.")
    if any(len(word) > 60 for word in value.split()):
        raise ValueError("Use bounded text without long unbroken tokens.")
    return value


def _paragraphs(value):
    if not isinstance(value, list) or not 1 <= len(value) <= 24:
        raise ValueError("Use 1-24 paragraphs.")
    result = [_plain(p, 1500, multiline=True) for p in value]
    if sum(map(len, result)) > MAX_TEXT:
        raise ValueError("Document text limit reached.")
    return result


def _document(title, paragraphs):
    from docx import Document
    from docx.shared import Inches, Pt, RGBColor
    doc = Document()
    doc.core_properties.author = "Nanou Browser"
    doc.core_properties.title = title
    section = doc.sections[0]
    section.top_margin = section.bottom_margin = Inches(.8)
    section.left_margin = section.right_margin = Inches(.8)
    normal = doc.styles["Normal"]
    normal.font.name = "Calibri"
    normal.font.size = Pt(11)
    normal.paragraph_format.space_after = Pt(8)
    normal.paragraph_format.line_spacing = 1.15
    heading = doc.add_heading(title, 0)
    for run in heading.runs:
        run.font.color.rgb = RGBColor.from_string("202020")
    for p in paragraphs:
        doc.add_paragraph(p)
    output = BytesIO()
    doc.save(output)
    return output.getvalue()


def _spreadsheet(title, headers, rows):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter
    if not isinstance(headers, list) or not 1 <= len(headers) <= 8:
        raise ValueError("Use 1-8 column headers.")
    headers = [_plain(v, 60) for v in headers]
    if len(set(headers)) != len(headers) or not isinstance(rows, list) or not 1 <= len(rows) <= 40:
        raise ValueError("Use unique headers and 1-40 data rows.")
    validated = []
    for row in rows:
        if not isinstance(row, list) or len(row) != len(headers):
            raise ValueError("Each row must match the header width.")
        values = []
        for value in row:
            if isinstance(value, str):
                values.append(_plain(value, 160) if value else "")
            elif value is None or type(value) is bool:
                values.append(value)
            elif type(value) in (int, float) and abs(value) <= 10**12 and math.isfinite(value):
                values.append(value)
            else:
                raise ValueError("Only bounded scalar values are allowed.")
        validated.append(values)
    if sum(len(str(v)) for row in validated for v in row) > MAX_TEXT:
        raise ValueError("Spreadsheet content limit reached.")
    book = Workbook()
    book.properties.creator = "Nanou Browser"
    book.properties.title = title
    sheet = book.active
    sheet.title = "Data"
    sheet.sheet_view.showGridLines = False
    sheet.freeze_panes = "A2"
    for r, row in enumerate([headers, *validated], 1):
        height = 24 if r == 1 else 20
        for c, value in enumerate(row, 1):
            cell = sheet.cell(r, c, value)
            if isinstance(value, str):
                # Even leading '=' or '+/-/@' is literal, never a formula.
                cell.data_type = "s"
            cell.alignment = Alignment(vertical="center", wrap_text=True)
            if r == 1:
                cell.fill = PatternFill("solid", fgColor="252525")
                cell.font = Font(bold=True, color="FFFFFF")
            elif r % 2 == 0:
                cell.fill = PatternFill("solid", fgColor="F5F5F5")
            height = max(height, min(100, 17 * (1 + len(str(value or "")) // 26)))
        sheet.row_dimensions[r].height = height
    for c, header in enumerate(headers, 1):
        width = max(14, min(34, max(len(str(row[c-1] or "")) for row in [headers, *validated]) + 3))
        sheet.column_dimensions[get_column_letter(c)].width = width
    sheet.auto_filter.ref = sheet.dimensions
    output = BytesIO()
    book.save(output)
    return output.getvalue()


def _presentation(title, slides):
    from pptx import Presentation
    from pptx.dml.color import RGBColor
    from pptx.enum.text import MSO_ANCHOR
    from pptx.util import Inches, Pt
    if not isinstance(slides, list) or not 1 <= len(slides) <= 8:
        raise ValueError("Use 1-8 slides.")
    validated = []
    for slide in slides:
        if not isinstance(slide, dict) or set(slide) != {"title", "bullets"}:
            raise ValueError("Use title and bullets for each slide.")
        if not isinstance(slide["bullets"], list) or not 1 <= len(slide["bullets"]) <= 5:
            raise ValueError("Use 1-5 bullets per slide.")
        validated.append((_plain(slide["title"], 65), [_plain(v, 100) for v in slide["bullets"]]))
    deck = Presentation()
    deck.slide_width, deck.slide_height = Inches(13.333), Inches(7.5)
    deck.core_properties.title = title
    deck.core_properties.author = "Nanou Browser"
    for index, (heading, bullets) in enumerate(validated, 1):
        slide = deck.slides.add_slide(deck.slide_layouts[6])
        slide.background.fill.solid()
        slide.background.fill.fore_color.rgb = RGBColor.from_string("F8F8F8")
        def textbox(x, y, w, h, value, size, color, bold=False):
            frame = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h)).text_frame
            frame.word_wrap = True
            frame.vertical_anchor = MSO_ANCHOR.MIDDLE
            frame.margin_left = frame.margin_right = Inches(.06)
            frame.margin_top = frame.margin_bottom = Inches(.03)
            p = frame.paragraphs[0]
            p.text = value
            p.space_before = p.space_after = Pt(0)
            p.line_spacing = 1.05
            p.font.name = "Calibri"
            p.font.size = Pt(size)
            p.font.bold = bold
            p.font.color.rgb = RGBColor.from_string(color)
        textbox(.65, .20, 11.8, .55, title, 12 if len(title) > 55 else 15, "A54A00", True)
        textbox(.65, .82, 12.0, 1.1, heading, 24 if len(heading) > 45 else 31, "202020", True)
        for i, bullet in enumerate(bullets):
            textbox(.8, 2.0+i*.9, 11.8, .83, "\u2022 " + bullet, 17 if len(bullet) > 70 else 21, "333333")
        textbox(.7, 7.0, 11.9, .3, f"NANOU  |  {index:02d}", 10, "666666")
    output = BytesIO()
    deck.save(output)
    return output.getvalue()


def _pdf(title, paragraphs):
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.colors import HexColor
    from reportlab.pdfbase.pdfmetrics import stringWidth
    from reportlab.pdfgen import canvas
    # Built-in Helvetica supports this first sandbox's Latin text repertoire.
    # Reject unsupported text instead of silently replacing glyphs.
    for value in [title, *paragraphs]:
        value.encode("cp1252")
    output = BytesIO()
    page = canvas.Canvas(output, pagesize=A4, pageCompression=1)
    page.setTitle(title)
    page.setAuthor("Nanou Browser")
    width, height = A4
    margin = 52
    y = height - margin
    number = 1
    def wrap(text, font, size):
        available = width - 2*margin
        line = ""
        for word in text.split():
            candidate = (line + " " + word).strip()
            if stringWidth(candidate, font, size) <= available:
                line = candidate
                continue
            if line:
                yield line
                line = ""
            while stringWidth(word, font, size) > available:
                end = 1
                while end < len(word) and stringWidth(word[:end+1], font, size) <= available:
                    end += 1
                yield word[:end]
                word = word[end:]
            line = word
        if line:
            yield line
    def footer():
        page.setFont("Helvetica", 9)
        page.setFillColor(HexColor("#666666"))
        page.drawRightString(width-margin, 32, f"{number}")
    def next_page():
        nonlocal y, number
        footer()
        page.showPage()
        number += 1
        y = height-margin
    page.setFont("Helvetica-Bold", 22)
    page.setFillColor(HexColor("#202020"))
    for line in wrap(title, "Helvetica-Bold", 22):
        page.drawString(margin, y, line)
        y -= 28
    y -= 15
    for paragraph in paragraphs:
        for part in paragraph.split("\n"):
            for line in list(wrap(part, "Helvetica", 11)) or [""]:
                if y < 64:
                    next_page()
                page.setFont("Helvetica", 11)
                page.setFillColor(HexColor("#303030"))
                page.drawString(margin, y, line)
                y -= 16
        y -= 9
    footer()
    page.save()
    return output.getvalue()


def render_native(name, payload):
    if name not in FORMATS or not isinstance(payload, dict):
        raise ValueError("Unsupported artifact type.")
    fields = {"document_create": {"title", "paragraphs"}, "pdf_create": {"title", "paragraphs"},
              "spreadsheet_create": {"title", "headers", "rows"}, "presentation_create": {"title", "slides"}}
    if set(payload) != fields[name]:
        raise ValueError("Invalid artifact fields.")
    title = _plain(payload["title"], 90)
    if name == "document_create":
        data = _document(title, _paragraphs(payload["paragraphs"]))
    elif name == "pdf_create":
        data = _pdf(title, _paragraphs(payload["paragraphs"]))
    elif name == "spreadsheet_create":
        data = _spreadsheet(title, payload["headers"], payload["rows"])
    else:
        data = _presentation(title, payload["slides"])
    if not data or len(data) > MAX_OUTPUT:
        raise ValueError("Generated artifact exceeds the sandbox output limit.")
    return data
