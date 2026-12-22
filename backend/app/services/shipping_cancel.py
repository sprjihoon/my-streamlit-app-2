"""배송봇: 직전 접수 취소.

봇으로 접수가 끝나면 그 접수(국내출고 송장 N장 / 회수신청 송장 N장)를 사용자·대화방별로 하나만 기억한다.
'직전 접수 취소'라고 하면 내용을 보여 주고 '네'를 받은 뒤에만 기존 취소 함수(웹과 같은 우체국 취소)를 부른다.

- 기억하는 것은 접수 번호뿐이다. 이름·주소 같은 값은 취소 안내를 만들 때 접수 목록(DB)에서 읽는다.
- 24시간이 지나면 봇으로 취소하지 않는다(웹 접수목록에서 한다). 남의 접수는 이 기록에 없으므로 취소할 수 없다.
- 우체국이 취소를 받아 주지 않으면 취소됐다고 말하지 않고, 접수 상태도 바꾸지 않는다.
"""
from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from fastapi import HTTPException

from backend.app.config import settings
from logic.db import get_connection

logger = logging.getLogger(__name__)

KIND_DOMESTIC = "domestic"
KIND_PICKUP = "pickup"
KIND_LABELS = {KIND_DOMESTIC: "국내출고(택배접수)", KIND_PICKUP: "회수신청"}

LAST_ORDER_TTL_SEC = 24 * 3600
PENDING_TTL_SEC = 300
MAX_REFS = 40  # 기간 접수(최대 30장)까지 담는다.
_KST = timezone(timedelta(hours=9))


def _now() -> float:
    return time.time()


def _ensure() -> None:
    with get_connection() as con:
        con.execute(
            """
            CREATE TABLE IF NOT EXISTS shipping_bot_last_orders (
                user_id TEXT NOT NULL,
                scope TEXT NOT NULL,
                kind TEXT NOT NULL,
                refs TEXT NOT NULL,
                created_ts REAL NOT NULL,
                pending_ts REAL,
                PRIMARY KEY (user_id, scope)
            )
            """
        )
        con.commit()


def record_last_order(user_id: str, scoped: str, kind: str, refs: List[Any]) -> None:
    """접수가 성공한 직후 호출한다. 국내출고는 접수 id, 회수신청은 수거 송장번호를 넣는다. 실패해도 접수는 막지 않는다."""
    cleaned = [r for r in refs if r not in (None, "")][:MAX_REFS]
    if kind not in KIND_LABELS or not cleaned:
        return
    try:
        _ensure()
        with get_connection() as con:
            con.execute(
                """
                INSERT INTO shipping_bot_last_orders (user_id, scope, kind, refs, created_ts, pending_ts)
                VALUES (?, ?, ?, ?, ?, NULL)
                ON CONFLICT(user_id, scope) DO UPDATE SET
                    kind = excluded.kind, refs = excluded.refs,
                    created_ts = excluded.created_ts, pending_ts = NULL
                """,
                (user_id, scoped, kind, json.dumps(cleaned), _now()),
            )
            con.commit()
    except Exception:
        logger.warning("shipping bot last order record failed")


def get_last(user_id: str, scoped: str) -> Optional[Dict[str, Any]]:
    try:
        _ensure()
        with get_connection() as con:
            row = con.execute(
                "SELECT kind, refs, created_ts FROM shipping_bot_last_orders WHERE user_id = ? AND scope = ?",
                (user_id, scoped),
            ).fetchone()
    except Exception:
        logger.warning("shipping bot last order read failed")
        return None
    if not row:
        return None
    try:
        refs = json.loads(row[1] or "[]")
    except ValueError:
        return None
    created = float(row[2] or 0)
    return {"kind": row[0], "refs": refs, "created_ts": created, "expired": _now() - created > LAST_ORDER_TTL_SEC}


def clear_last(user_id: str, scoped: str) -> None:
    try:
        _ensure()
        with get_connection() as con:
            con.execute("DELETE FROM shipping_bot_last_orders WHERE user_id = ? AND scope = ?", (user_id, scoped))
            con.commit()
    except Exception:
        logger.warning("shipping bot last order clear failed")


def set_pending(user_id: str, scoped: str) -> None:
    _ensure()
    with get_connection() as con:
        con.execute(
            "UPDATE shipping_bot_last_orders SET pending_ts = ? WHERE user_id = ? AND scope = ?",
            (_now(), user_id, scoped),
        )
        con.commit()


def clear_pending(user_id: str, scoped: str) -> None:
    try:
        _ensure()
        with get_connection() as con:
            con.execute(
                "UPDATE shipping_bot_last_orders SET pending_ts = NULL WHERE user_id = ? AND scope = ?",
                (user_id, scoped),
            )
            con.commit()
    except Exception:
        logger.warning("shipping bot cancel pending clear failed")


def pending_active(user_id: str, scoped: str) -> bool:
    """'직전 접수를 취소할까요?'에 대한 답을 기다리는 중인가."""
    try:
        _ensure()
        with get_connection() as con:
            row = con.execute(
                "SELECT pending_ts FROM shipping_bot_last_orders WHERE user_id = ? AND scope = ?",
                (user_id, scoped),
            ).fetchone()
    except Exception:
        return False
    return bool(row and row[0] and _now() - float(row[0]) <= PENDING_TTL_SEC)


# ─────────────────────────────────────
# 대상 조회·취소
# ─────────────────────────────────────


