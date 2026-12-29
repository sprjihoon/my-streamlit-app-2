"""창고 하이브리드 카트피킹 API.

화면은 이 모듈이 돌려주는 스냅샷만 렌더링한다.
기존 입고·반품·정산 테이블은 읽거나 쓰지 않는다.
합포장 송장은 마킹 후 PC에서 인쇄한다. 단건 송장은 PC 역발행 프로그램이 스캔 후 출력하고 이지오토에 넘긴다.
"""
from __future__ import annotations

import asyncio
import json
import sqlite3
import uuid
from datetime import datetime
from typing import Any, Optional

from fastapi import APIRouter, File, Header, HTTPException, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, Field

from backend.app.services.picking.batch_planner import OrderLine, plan_batch, plan_batch_by_marks, product_pick_qty
from backend.app.services.picking.location_route import level_delta, move_kind, stop_key
from backend.app.services.picking.gaps import build_gap_pdf, ensure_gap_tables, list_gaps, scan_gap
from backend.app.services.picking.intake import (
    dashboard,
    find_urgent_candidates,
    list_urgent,
    parse_order_rows,
    read_order_excel,
    register_urgent,
    rematch_pdf_pages,
    save_excel_orders,
    save_pdf,
    unregister_urgent,
)
from backend.app.services.picking.marking import (
    MAX_CART_BINS,
    assign_combo_marks,
    invoices_for_mark_range,
    invoices_for_print_scope,
    mark_summary,
    latest_pdf_file_ids,
    print_scope_options,
    scoped_invoice_nos,
)
from backend.app.services.picking.live import bump_live, current_revision, ensure_live_tables, live_snapshot
from backend.app.services.picking.print_job import build_mark_print_pdf, missing_pdf_invoices
from backend.app.services.picking.reverse_issue import (
    build_reverse_pdf,
    claim_by_barcode,
    complete_issue,
    list_reverse_queue,
    mark_picked_singles,
    release_claim,
    reprint_payload,
    unmark_picked_singles,
)
from logic.db import get_connection

router = APIRouter(prefix="/picking", tags=["picking"])

COLUMNS = 10
SEEN_LIMIT = 40


class StartPreviewRequest(BaseModel):
    cartId: str = "A01"
    mode: str
    markStart: int = 1
    markEnd: int = 30
    singleToteCount: int
    singleToteCapacity: int
    binCapacity: Optional[int] = None
    pdfFileId: Optional[int] = None
    vendorName: Optional[str] = None


class MarkPrintRequest(BaseModel):
    startNo: Optional[int] = Field(default=None, ge=1)
    endNo: Optional[int] = Field(default=None, ge=1)
    pdfFileId: Optional[int] = None
    vendorName: Optional[str] = None


class ReverseScanRequest(BaseModel):
    requestId: str
    barcode: str


class ReverseInvoiceRequest(BaseModel):
    requestId: str


class StartRequest(StartPreviewRequest):
    requestId: str


class VersionedRequest(BaseModel):
    requestId: str
    expectedVersion: int


class ScanRequest(VersionedRequest):
    barcode: str


class DestinationRef(BaseModel):
    type: str
    id: Any


class PutBody(VersionedRequest):
    destination: DestinationRef
    qty: int


class UndoBody(VersionedRequest):
    destination: DestinationRef


class HoldBody(VersionedRequest):
    destinations: list[DestinationRef]
    pickedQty: int
    reason: str = ""


class HandoffBody(VersionedRequest):
    part: str


class GapScanRequest(BaseModel):
    kind: str
    invoiceNo: str
    barcode: str
    fileId: Optional[int] = None
    pageIndex: Optional[int] = None


class UrgentSearchRequest(BaseModel):
    name: str = ""
    phone: str = ""
    barcode: str = ""
    invoiceNo: str = ""
    query: str = ""


class UrgentRegisterRequest(UrgentSearchRequest):
    invoiceNo: str


def ensure_picking_tables() -> None:
    with get_connection() as con:
        con.executescript(
            """
            CREATE TABLE IF NOT EXISTS wh_order (
                invoice_no TEXT PRIMARY KEY,
                ordered_at TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'open',
                urgent INTEGER NOT NULL DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS wh_order_line (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                invoice_no TEXT NOT NULL,
                sku TEXT NOT NULL,
                barcode TEXT NOT NULL,
                name TEXT NOT NULL,
                location TEXT NOT NULL,
                qty INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS wh_urgent (
                invoice_no TEXT PRIMARY KEY,
                registered_by TEXT,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS wh_pick_batch (
                batch_id TEXT PRIMARY KEY,
                worker_id INTEGER,
                cart_id TEXT NOT NULL,
                state_json TEXT NOT NULL,
                version INTEGER NOT NULL,
                stage TEXT NOT NULL,
                closed INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS wh_pick_request (
                request_id TEXT PRIMARY KEY,
                batch_id TEXT,
                response_json TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS wh_pick_event (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                batch_id TEXT NOT NULL,
                kind TEXT NOT NULL,
                payload_json TEXT,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS wh_excel_upload (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                filename TEXT NOT NULL,
                invoice_count INTEGER NOT NULL,
                line_count INTEGER NOT NULL,
                uploaded_by TEXT,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS wh_pdf_file (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                filename TEXT NOT NULL,
                stored_path TEXT NOT NULL,
                page_count INTEGER NOT NULL,
                uploaded_by TEXT,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS wh_pdf_page (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                file_id INTEGER NOT NULL,
                page_index INTEGER NOT NULL,
                invoice_no TEXT,
                matched INTEGER NOT NULL DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS wh_print_job (
                batch_id TEXT PRIMARY KEY,
                pdf_path TEXT,
                status TEXT NOT NULL,
                invoice_count INTEGER NOT NULL,
                created_at TEXT NOT NULL,
                completed_at TEXT
            );
            """
        )
        _add_column(con, "wh_order", "recipient_name", "TEXT")
        _add_column(con, "wh_order", "phone", "TEXT")
        _add_column(con, "wh_order", "order_no", "TEXT")
        _add_column(con, "wh_urgent", "name", "TEXT")
        _add_column(con, "wh_urgent", "phone", "TEXT")
        _add_column(con, "wh_urgent", "barcode", "TEXT")
        _add_column(con, "wh_order", "mark_no", "INTEGER")
        _add_column(con, "wh_order", "vendor_name", "TEXT")
        _add_column(con, "wh_order", "reverse_status", "TEXT")
        _add_column(con, "wh_order", "reverse_claimed_by", "TEXT")
        _add_column(con, "wh_order", "reverse_claimed_at", "TEXT")
        _add_column(con, "wh_order", "reverse_issued_at", "TEXT")
        ensure_live_tables(con)
        ensure_gap_tables(con)
        con.commit()


def _add_column(con: sqlite3.Connection, table: str, column: str, decl: str) -> None:
    names = [row[1] for row in con.execute(f"PRAGMA table_info({table})")]
    if column not in names:
        con.execute(f"ALTER TABLE {table} ADD COLUMN {column} {decl}")


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _token(query_token: Optional[str], authorization: Optional[str]) -> str:
    if query_token:
        return query_token
    if authorization and authorization.lower().startswith("bearer "):
        return authorization[7:].strip()
    raise HTTPException(status_code=401, detail="로그인이 필요합니다.")


