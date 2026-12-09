"""급여대장을 엑셀 서식으로 읽고 적는다."""
from __future__ import annotations

import calendar
from copy import copy
from datetime import datetime, date
from io import BytesIO
from pathlib import Path

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

TEMPLATE_PATH = Path(__file__).resolve().parents[2] / "assets" / "payroll_ledger_template.xlsx"
SKIP_SHEETS = {"급여대장", "급여명세서", "2023년 조견표", "급여명세서 수령 확인"}


def _blank_line() -> dict:
    return {
        "user_id": 0,
        "contract_id": None,
        "seq": 0,
        "employee_name": "",
        "affiliation": "",
        "hire_date": "",
        "resident_id": "",
        "work_days": "",
        "base_hours": 0,
        "overtime_hours": 0,
        "holiday_hours": 0,
        "night_hours": 0,
        "extra_hours": 0,
        "hourly": 0,
        "base_pay": 0,
        "overtime_pay": 0,
        "holiday_pay": 0,
        "night_pay": 0,
        "position_allowance": 0,
        "vehicle_allowance": 0,
        "meal_allowance": 0,
        "annual_leave_pay": 0,
        "special_pay": 0,
        "incentive_pay": 0,
        "attendance_deduction": 0,
        "settlement_pay": 0,
        "bonus_pay": 0,
        "income_tax": 0,
        "local_tax": 0,
        "pension": 0,
        "health": 0,
        "care": 0,
        "employment": 0,
        "industrial": 0,
        "year_end_tax": 0,
        "insurance_adjust": 0,
        "prepaid": 0,
        "gross_pay": 0,
        "deduction_total": 0,
        "net_pay": 0,
    }


def _number(value, default=0):
    if value is None or value == "":
        return default
    if isinstance(value, str):
        text = value.replace(",", "").strip()
        if not text:
            return default
        return float(text)
    return float(value)


def _text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%d")
    if isinstance(value, date):
        return value.isoformat()
    return str(value).strip()


def parse_payroll_xlsx(content: bytes) -> dict:
    """급여대장 시트의 계산된 값을 그대로 읽는다."""
    book = load_workbook(BytesIO(content), data_only=True)
    if "급여대장" not in book.sheetnames:
        raise ValueError("급여대장 시트가 없습니다.")
    ws = book["급여대장"]
    header_row = 5
    for row in range(1, 16):
        if _text(ws.cell(row, 2).value) == "성명":
            header_row = row
            break
    start = header_row + 3
    title = ws["A1"].value
    if isinstance(title, datetime):
        year, month = title.year, title.month
    else:
        text = _text(title)
        parts = text.replace(".", "-").split("-")
        if len(parts) < 2 or not parts[0].isdigit():
            raise ValueError("급여대장의 날짜를 읽지 못했습니다.")
        year, month = int(parts[0]), int(parts[1])
    lines = []
    row = start
    while row <= ws.max_row:
        marker = _text(ws.cell(row, 1).value)
        name = _text(ws.cell(row, 2).value)
        if marker == "합계" or not name:
            break
        line = _blank_line()
        line.update({
            "seq": int(_number(ws.cell(row, 1).value, len(lines) + 1)),
            "employee_name": name,
            "work_days": _text(ws.cell(row, 3).value),
            "base_hours": _number(ws.cell(row, 4).value),
            "overtime_hours": _number(ws.cell(row, 5).value),
            "base_pay": int(round(_number(ws.cell(row, 6).value))),
            "overtime_pay": int(round(_number(ws.cell(row, 7).value))),
            "holiday_pay": int(round(_number(ws.cell(row, 8).value))),
            "annual_leave_pay": int(round(_number(ws.cell(row, 9).value))),
            "gross_pay": int(round(_number(ws.cell(row, 10).value))),
            "income_tax": int(round(_number(ws.cell(row, 11).value))),
            "pension": int(round(_number(ws.cell(row, 12).value))),
            "year_end_tax": int(round(_number(ws.cell(row, 13).value))),
            "deduction_total": int(round(_number(ws.cell(row, 14).value))),
            "net_pay": int(round(_number(ws.cell(row, 15).value))),
            "affiliation": _text(ws.cell(row + 1, 1).value),
            "hire_date": _text(ws.cell(row + 1, 2).value),
            "holiday_hours": _number(ws.cell(row + 1, 3).value),
            "night_hours": _number(ws.cell(row + 1, 4).value),
            "hourly": _number(ws.cell(row + 1, 5).value),
            "night_pay": int(round(_number(ws.cell(row + 1, 6).value))),
            "special_pay": int(round(_number(ws.cell(row + 1, 7).value))),
            "incentive_pay": int(round(_number(ws.cell(row + 1, 8).value))),
            "attendance_deduction": int(round(_number(ws.cell(row + 1, 9).value))),
            "local_tax": int(round(_number(ws.cell(row + 1, 11).value))),
            "employment": int(round(_number(ws.cell(row + 1, 12).value))),
            "insurance_adjust": int(round(_number(ws.cell(row + 1, 13).value))),
            "resident_id": _text(ws.cell(row + 2, 1).value),
            "extra_hours": _number(ws.cell(row + 2, 3).value),
            "vehicle_allowance": int(round(_number(ws.cell(row + 2, 6).value))),
            "meal_allowance": int(round(_number(ws.cell(row + 2, 7).value))),
            "settlement_pay": int(round(_number(ws.cell(row + 2, 8).value))),
            "bonus_pay": int(round(_number(ws.cell(row + 2, 9).value))),
            "health": int(round(_number(ws.cell(row + 2, 11).value))),
            "care": int(round(_number(ws.cell(row + 2, 12).value))),
            "prepaid": int(round(_number(ws.cell(row + 2, 13).value))),
        })
        lines.append(line)
        row += 3
    if not lines:
        raise ValueError("급여대장에서 직원을 찾지 못했습니다.")
    return {
        "year": year,
        "month": month,
        "company_name": _text(ws["L3"].value) or "틸리언",
        "period_label": _text(ws["B3"].value),
        "lines": lines,
    }


