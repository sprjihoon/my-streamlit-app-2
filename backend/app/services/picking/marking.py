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
MARK_RANGE_SIZE = 30


def mark_ranges(mark_min: int | None, mark_max: int | None, size: int = MARK_RANGE_SIZE) -> list[dict]:
    if mark_min is None or mark_max is None or mark_max < mark_min:
        return []
    ranges = []
    start = int(mark_min)
    last = int(mark_max)
    while start <= last:
        end = min(last, start + size - 1)
        ranges.append({"startNo": start, "endNo": end, "count": end - start + 1})
        start = end + 1
    return ranges


def _has_pdf(con: sqlite3.Connection, invoice_no: str) -> bool:
    row = con.execute(
        "SELECT 1 FROM wh_pdf_page WHERE invoice_no = ? LIMIT 1",
        (invoice_no,),
    ).fetchone()
    return bool(row)


def combo_invoices(lines: list[OrderLine]):
    invoices = group_invoices(lines)
    return [inv for inv in invoices if not is_single_invoice(inv.lines)]


def latest_pdf_file_ids(con: sqlite3.Connection) -> dict[str, int]:
    rows = con.execute(
        """
        SELECT p.invoice_no, p.file_id
        FROM wh_pdf_page p
        JOIN (
            SELECT invoice_no, MAX(id) AS max_id
            FROM wh_pdf_page
            WHERE invoice_no IS NOT NULL AND invoice_no != ''
            GROUP BY invoice_no
        ) latest ON latest.max_id = p.id
        """
    ).fetchall()
    return {row[0]: int(row[1]) for row in rows}


def scoped_invoice_nos(
    con: sqlite3.Connection,
    *,
    pdf_file_id: int | None = None,
    vendor_name: str | None = None,
) -> set[str] | None:
    """PDF 차수나 업체명으로 인쇄 대상을 고른다. 둘 다 없으면 전체."""
    vendor = (vendor_name or "").strip()
    if pdf_file_id is None and not vendor:
        return None
    invoices = {row[0] for row in con.execute("SELECT invoice_no FROM wh_order")}
    if pdf_file_id is not None:
        latest = latest_pdf_file_ids(con)
        invoices = {invoice for invoice, file_id in latest.items() if file_id == int(pdf_file_id)}
    if vendor:
        named = {
            row[0]
            for row in con.execute(
                "SELECT invoice_no FROM wh_order WHERE TRIM(COALESCE(vendor_name, '')) = ?",
                (vendor,),
            )
        }
        invoices &= named
    return invoices


def print_scope_options(con: sqlite3.Connection) -> dict:
    latest = latest_pdf_file_ids(con)
    combo_open = set()
    rows = con.execute(
        """
        SELECT o.invoice_no, COUNT(DISTINCT l.sku) AS skus, COALESCE(SUM(l.qty), 0) AS qty,
               TRIM(COALESCE(o.vendor_name, '')) AS vendor_name
        FROM wh_order o
        LEFT JOIN wh_order_line l ON l.invoice_no = o.invoice_no
        WHERE o.status = 'open'
        GROUP BY o.invoice_no
        """
    ).fetchall()
    vendor_counts: dict[str, int] = {}
    pdf_counts: dict[int, int] = {}
    for invoice_no, skus, qty, vendor_name in rows:
        if int(skus or 0) == 1 and int(qty or 0) == 1:
            continue
        combo_open.add(invoice_no)
        if vendor_name:
            vendor_counts[vendor_name] = vendor_counts.get(vendor_name, 0) + 1
        file_id = latest.get(invoice_no)
        if file_id is not None:
            pdf_counts[file_id] = pdf_counts.get(file_id, 0) + 1
    marked_rows = con.execute(
        """
        SELECT invoice_no, mark_no, TRIM(COALESCE(vendor_name, ''))
        FROM wh_order
        WHERE status = 'open' AND mark_no IS NOT NULL
        """
    ).fetchall()
    pdf_marks: dict[int, list[int]] = {}
    vendor_marks: dict[str, list[int]] = {}
    for invoice_no, mark_no, vendor_name in marked_rows:
        if invoice_no not in combo_open:
            continue
        file_id = latest.get(invoice_no)
        if file_id is not None:
            pdf_marks.setdefault(file_id, []).append(int(mark_no))
        if vendor_name:
            vendor_marks.setdefault(vendor_name, []).append(int(mark_no))

    def _mark_span(values: list[int]) -> dict:
        if not values:
            return {"markedCount": 0, "markMin": None, "markMax": None}
        return {"markedCount": len(values), "markMin": min(values), "markMax": max(values)}

    pdf_batches = []
    for index, row in enumerate(
        con.execute(
            "SELECT id, filename, page_count, created_at FROM wh_pdf_file ORDER BY id"
        ).fetchall(),
        start=1,
    ):
        file_id = int(row[0])
        pdf_batches.append(
            {
                "fileId": file_id,
                "seq": index,
                "filename": row[1],
                "pageCount": int(row[2] or 0),
                "createdAt": row[3],
                "comboCount": pdf_counts.get(file_id, 0),
                **_mark_span(pdf_marks.get(file_id, [])),
            }
        )
    pdf_batches.sort(key=lambda item: (item["markMin"] is None, item["markMin"] or 0, item["seq"]))
    vendors = [
        {"name": name, "comboCount": count, **_mark_span(vendor_marks.get(name, []))}
        for name, count in vendor_counts.items()
    ]
    vendors.sort(key=lambda item: (item["markMin"] is None, item["markMin"] or 0, item["name"]))
    summary = mark_summary(con)
    return {
        "pdfBatches": pdf_batches,
        "vendors": vendors,
        "comboOpen": len(combo_open),
        "markRanges": mark_ranges(summary.get("markMin"), summary.get("markMax")),
    }


