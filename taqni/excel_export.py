"""تصدير الأسماء والدرجات إلى Excel: ورقة لكل شعبة، من اليمين لليسار."""
from __future__ import annotations

import re
from datetime import date

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

INK = "17332F"
TEAL = "0F5C55"
SAND = "F2EFE6"
LINE = "C9D3CE"
AMBER = "E2A72E"

thin = Side(style="thin", color=LINE)
BORDER = Border(left=thin, right=thin, top=thin, bottom=thin)
FONT = "Arial"


def _safe_sheet(name: str, used: set[str]) -> str:
    name = re.sub(r"[\\/*?:\[\]]", " ", name).strip()[:31] or "شعبة"
    base, k = name, 2
    while name in used:
        suffix = f" ({k})"
        name = base[: 31 - len(suffix)] + suffix
        k += 1
    used.add(name)
    return name


def write_workbook(path: str, sheets: list[dict]) -> str:
    """sheets: [{title, course, items:[{name, max}], rows:[{idnumber, fullname, email, grades:[..], total}], total_max}]"""
    wb = Workbook()
    wb.remove(wb.active)
    used: set[str] = set()
    for sh in sheets:
        ws = wb.create_sheet(_safe_sheet(sh["title"], used))
        ws.sheet_view.rightToLeft = True
        items = sh.get("items", [])
        has_total = sh.get("total_max") is not None

        # عنوان
        ncols = 3 + len(items) + (1 if has_total else 0)
        ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=max(ncols, 3))
        c = ws.cell(row=1, column=1, value=sh["course"])
        c.font = Font(name=FONT, size=14, bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor=TEAL)
        c.alignment = Alignment(horizontal="right", vertical="center")
        ws.row_dimensions[1].height = 28
        ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=max(ncols, 3))
        c = ws.cell(row=2, column=1, value=f"عدد المتدربين: {len(sh['rows'])}  —  تاريخ التنزيل: {date.today().isoformat()}  —  المصدر: منصة تقني")
        c.font = Font(name=FONT, size=10, color=INK)
        c.alignment = Alignment(horizontal="right")

        headers = ["م", "الرقم التدريبي", "اسم المتدرب"] + [
            f"{it['name']}\n(من {it['max']:g})" if it.get("max") is not None else it["name"] for it in items
        ]
        if has_total:
            headers.append(f"إجمالي المقرر\n(من {sh['total_max']:g})")
        for j, h in enumerate(headers, 1):
            c = ws.cell(row=4, column=j, value=h)
            c.font = Font(name=FONT, size=11, bold=True, color=INK)
            c.fill = PatternFill("solid", fgColor=SAND)
            c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            c.border = BORDER
        ws.row_dimensions[4].height = 42

        for i, r in enumerate(sh["rows"], 1):
            row = 4 + i
            vals = [i, r.get("idnumber") or "", r.get("fullname") or ""] + list(r.get("grades", []))
            if has_total:
                vals.append(r.get("total"))
            for j, v in enumerate(vals, 1):
                c = ws.cell(row=row, column=j, value=v)
                c.font = Font(name=FONT, size=11, color=INK)
                c.border = BORDER
                c.alignment = Alignment(horizontal="right" if j == 3 else "center", vertical="center")
                if isinstance(v, float):
                    c.number_format = "0.##"
            if has_total:
                ws.cell(row=row, column=len(vals)).font = Font(name=FONT, size=11, bold=True, color=TEAL)

        # متوسط كل عمود درجات بمعادلة
        if sh["rows"] and (items or has_total):
            last = 4 + len(sh["rows"])
            avg_row = last + 1
            c = ws.cell(row=avg_row, column=3, value="المتوسط")
            c.font = Font(name=FONT, bold=True, color=INK)
            c.alignment = Alignment(horizontal="right")
            for j in range(4, ncols + 1):
                col = get_column_letter(j)
                c = ws.cell(row=avg_row, column=j, value=f'=IFERROR(AVERAGE({col}5:{col}{last}),"")')
                c.number_format = "0.00"
                c.font = Font(name=FONT, bold=True, color=TEAL)
                c.alignment = Alignment(horizontal="center")
                c.border = Border(top=Side(style="medium", color=AMBER))

        ws.column_dimensions["A"].width = 5
        ws.column_dimensions["B"].width = 16
        ws.column_dimensions["C"].width = 34
        for j in range(4, ncols + 1):
            ws.column_dimensions[get_column_letter(j)].width = 14
        ws.freeze_panes = "D5"
        ws.print_options.horizontalCentered = True
        ws.page_setup.orientation = "landscape"
        ws.sheet_properties.pageSetUpPr.fitToPage = True
        ws.page_setup.fitToWidth = 1
        ws.page_setup.fitToHeight = 0
    wb.save(path)
    return path
