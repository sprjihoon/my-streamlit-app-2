"""엑셀·PDF 불일치와 빈 로케이션 송장을 기록하고, 바코드 스캔으로 처리한다."""
from __future__ import annotations

import sqlite3
from datetime import datetime

from backend.app.services.picking.intake import warehouse_dir
from backend.app.services.picking.print_job import _page_for_invoice


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def ensure_gap_tables(con: sqlite3.Connection) -> None:
    con.execute(
        """
        CREATE TABLE IF NOT EXISTS wh_gap_scan (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            kind TEXT NOT NULL,
            invoice_no TEXT NOT NULL,
            file_id INTEGER,
            page_index INTEGER,
            barcode TEXT NOT NULL,
            worker TEXT,
            created_at TEXT NOT NULL
        )
        """
    )


def _scan_map(con: sqlite3.Connection) -> dict[tuple, dict]:
    ensure_gap_tables(con)
    rows = con.execute(
        """
        SELECT kind, invoice_no, file_id, page_index, barcode, worker, created_at
        FROM wh_gap_scan
        ORDER BY id
        """
    ).fetchall()
    found = {}
    for kind, invoice_no, file_id, page_index, barcode, worker, created_at in rows:
        found[(kind, invoice_no, file_id, page_index)] = {
            "barcode": barcode,
            "worker": worker or "",
            "scannedAt": created_at,
        }
    return found


def _line_barcodes(raw: str | None) -> list[str]:
    return [item for item in (raw or "").split(",") if item]


def list_gaps(con: sqlite3.Connection) -> dict:
    ensure_gap_tables(con)
    scans = _scan_map(con)
    excel_only = []
    rows = con.execute(
        """
        SELECT o.invoice_no, o.recipient_name, TRIM(COALESCE(o.vendor_name, '')),
               COUNT(DISTINCT l.sku) AS skus, COALESCE(SUM(l.qty), 0) AS qty,
               GROUP_CONCAT(DISTINCT l.barcode) AS barcodes,
               MAX(CASE WHEN TRIM(COALESCE(l.location, '')) = '' THEN 1 ELSE 0 END) AS missing_location,
               o.mark_no
        FROM wh_order o
        LEFT JOIN wh_order_line l ON l.invoice_no = o.invoice_no
        WHERE o.status IN ('open', 'assigned', 'picked')
          AND o.invoice_no NOT IN (
            SELECT invoice_no FROM wh_pdf_page
            WHERE invoice_no IS NOT NULL AND invoice_no != '' AND matched = 1
          )
        GROUP BY o.invoice_no
        ORDER BY CASE WHEN o.mark_no IS NULL THEN 1 ELSE 0 END, o.mark_no, o.invoice_no
        """
    ).fetchall()
    for invoice_no, recipient, vendor, skus, qty, barcodes, missing_location, _mark_no in rows:
        scan = scans.get(("excel_only", invoice_no, None, None)) or {}
        excel_only.append(
            {
                "kind": "excel_only",
                "invoiceNo": invoice_no,
                "recipientName": recipient or "",
                "vendorName": vendor or "",
                "isSingle": int(skus or 0) == 1 and int(qty or 0) == 1,
                "barcodes": _line_barcodes(barcodes),
                "missingLocation": bool(missing_location),
                "status": "scanned" if scan else "open",
                "scannedBarcode": scan.get("barcode") or "",
                "scannedAt": scan.get("scannedAt") or "",
            }
        )

    pdf_only = []
    pages = con.execute(
        """
        SELECT p.file_id, p.page_index, p.invoice_no, f.filename
        FROM wh_pdf_page p
        JOIN wh_pdf_file f ON f.id = p.file_id
        WHERE p.matched = 0
        ORDER BY p.file_id, p.page_index
        """
    ).fetchall()
    for file_id, page_index, invoice_no, filename in pages:
        invoice = invoice_no or ""
        scan = scans.get(("pdf_only", invoice, int(file_id), int(page_index))) or {}
        pdf_only.append(
            {
                "kind": "pdf_only",
                "invoiceNo": invoice,
                "fileId": int(file_id),
                "pageIndex": int(page_index),
                "filename": filename or "",
                "status": "scanned" if scan else "open",
                "scannedBarcode": scan.get("barcode") or "",
                "scannedAt": scan.get("scannedAt") or "",
            }
        )

    missing_location = []
    loc_rows = con.execute(
        """
        SELECT o.invoice_no, o.recipient_name, TRIM(COALESCE(o.vendor_name, '')),
               COUNT(DISTINCT l.sku) AS skus, COALESCE(SUM(l.qty), 0) AS qty,
               GROUP_CONCAT(DISTINCT l.barcode) AS barcodes,
               GROUP_CONCAT(DISTINCT CASE WHEN TRIM(COALESCE(l.location, '')) = '' THEN l.barcode END) AS empty_barcodes,
               CASE WHEN EXISTS (
                 SELECT 1 FROM wh_pdf_page p WHERE p.invoice_no = o.invoice_no AND p.matched = 1
               ) THEN 1 ELSE 0 END AS has_pdf,
               o.mark_no
        FROM wh_order o
        LEFT JOIN wh_order_line l ON l.invoice_no = o.invoice_no
        WHERE o.status IN ('open', 'assigned', 'picked')
        GROUP BY o.invoice_no
        HAVING MAX(CASE WHEN TRIM(COALESCE(l.location, '')) = '' THEN 1 ELSE 0 END) = 1
        ORDER BY CASE WHEN o.mark_no IS NULL THEN 1 ELSE 0 END, o.mark_no, o.invoice_no
        """
    ).fetchall()
    for invoice_no, recipient, vendor, skus, qty, barcodes, empty_barcodes, has_pdf, _mark_no in loc_rows:
        scan = scans.get(("missing_location", invoice_no, None, None)) or {}
        missing_location.append(
            {
                "kind": "missing_location",
                "invoiceNo": invoice_no,
                "recipientName": recipient or "",
                "vendorName": vendor or "",
                "isSingle": int(skus or 0) == 1 and int(qty or 0) == 1,
                "barcodes": _line_barcodes(barcodes),
                "emptyBarcodes": _line_barcodes(empty_barcodes),
                "hasPdf": bool(has_pdf),
                "status": "scanned" if scan else "open",
                "scannedBarcode": scan.get("barcode") or "",
                "scannedAt": scan.get("scannedAt") or "",
            }
        )

    open_excel = [item for item in excel_only if item["status"] == "open"]
    open_pdf = [item for item in pdf_only if item["status"] == "open"]
    open_location = [item for item in missing_location if item["status"] == "open"]
    return {
        "excelOnly": excel_only,
        "pdfOnly": pdf_only,
        "missingLocation": missing_location,
        "excelOnlyOpen": len(open_excel),
        "pdfOnlyOpen": len(open_pdf),
        "missingLocationOpen": len(open_location),
        "openCount": len(open_excel) + len(open_pdf) + len(open_location),
    }