def require_user(token: Optional[str], authorization: Optional[str]) -> dict:
    raw = _token(token, authorization)
    with get_connection() as con:
        row = con.execute(
            """
            SELECT u.user_id, u.nickname, u.username
            FROM sessions s JOIN users u ON u.user_id = s.user_id
            WHERE s.token = ?
            """,
            (raw,),
        ).fetchone()
    if not row:
        raise HTTPException(status_code=401, detail="유효하지 않은 토큰입니다.")
    return {"user_id": row[0], "nickname": row[1], "username": row[2]}


def _fail(status: int, code: str, message: str, latest: dict | None = None) -> None:
    detail: dict[str, Any] = {"code": code, "message": message}
    if latest is not None:
        detail["latest"] = latest
    raise HTTPException(status_code=status, detail=detail)


def _load_lines(con: sqlite3.Connection, invoice_nos: set[str] | None = None) -> list[OrderLine]:
    urgent = {row[0] for row in con.execute("SELECT invoice_no FROM wh_urgent")}
    rows = con.execute(
        """
        SELECT o.invoice_no, l.sku, l.barcode, l.name, l.location, l.qty, o.ordered_at, o.urgent, o.mark_no
        FROM wh_order o
        JOIN wh_order_line l ON l.invoice_no = o.invoice_no
        WHERE o.status = 'open'
        """
    ).fetchall()
    return [
        OrderLine(
            invoice_no=row[0],
            sku=row[1],
            barcode=row[2],
            name=row[3],
            location=row[4],
            qty=int(row[5]),
            ordered_at=row[6],
            urgent=bool(row[7]) or row[0] in urgent,
            mark_no=int(row[8]) if row[8] is not None else None,
        )
        for row in rows
        if invoice_nos is None or row[0] in invoice_nos
    ]


def _seen(con: sqlite3.Connection, request_id: str) -> dict | None:
    row = con.execute("SELECT response_json FROM wh_pick_request WHERE request_id = ?", (request_id,)).fetchone()
    return json.loads(row[0]) if row else None


def _remember(con: sqlite3.Connection, request_id: str, batch_id: str | None, response: dict) -> dict:
    con.execute(
        "INSERT OR REPLACE INTO wh_pick_request (request_id, batch_id, response_json, created_at) VALUES (?,?,?,?)",
        (request_id, batch_id, json.dumps(response, ensure_ascii=False), _now()),
    )
    return response


def _event(con: sqlite3.Connection, batch_id: str, kind: str, payload: dict | None = None) -> None:
    con.execute(
        "INSERT INTO wh_pick_event (batch_id, kind, payload_json, created_at) VALUES (?,?,?,?)",
        (batch_id, kind, json.dumps(payload or {}, ensure_ascii=False), _now()),
    )
    bump_live(con, kind)


def _load_batch(con: sqlite3.Connection, batch_id: str) -> dict:
    row = con.execute(
        "SELECT state_json, closed FROM wh_pick_batch WHERE batch_id = ?",
        (batch_id,),
    ).fetchone()
    if not row or row[1]:
        _fail(404, "validation", "작업을 찾을 수 없습니다.")
    return json.loads(row[0])


def _batch_invoice_nos(state: dict) -> list[str]:
    combos = [str(item["invoiceNo"]) for item in state.get("invoices") or [] if item.get("invoiceNo")]
    singles = [str(invoice) for invoice in state.get("singleInvoices") or []]
    return combos + singles


def _held_combo_bins(state: dict) -> set[int]:
    held: set[int] = set()
    for run in state.get("runs") or []:
        for dest in run.get("dests") or []:
            ref = dest.get("ref") or {}
            if ref.get("type") == "bin" and dest.get("status") == "held":
                held.add(int(ref["id"]))
    return held


def _mark_combo_picked(con: sqlite3.Connection, state: dict) -> None:
    if state.get("stage") != "batch_done":
        return
    held_bins = _held_combo_bins(state)
    for item in state.get("invoices") or []:
        if int(item.get("bin") or 0) in held_bins:
            continue
        con.execute(
            "UPDATE wh_order SET status = 'picked' WHERE invoice_no = ? AND status = 'assigned'",
            (item["invoiceNo"],),
        )


def _release_batch_invoices(con: sqlite3.Connection, state: dict) -> None:
    for invoice_no in _batch_invoice_nos(state):
        con.execute(
            "UPDATE wh_order SET status = 'open' WHERE invoice_no = ? AND status IN ('assigned', 'picked')",
            (invoice_no,),
        )


def _settle_closed_batch(con: sqlite3.Connection, state: dict) -> None:
    if state.get("stage") != "batch_done":
        _release_batch_invoices(con, state)
        return
    _mark_combo_picked(con, state)
    held_bins = _held_combo_bins(state)
    for item in state.get("invoices") or []:
        if int(item.get("bin") or 0) in held_bins:
            con.execute(
                "UPDATE wh_order SET status = 'open' WHERE invoice_no = ? AND status = 'assigned'",
                (item["invoiceNo"],),
            )
    picked_singles = {item.get("invoiceNo") for item in state.get("pickedSingles") or []}
    for invoice_no in state.get("singleInvoices") or []:
        if invoice_no not in picked_singles:
            con.execute(
                "UPDATE wh_order SET status = 'open' WHERE invoice_no = ? AND status = 'assigned'",
                (invoice_no,),
            )


def _save_batch(con: sqlite3.Connection, state: dict) -> None:
    con.execute(
        """
        UPDATE wh_pick_batch
        SET state_json = ?, version = ?, stage = ?
        WHERE batch_id = ?
        """,
        (json.dumps(state, ensure_ascii=False), state["version"], state["stage"], state["batchId"]),
    )


def _ensure_version(state: dict, expected: int) -> None:
    if expected != state["version"]:
        _fail(409, "version_conflict", "다른 곳에서 상태가 바뀌었습니다. 최신 상태로 갱신합니다.", snapshot_of(state))


def _is_relevant(state: dict, product: dict) -> bool:
    bins = product.get("bins") or {}
    singles = int(product.get("singles") or 0)
    return bool(bins) or (singles > 0 and not state["singleStopped"] and state["totes"])


def _relevant_indexes(state: dict) -> list[int]:
    return [i for i, product in enumerate(state["products"]) if _is_relevant(state, product)]


def _plan_dests(state: dict, index: int) -> list[dict]:
    product = state["products"][index]
    dests = []
    for no, qty in sorted(((int(k), int(v)) for k, v in (product.get("bins") or {}).items()), key=lambda x: x[0]):
        dests.append({"key": f"bin:{no}", "ref": {"type": "bin", "id": no}, "target": qty, "done": 0, "status": "lit"})
    singles = int(product.get("singles") or 0)
    if singles > 0 and not state["singleStopped"]:
        remaining = singles
        for tote in state["totes"]:
            take = min(max(0, tote["capacity"] - tote["filled"]), remaining)
            if take > 0:
                dests.append(
                    {
                        "key": f"tote:{tote['id']}",
                        "ref": {"type": "tote", "id": tote["id"]},
                        "target": take,
                        "done": 0,
                        "status": "lit",
                    }
                )
                remaining -= take
    return dests