def render_payroll_xlsx(ledger: dict) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "급여대장"

    thin = Border(
        left=Side(style="thin", color="BFCBD9"),
        right=Side(style="thin", color="BFCBD9"),
        top=Side(style="thin", color="BFCBD9"),
        bottom=Side(style="thin", color="BFCBD9"),
    )
    center = Alignment(horizontal="center", vertical="center", wrap_text=True)
    left = Alignment(horizontal="left", vertical="center", wrap_text=True)
    header_fill = PatternFill("solid", fgColor="E8EEF7")
    total_fill = PatternFill("solid", fgColor="F4F7FB")
    title_font = Font(name="맑은 고딕", size=16, bold=True)
    font = Font(name="맑은 고딕", size=9)
    bold = Font(name="맑은 고딕", size=9, bold=True)

    ws.merge_cells("A1:G2")
    ws.merge_cells("H1:O2")
    ws["A1"] = f"{ledger['year']}-{ledger['month']:02d}-01"
    ws["H1"] = "급여대장"
    ws["A1"].font = title_font
    ws["H1"].font = title_font
    ws["A1"].alignment = center
    ws["H1"].alignment = center

    ws["A3"] = "임금산정기간"
    ws.merge_cells("B3:C3")
    ws["B3"] = ledger["period_label"]
    ws.merge_cells("L3:O3")
    ws["L3"] = ledger["company_name"]
    for cell in ("A3", "B3", "L3"):
        ws[cell].font = bold
        ws[cell].alignment = center

    headers = {
        "A4": "인적사항",
        "C4": "임금계산기초사항",
        "F4": "지급내역",
        "J4": "총급여액",
        "K4": "공제내역",
        "O4": "차감수령액",
        "A5": "순번",
        "B5": "성명",
        "C5": "근로일수",
        "D5": "기본근로시간수",
        "E5": "연장근로시간수",
        "F5": "기본급",
        "G5": "시간외근로수당",
        "H5": "휴일수당",
        "I5": "연차수당",
        "K5": "소득세",
        "L5": "국민연금",
        "M5": "연말정산환수",
        "N5": "공제합계",
        "A6": "소속",
        "B6": "입사일",
        "C6": "휴일근로시간수",
        "D6": "야간근로시간수",
        "E6": "시급",
        "F6": "야간근로수당",
        "G6": "특근수당",
        "H6": "인센티브",
        "I6": "근태공제",
        "K6": "주민세",
        "L6": "고용보험",
        "M6": "보험료정산",
        "A7": "주민번호",
        "C7": "가산근로산정시간",
        "D7": "추가부양가족수",
        "F7": "차량지원금",
        "G7": "식대",
        "H7": "정산수당",
        "I7": "직책·상여",
        "K7": "건강보험",
        "L7": "장기요양",
        "M7": "기지급액",
    }
    for coord, value in headers.items():
        ws[coord] = value
    merges = ("A4:B4", "C4:E4", "F4:I4", "K4:N4", "A7:B7", "J4:J7", "O4:O7")
    for ref in merges:
        ws.merge_cells(ref)
    for row in ws.iter_rows(min_row=4, max_row=7, min_col=1, max_col=15):
        for cell in row:
            cell.font = bold
            cell.fill = header_fill
            cell.alignment = center
            cell.border = thin

    money_cols = set("FGHIJKLMNO")
    start = 8
    for index, line in enumerate(ledger["lines"]):
        row = start + index * 3
        values = {
            row: {
                "A": line["seq"],
                "B": line["employee_name"],
                "C": line["work_days"],
                "D": line["base_hours"],
                "E": line["overtime_hours"],
                "F": line["base_pay"],
                "G": line["overtime_pay"],
                "H": line["holiday_pay"],
                "I": line["annual_leave_pay"],
                "J": line["gross_pay"],
                "K": line["income_tax"],
                "L": line["pension"],
                "M": line["year_end_tax"],
                "N": line["deduction_total"],
                "O": line["net_pay"],
            },
            row + 1: {
                "A": line["affiliation"],
                "B": line["hire_date"],
                "C": line["holiday_hours"],
                "D": line["night_hours"],
                "E": line["hourly"],
                "F": line["night_pay"],
                "G": line["special_pay"],
                "H": line["incentive_pay"],
                "I": line["attendance_deduction"],
                "K": line["local_tax"],
                "L": line["employment"],
                "M": line["insurance_adjust"],
            },
            row + 2: {
                "A": line["resident_id"],
                "C": line["extra_hours"],
                "D": 0,
                "F": line["vehicle_allowance"],
                "G": line["meal_allowance"],
                "H": line["settlement_pay"],
                "I": line["position_allowance"] + line["bonus_pay"],
                "K": line["health"],
                "L": line["care"],
                "M": line["prepaid"],
            },
        }
        for row_no, cols in values.items():
            for col, value in cols.items():
                cell = ws[f"{col}{row_no}"]
                cell.value = value
                cell.font = font
                cell.alignment = center if col != "A" or row_no == row else left
                cell.border = thin
                if col in money_cols and isinstance(value, (int, float)):
                    cell.number_format = "#,##0"
        for col in "ABCDEFGHIJKLMNO":
            for offset in range(3):
                cell = ws[f"{col}{row + offset}"]
                cell.border = thin
                cell.font = font
        ws.merge_cells(start_row=row, start_column=10, end_row=row + 2, end_column=10)
        ws.merge_cells(start_row=row, start_column=14, end_row=row + 2, end_column=14)
        ws.merge_cells(start_row=row, start_column=15, end_row=row + 2, end_column=15)

    total_row = start + len(ledger["lines"]) * 3
    ws.merge_cells(start_row=total_row, start_column=1, end_row=total_row + 2, end_column=2)
    ws[f"A{total_row}"] = "합계"
    totals = ledger["totals"]
    total_values = {
        total_row: {
            "F": totals["base_pay"],
            "G": totals["overtime_pay"],
            "H": totals["holiday_pay"],
            "I": totals["annual_leave_pay"],
            "J": totals["gross_pay"],
            "K": totals["income_tax"],
            "L": totals["pension"],
            "M": totals["year_end_tax"],
            "N": totals["deduction_total"],
            "O": totals["net_pay"],
        },
        total_row + 1: {
            "F": totals["night_pay"],
            "G": totals["special_pay"],
            "H": totals["incentive_pay"],
            "I": totals["attendance_deduction"],
            "K": totals["local_tax"],
            "L": totals["employment"],
            "M": totals["insurance_adjust"],
        },
        total_row + 2: {
            "F": totals["vehicle_allowance"],
            "G": totals["meal_allowance"],
            "H": totals["settlement_pay"],
            "I": totals["position_allowance"] + totals["bonus_pay"],
            "K": totals["health"],
            "L": totals["care"],
            "M": totals["prepaid"],
        },
    }
    for row_no, cols in total_values.items():
        for col, value in cols.items():
            cell = ws[f"{col}{row_no}"]
            cell.value = value
            cell.number_format = "#,##0"
    for row_no in range(total_row, total_row + 3):
        for col in range(1, 16):
            cell = ws.cell(row_no, col)
            cell.font = bold
            cell.fill = total_fill
            cell.alignment = center
            cell.border = thin
    ws.merge_cells(start_row=total_row, start_column=10, end_row=total_row + 2, end_column=10)
    ws.merge_cells(start_row=total_row, start_column=14, end_row=total_row + 2, end_column=14)
    ws.merge_cells(start_row=total_row, start_column=15, end_row=total_row + 2, end_column=15)

    widths = {
        "A": 16, "B": 14, "C": 14, "D": 14, "E": 14,
        "F": 14, "G": 14, "H": 12, "I": 12, "J": 14,
        "K": 12, "L": 12, "M": 12, "N": 14, "O": 14,
    }
    for col, width in widths.items():
        ws.column_dimensions[col].width = width
    ws.row_dimensions[1].height = 22
    ws.page_setup.orientation = "landscape"
    ws.page_setup.paperSize = ws.PAPERSIZE_A4
    ws.print_title_rows = "1:7"
    ws.page_setup.horizontalCentered = True
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.oddFooter.center.text = "근로계약 급여를 기준으로 만든 급여대장"
    last = total_row + 2
    ws.print_area = f"A1:O{last}"
    ws.freeze_panes = "A8"
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 1

    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _formula(cell) -> bool:
    return isinstance(cell.value, str) and cell.value.startswith("=")


