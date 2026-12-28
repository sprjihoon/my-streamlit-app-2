"""주문 엑셀·송장 PDF 저장과 긴급 주문 매칭."""
from __future__ import annotations

import io
import re
import sqlite3
from html.parser import HTMLParser
from datetime import datetime
from pathlib import Path
from typing import Any

import pandas as pd

from backend.app.config import settings

INVOICE_ALIASES = ("송장번호", "운송장번호", "운송장", "송장", "등기번호", "invoice", "invoice_no", "tracking")
BARCODE_ALIASES = ("바코드", "상품바코드", "barcode", "sku바코드")
SKU_ALIASES = ("상품코드", "sku", "자체상품코드", "품번")
NAME_ALIASES = ("상품명", "품명", "name", "product")
OPTION_ALIASES = ("옵션", "옵션명", "option")
QTY_ALIASES = ("수량", "상품수량", "내품수량", "qty", "quantity")
LOCATION_ALIASES = ("로케이션", "위치", "location", "로케이션번호")
ORDER_NO_ALIASES = ("주문번호", "order_no", "주문번호1")
ORDERED_AT_ALIASES = ("주문일", "주문일시", "주문일자", "결제일", "ordered_at")
RECIPIENT_ALIASES = ("수령자이름", "수령자명", "수령자", "수령인", "받는분명", "받는분", "받는사람", "이름", "고객명", "recipient")
PHONE_ALIASES = ("수령자휴대폰", "수령자전화", "받는분휴대폰", "받는분전화", "연락처", "전화번호", "휴대폰", "핸드폰", "phone", "mobile")
VENDOR_ALIASES = ("업체명", "업체", "판매처", "쇼핑몰", "거래처", "화주사", "화주", "vendor", "mall")

TRACKING_RE = re.compile(r"\d{5}-\d{4}-\d{4}|\d{11,14}")
LABEL_RE = re.compile(r"등기번호\s*[:：]?\s*(\d{5}-\d{4}-\d{4}|\d{11,14})")


def warehouse_dir() -> Path:
    path = Path(settings.UPLOAD_DIR) / "warehouse"
    path.mkdir(parents=True, exist_ok=True)
    (path / "excel").mkdir(exist_ok=True)
    (path / "pdf").mkdir(exist_ok=True)
    (path / "print").mkdir(exist_ok=True)
    return path


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def normalize_invoice(value: Any) -> str:
    text = str(value or "").strip()
    if text.endswith(".0"):
        text = text[:-2]
    return re.sub(r"[^0-9A-Za-z]", "", text)


def digits(value: Any) -> str:
    return re.sub(r"\D", "", str(value or ""))


def _norm_header(value: Any) -> str:
    return re.sub(r"\s+", "", str(value or "")).lower()


def _find_column(columns: list[str], aliases: tuple[str, ...]) -> str | None:
    normalized = {_norm_header(col): col for col in columns}
    for alias in aliases:
        key = _norm_header(alias)
        if key in normalized:
            return normalized[key]
    best = None
    best_score = -1
    for col in columns:
        header = _norm_header(col)
        for alias in aliases:
            key = _norm_header(alias)
            if key and key in header:
                # 수령자우편번호보다 수령자이름, 주문자휴대폰보다 수령자휴대폰을 고른다.
                score = len(key) * 1000 - len(header)
                if score > best_score:
                    best = col
                    best_score = score
    return best


def _cell(row: pd.Series, column: str | None) -> str:
    if not column:
        return ""
    value = row.get(column)
    if pd.isna(value):
        return ""
    return str(value).strip()


class _HtmlTableParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.rows: list[list[str]] = []
        self._row: list[str] | None = None
        self._cell: list[str] | None = None

    def handle_starttag(self, tag: str, attrs) -> None:
        if tag == "tr":
            self._row = []
        elif tag in {"td", "th"} and self._row is not None:
            self._cell = []

    def handle_endtag(self, tag: str) -> None:
        if tag in {"td", "th"} and self._cell is not None and self._row is not None:
            self._row.append("".join(self._cell).replace("\xa0", " ").strip())
            self._cell = None
        elif tag == "tr" and self._row is not None:
            if any(self._row):
                self.rows.append(self._row)
            self._row = None

    def handle_data(self, data: str) -> None:
        if self._cell is not None:
            self._cell.append(data)