def _current_dests(state: dict) -> list[dict]:
    if state["stage"] not in {"await_scan", "active"}:
        return []
    run = state["runs"][state["currentIndex"]]
    return run["dests"] if run["scanned"] else _plan_dests(state, state["currentIndex"])


def snapshot_of(state: dict, notice: dict | None = None) -> dict:
    dests = _current_dests(state)
    scanned = state["stage"] == "active"
    product = state["products"][state["currentIndex"]] if state["stage"] in {"await_scan", "active"} else None
    bin_count = 0 if state["cart"]["mode"] == "single_only" else state["cart"]["binCount"]
    totals: dict[int, int] = {}
    for item in state["products"]:
        for no, qty in (item.get("bins") or {}).items():
            totals[int(no)] = totals.get(int(no), 0) + int(qty)

    bins = []
    invoice_map = {int(item["bin"]): item for item in state.get("invoices") or []}
    for no in range(1, bin_count + 1):
        dest = next((d for d in dests if d["key"] == f"bin:{no}"), None)
        invoice = invoice_map.get(no) or {}
        bins.append(
            {
                "no": no,
                "status": dest["status"] if scanned and dest else "idle",
                "target": dest["target"] if dest else 0,
                "done": dest["done"] if dest else 0,
                "urgent": bool(invoice.get("urgent")),
                "invoiceTail": str(invoice.get("invoiceNo") or "")[-4:] or None,
                "markNo": invoice.get("markNo"),
                "overCapacity": state["cart"]["binCapacity"] is not None
                and totals.get(no, 0) > int(state["cart"]["binCapacity"]),
            }
        )

    totes = []
    for tote in state["totes"]:
        dest = next((d for d in dests if d["key"] == f"tote:{tote['id']}"), None)
        totes.append(
            {
                "id": tote["id"],
                "label": tote["label"],
                "status": dest["status"] if scanned and dest else "idle",
                "target": dest["target"] if dest else 0,
                "done": dest["done"] if dest else 0,
                "filled": tote["filled"],
                "capacity": tote["capacity"],
            }
        )

    top = [d for d in dests if d["ref"]["type"] == "bin"]
    bottom = [d for d in dests if d["ref"]["type"] == "tote"]
    all_dests = [d for run in state["runs"] for d in run["dests"]]
    held = [d for d in all_dests if d["status"] == "held"]
    rel = _relevant_indexes(state)
    pos = rel.index(state["currentIndex"]) if state["currentIndex"] in rel else -1
    next_index = next((i for i in rel if i > state["currentIndex"]), None)
    next_product = state["products"][next_index] if next_index is not None else None
    current_location = str((product or {}).get("recommendedLocation") or "")
    next_location = str((next_product or {}).get("recommendedLocation") or "") if next_product else None
    upcoming = []
    if product:
        started = False
        for index in rel:
            if index == state["currentIndex"]:
                started = True
            if not started:
                continue
            item = state["products"][index]
            upcoming.append(
                {
                    "name": item["name"],
                    "location": item["recommendedLocation"],
                    "qty": product_pick_qty(item),
                    "stop": stop_key(item["recommendedLocation"]),
                }
            )
            if len(upcoming) >= 5:
                break

    def _sum(items: list[dict], key: str) -> int:
        return sum(int(item[key]) for item in items)

    return {
        "batchId": state["batchId"],
        "version": state["version"],
        "stage": state["stage"],
        "cart": state["cart"],
        "print": state["print"],
        "product": None
        if not product
        else {
            "sku": product["sku"],
            "barcode": product["barcode"],
            "name": product["name"],
            "locations": product["locations"],
            "recommendedLocation": product["recommendedLocation"],
        },
        "next": None
        if not next_product
        else {
            "name": next_product["name"],
            "location": next_product["recommendedLocation"],
            "qty": product_pick_qty(next_product),
        },
        "route": None
        if not product
        else {
            "move": move_kind(current_location, next_location),
            "levelDelta": level_delta(current_location, next_location),
            "upcoming": upcoming,
        },
        "productIndex": {
            "current": len(rel) if state["stage"] == "batch_done" else (pos + 1 if pos >= 0 else 0),
            "total": len(rel),
        },
        "bins": bins,
        "totes": totes,
        "progress": {
            "done": _sum(dests, "done"),
            "held": sum(d["target"] for d in dests if d["status"] == "held"),
            "total": _sum(dests, "target"),
            "topDone": _sum(top, "done"),
            "topTotal": _sum(top, "target"),
            "bottomDone": _sum(bottom, "done"),
            "bottomTotal": _sum(bottom, "target"),
        },
        "singleStopped": state["singleStopped"],
        "handedOff": state["handedOff"],
        "summary": {
            "doneUnits": _sum(all_dests, "done"),
            "heldUnits": sum(d["target"] for d in held),
            "heldInvoices": len([d for d in held if d["ref"]["type"] == "bin"]),
            "products": len(rel),
        },
        "notice": notice,
    }


def _advance(state: dict) -> None:
    nxt = next((i for i in _relevant_indexes(state) if i > state["currentIndex"]), None)
    if nxt is None:
        state["stage"] = "batch_done"
    else:
        state["currentIndex"] = nxt
        state["stage"] = "await_scan"


def _complete_if_done(state: dict) -> tuple[bool, dict | None]:
    run = state["runs"][state["currentIndex"]]
    if not run["scanned"] or any(d["status"] == "lit" for d in run["dests"]):
        return False, None
    before = snapshot_of(state)
    _advance(state)
    return True, before


def _find_dest(state: dict, ref: DestinationRef) -> dict:
    run = state["runs"][state["currentIndex"]]
    key = f"{ref.type}:{ref.id}"
    dest = next((d for d in run["dests"] if d["key"] == key), None)
    if not dest:
        _fail(400, "validation", "현재 상품에 해당하는 목적지가 아닙니다.", snapshot_of(state))
    return dest


def _apply_tote(state: dict, ref: dict, delta: int) -> None:
    if ref["type"] != "tote":
        return
    for tote in state["totes"]:
        if tote["id"] == ref["id"]:
            tote["filled"] = max(0, tote["filled"] + delta)


