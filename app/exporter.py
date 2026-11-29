"""A proposal as an .xlsx download.

One sheet: the header fields, then per subject its highlights and one block per part with its dates, amount, the
selected items of each section and the part kind's fixed lines. Labels are the firm's (profile.toml). A proposal
with several subjects gets a heading row per subject.
"""

import re
import textwrap
from datetime import UTC, datetime
from io import BytesIO

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.worksheet.page import PageMargins

from app.draft.service import serialize
from app.firm import FIRM, ITEMS
from app.models import Proposal

INK = "253C38"
GREEN = "315E50"
BODY = Font(name="Arial", size=11, color=INK)
HEAD = Font(name="Georgia", size=17, color=INK)
BOLD = Font(name="Arial", bold=True, size=11, color=GREEN)
BAND_TEXT = Font(name="Arial", bold=True, size=12, color="FFFFFF")
BAND = PatternFill("solid", fgColor=GREEN)
LABEL_FILL = PatternFill("solid", fgColor="F0F3EA")
RULE = Side(style="thin", color="DEE3D7")
WRAP = Alignment(wrap_text=True, vertical="top", indent=1)


def filename(p: Proposal) -> str:
    title = re.sub(r"[^\w\- ]+", "", p.subjects[0].title if p.subjects else "proposal").strip() or "proposal"
    more = f" and {len(p.subjects) - 1} more" if len(p.subjects) > 1 else ""
    return f"{FIRM.name} proposal - {title}{more}.xlsx"


def proposal_xlsx(p: Proposal) -> bytes:
    d = serialize(p)
    wb = Workbook()
    ws = wb.active
    ws.title = "Proposal"
    ws.column_dimensions["A"].width = 44
    ws.column_dimensions["B"].width = 84
    ws.sheet_view.showGridLines = False
    ws.sheet_view.zoomScale = 90
    ws.freeze_panes = "B2"
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.sheet_properties.tabColor = GREEN
    ws.page_setup.paperSize = ws.PAPERSIZE_LETTER
    ws.page_setup.orientation = "portrait"
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.page_margins = PageMargins(left=0.4, right=0.4, top=0.5, bottom=0.5, header=0.2, footer=0.2)
    ws.print_options.horizontalCentered = True
    ws.print_title_rows = "1:1"
    ws.oddFooter.left.text = f"{FIRM.name.replace('&', '&&')} · Proposal"
    ws.oddFooter.right.text = "Page &P of &N"
    for corner in (ws.oddFooter.left, ws.oddFooter.right):
        corner.size = 9
        corner.font = "Arial"
        corner.color = "68736C"

    def row(label=None, value=None, font=None, fill=None):
        ws.append([label, value])
        r = ws.max_row
        for c in ws[r]:
            c.alignment = WRAP
            c.font = font or BODY
            if fill:
                c.fill = fill
        # Excel does not auto-fit wrapped rows written by openpyxl. Reserve enough height for both columns.
        heights = []
        for c in ws[r]:
            width = int((ws.column_dimensions[c.column_letter].width - 4) * 11 / c.font.sz * 0.9)
            lines = sum(max(1, len(textwrap.wrap(line, width=max(1, width))))
                        for line in str(c.value or "").split("\n"))
            heights.append(lines * c.font.sz * 1.4 + 10)
        ws.row_dimensions[r].height = max(24, *heights) if label is not None or value is not None else 14

    def rows(label: str, values: list[str]):
        start = ws.max_row + 1
        for i, v in enumerate(values or ["—"]):
            row(label if i == 0 else None, v)
        ws.cell(start, 1).font = BOLD
        for r in range(start, ws.max_row + 1):
            ws.cell(r, 1).fill = LABEL_FILL
        for c in ws[start]:
            c.border = Border(top=RULE)

    def fields(pairs):
        for label, value in pairs:
            if value:
                row(label, value)
                ws.cell(ws.max_row, 1).font = BOLD

    def band(text: str, font: Font, fill=None):
        row(text, None, font=font, fill=fill)
        ws.merge_cells(start_row=ws.max_row, start_column=1, end_row=ws.max_row, end_column=2)
        ws.cell(ws.max_row, 1).alignment = Alignment(wrap_text=True, vertical="center", indent=1)

    def subject_fields(s: dict):
        return [(f.label, s["details"].get(f.key)) for f in FIRM.subject.fields if f.rows == 1]

    subjects = d["subjects"]
    one = subjects[0] if len(subjects) == 1 else None  # a single subject's details go in the header
    row(f"{FIRM.name} proposal", " · ".join(s["title"] for s in subjects), font=HEAD)
    ws.row_dimensions[1].height = max(56, ws.row_dimensions[1].height)  # the title row gets air above the rule
    ws["A1"].font = BOLD
    for c in ws[1]:
        c.border = Border(bottom=Side(style="medium", color=GREEN))
        c.alignment = Alignment(wrap_text=True, vertical="center", indent=1)
    fields([(FIRM.client_label, d["client"]),
            *((f.label, d["details"].get(f.key)) for f in FIRM.proposal_fields),
            *(subject_fields(one) if one else []),
            ("Prepared", datetime.now(UTC).date().isoformat())])
    for s in subjects:
        if one is None:
            row()
            band(s["title"], HEAD)
            fields(subject_fields(s))
        if s["highlights"]:
            if one:
                row()
            rows(FIRM.highlights.label, s["highlights"])
        for part in (x for x in d["parts"] if x["subject_id"] == s["id"]):
            kind = FIRM.part(part["kind"])
            row()
            band(kind.label if kind else part["kind"], BAND_TEXT, BAND)
            if part["start_date"] or part["end_date"]:
                row("Dates", f"{part['start_date'] or '?'} to {part['end_date'] or '?'}")
            if part["amount"] is not None:
                row("Amount", f"${part['amount']:,.2f}")
            for section, items in part["sections"].items():
                rows(ITEMS[section].label if section in ITEMS else section,
                     [x["text"] for x in items if x["selected"]])
            if kind and kind.fixed:
                rows(kind.fixed_label, list(kind.fixed))
    out = BytesIO()
    ws.print_area = f"A1:B{ws.max_row}"
    wb.save(out)
    return out.getvalue()