def _fill_cell(cell, value) -> None:
    if _formula(cell):
        return
    cell.value = value


def _safe_sheet_title(affiliation: str, name: str, taken: set[str]) -> str:
    base = " ".join(part for part in ((affiliation or "").strip(), (name or "").strip()) if part) or "직원"
    base = "".join(ch for ch in base if ch not in r":\/?*[]")[:31] or "직원"
    title = base
    index = 2
    while title in taken or title in SKIP_SHEETS:
        suffix = f" {index}"
        title = f"{base[:31 - len(suffix)]}{suffix}"
        index += 1
    return title


def _person_sheets(book) -> dict[str, object]:
    found = {}
    for sheet_name in book.sheetnames:
        if sheet_name in SKIP_SHEETS:
            continue
        ws = book[sheet_name]
        name = _text(ws["B3"].value)
        if name:
            found[name] = ws
    return found


def _fill_person_sheet(ws, line: dict, company: str) -> None:
    _fill_cell(ws["B3"], (line.get("employee_name") or "").strip())
    if company:
        _fill_cell(ws["D3"], company)
    if line.get("affiliation"):
        _fill_cell(ws["B5"], line["affiliation"])
    if line.get("resident_id"):
        _fill_cell(ws["B6"], line["resident_id"])
    hire = line.get("hire_date") or ""
    if hire and not _formula(ws["B9"]):
        try:
            ws["B9"] = datetime.strptime(str(hire)[:10], "%Y-%m-%d")
        except ValueError:
            ws["B9"] = hire
    _fill_cell(ws["H20"], int(line.get("net_pay") or 0))
    _fill_cell(ws["D20"], int(line.get("vehicle_allowance") or 0))
    _fill_cell(ws["E20"], int(line.get("meal_allowance") or 0))
    _fill_cell(ws["E24"], int(line.get("income_tax") or 0))
    _fill_cell(ws["B24"], int(line.get("pension") or 0))
    _fill_cell(ws["B13"], line.get("base_hours") or 0)
    _fill_cell(ws["C13"], line.get("overtime_hours") or 0)
    _fill_cell(ws["D13"], line.get("holiday_hours") or 0)
    _fill_cell(ws["E13"], line.get("night_hours") or 0)
    _fill_cell(ws["F13"], line.get("work_days") or "만근")
    _fill_cell(ws["I33"], int(line.get("position_allowance") or 0))
    _fill_cell(ws["I39"], int(line.get("annual_leave_pay") or 0))
    _fill_cell(ws["H40"], int(line.get("incentive_pay") or 0))
    _fill_cell(ws["G33"], int(line.get("special_pay") or 0))
    _fill_cell(ws["M39"], int(line.get("year_end_tax") or 0))
    _fill_cell(ws["M40"], int(line.get("insurance_adjust") or 0))
    _fill_cell(ws["M41"], int(line.get("prepaid") or 0))
    if not _formula(ws["I40"]):
        _fill_cell(ws["I40"], int(line.get("attendance_deduction") or 0))
    elif not _formula(ws["H33"]):
        _fill_cell(ws["H33"], int(line.get("attendance_deduction") or 0))
    _fill_cell(ws["H41"], int(line.get("bonus_pay") or 0) or int(line.get("settlement_pay") or 0))