def _read_html_table(content: bytes) -> pd.DataFrame:
    text = content.decode("utf-8-sig", errors="replace")
    parser = _HtmlTableParser()
    parser.feed(text)
    if not parser.rows:
        raise ValueError("엑셀 HTML에서 주문 표를 찾지 못했습니다.")
    width = max(len(row) for row in parser.rows)
    header = parser.rows[0] + [""] * (width - len(parser.rows[0]))
    body = [row + [""] * (width - len(row)) for row in parser.rows[1:]]
    return pd.DataFrame(body, columns=header).astype(str)


def _looks_like_html_workbook(content: bytes) -> bool:
    head = content.lstrip()[:500].lower()
    return head.startswith(b"<") and (b"<html" in head or b"<table" in head or b"<meta" in head)


def read_order_excel(content: bytes, filename: str) -> pd.DataFrame:
    lower = filename.lower()
    if lower.endswith(".csv"):
        return pd.read_csv(io.BytesIO(content), dtype=str)
    if _looks_like_html_workbook(content):
        return _read_html_table(content)
    return pd.read_excel(io.BytesIO(content), dtype=str)


def parse_order_rows(df: pd.DataFrame) -> tuple[list[dict], list[str]]:
    columns = [str(col) for col in df.columns]
    mapping = {
        "invoice": _find_column(columns, INVOICE_ALIASES),
        "barcode": _find_column(columns, BARCODE_ALIASES),
        "sku": _find_column(columns, SKU_ALIASES),
        "name": _find_column(columns, NAME_ALIASES),
        "option": _find_column(columns, OPTION_ALIASES),
        "qty": _find_column(columns, QTY_ALIASES),
        "location": _find_column(columns, LOCATION_ALIASES),
        "order_no": _find_column(columns, ORDER_NO_ALIASES),
        "ordered_at": _find_column(columns, ORDERED_AT_ALIASES),
        "recipient": _find_column(columns, RECIPIENT_ALIASES),
        "phone": _find_column(columns, PHONE_ALIASES),
        "vendor": _find_column(columns, VENDOR_ALIASES),
    }
    errors: list[str] = []
    if not mapping["invoice"]:
        errors.append("송장번호 컬럼을 찾지 못했습니다.")
    if not mapping["barcode"] and not mapping["sku"]:
        errors.append("바코드 또는 상품코드 컬럼을 찾지 못했습니다.")
    if not mapping["location"]:
        errors.append("로케이션 컬럼을 찾지 못했습니다.")
    if errors:
        return [], errors

    rows: list[dict] = []
    for index, row in df.iterrows():
        invoice = normalize_invoice(_cell(row, mapping["invoice"]))
        if not invoice:
            continue
        barcode = _cell(row, mapping["barcode"]) or _cell(row, mapping["sku"])
        sku = _cell(row, mapping["sku"]) or barcode
        name = _cell(row, mapping["name"]) or sku
        option = _cell(row, mapping["option"])
        if option:
            name = f"{name} / {option}"
        qty_text = _cell(row, mapping["qty"]) or "1"
        try:
            qty = max(1, int(float(qty_text)))
        except ValueError:
            errors.append(f"{int(index) + 2}행 수량을 읽지 못했습니다.")
            continue
        location = _cell(row, mapping["location"])
        if not location:
            errors.append(f"{int(index) + 2}행 로케이션이 비어 있습니다. 출력 순서를 뒤로 밉니다.")
        rows.append(
            {
                "invoice_no": invoice,
                "sku": sku,
                "barcode": barcode,
                "name": name,
                "location": location,
                "qty": qty,
                "order_no": _cell(row, mapping["order_no"]),
                "ordered_at": _cell(row, mapping["ordered_at"]) or _now(),
                "recipient_name": _cell(row, mapping["recipient"]),
                "phone": digits(_cell(row, mapping["phone"])),
                "vendor_name": _cell(row, mapping["vendor"]),
            }
        )
    if not rows and not errors:
        errors.append("저장할 주문 행이 없습니다.")
    return rows, errors


def rematch_pdf_pages(con: sqlite3.Connection) -> None:
    invoices = [row[0] for row in con.execute("SELECT invoice_no FROM wh_order")]
    compact = {normalize_invoice(item): item for item in invoices}
    for page_id, invoice in con.execute("SELECT id, invoice_no FROM wh_pdf_page"):
        matched_invoice = invoice if invoice in invoices else compact.get(normalize_invoice(invoice), "")
        con.execute(
            "UPDATE wh_pdf_page SET invoice_no = ?, matched = ? WHERE id = ?",
            (matched_invoice or invoice, 1 if matched_invoice else 0, page_id),
        )


