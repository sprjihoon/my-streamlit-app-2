"""합포장 송장 PDF를 빈 번호 순으로 묶고 번호를 찍는다. 실제 프린터 전송은 하지 않는다."""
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


def build_batch_print_pdf(con: sqlite3.Connection, batch_id: str, invoices: list[dict]) -> str:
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
        label = f"{int(item['bin']):02d}"
        page.insert_text((18, 28), label, fontsize=22, color=(0.85, 0.1, 0.1))
    path = warehouse_dir() / "print" / f"{batch_id}.pdf"
    out.save(path)
    out.close()
    return str(path)