def _apply_style(cell, snapshot: dict) -> None:
    cell.font = copy(snapshot["font"])
    cell.border = copy(snapshot["border"])
    cell.fill = copy(snapshot["fill"])
    cell.alignment = copy(snapshot["alignment"])
    cell.number_format = snapshot["number_format"]


def _row_style(ws, row: int) -> list[dict]:
    return [
        {
            "font": copy(ws.cell(row, col).font),
            "border": copy(ws.cell(row, col).border),
            "fill": copy(ws.cell(row, col).fill),
            "alignment": copy(ws.cell(row, col).alignment),
            "number_format": ws.cell(row, col).number_format,
        }
        for col in range(1, 16)
    ]


def _unmerge_from(ws, min_row: int) -> None:
    for ref in [str(rng) for rng in ws.merged_cells.ranges if rng.min_row >= min_row]:
        ws.unmerge_cells(ref)


def _amount(line: dict, key: str) -> int:
    try:
        return int(round(float(line.get(key) or 0)))
    except (TypeError, ValueError):
        return 0


def _hours(line: dict, key: str):
    try:
        value = float(line.get(key) or 0)
    except (TypeError, ValueError):
        return 0
    if value == int(value):
        return int(value)
    return value


def _hire_value(value):
    text = str(value or "")[:10]
    try:
        return datetime.strptime(text, "%Y-%m-%d")
    except ValueError:
        return value or None