def save_excel_orders(con: sqlite3.Connection, rows: list[dict], filename: str, worker: str) -> dict:
    saved_invoices: set[str] = set()
    skipped = 0
    for row in rows:
        current = con.execute("SELECT status FROM wh_order WHERE invoice_no = ?", (row["invoice_no"],)).fetchone()
        if current and current[0] != "open":
            skipped += 1
            continue
        con.execute(
            """
            INSERT INTO wh_order (invoice_no, ordered_at, status, urgent, recipient_name, phone, order_no, vendor_name)
            VALUES (?, ?, 'open', 0, ?, ?, ?, ?)
            ON CONFLICT(invoice_no) DO UPDATE SET
                ordered_at = excluded.ordered_at,
                recipient_name = excluded.recipient_name,
                phone = excluded.phone,
                order_no = excluded.order_no,
                vendor_name = excluded.vendor_name
            """,
            (
                row["invoice_no"],
                row["ordered_at"],
                row["recipient_name"],
                row["phone"],
                row["order_no"],
                row.get("vendor_name") or "",
            ),
        )
        saved_invoices.add(row["invoice_no"])
    for invoice in saved_invoices:
        con.execute("DELETE FROM wh_order_line WHERE invoice_no = ?", (invoice,))
    for row in rows:
        if row["invoice_no"] not in saved_invoices:
            continue
        con.execute(
            """
            INSERT INTO wh_order_line (invoice_no, sku, barcode, name, location, qty)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (row["invoice_no"], row["sku"], row["barcode"], row["name"], row["location"], row["qty"]),
        )
    con.execute(
        "INSERT INTO wh_excel_upload (filename, invoice_count, line_count, uploaded_by, created_at) VALUES (?,?,?,?,?)",
        (filename, len(saved_invoices), len([r for r in rows if r["invoice_no"] in saved_invoices]), worker, _now()),
    )
    apply_urgent_flags(con)
    rematch_pdf_pages(con)
    return {"invoices": len(saved_invoices), "lines": len(rows), "skippedAssigned": skipped}


def invoice_from_label_text(text: str) -> str:
    """글로박스 송장에서 등기번호를 고른다. 앞에 있는 휴대폰 번호는 쓰지 않는다."""
    labeled = LABEL_RE.search(text or "")
    if labeled:
        return normalize_invoice(labeled.group(1))
    found = [normalize_invoice(item) for item in TRACKING_RE.findall(text or "")]
    tracking = [item for item in found if len(item) == 13 and not item.startswith("010")]
    if tracking:
        return tracking[0]
    return next((item for item in found if item and not item.startswith("010")), "")


def extract_pdf_pages(content: bytes) -> list[dict]:
    import fitz

    doc = fitz.open(stream=content, filetype="pdf")
    pages = []
    for index, page in enumerate(doc):
        text = page.get_text() or ""
        pages.append({"page": index, "invoice_no": invoice_from_label_text(text), "text": text[:500]})
    doc.close()
    return pages


def save_pdf(con: sqlite3.Connection, content: bytes, filename: str, worker: str) -> dict:
    folder = warehouse_dir() / "pdf"
    stamp = datetime.now().strftime("%Y%m%d%H%M%S")
    stored = folder / f"{stamp}_{Path(filename).name}"
    stored.write_bytes(content)
    pages = extract_pdf_pages(content)
    known = [row[0] for row in con.execute("SELECT invoice_no FROM wh_order")]
    compact_known = {normalize_invoice(item): item for item in known}
    cur = con.execute(
        "INSERT INTO wh_pdf_file (filename, stored_path, page_count, uploaded_by, created_at) VALUES (?,?,?,?,?)",
        (filename, str(stored), len(pages), worker, _now()),
    )
    file_id = cur.lastrowid
    matched = 0
    unmatched = 0
    for page in pages:
        text = page.get("text") or ""
        compact_text = normalize_invoice(text)
        invoice = compact_known.get(page["invoice_no"], "")
        if not invoice:
            invoice = next((item for item in known if item and (item in text or normalize_invoice(item) in compact_text)), "")
        exists = bool(invoice)
        if exists:
            matched += 1
        else:
            unmatched += 1
            invoice = page["invoice_no"]
        con.execute(
            """
            INSERT INTO wh_pdf_page (file_id, page_index, invoice_no, matched)
            VALUES (?, ?, ?, ?)
            """,
            (file_id, page["page"], invoice, 1 if exists else 0),
        )
    return {
        "fileId": file_id,
        "pages": len(pages),
        "matched": matched,
        "unmatched": unmatched,
        "filename": filename,
    }


def find_urgent_candidates(
    con: sqlite3.Connection,
    name: str,
    phone: str,
    barcode: str,
    invoice_no: str,
    query: str = "",
) -> list[dict]:
    invoice = normalize_invoice(invoice_no)
    phone_digits = digits(phone)
    name = (name or "").strip()
    barcode = (barcode or "").strip()
    query = (query or "").strip()
    query_invoice = normalize_invoice(query)
    query_digits = digits(query)
    rows = con.execute(
        """
        SELECT o.invoice_no, o.recipient_name, o.phone, o.status, o.urgent,
               GROUP_CONCAT(l.barcode, ',') AS barcodes
        FROM wh_order o
        LEFT JOIN wh_order_line l ON l.invoice_no = o.invoice_no
        WHERE o.status = 'open'
        GROUP BY o.invoice_no
        """
    ).fetchall()
    hits = []
    for row in rows:
        score = 0
        reasons = []
        barcodes = [item for item in (row[5] or "").split(",") if item]
        if query:
            if query_invoice and query_invoice in (row[0] or ""):
                score += 5
                reasons.append("송장번호")
            if query_digits and query_digits in digits(row[2]):
                score += 3
                reasons.append("연락처")
            if query in (row[1] or ""):
                score += 2
                reasons.append("이름")
            if any(query in item or query_invoice and query_invoice in item for item in barcodes):
                score += 2
                reasons.append("바코드")
        else:
            if invoice and row[0] == invoice:
                score += 5
                reasons.append("송장번호")
            if phone_digits and digits(row[2]) == phone_digits:
                score += 3
                reasons.append("연락처")
            if name and name in (row[1] or ""):
                score += 2
                reasons.append("이름")
            if barcode and barcode in barcodes:
                score += 2
                reasons.append("바코드")
        if score:
            hits.append(
                {
                    "invoiceNo": row[0],
                    "recipientName": row[1] or "",
                    "phone": row[2] or "",
                    "urgent": bool(row[4]),
                    "reasons": reasons,
                    "score": score,
                }
            )
    hits.sort(key=lambda item: (-item["score"], item["invoiceNo"]))
    return hits


def register_urgent(con: sqlite3.Connection, invoice_no: str, worker: str, name: str, phone: str, barcode: str) -> None:
    invoice = normalize_invoice(invoice_no)
    row = con.execute("SELECT status FROM wh_order WHERE invoice_no = ?", (invoice,)).fetchone()
    if not row:
        raise ValueError("해당 송장을 주문 목록에서 찾지 못했습니다.")
    if row[0] != "open":
        raise ValueError("이미 피킹에 배정된 송장입니다.")
    con.execute(
        """
        INSERT INTO wh_urgent (invoice_no, registered_by, created_at, name, phone, barcode)
        VALUES (?, ?, ?, ?, ?, ?)
        ON CONFLICT(invoice_no) DO UPDATE SET
            registered_by = excluded.registered_by,
            created_at = excluded.created_at,
            name = excluded.name,
            phone = excluded.phone,
            barcode = excluded.barcode
        """,
        (invoice, worker, _now(), name, digits(phone), barcode),
    )
    apply_urgent_flags(con)


def apply_urgent_flags(con: sqlite3.Connection) -> None:
    con.execute("UPDATE wh_order SET urgent = 1 WHERE invoice_no IN (SELECT invoice_no FROM wh_urgent)")


def list_urgent(con: sqlite3.Connection) -> list[dict]:
    rows = con.execute(
        """
        SELECT u.invoice_no, u.registered_by, u.created_at, u.name, u.phone, u.barcode,
               o.recipient_name, o.phone, o.vendor_name, o.status, o.mark_no, o.urgent
        FROM wh_urgent u
        LEFT JOIN wh_order o ON o.invoice_no = u.invoice_no
        ORDER BY u.created_at DESC, u.invoice_no
        """
    ).fetchall()
    items = [
        {
            "invoiceNo": row[0],
            "registeredBy": row[1] or "",
            "createdAt": row[2] or "",
            "name": row[3] or "",
            "phone": row[4] or "",
            "barcode": row[5] or "",
            "recipientName": row[6] or "",
            "orderPhone": row[7] or "",
            "vendorName": row[8] or "",
            "status": row[9] or "",
            "markNo": int(row[10]) if row[10] is not None else None,
            "urgent": bool(row[11]),
        }
        for row in rows
    ]
    known = {item["invoiceNo"] for item in items}
    extras = con.execute(
        """
        SELECT invoice_no, recipient_name, phone, vendor_name, status, mark_no
        FROM wh_order
        WHERE urgent = 1 AND invoice_no NOT IN (SELECT invoice_no FROM wh_urgent)
        ORDER BY invoice_no
        """
    ).fetchall()
    for row in extras:
        if row[0] in known:
            continue
        items.append(
            {
                "invoiceNo": row[0],
                "registeredBy": "",
                "createdAt": "",
                "name": "",
                "phone": "",
                "barcode": "",
                "recipientName": row[1] or "",
                "orderPhone": row[2] or "",
                "vendorName": row[3] or "",
                "status": row[4] or "",
                "markNo": int(row[5]) if row[5] is not None else None,
                "urgent": True,
            }
        )
    return items


def unregister_urgent(con: sqlite3.Connection, invoice_no: str) -> dict:
    invoice = normalize_invoice(invoice_no)
    row = con.execute("SELECT invoice_no, status, mark_no, urgent FROM wh_order WHERE invoice_no = ?", (invoice,)).fetchone()
    urgent_row = con.execute("SELECT invoice_no FROM wh_urgent WHERE invoice_no = ?", (invoice,)).fetchone()
    if not urgent_row and not (row and row[3]):
        raise ValueError("긴급 등록된 송장을 찾지 못했습니다.")
    con.execute("DELETE FROM wh_urgent WHERE invoice_no = ?", (invoice,))
    if row:
        con.execute("UPDATE wh_order SET urgent = 0 WHERE invoice_no = ?", (invoice,))
    return {
        "invoiceNo": invoice,
        "marked": bool(row and row[2] is not None),
        "status": row[1] if row else "",
    }


def dashboard(con: sqlite3.Connection) -> dict:
    open_orders = con.execute("SELECT COUNT(*) FROM wh_order WHERE status = 'open'").fetchone()[0]
    urgent = con.execute("SELECT COUNT(*) FROM wh_order WHERE status = 'open' AND urgent = 1").fetchone()[0]
    pdf_matched = con.execute(
        """
        SELECT COUNT(DISTINCT o.invoice_no)
        FROM wh_order o
        JOIN wh_pdf_page p ON p.invoice_no = o.invoice_no
        WHERE o.status = 'open'
        """
    ).fetchone()[0]
    missing_pdf = con.execute(
        """
        SELECT COUNT(*) FROM wh_order o
        WHERE o.status = 'open'
          AND o.invoice_no NOT IN (SELECT invoice_no FROM wh_pdf_page WHERE invoice_no IS NOT NULL AND invoice_no != '')
        """
    ).fetchone()[0]
    pending_print = con.execute("SELECT COUNT(*) FROM wh_print_job WHERE status = 'pending'").fetchone()[0]
    missing_combo_rows = con.execute(
        """
        SELECT o.invoice_no, o.recipient_name, TRIM(COALESCE(o.vendor_name, '')),
               COUNT(DISTINCT l.sku) AS skus, COALESCE(SUM(l.qty), 0) AS qty
        FROM wh_order o
        LEFT JOIN wh_order_line l ON l.invoice_no = o.invoice_no
        WHERE o.status = 'open'
          AND o.invoice_no NOT IN (SELECT invoice_no FROM wh_pdf_page WHERE invoice_no IS NOT NULL AND invoice_no != '')
        GROUP BY o.invoice_no
        ORDER BY o.invoice_no
        """
    ).fetchall()
    missing_pdf_invoices = [
        {
            "invoiceNo": row[0],
            "recipientName": row[1] or "",
            "vendorName": row[2] or "",
        }
        for row in missing_combo_rows
        if not (int(row[3] or 0) == 1 and int(row[4] or 0) == 1)
    ]
    return {
        "openOrders": open_orders,
        "urgentOrders": urgent,
        "pdfMatched": pdf_matched,
        "missingPdf": missing_pdf,
        "missingPdfInvoices": missing_pdf_invoices,
        "pendingPrintJobs": pending_print,
    }