def _plan_from_request(con: sqlite3.Connection, req: StartPreviewRequest) -> dict:
    if req.mode not in {"multi_only", "multi_single", "single_only"}:
        _fail(400, "validation", "피킹 모드가 올바르지 않습니다.")
    scope = scoped_invoice_nos(con, pdf_file_id=req.pdfFileId, vendor_name=req.vendorName)
    lines = _load_lines(con, scope)
    if req.mode == "single_only":
        planned = plan_batch(
            lines,
            mode=req.mode,
            invoice_count=0,
            single_tote_count=req.singleToteCount,
            single_tote_capacity=req.singleToteCapacity,
        )
    else:
        if req.markStart < 1 or req.markEnd < req.markStart:
            _fail(400, "validation", "시작번호와 끝번호를 확인하세요.")
        if req.markEnd - req.markStart + 1 > MAX_CART_BINS:
            _fail(400, "validation", f"한 번에 사용할 수 있는 빈은 최대 {MAX_CART_BINS}개입니다.")
        try:
            invoices_for_mark_range(
                con,
                req.markStart,
                req.markEnd,
                pdf_file_id=req.pdfFileId,
                vendor_name=req.vendorName,
            )
            planned = plan_batch_by_marks(
                lines,
                mode=req.mode,
                mark_start=req.markStart,
                mark_end=req.markEnd,
                single_tote_count=0 if req.mode == "multi_only" else req.singleToteCount,
                single_tote_capacity=req.singleToteCapacity,
                allow_gaps=scope is not None,
            )
        except ValueError as exc:
            _fail(400, "validation", str(exc))
    if req.binCapacity is not None:
        totals: dict[int, int] = {}
        for product in planned["products"]:
            for no, qty in product["bins"].items():
                totals[int(no)] = totals.get(int(no), 0) + int(qty)
        planned["preview"]["overCapacityInvoices"] = len([total for total in totals.values() if total > req.binCapacity])
    return planned


@router.post("/preview")
def preview(req: StartPreviewRequest, token: Optional[str] = None, authorization: Optional[str] = Header(default=None)):
    require_user(token, authorization)
    ensure_picking_tables()
    with get_connection() as con:
        return _plan_from_request(con, req)["preview"]


@router.post("/batches")
def start_batch(
    req: StartRequest,
    token: Optional[str] = None,
    authorization: Optional[str] = Header(default=None),
):
    user = require_user(token, authorization)
    ensure_picking_tables()
    with get_connection() as con:
        cached = _seen(con, req.requestId)
        if cached:
            batch_id = cached.get("batchId") if isinstance(cached, dict) else None
            if batch_id:
                row = con.execute(
                    "SELECT state_json, closed FROM wh_pick_batch WHERE batch_id = ?",
                    (batch_id,),
                ).fetchone()
                if row and not row[1]:
                    con.commit()
                    return snapshot_of(json.loads(row[0]))
            con.commit()
            return cached
        planned = _plan_from_request(con, req)
        if not planned["products"]:
            con.rollback()
            _fail(400, "validation", "배정할 주문이 없습니다. 설정을 바꿔 다시 시도하세요.")
        use_top = req.mode != "single_only"
        tote_count = 0 if req.mode == "multi_only" else req.singleToteCount
        combo_invoices = planned["invoices"] if use_top else []
        if combo_invoices:
            missing = missing_pdf_invoices(con, [item["invoiceNo"] for item in combo_invoices])
            if missing:
                con.rollback()
                _fail(400, "validation", f"합포장 송장 PDF가 없습니다: {', '.join(missing[:5])}")
        batch_id = f"B-{uuid.uuid4().hex[:10]}"
        batch_no = str(con.execute("SELECT COUNT(*) FROM wh_pick_batch").fetchone()[0] + 1).zfill(3)
        products = planned["products"]
        print_total = len(combo_invoices)
        bin_count = (req.markEnd - req.markStart + 1) if use_top else 0
        state = {
            "batchId": batch_id,
            "version": 1,
            "stage": "print_ready",
            "cart": {
                "cartId": req.cartId,
                "batchNo": batch_no,
                "mode": req.mode,
                "binCount": bin_count,
                "columns": COLUMNS,
                "singleToteCount": tote_count,
                "singleToteCapacity": req.singleToteCapacity,
                "binCapacity": req.binCapacity,
                "markStart": req.markStart if use_top else None,
                "markEnd": req.markEnd if use_top else None,
            },
            "print": {"done": print_total, "total": print_total},
            "products": products,
            "invoices": planned["invoices"],
            "singleInvoices": planned["singles"],
            "pickedSingles": [],
            "currentIndex": 0,
            "runs": [{"scanned": False, "dests": []} for _ in products],
            "totes": [
                {"id": f"T{i+1}", "label": str(i + 1), "capacity": req.singleToteCapacity, "filled": 0}
                for i in range(tote_count)
            ],
            "singleStopped": False,
            "handedOff": {"top": False, "bottom": False},
        }
        snapshot = snapshot_of(state)
        con.execute(
            """
            INSERT INTO wh_pick_batch (batch_id, worker_id, cart_id, state_json, version, stage, closed, created_at)
            VALUES (?,?,?,?,?,?,0,?)
            """,
            (batch_id, user["user_id"], req.cartId, json.dumps(state, ensure_ascii=False), 1, state["stage"], _now()),
        )
        assigned = [item["invoiceNo"] for item in planned["invoices"]] + planned["singles"]
        for invoice_no in assigned:
            con.execute("UPDATE wh_order SET status = 'assigned' WHERE invoice_no = ?", (invoice_no,))
        _remember(con, req.requestId, batch_id, snapshot)
        _event(con, batch_id, "start", {"mode": req.mode})
        con.commit()
        return snapshot


@router.get("/batches/{batch_id}")
def restore_batch(batch_id: str, token: Optional[str] = None, authorization: Optional[str] = Header(default=None)):
    require_user(token, authorization)
    ensure_picking_tables()
    with get_connection() as con:
        row = con.execute("SELECT state_json, closed FROM wh_pick_batch WHERE batch_id = ?", (batch_id,)).fetchone()
        if not row or row[1]:
            raise HTTPException(status_code=404, detail="작업을 찾을 수 없습니다.")
        return snapshot_of(json.loads(row[0]))


def _mutate(batch_id: str, request_id: str, expected: int, token: Optional[str], authorization: Optional[str], work):
    require_user(token, authorization)
    ensure_picking_tables()
    with get_connection() as con:
        cached = _seen(con, request_id)
        if cached:
            con.commit()
            return cached
        state = _load_batch(con, batch_id)
        _ensure_version(state, expected)
        response = work(con, state)
        state["version"] += 1
        if isinstance(response, dict) and "snapshot" in response:
            response["snapshot"]["version"] = state["version"]
            if response.get("completedSnapshot"):
                response["completedSnapshot"]["version"] = state["version"]
        elif isinstance(response, dict) and "version" in response:
            response = snapshot_of(state)
        _save_batch(con, state)
        _mark_combo_picked(con, state)
        _remember(con, request_id, batch_id, response)
        con.commit()
        return response


@router.post("/batches/{batch_id}/begin")
def begin_picking(
    batch_id: str,
    req: VersionedRequest,
    token: Optional[str] = None,
    authorization: Optional[str] = Header(default=None),
):
    def work(con, state):
        if state["stage"] != "print_ready":
            _fail(400, "validation", "송장을 빈에 꽂은 뒤에 시작할 수 있습니다.", snapshot_of(state))
        first = next(iter(_relevant_indexes(state)), None)
        if first is None:
            state["stage"] = "batch_done"
        else:
            state["currentIndex"] = first
            state["stage"] = "await_scan"
        _event(con, batch_id, "begin")
        return snapshot_of(state)

    return _mutate(batch_id, req.requestId, req.expectedVersion, token, authorization, work)