def _set_value(cell, value) -> None:
    from openpyxl.cell.cell import MergedCell
    if isinstance(cell, MergedCell):
        return
    cell.value = value


def _mask_rrn(value: str) -> str:
    text = (value or "").strip()
    if len(text) >= 8:
        return f"{text[:8]}******"
    return text


def _ledger_rows(line: dict, seq: int) -> list[dict[int, object]]:
    extra = _amount(line, "incentive_pay") + _amount(line, "special_pay")
    return [
        {
            1: seq,
            2: (line.get("employee_name") or "").strip(),
            3: line.get("work_days") or "",
            4: _hours(line, "base_hours"),
            5: _hours(line, "overtime_hours"),
            6: _amount(line, "base_pay"),
            7: _amount(line, "overtime_pay"),
            8: _amount(line, "holiday_pay"),
            9: _amount(line, "annual_leave_pay"),
            10: _amount(line, "gross_pay"),
            11: _amount(line, "income_tax"),
            12: _amount(line, "pension"),
            13: _amount(line, "year_end_tax"),
            14: _amount(line, "deduction_total"),
            15: _amount(line, "net_pay"),
        },
        {
            1: line.get("affiliation") or "",
            2: _hire_value(line.get("hire_date")),
            3: _hours(line, "holiday_hours"),
            4: _hours(line, "night_hours"),
            5: _hours(line, "hourly"),
            6: _amount(line, "night_pay"),
            7: _amount(line, "position_allowance"),
            8: extra,
            9: _amount(line, "attendance_deduction"),
            11: _amount(line, "local_tax"),
            12: _amount(line, "employment"),
            13: _amount(line, "insurance_adjust"),
        },
        {
            1: line.get("resident_id") or "",
            3: _hours(line, "extra_hours"),
            6: _amount(line, "vehicle_allowance"),
            7: _amount(line, "meal_allowance"),
            8: _amount(line, "settlement_pay"),
            9: _amount(line, "bonus_pay"),
            11: _amount(line, "health"),
            12: _amount(line, "care"),
            13: _amount(line, "prepaid"),
        },
    ]