def _has_matched_pdf(con: sqlite3.Connection, invoice_no: str) -> bool:
    row = con.execute(
        """
        SELECT 1 FROM wh_pdf_page
        WHERE invoice_no = ? AND matched = 1
        LIMIT 1
        """,
        (invoice_no,),
    ).fetchone()
    return bool(row)


def _invoice_barcodes(con: sqlite3.Connection, invoice_no: str, empty_only: bool = False) -> set[str]:
    sql = "SELECT barcode, location FROM wh_order_line WHERE invoice_no = ?"
    found = set()
    for barcode, location in con.execute(sql, (invoice_no,)):
        if empty_only and (location or "").strip():
            continue
        found.add(str(barcode or "").strip().upper())
    return found


def _matched_page(con: sqlite3.Connection, invoice_no: str) -> tuple[int, int] | None:
    row = con.execute(
        """
        SELECT file_id, page_index
        FROM wh_pdf_page
        WHERE invoice_no = ? AND matched = 1
        ORDER BY id DESC
        LIMIT 1
        """,
        (invoice_no,),
    ).fetchone()
    if not row:
        return None
    return int(row[0]), int(row[1])


def scan_gap(
    con: sqlite3.Connection,
    *,
    kind: str,
    invoice_no: str,
    barcode: str,
    worker: str,
    file_id: int | None = None,
    page_index: int | None = None,
) -> dict:
    ensure_gap_tables(con)
    code = (barcode or "").strip()
    invoice = (invoice_no or "").strip()
    if not code:
        raise ValueError("바코드를 입력하세요.")
    if kind not in {"excel_only", "pdf_only", "missing_location"}:
        raise ValueError("처리할 구분이 올바르지 않습니다.")
    if not invoice:
        raise ValueError("송장번호가 없습니다.")

    if kind == "excel_only":
        row = con.execute("SELECT invoice_no FROM wh_order WHERE invoice_no = ?", (invoice,)).fetchone()
        if not row:
            raise ValueError("엑셀 주문을 찾지 못했습니다.")
        if _has_matched_pdf(con, invoice):
            raise ValueError("이미 PDF와 연결된 송장입니다.")
        if code.upper() not in _invoice_barcodes(con, invoice):
            raise ValueError("이 송장의 상품 바코드가 아닙니다.")
        con.execute(
            """
            INSERT INTO wh_gap_scan (kind, invoice_no, file_id, page_index, barcode, worker, created_at)
            VALUES (?, ?, NULL, NULL, ?, ?, ?)
            """,
            (kind, invoice, code, worker, _now()),
        )
        return {
            "ok": True,
            "kind": kind,
            "invoiceNo": invoice,
            "barcode": code,
            "printed": False,
            "message": "엑셀에만 있는 송장입니다. 상품 스캔을 기록했습니다. 송장 PDF가 없어 라벨은 출력하지 않았습니다.",
        }

    if kind == "missing_location":
        row = con.execute("SELECT invoice_no FROM wh_order WHERE invoice_no = ?", (invoice,)).fetchone()
        if not row:
            raise ValueError("주문을 찾지 못했습니다.")
        empty_barcodes = _invoice_barcodes(con, invoice, empty_only=True)
        if not empty_barcodes:
            raise ValueError("로케이션이 빈 상품이 없습니다.")
        if code.upper() not in empty_barcodes:
            raise ValueError("로케이션이 빈 상품 바코드를 스캔하세요.")
        con.execute(
            """
            INSERT INTO wh_gap_scan (kind, invoice_no, file_id, page_index, barcode, worker, created_at)
            VALUES (?, ?, NULL, NULL, ?, ?, ?)
            """,
            (kind, invoice, code, worker, _now()),
        )
        page = _matched_page(con, invoice)
        if page and _page_for_invoice(con, invoice):
            return {
                "ok": True,
                "kind": kind,
                "invoiceNo": invoice,
                "barcode": code,
                "fileId": page[0],
                "pageIndex": page[1],
                "printed": True,
                "message": "빈 로케이션 송장입니다. 상품 스캔을 기록하고 해당 송장을 출력합니다.",
            }
        return {
            "ok": True,
            "kind": kind,
            "invoiceNo": invoice,
            "barcode": code,
            "printed": False,
            "message": "빈 로케이션 송장입니다. 상품 스캔을 기록했습니다. 송장 PDF가 없어 라벨은 출력하지 않았습니다.",
        }

    page = con.execute(
        """
        SELECT file_id, page_index, invoice_no, matched
        FROM wh_pdf_page
        WHERE invoice_no = ?
          AND (? IS NULL OR file_id = ?)
          AND (? IS NULL OR page_index = ?)
        ORDER BY id DESC
        LIMIT 1
        """,
        (invoice, file_id, file_id, page_index, page_index),
    ).fetchone()
    if not page:
        raise ValueError("PDF에만 있는 송장을 찾지 못했습니다.")
    if int(page[3] or 0) == 1:
        raise ValueError("이미 주문과 연결된 PDF입니다.")
    con.execute(
        """
        INSERT INTO wh_gap_scan (kind, invoice_no, file_id, page_index, barcode, worker, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (kind, invoice, int(page[0]), int(page[1]), code, worker, _now()),
    )
    return {
        "ok": True,
        "kind": kind,
        "invoiceNo": invoice,
        "barcode": code,
        "fileId": int(page[0]),
        "pageIndex": int(page[1]),
        "printed": True,
        "message": "PDF에만 있는 송장입니다. 상품 스캔을 기록하고 해당 송장을 출력합니다.",
    }


def build_gap_pdf(con: sqlite3.Connection, file_id: int, page_index: int) -> str:
    row = con.execute(
        """
        SELECT f.stored_path, p.page_index, p.invoice_no
        FROM wh_pdf_page p
        JOIN wh_pdf_file f ON f.id = p.file_id
        WHERE p.file_id = ? AND p.page_index = ?
        """,
        (file_id, page_index),
    ).fetchone()
    if not row:
        raise ValueError("출력할 PDF 쪽을 찾지 못했습니다.")
    import fitz

    src = fitz.open(row[0])
    out = fitz.open()
    out.insert_pdf(src, from_page=int(row[1]), to_page=int(row[1]))
    src.close()
    invoice = row[2] or f"{file_id}-{page_index}"
    path = warehouse_dir() / "print" / f"gap-{invoice}.pdf"
    out.save(path)
    out.close()
    return str(path)
