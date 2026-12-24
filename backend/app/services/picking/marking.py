"""합포장 송장에 서버가 순번을 부여하고, 출력된 시작·끝 번호로 빈을 배정한다.

단건 송장은 마킹하지 않는다. 이미 찍힌 번호는 다시 바꾸지 않는다.
"""
from __future__ import annotations

import sqlite3

from backend.app.services.picking.batch_planner import (
    OrderLine,
    assign_bin_numbers,
    group_invoices,
    is_single_invoice,
)
from backend.app.services.picking.print_job import missing_pdf_invoices

MAX_CART_BINS = 60


def _has_pdf(con: sqlite3.Connection, invoice_no: str) -> bool:
    row = con.execute(
        "SELECT 1 FROM wh_pdf_page WHERE invoice_no = ? LIMIT 1",
        (invoice_no,),
    ).fetchone()
    return bool(row)


def combo_invoices(lines: list[OrderLine]):
    invoices = group_invoices(lines)
    return [inv for inv in invoices if not is_single_invoice(inv.lines)]


def assign_combo_marks(con: sqlite3.Connection, lines: list[OrderLine]) -> dict:
    """미마킹 합포장에 이어서 번호를 붙인다. PDF가 없는 합포장은 건너뛴다."""
    existing = {
        row[0]: int(row[1])
        for row in con.execute("SELECT invoice_no, mark_no FROM wh_order WHERE mark_no IS NOT NULL")
        if row[1] is not None
    }
    next_mark = (max(existing.values()) if existing else 0) + 1
    combos = combo_invoices(lines)
    unmarked = [inv for inv in combos if inv.invoice_no not in existing]
    skipped_pdf = []
    ready = []
    for inv in unmarked:
        if _has_pdf(con, inv.invoice_no):
            ready.append(inv)
        else:
            skipped_pdf.append(inv.invoice_no)

    numbered = assign_bin_numbers(ready)
    assigned = []
    for _, inv in numbered:
        con.execute("UPDATE wh_order SET mark_no = ? WHERE invoice_no = ?", (next_mark, inv.invoice_no))
        assigned.append({"invoiceNo": inv.invoice_no, "markNo": next_mark, "urgent": inv.urgent})
        next_mark += 1

    summary = mark_summary(con)
    summary.update(
        {
            "assigned": assigned,
            "assignedCount": len(assigned),
            "skippedNoPdf": skipped_pdf,
        }
    )
    return summary


def mark_summary(con: sqlite3.Connection) -> dict:
    marked_open = con.execute(
        """
        SELECT COUNT(*), MIN(mark_no), MAX(mark_no)
        FROM wh_order
        WHERE status = 'open' AND mark_no IS NOT NULL
        """
    ).fetchone()
    unmarked_combo = 0
    rows = con.execute(
        """
        SELECT o.invoice_no, COUNT(DISTINCT l.sku) AS skus, COALESCE(SUM(l.qty), 0) AS qty
        FROM wh_order o
        LEFT JOIN wh_order_line l ON l.invoice_no = o.invoice_no
        WHERE o.status = 'open' AND o.mark_no IS NULL
        GROUP BY o.invoice_no
        """
    ).fetchall()
    for row in rows:
        if not (int(row[1] or 0) == 1 and int(row[2] or 0) == 1):
            unmarked_combo += 1
    return {
        "markedOpen": int(marked_open[0] or 0),
        "markMin": int(marked_open[1]) if marked_open[1] is not None else None,
        "markMax": int(marked_open[2]) if marked_open[2] is not None else None,
        "unmarkedCombo": unmarked_combo,
    }


def invoices_for_mark_range(
    con: sqlite3.Connection,
    start: int,
    end: int,
    *,
    max_count: int | None = MAX_CART_BINS,
) -> list[dict]:
    if start < 1 or end < start:
        raise ValueError("시작번호와 끝번호를 확인하세요.")
    if max_count is not None and end - start + 1 > max_count:
        raise ValueError(f"한 번에 사용할 수 있는 빈은 최대 {max_count}개입니다.")
    rows = con.execute(
        """
        SELECT invoice_no, mark_no, status, urgent
        FROM wh_order
        WHERE mark_no BETWEEN ? AND ?
        ORDER BY mark_no
        """,
        (start, end),
    ).fetchall()
    found = {int(row[1]): row for row in rows}
    missing = [no for no in range(start, end + 1) if no not in found]
    if missing:
        shown = ", ".join(str(no) for no in missing[:8])
        raise ValueError(f"마킹되지 않은 번호가 있습니다: {shown}")
    blocked = [int(row[1]) for row in rows if row[2] != "open"]
    if blocked:
        shown = ", ".join(str(no) for no in blocked[:8])
        raise ValueError(f"이미 배정된 번호가 있습니다: {shown}")
    invoices = [
        {"invoiceNo": row[0], "markNo": int(row[1]), "urgent": bool(row[3]), "bin": int(row[1]) - start + 1}
        for row in rows
    ]
    missing_pdf = missing_pdf_invoices(con, [item["invoiceNo"] for item in invoices])
    if missing_pdf:
        raise ValueError(f"합포장 송장 PDF가 없습니다: {', '.join(missing_pdf[:5])}")
    singles = []
    for item in invoices:
        stats = con.execute(
            """
            SELECT COUNT(DISTINCT sku), COALESCE(SUM(qty), 0)
            FROM wh_order_line
            WHERE invoice_no = ?
            """,
            (item["invoiceNo"],),
        ).fetchone()
        if stats and int(stats[0] or 0) == 1 and int(stats[1] or 0) == 1:
            singles.append(item["invoiceNo"])
    if singles:
        raise ValueError(f"단건 송장은 출력하지 않습니다: {', '.join(singles[:5])}")
    return invoices