def _write_person_sheet_values(ws, line: dict) -> None:
    """개인 시트의 급여칸은 수식 대신 대장 금액을 적는다. 0으로 나누거나 빈 수식이 남지 않는다."""
    deductions = (
        _amount(line, "pension")
        + _amount(line, "health")
        + _amount(line, "care")
        + _amount(line, "income_tax")
        + _amount(line, "local_tax")
        + _amount(line, "employment")
    )
    known = {
        "B13": _hours(line, "base_hours"),
        "C13": _hours(line, "overtime_hours"),
        "D13": _hours(line, "holiday_hours"),
        "E13": _hours(line, "night_hours"),
        "F13": line.get("work_days") or "",
        "H20": _amount(line, "net_pay"),
        "D20": _amount(line, "vehicle_allowance"),
        "E20": _amount(line, "meal_allowance"),
        "B24": _amount(line, "pension"),
        "C24": _amount(line, "health"),
        "D24": _amount(line, "care"),
        "E24": _amount(line, "income_tax"),
        "F24": _amount(line, "local_tax"),
        "G24": _amount(line, "employment"),
        "H24": deductions,
        "I31": _hours(line, "hourly"),
        "H31": _amount(line, "holiday_pay"),
        "I33": _amount(line, "position_allowance"),
        "H40": _amount(line, "incentive_pay") + _amount(line, "special_pay"),
        "I39": _amount(line, "annual_leave_pay"),
        "H41": _amount(line, "bonus_pay") or _amount(line, "settlement_pay"),
        "M39": _amount(line, "year_end_tax"),
        "M40": _amount(line, "insurance_adjust"),
        "M41": _amount(line, "prepaid"),
    }
    for coord, value in known.items():
        _set_value(ws[coord], value)
    for offset, cols in enumerate(_ledger_rows(line, int(line.get("seq") or 1))):
        for col, value in cols.items():
            _set_value(ws.cell(39 + offset, col), value)


def _write_person_block(ws, start: int, line: dict, seq: int, styles: list[list[dict]]) -> None:
    rows = _ledger_rows(line, seq)
    for offset in range(3):
        row = start + offset
        for col in range(1, 16):
            cell = ws.cell(row, col)
            _apply_style(cell, styles[offset][col - 1])
            _set_value(cell, rows[offset].get(col))
    ws.merge_cells(start_row=start, start_column=10, end_row=start + 2, end_column=10)
    ws.merge_cells(start_row=start, start_column=14, end_row=start + 2, end_column=14)
    ws.merge_cells(start_row=start, start_column=15, end_row=start + 2, end_column=15)
    ws.merge_cells(start_row=start + 2, start_column=1, end_row=start + 2, end_column=2)


def _write_total_block(ws, start: int, lines: list[dict], styles: list[list[dict]]) -> None:
    def total(key: str) -> int:
        return sum(_amount(line, key) for line in lines)

    extra = sum(_amount(line, "incentive_pay") + _amount(line, "special_pay") for line in lines)
    rows = [
        {
            1: "합계",
            6: total("base_pay"),
            7: total("overtime_pay"),
            8: total("holiday_pay"),
            9: total("annual_leave_pay"),
            10: total("gross_pay"),
            11: total("income_tax"),
            12: total("pension"),
            13: total("year_end_tax"),
            14: total("deduction_total"),
            15: total("net_pay"),
        },
        {
            6: total("night_pay"),
            7: total("position_allowance"),
            8: extra,
            9: total("attendance_deduction"),
            11: total("local_tax"),
            12: total("employment"),
            13: total("insurance_adjust"),
        },
        {
            6: total("vehicle_allowance"),
            7: total("meal_allowance"),
            8: total("settlement_pay"),
            9: total("bonus_pay"),
            11: total("health"),
            12: total("care"),
            13: total("prepaid"),
        },
    ]
    for offset in range(3):
        row = start + offset
        for col in range(1, 16):
            cell = ws.cell(row, col)
            _apply_style(cell, styles[offset][col - 1])
            _set_value(cell, rows[offset].get(col))
    ws.merge_cells(start_row=start, start_column=1, end_row=start + 2, end_column=2)
    ws.merge_cells(start_row=start, start_column=10, end_row=start + 2, end_column=10)
    ws.merge_cells(start_row=start, start_column=14, end_row=start + 2, end_column=14)
    ws.merge_cells(start_row=start, start_column=15, end_row=start + 2, end_column=15)


def _rewrite_summary(ws, lines: list[dict]) -> None:
    person_styles = [_row_style(ws, row) for row in (8, 9, 10)]
    total_styles = [_row_style(ws, row) for row in (32, 33, 34)]
    _unmerge_from(ws, 8)
    for row in range(8, 80):
        for col in range(1, 16):
            ws.cell(row, col).value = None
    for index, line in enumerate(lines):
        _write_person_block(ws, 8 + index * 3, line, index + 1, person_styles)
    reserved = max(8, len(lines))
    total_row = 8 + reserved * 3
    _write_total_block(ws, total_row, lines, total_styles)
    last = total_row + 2
    ws.print_area = f"A1:O{last}"
    for row in range(8, last + 1):
        ws.row_dimensions[row].height = 18