@router.post("/batches/{batch_id}/scan")
def scan_product(
    batch_id: str,
    req: ScanRequest,
    token: Optional[str] = None,
    authorization: Optional[str] = Header(default=None),
):
    require_user(token, authorization)
    ensure_picking_tables()
    with get_connection() as con:
        cached = _seen(con, req.requestId)
        if cached:
            con.commit()
            return cached
        state = _load_batch(con, batch_id)
        code = req.barcode.strip().upper()
        if state["stage"] == "active":
            con.commit()
            return {
                "snapshot": snapshot_of(state),
                "result": "duplicate",
                "message": "이미 스캔한 상품입니다. 점등된 빈에 넣고 터치하세요.",
            }
        if state["stage"] != "await_scan":
            con.commit()
            return {"snapshot": snapshot_of(state), "result": "not_ready", "message": "지금은 스캔할 수 없습니다."}
        product = state["products"][state["currentIndex"]]
        if code != str(product["barcode"]).upper():
            con.commit()
            return {
                "snapshot": snapshot_of(state),
                "result": "mismatch",
                "message": "다른 상품입니다. 현재 위치의 상품 바코드를 스캔하세요.",
            }
        _ensure_version(state, req.expectedVersion)
        run = state["runs"][state["currentIndex"]]
        run["dests"] = _plan_dests(state, state["currentIndex"])
        run["scanned"] = True
        state["stage"] = "active"
        state["version"] += 1
        response = {"snapshot": snapshot_of(state), "result": "ok", "message": "점등된 빈에 상품을 넣고 터치하세요."}
        _save_batch(con, state)
        _remember(con, req.requestId, batch_id, response)
        _event(con, batch_id, "scan", {"barcode": code})
        con.commit()
        return response


@router.post("/batches/{batch_id}/put")
def put_item(
    batch_id: str,
    req: PutBody,
    token: Optional[str] = None,
    authorization: Optional[str] = Header(default=None),
):
    def work(con, state):
        if state["stage"] != "active":
            _fail(400, "validation", "스캔 후에 투입할 수 있습니다.", snapshot_of(state))
        dest = _find_dest(state, req.destination)
        if dest["status"] != "lit":
            _fail(400, "validation", "이미 처리된 목적지입니다.", snapshot_of(state))
        if req.qty != dest["target"]:
            _fail(400, "validation", "투입 수량이 목표와 다릅니다.", snapshot_of(state))
        dest["status"] = "done"
        dest["done"] = dest["target"]
        _apply_tote(state, dest["ref"], dest["done"])
        if dest["ref"]["type"] == "tote":
            product = state["products"][state["currentIndex"]]
            mark_picked_singles(con, state, str(product["barcode"]), int(dest["done"]), str(dest["ref"]["id"]))
        completed, before = _complete_if_done(state)
        _event(con, batch_id, "put", {"destination": dest["key"]})
        return {
            "snapshot": snapshot_of(state),
            "productCompleted": completed,
            "completedSnapshot": before,
        }

    return _mutate(batch_id, req.requestId, req.expectedVersion, token, authorization, work)


@router.post("/batches/{batch_id}/undo")
def undo_item(
    batch_id: str,
    req: UndoBody,
    token: Optional[str] = None,
    authorization: Optional[str] = Header(default=None),
):
    def work(con, state):
        if state["stage"] != "active":
            _fail(400, "validation", "현재 상품에서만 투입을 취소할 수 있습니다.", snapshot_of(state))
        dest = _find_dest(state, req.destination)
        if dest["status"] != "done":
            _fail(400, "validation", "완료된 목적지만 취소할 수 있습니다.", snapshot_of(state))
        if dest["ref"]["type"] == "tote":
            product = state["products"][state["currentIndex"]]
            unmark_picked_singles(con, state, str(product["barcode"]), int(dest["done"]), str(dest["ref"]["id"]))
        _apply_tote(state, dest["ref"], -dest["done"])
        dest["status"] = "lit"
        dest["done"] = 0
        _event(con, batch_id, "undo", {"destination": dest["key"]})
        return snapshot_of(state)

    return _mutate(batch_id, req.requestId, req.expectedVersion, token, authorization, work)


@router.post("/batches/{batch_id}/hold")
def hold_item(
    batch_id: str,
    req: HoldBody,
    token: Optional[str] = None,
    authorization: Optional[str] = Header(default=None),
):
    def work(con, state):
        if state["stage"] != "active":
            _fail(400, "validation", "스캔한 상품에서만 보류할 수 있습니다.", snapshot_of(state))
        if not req.destinations:
            _fail(400, "validation", "보류할 빈을 선택하세요.", snapshot_of(state))
        targets = [_find_dest(state, ref) for ref in req.destinations]
        if any(dest["status"] != "lit" for dest in targets):
            _fail(400, "validation", "이미 처리된 목적지가 포함되어 있습니다.", snapshot_of(state))
        for dest in targets:
            dest["status"] = "held"
        completed, before = _complete_if_done(state)
        _event(con, batch_id, "hold", {"reason": req.reason, "pickedQty": req.pickedQty})
        return {
            "snapshot": snapshot_of(state),
            "productCompleted": completed,
            "completedSnapshot": before,
        }

    return _mutate(batch_id, req.requestId, req.expectedVersion, token, authorization, work)


@router.post("/batches/{batch_id}/stop-single")
def stop_single(
    batch_id: str,
    req: VersionedRequest,
    token: Optional[str] = None,
    authorization: Optional[str] = Header(default=None),
):
    def work(con, state):
        state["singleStopped"] = True
        run = state["runs"][state["currentIndex"]]
        if run["scanned"]:
            for dest in run["dests"]:
                if dest["ref"]["type"] == "tote" and dest["status"] == "lit":
                    dest["status"] = "held"
            _complete_if_done(state)
        elif state["stage"] == "await_scan" and not _is_relevant(state, state["products"][state["currentIndex"]]):
            _advance(state)
        _event(con, batch_id, "stop_single")
        return snapshot_of(state, {"level": "info", "text": "단건 수거를 중지했습니다. 미수거 예약을 해제했습니다."})

    return _mutate(batch_id, req.requestId, req.expectedVersion, token, authorization, work)


@router.post("/batches/{batch_id}/handoff")
def handoff(
    batch_id: str,
    req: HandoffBody,
    token: Optional[str] = None,
    authorization: Optional[str] = Header(default=None),
):
    def work(con, state):
        if state["stage"] != "batch_done":
            _fail(400, "validation", "모든 상품이 끝난 뒤에 인계할 수 있습니다.", snapshot_of(state))
        if req.part not in {"top", "bottom"}:
            _fail(400, "validation", "인계 구역이 올바르지 않습니다.", snapshot_of(state))
        state["handedOff"][req.part] = True
        _event(con, batch_id, "handoff", {"part": req.part})
        return snapshot_of(state)

    return _mutate(batch_id, req.requestId, req.expectedVersion, token, authorization, work)


