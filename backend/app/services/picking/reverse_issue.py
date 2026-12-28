"""단건 송장 역발행. 합포장은 대상이 아니다. 저장된 PDF만 재출력한다."""
from __future__ import annotations

import sqlite3
from datetime import datetime

from backend.app.services.picking.batch_planner import OrderLine, is_single_invoice
from backend.app.services.picking.intake import warehouse_dir
from backend.app.services.picking.print_job import _page_for_invoice


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _lines_for(con: sqlite3.Connection, invoice_no: str) -> list[OrderLine]:
    rows = con.execute(
        """
        SELECT invoice_no, sku, barcode, name, location, qty
        FROM wh_order_line WHERE invoice_no = ?
        """,
        (invoice_no,),
    ).fetchall()
    return [
        OrderLine(
            invoice_no=row[0],
            sku=row[1],
            barcode=row[2],
            name=row[3],
            location=row[4],
            qty=int(row[5]),
            ordered_at="",
            urgent=False,
        )
        for row in rows
    ]


def is_single_order(con: sqlite3.Connection, invoice_no: str) -> bool:
    lines = _lines_for(con, invoice_no)
    return bool(lines) and is_single_invoice(lines)


def _order_payload(con: sqlite3.Connection, invoice_no: str) -> dict | None:
    row = con.execute(
        """
        SELECT o.invoice_no, o.status, o.urgent, o.recipient_name, o.ordered_at,
               o.reverse_status, l.barcode, l.name, l.sku, l.location, l.qty
        FROM wh_order o
        JOIN wh_order_line l ON l.invoice_no = o.invoice_no
        WHERE o.invoice_no = ?
        ORDER BY l.id
        LIMIT 1
        """,
        (invoice_no,),
    ).fetchone()
    if not row:
        return None
    return {
        "invoiceNo": row[0],
        "status": row[1],
        "urgent": bool(row[2]),
        "recipientName": row[3] or "",
        "orderedAt": row[4],
        "reverseStatus": row[5] or "",
        "barcode": row[6],
        "name": row[7],
        "sku": row[8],
        "location": row[9],
        "qty": int(row[10]),
        "hasPdf": _page_for_invoice(con, invoice_no) is not None,
        "isSingle": is_single_order(con, invoice_no),
    }


def _eligible_status(status: str) -> bool:
    return status in {"open", "picked"}


def list_reverse_queue(con: sqlite3.Connection) -> dict:
    rows = con.execute(
        """
        SELECT o.invoice_no
        FROM wh_order o
        ORDER BY o.urgent DESC,
                 CASE WHEN EXISTS (
                   SELECT 1 FROM wh_order_line l
                   WHERE l.invoice_no = o.invoice_no AND TRIM(COALESCE(l.location, '')) = ''
                 ) THEN 1 ELSE 0 END,
                 o.ordered_at, o.invoice_no
        """
    ).fetchall()
    pending = []
    issued = []
    for (invoice_no,) in rows:
        item = _order_payload(con, invoice_no)
        if not item or not item["isSingle"]:
            continue
        if item["reverseStatus"] == "issued" or item["status"] == "issued":
            issued.append(item)
            continue
        if _eligible_status(item["status"]) and item["hasPdf"] and item["reverseStatus"] != "claimed":
            pending.append(item)
        elif item["reverseStatus"] == "claimed":
            pending.append(item)
    return {
        "pending": pending,
        "issued": issued,
        "pendingCount": len([item for item in pending if item["reverseStatus"] != "claimed"]),
        "issuedCount": len(issued),
    }


def _candidates(con: sqlite3.Connection, barcode: str) -> list[dict]:
    code = barcode.strip().upper()
    rows = con.execute(
        """
        SELECT DISTINCT o.invoice_no, o.urgent, o.ordered_at, o.status, o.reverse_status,
               CASE WHEN EXISTS (
                 SELECT 1 FROM wh_order_line x
                 WHERE x.invoice_no = o.invoice_no AND TRIM(COALESCE(x.location, '')) = ''
               ) THEN 1 ELSE 0 END AS missing_location
        FROM wh_order o
        JOIN wh_order_line l ON l.invoice_no = o.invoice_no
        WHERE UPPER(l.barcode) = ?
        ORDER BY o.urgent DESC, missing_location, o.ordered_at, o.invoice_no
        """,
        (code,),
    ).fetchall()
    hits = []
    for invoice_no, urgent, ordered_at, status, reverse_status, missing_location in rows:
        if not is_single_order(con, invoice_no):
            continue
        if reverse_status == "issued" or status == "issued":
            continue
        if reverse_status == "claimed":
            continue
        if not _eligible_status(status):
            continue
        if not _page_for_invoice(con, invoice_no):
            continue
        hits.append(
            {
                "invoiceNo": invoice_no,
                "urgent": bool(urgent),
                "orderedAt": ordered_at,
                "missingLocation": bool(missing_location),
            }
        )
    hits.sort(
        key=lambda item: (
            0 if item["urgent"] else 1,
            1 if item.get("missingLocation") else 0,
            item["orderedAt"] or "",
            item["invoiceNo"],
        )
    )
    return hits


