"""창고 출고·피킹·역발행 진행 스냅샷. 화면은 이 자료만 그린다."""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime

from backend.app.services.picking.gaps import list_gaps
from backend.app.services.picking.intake import dashboard
from backend.app.services.picking.marking import mark_summary
from backend.app.services.picking.reverse_issue import list_reverse_queue

STAGE_LABELS = {
    "print_ready": "시작 대기",
    "await_scan": "스캔 대기",
    "active": "투입 중",
    "batch_done": "피킹 완료",
}

KIND_LABELS = {
    "excel": "주문 엑셀 저장",
    "pdf": "송장 PDF 저장",
    "urgent": "긴급 등록",
    "urgent_delete": "긴급 해제",
    "mark": "합포장 마킹",
    "print": "합포장 송장 인쇄",
    "start": "태블릿 피킹 시작",
    "begin": "태블릿 작업 시작",
    "scan": "태블릿 상품 스캔",
    "put": "태블릿 빈 투입",
    "undo": "태블릿 투입 취소",
    "hold": "태블릿 보류",
    "stop_single": "단건 수거 중지",
    "handoff": "태블릿 인계",
    "close": "태블릿 작업 종료",
    "reverse_scan": "단건 역발행 스캔",
    "reverse_complete": "단건 역발행 완료",
    "reverse_release": "단건 역발행 해제",
    "reverse_reprint": "단건 송장 재출력",
    "gap_scan": "불일치 송장 스캔",
}


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def ensure_live_tables(con: sqlite3.Connection) -> None:
    con.executescript(
        """
        CREATE TABLE IF NOT EXISTS wh_live_revision (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            revision INTEGER NOT NULL,
            kind TEXT,
            updated_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS wh_live_event (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            kind TEXT NOT NULL,
            message TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        """
    )
    row = con.execute("SELECT revision FROM wh_live_revision WHERE id = 1").fetchone()
    if not row:
        con.execute(
            "INSERT INTO wh_live_revision (id, revision, kind, updated_at) VALUES (1, 0, '', ?)",
            (_now(),),
        )


def bump_live(con: sqlite3.Connection, kind: str, message: str | None = None) -> int:
    ensure_live_tables(con)
    text = message or KIND_LABELS.get(kind) or kind
    now = _now()
    con.execute(
        """
        UPDATE wh_live_revision
        SET revision = revision + 1, kind = ?, updated_at = ?
        WHERE id = 1
        """,
        (kind, now),
    )
    con.execute(
        "INSERT INTO wh_live_event (kind, message, created_at) VALUES (?,?,?)",
        (kind, text, now),
    )
    con.execute(
        """
        DELETE FROM wh_live_event
        WHERE id NOT IN (SELECT id FROM wh_live_event ORDER BY id DESC LIMIT 40)
        """
    )
    row = con.execute("SELECT revision FROM wh_live_revision WHERE id = 1").fetchone()
    return int(row[0] if row else 0)


def current_revision(con: sqlite3.Connection) -> dict:
    ensure_live_tables(con)
    row = con.execute(
        "SELECT revision, kind, updated_at FROM wh_live_revision WHERE id = 1"
    ).fetchone()
    return {
        "revision": int(row[0] if row else 0),
        "kind": (row[1] or "") if row else "",
        "updatedAt": (row[2] or "") if row else "",
    }


def _is_single_row(skus: int, qty: int) -> bool:
    return int(skus or 0) == 1 and int(qty or 0) == 1


def _order_counts(con: sqlite3.Connection) -> dict:
    rows = con.execute(
        """
        SELECT o.invoice_no, o.status, o.urgent, o.mark_no, o.reverse_status,
               COUNT(DISTINCT l.sku) AS skus, COALESCE(SUM(l.qty), 0) AS qty
        FROM wh_order o
        LEFT JOIN wh_order_line l ON l.invoice_no = o.invoice_no
        GROUP BY o.invoice_no
        """
    ).fetchall()
    counts = {
        "total": 0,
        "comboOpen": 0,
        "comboAssigned": 0,
        "comboPicked": 0,
        "singleOpen": 0,
        "singleAssigned": 0,
        "singlePicked": 0,
        "singleIssued": 0,
        "urgentOpen": 0,
    }
    for _invoice, status, urgent, _mark, reverse_status, skus, qty in rows:
        counts["total"] += 1
        single = _is_single_row(skus, qty)
        if single:
            if reverse_status == "issued" or status == "issued":
                counts["singleIssued"] += 1
            elif status == "picked":
                counts["singlePicked"] += 1
            elif status == "assigned":
                counts["singleAssigned"] += 1
            else:
                counts["singleOpen"] += 1
        else:
            if status == "assigned":
                counts["comboAssigned"] += 1
            elif status == "picked":
                counts["comboPicked"] += 1
            elif status == "open":
                counts["comboOpen"] += 1
        if status == "open" and urgent:
            counts["urgentOpen"] += 1
    return counts