def assign_combo_marks(
    con: sqlite3.Connection,
    lines: list[OrderLine],
    invoice_nos: set[str] | None = None,
) -> dict:
    """미마킹 합포장에 이어서 번호를 붙인다. PDF가 없는 합포장은 건너뛴다."""
    existing = {
        row[0]: int(row[1])
        for row in con.execute("SELECT invoice_no, mark_no FROM wh_order WHERE mark_no IS NOT NULL")
        if row[1] is not None
    }
    next_mark = (max(existing.values()) if existing else 0) + 1
    combos = combo_invoices(lines)
    if invoice_nos is not None:
        combos = [inv for inv in combos if inv.invoice_no in invoice_nos]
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
    last_marked = con.execute(
        "SELECT MIN(mark_no), MAX(mark_no) FROM wh_order WHERE mark_no IS NOT NULL"
    ).fetchone()
    return {
        "markedOpen": int(marked_open[0] or 0),
        "markMin": int(marked_open[1]) if marked_open[1] is not None else None,
        "markMax": int(marked_open[2]) if marked_open[2] is not None else None,
        "lastMarkMin": int(last_marked[0]) if last_marked[0] is not None else None,
        "lastMarkMax": int(last_marked[1]) if last_marked[1] is not None else None,
        "unmarkedCombo": unmarked_combo,
        "markRanges": mark_ranges(
            int(marked_open[1]) if marked_open[1] is not None else None,
            int(marked_open[2]) if marked_open[2] is not None else None,
        ),
    }


def invoices_for_mark_range(
    con: sqlite3.Connection,
    start: int,
    end: int,
    *,
    max_count: int | None = MAX_CART_BINS,
    pdf_file_id: int | None = None,
    vendor_name: str | None = None,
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
    scope = scoped_invoice_nos(con, pdf_file_id=pdf_file_id, vendor_name=vendor_name)
    selected = rows
    if scope is not None:
        # 동선 마킹이면 업체·차수 번호가 중간에 비므로, 구간 안의 해당 송장만 고른다.
        selected = [row for row in rows if row[0] in scope]
        if not selected:
            raise ValueError("선택한 차수·업체에 해당하는 마킹 송장이 없습니다.")
    blocked = [int(row[1]) for row in selected if row[2] != "open"]
    if blocked:
        shown = ", ".join(str(no) for no in blocked[:8])
        raise ValueError(f"이미 배정된 번호가 있습니다: {shown}")
    invoices = [
        {"invoiceNo": row[0], "markNo": int(row[1]), "urgent": bool(row[3]), "bin": int(row[1]) - start + 1}
        for row in selected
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


def invoices_for_print_scope(
    con: sqlite3.Connection,
    *,
    pdf_file_id: int | None = None,
    vendor_name: str | None = None,
) -> list[dict]:
    """선택한 PDF 차수·업체·전체의 마킹된 합포장을 번호 순으로 모은다. 장수 제한은 없다."""
    scope = scoped_invoice_nos(con, pdf_file_id=pdf_file_id, vendor_name=vendor_name)
    rows = con.execute(
        """
        SELECT invoice_no, mark_no, status, urgent
        FROM wh_order
        WHERE status = 'open' AND mark_no IS NOT NULL
        ORDER BY mark_no
        """
    ).fetchall()
    invoices = []
    for row in rows:
        invoice_no = row[0]
        if scope is not None and invoice_no not in scope:
            continue
        stats = con.execute(
            """
            SELECT COUNT(DISTINCT sku), COALESCE(SUM(qty), 0)
            FROM wh_order_line
            WHERE invoice_no = ?
            """,
            (invoice_no,),
        ).fetchone()
        if stats and int(stats[0] or 0) == 1 and int(stats[1] or 0) == 1:
            continue
        invoices.append(
            {
                "invoiceNo": invoice_no,
                "markNo": int(row[1]),
                "urgent": bool(row[3]),
                "bin": int(row[1]),
            }
        )
    if not invoices:
        raise ValueError("인쇄할 합포장 송장이 없습니다. 단건은 인쇄하지 않습니다.")
    missing_pdf = missing_pdf_invoices(con, [item["invoiceNo"] for item in invoices])
    if missing_pdf:
        raise ValueError(f"합포장 송장 PDF가 없습니다: {', '.join(missing_pdf[:5])}")
    return invoices