def claim_by_barcode(con: sqlite3.Connection, barcode: str, worker: str) -> dict:
    code = (barcode or "").strip()
    if not code:
        raise ValueError("바코드를 입력하세요.")
    hits = _candidates(con, code)
    if not hits:
        combo = con.execute(
            """
            SELECT o.invoice_no
            FROM wh_order o
            JOIN wh_order_line l ON l.invoice_no = o.invoice_no
            WHERE UPPER(l.barcode) = ?
            """,
            (code.upper(),),
        ).fetchall()
        if any(not is_single_order(con, row[0]) for row in combo):
            raise ValueError("합포장 상품입니다. 단건만 역발행합니다.")
        raise ValueError("역발행할 단건 송장이 없습니다.")
    invoice_no = hits[0]["invoiceNo"]
    con.execute(
        """
        UPDATE wh_order
        SET reverse_status = 'claimed', reverse_claimed_by = ?, reverse_claimed_at = ?
        WHERE invoice_no = ?
        """,
        (worker, _now(), invoice_no),
    )
    payload = _order_payload(con, invoice_no)
    if not payload:
        raise ValueError("송장을 찾을 수 없습니다.")
    payload["remaining"] = len(hits) - 1
    return payload


def complete_issue(con: sqlite3.Connection, invoice_no: str) -> dict:
    item = _order_payload(con, invoice_no)
    if not item:
        raise ValueError("송장을 찾을 수 없습니다.")
    if not item["isSingle"]:
        raise ValueError("합포장 송장은 역발행하지 않습니다.")
    if item["reverseStatus"] == "issued" or item["status"] == "issued":
        return item
    if item["reverseStatus"] != "claimed":
        raise ValueError("스캔으로 먼저 송장을 잡아야 합니다.")
    con.execute(
        """
        UPDATE wh_order
        SET status = 'issued', reverse_status = 'issued', reverse_issued_at = ?
        WHERE invoice_no = ?
        """,
        (_now(), invoice_no),
    )
    return _order_payload(con, invoice_no) or item


def release_claim(con: sqlite3.Connection, invoice_no: str) -> dict:
    item = _order_payload(con, invoice_no)
    if not item:
        raise ValueError("송장을 찾을 수 없습니다.")
    if item["reverseStatus"] == "issued" or item["status"] == "issued":
        raise ValueError("이미 역발행된 송장입니다.")
    con.execute(
        """
        UPDATE wh_order
        SET reverse_status = NULL, reverse_claimed_by = NULL, reverse_claimed_at = NULL
        WHERE invoice_no = ?
        """,
        (invoice_no,),
    )
    return _order_payload(con, invoice_no) or item


def reprint_payload(con: sqlite3.Connection, invoice_no: str) -> dict:
    item = _order_payload(con, invoice_no)
    if not item:
        raise ValueError("송장을 찾을 수 없습니다.")
    if not item["isSingle"]:
        raise ValueError("합포장 송장은 역발행 재출력 대상이 아닙니다.")
    if not item["hasPdf"]:
        raise ValueError("송장 PDF가 없습니다.")
    return item


def build_reverse_pdf(con: sqlite3.Connection, invoice_no: str) -> str:
    found = _page_for_invoice(con, invoice_no)
    if not found:
        raise ValueError(f"송장 PDF가 없습니다: {invoice_no}")
    import fitz

    src = fitz.open(found[0])
    out = fitz.open()
    start = found[1]
    end = start
    if start + 1 < len(src):
        next_text = src[start + 1].get_text() or ""
        if invoice_no not in next_text.replace("-", "") and any(
            key in next_text for key in ("수령자", "받는분", "상품명", "수량")
        ):
            end = start + 1
    out.insert_pdf(src, from_page=start, to_page=end)
    src.close()
    path = warehouse_dir() / "print" / f"reverse-{invoice_no}.pdf"
    out.save(path)
    out.close()
    return str(path)


def mark_picked_singles(con: sqlite3.Connection, state: dict, barcode: str, qty: int, tote_id: str) -> None:
    invoices = list(state.get("singleInvoices") or [])
    picked = list(state.get("pickedSingles") or [])
    taken = {item["invoiceNo"] for item in picked}
    marked = 0
    code = barcode.strip().upper()
    for invoice_no in invoices:
        if marked >= qty:
            break
        if invoice_no in taken:
            continue
        row = con.execute(
            "SELECT barcode FROM wh_order_line WHERE invoice_no = ? LIMIT 1",
            (invoice_no,),
        ).fetchone()
        if not row or str(row[0]).upper() != code:
            continue
        picked.append({"invoiceNo": invoice_no, "toteId": tote_id, "barcode": barcode})
        con.execute("UPDATE wh_order SET status = 'picked' WHERE invoice_no = ? AND status = 'assigned'", (invoice_no,))
        marked += 1
    state["pickedSingles"] = picked


def unmark_picked_singles(con: sqlite3.Connection, state: dict, barcode: str, qty: int, tote_id: str) -> None:
    picked = list(state.get("pickedSingles") or [])
    code = barcode.strip().upper()
    remain = []
    restored = 0
    for item in reversed(picked):
        if restored < qty and item.get("toteId") == tote_id and str(item.get("barcode") or "").upper() == code:
            con.execute(
                "UPDATE wh_order SET status = 'assigned' WHERE invoice_no = ? AND status = 'picked'",
                (item["invoiceNo"],),
            )
            restored += 1
            continue
        remain.append(item)
    remain.reverse()
    state["pickedSingles"] = remain
