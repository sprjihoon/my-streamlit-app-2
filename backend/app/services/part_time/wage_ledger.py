"""노무사 전달 잡급대장. 주신 잡급대장 시트만 채우고 급여명세서 탭은 넣지 않는다."""
from __future__ import annotations

import calendar
from datetime import date
from io import BytesIO
from pathlib import Path

from openpyxl import load_workbook

_TEMPLATE = Path(__file__).resolve().parents[2] / "assets" / "part_time_wage_ledger_template.xlsx"
_SHEET = "잡급대장1~10"
_SLOTS = 20
_FIRST_ROW = 6
_JOB_CODE = 28


def _number(value) -> float | int:
    number = float(value or 0)
    if abs(number - round(number)) < 1e-9:
        return int(round(number))
    return round(number, 2)


def _won(value) -> int | None:
    amount = int(value or 0)
    return amount or None


def _set_plain(cell, value) -> None:
    if isinstance(cell.value, str) and cell.value.startswith("="):
        return
    cell.value = value


def _clear_slot(ws, row: int) -> None:
    _set_plain(ws.cell(row, 2), None)
    _set_plain(ws.cell(row, 3), None)
    for col in range(5, 20):
        _set_plain(ws.cell(row, col), None)
    for col in range(5, 21):
        _set_plain(ws.cell(row + 1, col), None)
    for coord in ((row, 24), (row, 25), (row, 26), (row, 27), (row, 34), (row, 40), (row + 1, 31), (row + 1, 32), (row + 1, 34)):
        _set_plain(ws.cell(*coord), None)


def _ensure_formulas(ws, row: int) -> None:
    nxt = row + 1
    ws.cell(row, 21).value = f"=SUM(E{row}:T{nxt})"
    ws.cell(row, 23).value = f"=AL{row}"
    ws.cell(row, 28).value = f"=X{row}+Y{row}+Z{row}+AA{row}"
    ws.cell(row, 29).value = f"=W{row}-AB{row}"
    ws.cell(row, 38).value = f"=(AH{row}+AH{nxt})*AF{nxt}"
    ws.cell(row, 39).value = f"=ROUNDDOWN(W{row}*1,-3)"
    labels = {
        (row, 30): "직종코드",
        (row, 31): _JOB_CODE,
        (row, 32): "시급",
        (row, 33): "기본근무시간",
        (nxt, 30): "근무시간",
        (nxt, 33): "주휴시간",
    }
    for (label_row, col), text in labels.items():
        cell = ws.cell(label_row, col)
        if cell.value in (None, ""):
            cell.value = text


def _fill_slot(ws, row: int, person: dict) -> None:
    _clear_slot(ws, row)
    _ensure_formulas(ws, row)
    ws.cell(row, 2).value = person.get("name") or ""
    ws.cell(row, 3).value = person.get("resident_id") or ""
    hours_by_day = person.get("hours_by_day") or {}
    for day, hours in hours_by_day.items():
        if _number(hours) <= 0:
            continue
        day_no = int(day)
        if day_no < 1 or day_no > 31:
            continue
        if day_no <= 15:
            ws.cell(row, 4 + day_no).value = 1
        else:
            ws.cell(row + 1, 4 + day_no - 15).value = 1
    basic = _number(person.get("basic_hours"))
    holiday = _number(person.get("weekly_holiday_hours"))
    days = sum(1 for hours in hours_by_day.values() if _number(hours) > 0)
    ws.cell(row, 34).value = basic
    ws.cell(row + 1, 34).value = holiday
    ws.cell(row + 1, 32).value = int(person.get("hourly_wage") or 0)
    if days:
        ws.cell(row + 1, 31).value = _number(float(person.get("basic_hours") or 0) / days)
    ws.cell(row, 24).value = _won(person.get("pension"))
    ws.cell(row, 25).value = _won(person.get("employment_insurance"))
    ws.cell(row, 26).value = _won(person.get("health"))
    ws.cell(row, 27).value = _won(person.get("care"))


def render_part_time_wage_ledger_xlsx(year: int, month: int, company: dict, people: list[dict]) -> bytes:
    book = load_workbook(_TEMPLATE)
    if "일용직급여명세서1" in book.sheetnames:
        del book["일용직급여명세서1"]
    sheet = book[_SHEET]
    sheet["C1"] = (company or {}).get("company_name") or "틸리언"
    sheet["D1"] = date(year, month, 1)
    last = calendar.monthrange(year, month)[1]
    sheet["W2"] = f"{year}.{month:02d}.01~{year}.{month:02d}.{last:02d}"
    chosen = list(people or [])[:_SLOTS]
    for index in range(_SLOTS):
        row = _FIRST_ROW + index * 2
        if index < len(chosen):
            _fill_slot(sheet, row, chosen[index])
            sheet.cell(row, 1).value = index + 1
        else:
            _clear_slot(sheet, row)
    buffer = BytesIO()
    book.save(buffer)
    return buffer.getvalue()