@router.post("/batches/{batch_id}/close")
def close_batch(batch_id: str, token: Optional[str] = None, authorization: Optional[str] = Header(default=None)):
    require_user(token, authorization)
    ensure_picking_tables()
    with get_connection() as con:
        row = con.execute(
            "SELECT state_json, closed FROM wh_pick_batch WHERE batch_id = ?",
            (batch_id,),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="작업을 찾을 수 없습니다.")
        if not row[1]:
            _settle_closed_batch(con, json.loads(row[0]))
            con.execute("UPDATE wh_pick_batch SET closed = 1 WHERE batch_id = ?", (batch_id,))
            bump_live(con, "close")
        con.commit()
    return {"ok": True}


@router.get("/live")
def picking_live(token: Optional[str] = None, authorization: Optional[str] = Header(default=None)):
    require_user(token, authorization)
    ensure_picking_tables()
    with get_connection() as con:
        return live_snapshot(con)


@router.get("/live/stream")
async def picking_live_stream(token: Optional[str] = None, authorization: Optional[str] = Header(default=None)):
    require_user(token, authorization)
    ensure_picking_tables()

    async def events():
        last = -1
        idle = 0
        while True:
            with get_connection() as con:
                revision = current_revision(con)["revision"]
                payload = None
                if revision != last:
                    payload = live_snapshot(con)
            if payload is not None:
                last = int(payload["revision"])
                idle = 0
                yield f"event: live\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"
            else:
                idle += 1
                if idle >= 60:
                    idle = 0
                    yield ": ping\n\n"
            await asyncio.sleep(0.25)

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.get("/dashboard")
def picking_dashboard(token: Optional[str] = None, authorization: Optional[str] = Header(default=None)):
    require_user(token, authorization)
    ensure_picking_tables()
    with get_connection() as con:
        data = dashboard(con)
        data.update(mark_summary(con))
        data.update(print_scope_options(con))
        data["gaps"] = list_gaps(con)
        return data


@router.get("/orders")
def list_orders(
    token: Optional[str] = None,
    authorization: Optional[str] = Header(default=None),
    page: Optional[int] = None,
    pageSize: int = 20,
):
    require_user(token, authorization)
    ensure_picking_tables()
    with get_connection() as con:
        rows = con.execute(
            """
            SELECT o.invoice_no, o.ordered_at, o.status, o.urgent, o.recipient_name, o.phone, o.order_no,
                   COUNT(l.id) AS lines,
                   SUM(l.qty) AS qty,
                   CASE WHEN EXISTS (
                     SELECT 1 FROM wh_pdf_page p WHERE p.invoice_no = o.invoice_no
                   ) THEN 1 ELSE 0 END AS has_pdf,
                   o.mark_no,
                   COUNT(DISTINCT l.sku) AS skus,
                   o.reverse_status,
                   o.vendor_name,
                   MAX(CASE WHEN TRIM(COALESCE(l.location, '')) = '' THEN 1 ELSE 0 END) AS missing_location,
                   GROUP_CONCAT(l.location, ', ') AS locations
            FROM wh_order o
            LEFT JOIN wh_order_line l ON l.invoice_no = o.invoice_no
            GROUP BY o.invoice_no
            ORDER BY CASE WHEN o.mark_no IS NULL THEN 1 ELSE 0 END, o.mark_no, o.urgent DESC, o.ordered_at, o.invoice_no
            """
        ).fetchall()
        latest_pdf = latest_pdf_file_ids(con)
    orders = [
        {
            "invoiceNo": row[0],
            "orderedAt": row[1],
            "status": row[2],
            "urgent": bool(row[3]),
            "recipientName": row[4] or "",
            "phone": row[5] or "",
            "orderNo": row[6] or "",
            "lines": row[7],
            "qty": row[8] or 0,
            "hasPdf": bool(row[9]),
            "markNo": int(row[10]) if row[10] is not None else None,
            "isSingle": int(row[11] or 0) == 1 and int(row[8] or 0) == 1,
            "reverseStatus": row[12] or "",
            "vendorName": row[13] or "",
            "pdfFileId": latest_pdf.get(row[0]),
            "missingLocation": bool(row[14]),
            "locations": list(dict.fromkeys(part.strip() for part in str(row[15] or "").split(",") if part.strip())),
        }
        for row in rows
    ]
    total = len(orders)
    if page is None:
        return {"orders": orders, "total": total, "page": 1, "pageSize": total or pageSize}
    size = max(1, min(int(pageSize or 20), 100))
    current = max(1, int(page or 1))
    start = (current - 1) * size
    return {
        "orders": orders[start : start + size],
        "total": total,
        "page": current,
        "pageSize": size,
    }


@router.post("/orders/excel")
async def upload_order_excel(
    file: UploadFile = File(...),
    token: Optional[str] = None,
    authorization: Optional[str] = Header(default=None),
):
    user = require_user(token, authorization)
    ensure_picking_tables()
    content = await file.read()
    filename = file.filename or "orders.xlsx"
    try:
        frame = read_order_excel(content, filename)
    except Exception as exc:
        _fail(400, "validation", f"엑셀을 읽지 못했습니다: {exc}")
    rows, errors = parse_order_rows(frame)
    if errors and not rows:
        _fail(400, "validation", " / ".join(errors[:5]))
    with get_connection() as con:
        result = save_excel_orders(con, rows, filename, user["nickname"] or user["username"])
        bump_live(con, "excel")
        con.commit()
    result["warnings"] = errors
    return result


@router.post("/orders/pdf")
async def upload_invoice_pdf(
    file: UploadFile = File(...),
    token: Optional[str] = None,
    authorization: Optional[str] = Header(default=None),
):
    user = require_user(token, authorization)
    ensure_picking_tables()
    content = await file.read()
    filename = file.filename or "invoices.pdf"
    if not filename.lower().endswith(".pdf"):
        _fail(400, "validation", "PDF 파일만 저장할 수 있습니다.")
    with get_connection() as con:
        try:
            result = save_pdf(con, content, filename, user["nickname"] or user["username"])
        except Exception as exc:
            con.rollback()
            _fail(400, "validation", f"PDF를 저장하지 못했습니다: {exc}")
        rematch_pdf_pages(con)
        bump_live(con, "pdf")
        con.commit()
    return result


@router.post("/urgent/search")
def search_urgent(
    req: UrgentSearchRequest,
    token: Optional[str] = None,
    authorization: Optional[str] = Header(default=None),
):
    require_user(token, authorization)
    ensure_picking_tables()
    if not any([req.query.strip(), req.name.strip(), req.phone.strip(), req.barcode.strip(), req.invoiceNo.strip()]):
        _fail(400, "validation", "이름, 연락처, 바코드, 송장번호 중 하나를 입력하세요.")
    with get_connection() as con:
        return {"candidates": find_urgent_candidates(con, req.name, req.phone, req.barcode, req.invoiceNo, req.query)}


