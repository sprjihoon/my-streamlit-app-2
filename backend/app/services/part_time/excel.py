"""노무사에게 넘기는 알바 근무. 이름, 주민번호, 근무일, 시간, 시급, 총지급액만 적는다."""
from __future__ import annotations

from io import BytesIO

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

_HEADERS = ("이름", "주민번호", "근무일", "근무시간", "주휴시간", "시급", "총지급액")
_THIN = Border(
    left=Side(style="thin", color="D0D5DD"),
    right=Side(style="thin", color="D0D5DD"),
    top=Side(style="thin", color="D0D5DD"),
    bottom=Side(style="thin", color="D0D5DD"),
)
_FONT = Font(name="맑은 고딕", size=10)
_BOLD = Font(name="맑은 고딕", size=10, bold=True)
_TITLE = Font(name="맑은 고딕", size=14, bold=True)
_HEAD = PatternFill("solid", fgColor="F3F4F6")


def _hours(value) -> float | int:
    number = float(value or 0)
    if abs(number - round(number)) < 1e-9:
        return int(round(number))
    return round(number, 2)


def _won(value) -> int:
    return int(round(float(value or 0)))


def _work_days(person: dict, month: int) -> str:
    hours_by_day = person.get("hours_by_day") or {}
    days = sorted(int(day) for day, hours in hours_by_day.items() if float(hours or 0) > 0)
    if not days:
        found = set()
        for line in person.get("lines") or []:
            text = str(line.get("work_date") or "")
            if len(text) >= 10 and float(line.get("hours") or 0) > 0:
                found.add(int(text[8:10]))
        days = sorted(found)
    return ", ".join(f"{month}/{day}" for day in days)


def render_part_time_xlsx(year: int, month: int, company: dict, people: list[dict]) -> bytes:
    book = Workbook()
    sheet = book.active
    sheet.title = "알바근무"
    company_name = (company or {}).get("company_name") or "틸리언"
    sheet["A1"] = f"{company_name} {year}년 {month}월 알바 근무시간"
    sheet["A1"].font = _TITLE
    sheet.merge_cells("A1:G1")
    sheet.row_dimensions[1].height = 24

    for col, header in enumerate(_HEADERS, start=1):
        cell = sheet.cell(2, col, header)
        cell.font = _BOLD
        cell.fill = _HEAD
        cell.border = _THIN
        cell.alignment = Alignment(horizontal="center", vertical="center")

    for index, person in enumerate(people or []):
        row = 3 + index
        basic = _hours(person.get("basic_hours"))
        holiday = _hours(person.get("weekly_holiday_hours"))
        wage = _won(person.get("hourly_wage"))
        total = person.get("total_pay")
        if total is None:
            total = _won(float(basic) * wage + float(holiday) * wage)
        values = [
            person.get("name") or "",
            person.get("resident_id") or "",
            _work_days(person, month),
            basic,
            holiday,
            wage,
            _won(total),
        ]
        for col, value in enumerate(values, start=1):
            cell = sheet.cell(row, col, value)
            cell.font = _FONT
            cell.border = _THIN
            cell.alignment = Alignment(horizontal="center" if col > 1 else "left", vertical="center", wrap_text=True)
        sheet.cell(row, 2).number_format = "@"
        sheet.cell(row, 6).number_format = "#,##0"
        sheet.cell(row, 7).number_format = "#,##0"

    widths = (14, 18, 28, 12, 12, 12, 14)
    for col, width in enumerate(widths, start=1):
        sheet.column_dimensions[get_column_letter(col)].width = width
    sheet.auto_filter.ref = f"A2:G{max(2, 2 + len(people or []))}"
    sheet.freeze_panes = "A3"
    sheet.page_setup.orientation = "landscape"
    sheet.page_setup.fitToPage = True
    sheet.page_setup.fitToWidth = 1
    sheet.page_setup.fitToHeight = 0
    sheet.sheet_properties.pageSetUpPr.fitToPage = True
    sheet.print_title_rows = "1:2"
    sheet.page_setup.paperSize = sheet.PAPERSIZE_A4
    sheet.oddHeader.left.text = f"{company_name} {year}년 {month}월 알바 근무시간"
    buffer = BytesIO()
    book.save(buffer)
    return buffer.getvalue()