def _fill_receipt_names(ws, names: list[str]) -> None:
    for index in range(20):
        cell = ws.cell(4 + index, 2)
        cell.value = names[index] if index < len(names) else None


def _write_slip_values(ws, lines: list[dict], company: str, period: str, year: int, month: int) -> None:
    """급여명세서 보이는 칸에 금액·성명을 값으로 적는다."""
    when = datetime(year, month, 1)
    for index, line in enumerate(lines):
        start = 1 + index * 22
        extra = _amount(line, "incentive_pay") + _amount(line, "special_pay")
        values = {
            (0, 1): when,
            (0, 4): "급여명세서",
            (1, 1): company,
            (1, 2): "임금산정기간",
            (1, 3): period,
            (1, 6): "지급일 ",
            (1, 7): "매달  15일",
            (2, 1): "성명",
            (2, 2): (line.get("employee_name") or "").strip(),
            (2, 3): "주민번호",
            (2, 4): _mask_rrn(line.get("resident_id") or ""),
            (2, 6): "직무",
            (2, 7): line.get("affiliation") or "",
            (3, 5): "통상시급",
            (3, 7): _hours(line, "hourly"),
            (4, 1): "지급액",
            (4, 3): "공제액",
            (4, 5): "산출근거",
            (5, 1): "기본급",
            (5, 2): _amount(line, "base_pay"),
            (5, 3): "소득세",
            (5, 4): _amount(line, "income_tax"),
            (5, 5): "기초자료",
            (5, 6): "총근로일수 ",
            (5, 8): line.get("work_days") or "",
            (6, 1): "시간외근로수당",
            (6, 2): _amount(line, "overtime_pay"),
            (6, 3): "주민세",
            (6, 4): _amount(line, "local_tax"),
            (6, 6): "기본근로시간수",
            (6, 8): _hours(line, "base_hours"),
            (7, 1): "휴일수당",
            (7, 2): _amount(line, "holiday_pay"),
            (7, 3): "건강보험",
            (7, 4): _amount(line, "health"),
            (7, 6): "연장근로시간수 ",
            (7, 8): _hours(line, "overtime_hours"),
            (8, 1): "야간근로수당",
            (8, 2): _amount(line, "night_pay"),
            (8, 3): "국민연금",
            (8, 4): _amount(line, "pension"),
            (8, 6): "휴일근로시간수",
            (8, 8): _hours(line, "holiday_hours"),
            (9, 1): "직책수당",
            (9, 2): _amount(line, "position_allowance"),
            (9, 3): "고용보험",
            (9, 4): _amount(line, "employment"),
            (9, 6): "야간근로시간수",
            (9, 8): _hours(line, "night_hours"),
            (10, 1): "특근수당",
            (10, 2): extra,
            (10, 3): "장기요양",
            (10, 4): _amount(line, "care"),
            (11, 1): "차량지원금",
            (11, 2): _amount(line, "vehicle_allowance"),
            (11, 3): "연말정산환수",
            (11, 4): _amount(line, "year_end_tax"),
            (12, 1): "식대",
            (12, 2): _amount(line, "meal_allowance"),
            (12, 3): "보험료정산",
            (12, 4): _amount(line, "insurance_adjust"),
            (13, 1): "정산수당",
            (13, 2): _amount(line, "settlement_pay"),
            (13, 3): "기지급액",
            (13, 4): _amount(line, "prepaid"),
            (14, 1): "연차수당",
            (14, 2): _amount(line, "annual_leave_pay"),
            (15, 1): "근태공제",
            (15, 2): _amount(line, "attendance_deduction"),
            (16, 1): "상여금",
            (16, 2): _amount(line, "bonus_pay"),
            (17, 2): 0,
            (18, 2): 0,
            (19, 1): "지급 합계",
            (19, 2): _amount(line, "gross_pay"),
            (19, 3): "공제계",
            (19, 4): _amount(line, "deduction_total"),
            (19, 6): _amount(line, "net_pay"),
            (21, 1): "귀하의 노고에 감사드립니다.",
        }
        for (offset, col), value in values.items():
            _set_value(ws.cell(start + offset, col), value)


def _clear_formula_errors(book) -> None:
    for ws in book.worksheets:
        for row in ws.iter_rows():
            for cell in row:
                value = cell.value
                if isinstance(value, str) and ("#REF!" in value or "#DIV/0!" in value or "#VALUE!" in value or "#N/A" in value or "#NAME?" in value):
                    _set_value(cell, None)