@router.get("/urgent")
def get_urgent_list(token: Optional[str] = None, authorization: Optional[str] = Header(default=None)):
    require_user(token, authorization)
    ensure_picking_tables()
    with get_connection() as con:
        return {"items": list_urgent(con)}


@router.post("/urgent")
def create_urgent(
    req: UrgentRegisterRequest,
    token: Optional[str] = None,
    authorization: Optional[str] = Header(default=None),
):
    user = require_user(token, authorization)
    ensure_picking_tables()
    with get_connection() as con:
        try:
            register_urgent(con, req.invoiceNo, user["nickname"] or user["username"], req.name, req.phone, req.barcode)
        except ValueError as exc:
            con.rollback()
            _fail(400, "validation", str(exc))
        bump_live(con, "urgent")
        con.commit()
        items = list_urgent(con)
    return {"ok": True, "invoiceNo": req.invoiceNo, "items": items}


@router.delete("/urgent/{invoice_no}")
def delete_urgent(
    invoice_no: str,
    token: Optional[str] = None,
    authorization: Optional[str] = Header(default=None),
):
    require_user(token, authorization)
    ensure_picking_tables()
    with get_connection() as con:
        try:
            result = unregister_urgent(con, invoice_no)
        except ValueError as exc:
            con.rollback()
            _fail(400, "validation", str(exc))
        bump_live(con, "urgent_delete")
        con.commit()
        items = list_urgent(con)
    return {"ok": True, **result, "items": items}


@router.get("/print-jobs")
def list_print_jobs(token: Optional[str] = None, authorization: Optional[str] = Header(default=None)):
    require_user(token, authorization)
    ensure_picking_tables()
    with get_connection() as con:
        rows = con.execute(
            """
            SELECT j.batch_id, j.status, j.invoice_count, j.created_at, j.completed_at, b.stage, b.cart_id
            FROM wh_print_job j
            LEFT JOIN wh_pick_batch b ON b.batch_id = j.batch_id
            ORDER BY j.created_at DESC
            """
        ).fetchall()
    return {
        "jobs": [
            {
                "batchId": row[0],
                "status": row[1],
                "invoiceCount": row[2],
                "createdAt": row[3],
                "completedAt": row[4],
                "stage": row[5],
                "cartId": row[6],
            }
            for row in rows
        ]
    }


@router.get("/print-jobs/{batch_id}/pdf")
def download_print_pdf(batch_id: str, token: Optional[str] = None, authorization: Optional[str] = Header(default=None)):
    require_user(token, authorization)
    ensure_picking_tables()
    with get_connection() as con:
        row = con.execute("SELECT pdf_path FROM wh_print_job WHERE batch_id = ?", (batch_id,)).fetchone()
    if not row or not row[0]:
        raise HTTPException(status_code=404, detail="출력용 PDF가 없습니다.")
    return FileResponse(row[0], media_type="application/pdf", filename=f"{batch_id}.pdf")


@router.post("/print-jobs/{batch_id}/complete")
def complete_print_job(batch_id: str, token: Optional[str] = None, authorization: Optional[str] = Header(default=None)):
    require_user(token, authorization)
    ensure_picking_tables()
    with get_connection() as con:
        job = con.execute("SELECT status FROM wh_print_job WHERE batch_id = ?", (batch_id,)).fetchone()
        if not job:
            _fail(404, "validation", "출력 작업을 찾을 수 없습니다.")
        row = con.execute("SELECT state_json, closed FROM wh_pick_batch WHERE batch_id = ?", (batch_id,)).fetchone()
        if not row or row[1]:
            _fail(404, "validation", "작업을 찾을 수 없습니다.")
        state = json.loads(row[0])
        if state["stage"] == "printing":
            state["print"]["done"] = state["print"]["total"]
            state["stage"] = "print_ready"
            state["version"] += 1
            con.execute(
                "UPDATE wh_pick_batch SET state_json = ?, version = ?, stage = ? WHERE batch_id = ?",
                (json.dumps(state, ensure_ascii=False), state["version"], state["stage"], batch_id),
            )
        con.execute(
            "UPDATE wh_print_job SET status = 'done', completed_at = ? WHERE batch_id = ?",
            (_now(), batch_id),
        )
        bump_live(con, "print")
        con.commit()
        return snapshot_of(state)


@router.get("/marks")
def get_marks(token: Optional[str] = None, authorization: Optional[str] = Header(default=None)):
    require_user(token, authorization)
    ensure_picking_tables()
    with get_connection() as con:
        return mark_summary(con)


def _print_job_id(start_no: int | None, end_no: int | None, pdf_file_id: int | None, vendor_name: str | None) -> str:
    if start_no and end_no:
        return f"marks-{start_no}-{end_no}"
    vendor = (vendor_name or "").strip()
    if pdf_file_id:
        return f"marks-pdf-{pdf_file_id}"
    if vendor:
        return f"marks-vendor-{vendor}"
    return "marks-all"


def _collect_print_invoices(
    con: sqlite3.Connection,
    *,
    start_no: int | None,
    end_no: int | None,
    pdf_file_id: int | None,
    vendor_name: str | None,
    assign_missing: bool,
) -> list[dict]:
    if start_no and end_no:
        invoices = invoices_for_mark_range(con, start_no, end_no, max_count=None)
    else:
        if assign_missing:
            scope = scoped_invoice_nos(con, pdf_file_id=pdf_file_id, vendor_name=vendor_name)
            assign_combo_marks(con, _load_lines(con), scope)
        invoices = invoices_for_print_scope(con, pdf_file_id=pdf_file_id, vendor_name=vendor_name)
    return sorted(invoices, key=lambda item: int(item["markNo"]))


@router.post("/marks/assign")
def assign_marks(
    req: Optional[MarkPrintRequest] = None,
    token: Optional[str] = None,
    authorization: Optional[str] = Header(default=None),
):
    require_user(token, authorization)
    ensure_picking_tables()
    body = req or MarkPrintRequest()
    with get_connection() as con:
        scope = scoped_invoice_nos(con, pdf_file_id=body.pdfFileId, vendor_name=body.vendorName)
        result = assign_combo_marks(con, _load_lines(con), scope)
        bump_live(con, "mark")
        con.commit()
        return result


@router.post("/marks/print")
def print_marked_invoices(
    req: MarkPrintRequest,
    token: Optional[str] = None,
    authorization: Optional[str] = Header(default=None),
):
    require_user(token, authorization)
    ensure_picking_tables()
    with get_connection() as con:
        try:
            invoices = _collect_print_invoices(
                con,
                start_no=req.startNo,
                end_no=req.endNo,
                pdf_file_id=req.pdfFileId,
                vendor_name=req.vendorName,
                assign_missing=True,
            )
            start_no = int(invoices[0]["markNo"])
            end_no = int(invoices[-1]["markNo"])
            job_id = _print_job_id(req.startNo, req.endNo, req.pdfFileId, req.vendorName)
            path = build_mark_print_pdf(con, invoices, filename=f"{job_id}.pdf")
        except ValueError as exc:
            con.rollback()
            _fail(400, "validation", str(exc))
        con.execute(
            """
            INSERT OR REPLACE INTO wh_print_job (batch_id, pdf_path, status, invoice_count, created_at)
            VALUES (?, ?, 'pending', ?, ?)
            """,
            (job_id, path, len(invoices), _now()),
        )
        bump_live(con, "print")
        con.commit()
    return {
        "startNo": start_no,
        "endNo": end_no,
        "invoiceCount": len(invoices),
        "invoices": invoices,
        "pdfFileId": req.pdfFileId,
        "vendorName": req.vendorName,
    }