def _batch_progress(state: dict) -> dict:
    products = state.get("products") or []
    runs = state.get("runs") or []
    done_products = 0
    total_products = 0
    done_units = 0
    total_units = 0
    for index, product in enumerate(products):
        bins = product.get("bins") or {}
        singles = int(product.get("singles") or 0)
        relevant = bool(bins) or (singles > 0 and not state.get("singleStopped") and state.get("totes"))
        if not relevant:
            continue
        total_products += 1
        run = runs[index] if index < len(runs) else {"dests": []}
        dests = run.get("dests") or []
        if dests and all(dest.get("status") in {"done", "held"} for dest in dests):
            done_products += 1
        for dest in dests:
            total_units += int(dest.get("target") or 0)
            done_units += int(dest.get("done") or 0)
        if not dests:
            for qty in bins.values():
                total_units += int(qty)
            if singles and not state.get("singleStopped"):
                total_units += singles
    return {
        "doneProducts": done_products,
        "totalProducts": total_products,
        "doneUnits": done_units,
        "totalUnits": total_units,
    }


def _active_batches(con: sqlite3.Connection) -> list[dict]:
    from backend.app.api.picking import snapshot_of

    rows = con.execute(
        """
        SELECT b.batch_id, b.cart_id, b.state_json, b.stage, b.created_at, u.nickname, u.username
        FROM wh_pick_batch b
        LEFT JOIN users u ON u.user_id = b.worker_id
        WHERE b.closed = 0
        ORDER BY b.created_at DESC
        """
    ).fetchall()
    batches = []
    for batch_id, cart_id, state_json, stage, created_at, nickname, username in rows:
        state = json.loads(state_json)
        snap = snapshot_of(state)
        progress = _batch_progress(state)
        product = snap.get("product") or {}
        cart = snap.get("cart") or {}
        batches.append(
            {
                "batchId": batch_id,
                "cartId": cart_id,
                "batchNo": cart.get("batchNo"),
                "worker": nickname or username or "",
                "stage": stage,
                "stageLabel": STAGE_LABELS.get(stage, stage),
                "mode": cart.get("mode"),
                "markStart": cart.get("markStart"),
                "markEnd": cart.get("markEnd"),
                "binCount": cart.get("binCount") or 0,
                "createdAt": created_at,
                "productName": product.get("name") or "",
                "barcode": product.get("barcode") or "",
                "location": product.get("recommendedLocation") or "",
                "productIndex": snap.get("productIndex") or {"current": 0, "total": 0},
                "progress": progress,
                "bins": snap.get("bins") or [],
                "totes": snap.get("totes") or [],
            }
        )
    return batches


def live_snapshot(con: sqlite3.Connection) -> dict:
    ensure_live_tables(con)
    revision = current_revision(con)
    dash = dashboard(con)
    dash["gaps"] = list_gaps(con)
    marks = mark_summary(con)
    counts = _order_counts(con)
    reverse = list_reverse_queue(con)
    claimed = [item for item in reverse.get("pending") or [] if item.get("reverseStatus") == "claimed"]
    pending = [item for item in reverse.get("pending") or [] if item.get("reverseStatus") != "claimed"]
    events = [
        {"kind": row[0], "message": row[1], "createdAt": row[2]}
        for row in con.execute(
            "SELECT kind, message, created_at FROM wh_live_event ORDER BY id DESC LIMIT 20"
        )
    ]
    batches = _active_batches(con)
    return {
        **revision,
        "outbound": {
            **dash,
            **marks,
            **counts,
        },
        "picking": {
            "activeCount": len(batches),
            "batches": batches,
        },
        "reverse": {
            "pendingCount": len(pending),
            "claimedCount": len(claimed),
            "issuedCount": reverse.get("issuedCount") or 0,
            "pending": pending[:30],
            "claimed": claimed[:20],
            "issued": (reverse.get("issued") or [])[:20],
        },
        "events": events,
    }
