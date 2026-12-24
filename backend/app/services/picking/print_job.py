"""합포장 송장 PDF를 마킹 번호 순으로 묶고 번호를 찍는다. 실제 프린터 전송은 하지 않는다."""
from __future__ import annotations

import sqlite3
from pathlib import Path

from backend.app.services.picking.intake import warehouse_dir


def _page_for_invoice(con: sqlite3.Connection, invoice_no: str) -> tuple[str, int] | None:
    row = con.execute(
        """
        SELECT f.stored_path, p.page_index
        FROM wh_pdf_page p
        JOIN wh_pdf_file f ON f.id = p.file_id
        WHERE p.invoice_no = ?
        ORDER BY p.id DESC
        LIMIT 1
        """,
        (invoice_no,),
    ).fetchone()
    if not row:
        return None
    return row[0], int(row[1])


def missing_pdf_invoices(con: sqlite3.Connection, invoice_nos: list[str]) -> list[str]:
    missing = []
    for invoice in invoice_nos:
        if not _page_for_invoice(con, invoice):
            missing.append(invoice)
    return missing


def _stamp_label(item: dict) -> str:
    number = int(item.get("markNo") or item.get("bin") or 0)
    return f"{number:02d}" if number < 100 else str(number)


def _build_stamped_pdf(con: sqlite3.Connection, invoices: list[dict], filename: str) -> str:
    import fitz

    out = fitz.open()
    for item in invoices:
        found = _page_for_invoice(con, item["invoiceNo"])
        if not found:
            raise ValueError(f"송장 PDF가 없습니다: {item['invoiceNo']}")
        src = fitz.open(found[0])
        out.insert_pdf(src, from_page=found[1], to_page=found[1])
        src.close()
        page = out[-1]
        page.insert_text((18, 28), _stamp_label(item), fontsize=22, color=(0.85, 0.1, 0.1))
    path = warehouse_dir() / "print" / filename
    out.save(path)
    out.close()
    return str(path)


def build_batch_print_pdf(con: sqlite3.Connection, batch_id: str, invoices: list[dict]) -> str:
    return _build_stamped_pdf(con, invoices, f"{batch_id}.pdf")


def build_mark_print_pdf(
    con: sqlite3.Connection,
    invoices: list[dict],
    filename: str | None = None,
    start: int | None = None,
    end: int | None = None,
) -> str:
    ordered = sorted(invoices, key=lambda item: int(item["markNo"]))
    if not filename:
        if start is None:
            start = int(ordered[0]["markNo"]) if ordered else 0
        if end is None:
            end = int(ordered[-1]["markNo"]) if ordered else 0
        filename = f"marks-{start}-{end}.pdf"
    return _build_stamped_pdf(con, ordered, filename)