@router.get("/marks/pdf")
def download_mark_pdf(
    startNo: Optional[int] = None,
    endNo: Optional[int] = None,
    pdfFileId: Optional[int] = None,
    vendorName: Optional[str] = None,
    token: Optional[str] = None,
    authorization: Optional[str] = Header(default=None),
):
    require_user(token, authorization)
    ensure_picking_tables()
    job_id = _print_job_id(startNo, endNo, pdfFileId, vendorName)
    with get_connection() as con:
        row = con.execute("SELECT pdf_path FROM wh_print_job WHERE batch_id = ?", (job_id,)).fetchone()
        if not row or not row[0]:
            try:
                invoices = _collect_print_invoices(
                    con,
                    start_no=startNo,
                    end_no=endNo,
                    pdf_file_id=pdfFileId,
                    vendor_name=vendorName,
                    assign_missing=False,
                )
                path = build_mark_print_pdf(con, invoices, filename=f"{job_id}.pdf")
            except ValueError as exc:
                _fail(400, "validation", str(exc))
            con.execute(
                """
                INSERT OR REPLACE INTO wh_print_job (batch_id, pdf_path, status, invoice_count, created_at)
                VALUES (?, ?, 'pending', ?, ?)
                """,
                (job_id, path, len(invoices), _now()),
            )
            con.commit()
            row = (path,)
    return FileResponse(row[0], media_type="application/pdf", filename=f"{job_id}.pdf")


@router.get("/reverse/queue")
def reverse_queue(token: Optional[str] = None, authorization: Optional[str] = Header(default=None)):
    require_user(token, authorization)
    ensure_picking_tables()
    with get_connection() as con:
        return list_reverse_queue(con)


@router.post("/reverse/scan")
def reverse_scan(
    req: ReverseScanRequest,
    token: Optional[str] = None,
    authorization: Optional[str] = Header(default=None),
):
    user = require_user(token, authorization)
    ensure_picking_tables()
    with get_connection() as con:
        cached = _seen(con, req.requestId)
        if cached:
            con.commit()
            return cached
        try:
            payload = claim_by_barcode(con, req.barcode, user["nickname"] or user["username"])
        except ValueError as exc:
            con.rollback()
            _fail(400, "validation", str(exc))
        _remember(con, req.requestId, None, payload)
        bump_live(con, "reverse_scan", f"단건 역발행 스캔 {payload.get('invoiceNo')}")
        con.commit()
        return payload


@router.get("/reverse/{invoice_no}/pdf")
def reverse_pdf(
    invoice_no: str,
    token: Optional[str] = None,
    authorization: Optional[str] = Header(default=None),
):
    require_user(token, authorization)
    ensure_picking_tables()
    with get_connection() as con:
        try:
            reprint_payload(con, invoice_no)
            path = build_reverse_pdf(con, invoice_no)
        except ValueError as exc:
            _fail(400, "validation", str(exc))
        con.commit()
    return FileResponse(path, media_type="application/pdf", filename=f"{invoice_no}.pdf")


@router.post("/reverse/{invoice_no}/complete")
def reverse_complete(
    invoice_no: str,
    req: ReverseInvoiceRequest,
    token: Optional[str] = None,
    authorization: Optional[str] = Header(default=None),
):
    require_user(token, authorization)
    ensure_picking_tables()
    with get_connection() as con:
        cached = _seen(con, req.requestId)
        if cached:
            con.commit()
            return cached
        try:
            payload = complete_issue(con, invoice_no)
        except ValueError as exc:
            con.rollback()
            _fail(400, "validation", str(exc))
        _remember(con, req.requestId, None, payload)
        bump_live(con, "reverse_complete", f"단건 역발행 완료 {invoice_no}")
        con.commit()
        return payload


@router.post("/reverse/{invoice_no}/release")
def reverse_release(
    invoice_no: str,
    req: ReverseInvoiceRequest,
    token: Optional[str] = None,
    authorization: Optional[str] = Header(default=None),
):
    require_user(token, authorization)
    ensure_picking_tables()
    with get_connection() as con:
        cached = _seen(con, req.requestId)
        if cached:
            con.commit()
            return cached
        try:
            payload = release_claim(con, invoice_no)
        except ValueError as exc:
            con.rollback()
            _fail(400, "validation", str(exc))
        _remember(con, req.requestId, None, payload)
        bump_live(con, "reverse_release", f"단건 역발행 해제 {invoice_no}")
        con.commit()
        return payload


@router.post("/reverse/{invoice_no}/reprint")
def reverse_reprint(
    invoice_no: str,
    req: ReverseInvoiceRequest,
    token: Optional[str] = None,
    authorization: Optional[str] = Header(default=None),
):
    require_user(token, authorization)
    ensure_picking_tables()
    with get_connection() as con:
        cached = _seen(con, req.requestId)
        if cached:
            con.commit()
            return cached
        try:
            payload = reprint_payload(con, invoice_no)
        except ValueError as exc:
            con.rollback()
            _fail(400, "validation", str(exc))
        _remember(con, req.requestId, None, payload)
        bump_live(con, "reverse_reprint", f"단건 송장 재출력 {invoice_no}")
        con.commit()
        return payload


@router.post("/gaps/scan")
def gap_scan(
    req: GapScanRequest,
    token: Optional[str] = None,
    authorization: Optional[str] = Header(default=None),
):
    user = require_user(token, authorization)
    ensure_picking_tables()
    with get_connection() as con:
        try:
            payload = scan_gap(
                con,
                kind=req.kind,
                invoice_no=req.invoiceNo,
                barcode=req.barcode,
                worker=user["nickname"] or user["username"],
                file_id=req.fileId,
                page_index=req.pageIndex,
            )
        except ValueError as exc:
            con.rollback()
            _fail(400, "validation", str(exc))
        bump_live(con, "gap_scan", f"불일치 송장 스캔 {payload.get('invoiceNo')}")
        con.commit()
        return payload


@router.get("/gaps/pdf")
def gap_pdf(
    fileId: int,
    pageIndex: int,
    token: Optional[str] = None,
    authorization: Optional[str] = Header(default=None),
):
    require_user(token, authorization)
    ensure_picking_tables()
    with get_connection() as con:
        try:
            path = build_gap_pdf(con, fileId, pageIndex)
        except ValueError as exc:
            _fail(400, "validation", str(exc))
        con.commit()
    return FileResponse(path, media_type="application/pdf", filename=f"gap-{fileId}-{pageIndex}.pdf")