@dataclass
class Item:
    ref_id: int
    tracking_no: str
    recipient_name: str
    status: str

    @property
    def canceled(self) -> bool:
        return self.status == "canceled"


def load_items(last: Dict[str, Any]) -> List[Item]:
    refs = list(last.get("refs") or [])
    if not refs:
        return []
    marks = ",".join("?" for _ in refs)
    try:
        with get_connection() as con:
            if last["kind"] == KIND_DOMESTIC:
                rows = con.execute(
                    f"SELECT id, tracking_no, recipient_name, status FROM domestic_shipments WHERE id IN ({marks}) ORDER BY id",
                    [int(r) for r in refs],
                ).fetchall()
            else:
                rows = con.execute(
                    f"SELECT id, tracking_no, recipient_name, status FROM kpost_pickup_requests "
                    f"WHERE tracking_no IN ({marks}) ORDER BY id",
                    [str(r) for r in refs],
                ).fetchall()
    except Exception:
        logger.warning("shipping bot cancel target read failed")
        return []
    return [Item(int(r[0]), str(r[1] or ""), str(r[2] or ""), str(r[3] or "")) for r in rows]


@dataclass
class CancelResult:
    cancelled: List[str] = field(default_factory=list)
    failed: List[tuple] = field(default_factory=list)  # (송장번호, 이유)
    already: List[str] = field(default_factory=list)


def _reason(exc: Exception) -> str:
    if isinstance(exc, HTTPException):
        return str(exc.detail or "").strip()[:120] or "우체국이 취소를 받아 주지 않았어요."
    return "취소 중 문제가 생겼어요."


def cancel_items(kind: str, items: List[Item], *, actor_name: str) -> CancelResult:
    """동기 함수. 호출자는 스레드에서 실행한다. 하나씩 취소하고, 실패한 것만 따로 모아 돌려준다."""
    from backend.app.api.domestic_shipping import cancel_domestic_for
    from backend.app.api.kpost_pickup.tracking import cancel_pickup_for
    from backend.app.services.shipping_domestic import UNKNOWN_ACTOR_NAME

    name = (actor_name or "").strip() or UNKNOWN_ACTOR_NAME
    result = CancelResult()
    for item in items:
        label = item.tracking_no or str(item.ref_id)
        if item.canceled:
            result.already.append(label)
            continue
        try:
            if kind == KIND_DOMESTIC:
                done = cancel_domestic_for(item.ref_id, user_name=name, source="bot")
            else:
                done = cancel_pickup_for(item.ref_id, user_name=name, strict=True, source="bot")
        except Exception as exc:  # HTTPException 포함. 상태는 바뀌지 않았다.
            logger.warning("shipping bot cancel failed: kind=%s id=%s", kind, item.ref_id)
            result.failed.append((label, _reason(exc)))
            continue
        (result.already if done.get("already") else result.cancelled).append(label)
    return result


# ─────────────────────────────────────
# 응답 문구
# ─────────────────────────────────────

NO_LAST = (
    "취소할 직전 접수가 없어요. 봇으로 접수한 뒤 24시간 안의 접수만 취소할 수 있어요. "
    "그 밖의 접수는 웹 접수목록에서 취소해 주세요."
)


def list_link(kind: str) -> str:
    base = (settings.FRONTEND_URL or "https://tillion.io.kr").rstrip("/")
    return f"{base}/domestic-shipping-list" if kind == KIND_DOMESTIC else f"{base}/kpost-pickup-list"


def _clock(ts: float) -> str:
    try:
        return datetime.fromtimestamp(ts, _KST).strftime("%H:%M")
    except (OverflowError, OSError, ValueError):
        return ""


def render_confirm(kind: str, items: List[Item], created_ts: float) -> str:
    lines = ["직전 접수를 취소할까요?", f"[{KIND_LABELS[kind]}] 송장 {len(items)}장"]
    for item in items:
        who = f" ({item.recipient_name})" if item.recipient_name else ""
        lines.append(f"• {item.tracking_no or '(송장번호 없음)'}{who}")
    clock = _clock(created_ts)
    if clock:
        lines.append(f"접수 시각: {clock}")
    lines.append("우체국에 취소를 요청해요. 취소되면 이 송장은 쓸 수 없어요.")
    lines.append("취소하려면 '네', 그대로 두려면 '아니'라고 보내 주세요.")
    return "\n".join(lines)


def render_result(kind: str, result: CancelResult) -> str:
    link = list_link(kind)
    label = KIND_LABELS[kind]
    if result.failed and not result.cancelled:
        reason = result.failed[0][1]
        return (
            f"{label} 접수를 취소하지 못했어요. {reason}\n"
            f"접수는 그대로예요. 접수목록에서 확인해 주세요: {link}"
        )
    lines = []
    if result.failed:
        lines.append("일부만 취소됐어요.")
    else:
        lines.append(f"직전 {label} 접수를 취소했어요.")
    if result.cancelled:
        lines.append("취소된 송장: " + ", ".join(result.cancelled))
    if result.already:
        lines.append("이미 취소돼 있던 송장: " + ", ".join(result.already))
    for tracking, reason in result.failed:
        lines.append(f"취소 못한 송장: {tracking} — {reason}")
    if result.failed:
        lines.append(f"취소 못한 송장은 접수목록에서 확인해 주세요: {link}")
    return "\n".join(lines)