def _extend_statement_slots(ws, count: int) -> None:
    if count <= 8:
        return
    for index in range(8, count):
        ledger_row = 8 + index * 3
        src = 1 + (index - 1) * 3
        dest = 1 + index * 3
        for offset in range(3):
            for col in range(31, 45):
                sample = ws.cell(src + offset, col).value
                if not isinstance(sample, str) or "급여대장!" not in sample:
                    continue
                old_row = 8 + (index - 1) * 3 + offset
                ws.cell(dest + offset, col).value = sample.replace(f"!A{old_row}", f"!A{ledger_row + offset}").replace(
                    f"!B{old_row}", f"!B{ledger_row + offset}"
                ).replace(f"!C{old_row}", f"!C{ledger_row + offset}").replace(
                    f"!D{old_row}", f"!D{ledger_row + offset}"
                ).replace(f"!E{old_row}", f"!E{ledger_row + offset}").replace(
                    f"!F{old_row}", f"!F{ledger_row + offset}"
                ).replace(f"!G{old_row}", f"!G{ledger_row + offset}").replace(
                    f"!H{old_row}", f"!H{ledger_row + offset}"
                ).replace(f"!I{old_row}", f"!I{ledger_row + offset}").replace(
                    f"!J{old_row}", f"!J{ledger_row + offset}"
                ).replace(f"!K{old_row}", f"!K{ledger_row + offset}").replace(
                    f"!L{old_row}", f"!L{ledger_row + offset}"
                ).replace(f"!M{old_row}", f"!M{ledger_row + offset}").replace(
                    f"!N{old_row}", f"!N{ledger_row + offset}"
                )


def fill_official_xlsx(ledger: dict) -> bytes:
    """10월 급여대장 엑셀 양식에 그달 인원·금액을 넣어 노무사 전달용으로 만든다."""
    if not TEMPLATE_PATH.is_file():
        return render_payroll_xlsx(ledger)
    year = int(ledger["year"])
    month = int(ledger["month"])
    last = calendar.monthrange(year, month)[1]
    book = load_workbook(TEMPLATE_PATH)
    company = ledger.get("company_name") or "틸리언"
    lines = [line for line in (ledger.get("lines") or []) if (line.get("employee_name") or "").strip()]
    by_name = _person_sheets(book)
    prototype = None
    for sheet_name in book.sheetnames:
        if sheet_name not in SKIP_SHEETS:
            prototype = book[sheet_name]
            if _formula(book[sheet_name]["B24"]):
                break
    if prototype is None:
        return render_payroll_xlsx(ledger)
    used = []
    taken = set(book.sheetnames)
    for line in lines:
        name = (line.get("employee_name") or "").strip()
        ws = by_name.get(name)
        if ws is None:
            ws = book.copy_worksheet(prototype)
            title = _safe_sheet_title(line.get("affiliation") or "", name, taken)
            ws.title = title
            taken.add(title)
            by_name[name] = ws
        _fill_person_sheet(ws, line, company)
        _write_person_sheet_values(ws, line)
        used.append(ws.title)
    keep = set(used)
    for sheet_name in list(book.sheetnames):
        if sheet_name in SKIP_SHEETS or sheet_name in keep:
            continue
        del book[sheet_name]
    desired = used + [name for name in ("급여대장", "급여명세서", "2023년 조견표", "급여명세서 수령 확인") if name in book.sheetnames]
    for index, title in enumerate(desired):
        current = book.sheetnames.index(title)
        if current != index:
            book.move_sheet(book[title], offset=index - current)
    summary = book["급여대장"]
    summary["A1"] = datetime(year, month, 1)
    summary["B3"] = ledger.get("period_label") or f"{year}.{month:02d}.01~{year}.{month:02d}.{last:02d}"
    summary["L3"] = company
    _rewrite_summary(summary, lines)
    if "급여명세서 수령 확인" in book.sheetnames:
        _fill_receipt_names(book["급여명세서 수령 확인"], [line["employee_name"].strip() for line in lines])
    if "급여명세서" in book.sheetnames:
        _extend_statement_slots(book["급여명세서"], len(used))
        _write_slip_values(
            book["급여명세서"],
            lines,
            company,
            ledger.get("period_label") or f"{year}.{month:02d}.01~{year}.{month:02d}.{last:02d}",
            year,
            month,
        )
    _clear_formula_errors(book)
    buf = BytesIO()
    book.save(buf)
    return buf.getvalue()
