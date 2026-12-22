"""배송봇 회수신청 어댑터.

웹 '회수신청'과 같은 접수 함수(`create_pickup_for`)를 얇게 감싼다. 검증·중복 방지·우체국 호출·저장은 기존 코드가 한다.
이 파일은 (1) 말하지 않은 값의 기본값, (2) 우편번호·상세주소·수거일 보완, (3) 결과 정리만 맡는다.

- 품명은 의류, 박스는 극소가 기본이다(웹 화면의 기본값과 같다).
- 수거일을 말하지 않으면 웹과 같이 다음 영업일로 제안한다. 요약에서 '(기본)'으로 보여 주고 확인을 받는다.
- 상세주소(동·호수, 층)가 없으면 우체국 수거가 안 되므로 반드시 묻는다.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any, Dict, List, Optional, Tuple

from fastapi import HTTPException

from backend.app.api.kpost_pickup.common import ensure_pickup_tables
from backend.app.api.kpost_pickup.pickup import SOURCE_BOT, PickupSubmitRequest, create_pickup_for
from backend.app.config import settings
from backend.app.services.epost.client import has_epost_credentials
from backend.app.services.epost.fields import (
    PICKUP_BOX_SIZE_MAP,
    default_ret_visit_iso,
    nearest_pickup_days,
    normalize_phone,
    normalize_ret_visit_ymd,
    pickup_block_reason,
    pickup_max_days,
    pickup_window,
    split_pickup_address,
    today_kst,
    validate_pickup_address_detail,
)
from backend.app.services.shipping_domestic import UNKNOWN_ACTOR_NAME, find_zip
from backend.app.services.shipping_nlu import normalize_box_size
from logic.db import get_connection

logger = logging.getLogger(__name__)

DEFAULT_GOODS_NAME = "의류"
DEFAULT_BOX_SIZE = "MICRO"
DEFAULT_BOX_LABEL = "극소"
MAX_BOXES = 20  # 봇에서 한 번에 접수할 수 있는 송장 수. 웹은 99장까지.
MAX_RANGE_DAYS = 10  # 기간으로 접수할 때 한 번에 접수하는 수거일 수(날짜마다 우체국에 따로 접수한다).
MAX_RANGE_INVOICES = 30  # 기간 접수 전체 송장 수 상한(수거일 수 × 하루 박스 수).
_WEEKDAYS = "월화수목금토일"


def fmt_day(iso: str) -> str:
    """'2026-12-28' → '12/28(월)'."""
    d = date.fromisoformat(iso)
    return f"{d.month}/{d.day}({_WEEKDAYS[d.weekday()]})"


def _to_iso(text: str) -> Optional[str]:
    ymd = re.sub(r"\D", "", str(text or ""))[:8]
    if len(ymd) != 8:
        return None
    try:
        return date(int(ymd[:4]), int(ymd[4:6]), int(ymd[6:8])).isoformat()
    except ValueError:
        return None


@dataclass
class Prepared:
    """우편번호·상세주소·수거일을 채운 뒤의 초안."""

    fields: Dict[str, Any]
    missing: List[str] = field(default_factory=list)
    notices: List[str] = field(default_factory=list)
    zip_source: str = ""  # "" | "address" | "history" | "kakao"
    pickup_date: str = ""  # 실제로 접수할 첫 수거일(YYYY-MM-DD). 비어 있으면 아직 정하지 못한 것
    date_defaulted: bool = False
    # 기간 접수: 실제로 접수할 모든 수거일(하루만이면 1개)과, 기간 안에서 건너뛴 날(휴무일)과 이유
    pickup_dates: List[str] = field(default_factory=list)
    skipped: List[Tuple[str, str]] = field(default_factory=list)

    @property
    def is_range(self) -> bool:
        return len(self.pickup_dates) > 1

    @property
    def complete(self) -> bool:
        return not self.missing and bool(self.pickup_date)


def box_size_code(fields: Dict[str, Any]) -> str:
    """접수할 박스 규격 코드. 말하지 않았거나 알 수 없으면 기본(극소)."""
    return normalize_box_size(fields.get("box_size")) or DEFAULT_BOX_SIZE


def box_spec(fields: Dict[str, Any]) -> Dict[str, Any]:
    return PICKUP_BOX_SIZE_MAP[box_size_code(fields)]


def box_count(fields: Dict[str, Any]) -> int:
    """접수할 송장 장수(박스 수). 말하지 않으면 1장."""
    try:
        count = int(fields.get("box_quantity") or 1)
    except (TypeError, ValueError):
        count = 1
    return max(1, min(count, MAX_BOXES))


def prepare(fields: Dict[str, Any]) -> Prepared:
    """우편번호·상세주소·수거일을 정리하고 모자란 것을 알려 준다. 접수 행은 만들지 않는다."""
    ensure_pickup_tables()
    data = dict(fields)
    prepared = Prepared(fields=data)

    addr1 = str(data.get("addr1") or "").strip()
    if addr1 and not data.get("zipcode"):
        found, cleaned, source = find_zip(addr1)
        if found:
            data["zipcode"] = found
            data["addr1"] = cleaned
            prepared.zip_source = source

    # 웹과 같은 규칙으로 도로명 주소와 상세주소를 나눈다(주소 끝에 '3층' 같은 상세가 붙은 경우).
    addr1 = str(data.get("addr1") or "").strip()
    if addr1:
        road, detail = split_pickup_address(addr1, str(data.get("addr2") or ""))
        problem = validate_pickup_address_detail(detail)
        if road:
            data["addr1"] = road
        if detail:
            data["addr2"] = detail
        else:
            data.pop("addr2", None)
        if problem:
            prepared.missing.append("addr2")
            if detail:  # 한 글자 숫자만 같은 경우. 값은 버리고 이유를 알려 준다.
                data.pop("addr2", None)
                prepared.notices.append(problem)

    requested = str(data.get("pickup_date") or "").strip()
    requested_end = str(data.get("pickup_date_end") or "").strip()
    if requested_end:
        _plan_range(prepared, data, requested, requested_end)
    elif requested:
        iso = _to_iso(requested)
        # 오늘·과거는 주말/공휴일 여부와 상관없이 먼저 거절한다(웹과 같은 '오늘 이후' 규칙).
        # 범위(오늘 초과 ~ 오늘+N일)를 벗어난 날짜는 주말이어도 '기간 밖' 안내가 먼저 나가게 한다.
        in_window = bool(iso) and today_kst().isoformat() < iso <= (today_kst() + timedelta(days=pickup_max_days())).isoformat()
        reason = pickup_block_reason(iso) if in_window else None
        try:
            if reason:
                raise _UnavailableDate(iso, reason)
            ymd = normalize_ret_visit_ymd(requested)
            prepared.pickup_date = f"{ymd[:4]}-{ymd[4:6]}-{ymd[6:8]}"
            prepared.pickup_dates = [prepared.pickup_date]
        except _UnavailableDate as exc:
            data.pop("pickup_date", None)
            prepared.notices.append(_unavailable_notice(exc.iso, exc.reason))
            prepared.missing.append("pickup_date")
        except ValueError as exc:
            data.pop("pickup_date", None)
            first, last = pickup_window()
            prepared.notices.append(f"{exc} 수거는 {fmt_day(first)}부터 {fmt_day(last)}까지 신청할 수 있어요.")
            prepared.missing.append("pickup_date")
    else:
        prepared.pickup_date = default_ret_visit_iso()
        prepared.pickup_dates = [prepared.pickup_date]
        prepared.date_defaulted = True
    return prepared


class _UnavailableDate(ValueError):
    def __init__(self, iso: str, reason: str) -> None:
        super().__init__(reason)
        self.iso = iso
        self.reason = reason


def _unavailable_notice(iso: str, reason: str) -> str:
    """휴무일을 골랐을 때: 왜 안 되는지와 가장 가까운 수거 가능일을 알려 준다."""
    before, after = nearest_pickup_days(iso)
    text = f"{fmt_day(iso)}은 {reason}이에요. 토·일·공휴일에는 수거할 수 없어요."
    options = [fmt_day(day) for day in (before, after) if day]
    if options:
        text += f" 가까운 수거 가능일은 {' 또는 '.join(options)}이에요."
    return text


def _plan_range(prepared: "Prepared", data: Dict[str, Any], requested: str, requested_end: str) -> None:
    """'시작일~종료일' 기간을 수거 가능일로 풀어낸다. 주말·공휴일은 건너뛰고 건너뛴 날을 알려 준다."""
    first, last = pickup_window()
    start = _to_iso(requested) if requested else first
    end = _to_iso(requested_end)
    problem = ""
    if not start or not end:
        problem = "기간의 날짜 형식이 올바르지 않아요. (예: 회수일: 12/28, 회수종료일: 1/5)"
    elif start <= today_kst().isoformat():
        problem = f"수거 시작일은 오늘 이후여야 해요. {fmt_day(first)}부터 신청할 수 있어요."
    elif end < start:
        problem = f"종료일({fmt_day(end)})이 시작일({fmt_day(start)})보다 빨라요."
    elif end > last:
        problem = f"수거는 {fmt_day(last)}까지만 신청할 수 있어요. 종료일을 {fmt_day(last)} 이전으로 알려 주세요."
    days: List[str] = []
    skipped: List[Tuple[str, str]] = []
    if not problem:
        day = date.fromisoformat(start)
        stop = date.fromisoformat(end)
        while day <= stop:
            iso = day.isoformat()
            reason = pickup_block_reason(iso)
            if reason:
                skipped.append((iso, reason))
            else:
                days.append(iso)
            day += timedelta(days=1)
        boxes = box_count(data)
        if not days:
            problem = "그 기간에는 수거할 수 있는 평일이 없어요. 다른 기간을 알려 주세요."
        elif len(days) > MAX_RANGE_DAYS:
            problem = (
                f"기간에 수거일이 {len(days)}일이에요. 한 번에 최대 {MAX_RANGE_DAYS}일까지 접수할 수 있어요. 기간을 줄여 주세요."
            )
        elif len(days) * boxes > MAX_RANGE_INVOICES:
            problem = (
                f"수거일 {len(days)}일 × 박스 {boxes}개 = 송장 {len(days) * boxes}장이에요. "
                f"한 번에 최대 {MAX_RANGE_INVOICES}장까지 접수할 수 있어요. 기간이나 박스 수를 줄여 주세요."
            )
    if problem:
        # 초안에는 시작일·종료일을 그대로 두어, 고칠 쪽만 다시 말하면 되게 한다.
        prepared.notices.append(problem)
        prepared.missing.append("pickup_date")
        return
    prepared.pickup_dates = days
    prepared.pickup_date = days[0]
    prepared.skipped = skipped


# ─────────────────────────────────────
# 접수
# ─────────────────────────────────────


@dataclass
class SubmitResult:
    ok: bool
    tracking_nos: List[str] = field(default_factory=list)
    requested: int = 1
    partial: bool = False
    price: str = ""  # 송장 1장당 요금
    pickup_date: str = ""
    duplicate: bool = False
    message: str = ""
    # True면 우체국에는 접수됐을 수 있다. 같은 내용을 바로 다시 보내지 않게 안내한다.
    uncertain: bool = False
    # 기간 접수: 날짜별 송장번호, 건너뛴 날(휴무일), 중간에 실패한 날과 이유
    by_day: Dict[str, List[str]] = field(default_factory=dict)
    skipped: List[Tuple[str, str]] = field(default_factory=list)
    failed_day: str = ""
    failed_message: str = ""
    days_requested: int = 1
    duplicate_days: List[str] = field(default_factory=list)


def build_request(prepared: Prepared, day: str = "") -> PickupSubmitRequest:
    fields = prepared.fields
    return PickupSubmitRequest(
        recipient_name=str(fields.get("recipient_name") or ""),
        recipient_phone=str(fields.get("recipient_phone") or ""),
        zipcode=str(fields.get("zipcode") or ""),
        addr1=str(fields.get("addr1") or ""),
        addr2=str(fields.get("addr2") or ""),
        pickup_date=day or prepared.pickup_date,
        goods_name=str(fields.get("goods_name") or "").strip() or DEFAULT_GOODS_NAME,
        box_size=box_size_code(fields),
        box_quantity=box_count(fields),
        notes=str(fields.get("notes") or ""),
        confirm=True,
        test_mode=False,
    )


def submit(fields: Dict[str, Any], *, actor_name: str) -> SubmitResult:
    """확인이 끝난 초안을 접수한다. 동기 함수이므로 호출자는 스레드에서 실행한다."""
    if not has_epost_credentials():
        # 연결이 없으면 기존 함수가 '테스트 접수'로 저장하는데, 봇에서는 실접수처럼 보이면 안 된다.
        return SubmitResult(ok=False, message="우체국 연결 설정이 없어 접수할 수 없어요. 관리자에게 알려 주세요.")

    prepared = prepare(fields)
    if not prepared.complete:
        return SubmitResult(ok=False, message="접수에 필요한 정보가 아직 모자라요. 내용을 다시 확인해 주세요.")

    name = (actor_name or "").strip() or UNKNOWN_ACTOR_NAME
    days = prepared.pickup_dates or [prepared.pickup_date]
    if len(days) == 1:
        result = _submit_one(build_request(prepared, days[0]), name)
        result.skipped = list(prepared.skipped)
        return result
    return _submit_range(prepared, days, name)


def _submit_range(prepared: Prepared, days: List[str], name: str) -> SubmitResult:
    """수거일마다 1건씩(하루 박스 수만큼 송장) 차례로 접수한다.

    날짜별 중복 방지(같은 접수자·연락처·수거일)가 이미 있으므로, 중간에 실패해 다시 '네'를 보내면
    이미 접수된 날은 새로 접수하지 않고 남은 날만 접수한다.
    """
    total = SubmitResult(ok=True, days_requested=len(days), pickup_date=days[0], skipped=list(prepared.skipped))
    total.requested = box_count(prepared.fields) * len(days)
    duplicates = 0
    for day in days:
        one = _submit_one(build_request(prepared, day), name)
        if not one.ok:
            if not total.by_day:
                # 첫 날부터 실패하면 아무것도 접수되지 않았다. 단일 접수와 같은 실패로 돌려준다.
                one.skipped = list(prepared.skipped)
                one.days_requested = len(days)
                return one
            total.failed_day = day
            total.failed_message = one.message
            total.uncertain = one.uncertain
            break
        total.by_day[day] = list(one.tracking_nos)
        total.tracking_nos.extend(one.tracking_nos)
        total.price = one.price or total.price
        if one.duplicate:
            duplicates += 1
            total.duplicate_days.append(day)
        if one.partial:
            total.partial = True
            total.failed_day = day
            total.failed_message = "이 날짜는 박스 일부만 접수됐어요."
            break
    total.duplicate = duplicates == len(total.by_day) and bool(total.by_day)
    return total


def _submit_one(request: PickupSubmitRequest, name: str) -> SubmitResult:
    try:
        created = create_pickup_for(request, user_name=name, source=SOURCE_BOT)
    except HTTPException as exc:
        detail = str(exc.detail or "").strip()
        if exc.status_code == 400:
            return SubmitResult(ok=False, message=detail or "입력한 내용을 다시 확인해 주세요.")
        if exc.status_code == 502 and detail.startswith("EPost Error") and "이미 접수되었을 수 있습니다" not in detail:
            # 우체국이 내용을 보고 거절한 경우(접수 안 됨). 날짜 문제일 수 있어 가능한 기간을 함께 알려 준다.
            first, last = pickup_window()
            return SubmitResult(
                ok=False,
                message=(
                    f"우체국이 접수를 받지 않았어요. ({detail})\n"
                    f"수거일이 원인이면 {fmt_day(first)}~{fmt_day(last)} 사이 평일로 다시 알려 주세요."
                ),
            )
        logger.warning("shipping bot pickup submit failed: status=%s", exc.status_code)
        return SubmitResult(
            ok=False,
            uncertain=True,
            message="우체국 접수 중 문제가 생겼어요. 접수가 됐는지 확인되지 않았어요.",
        )
    except Exception:
        logger.exception("shipping bot pickup submit error")
        return SubmitResult(
            ok=False,
            uncertain=True,
            message="접수 중 문제가 생겼어요. 접수가 됐는지 확인되지 않았어요.",
        )

    if created.get("is_test"):
        # 위에서 연결을 확인했으므로 일어나면 안 되는 경우. 실접수처럼 안내하지 않는다.
        return SubmitResult(ok=False, message="테스트로만 저장돼 실접수가 되지 않았어요. 관리자에게 알려 주세요.")

    trackings = [
        str(item or "").strip()
        for item in (created.get("tracking_nos") or [created.get("tracking_no")])
    ]
    trackings = [item for item in trackings if item]
    if not trackings:
        # 접수 완료라고 하면서 송장번호를 못 알려 주는 일이 없게 한다. 우체국에는 접수됐을 수 있다.
        return SubmitResult(
            ok=False,
            uncertain=True,
            message="접수는 처리됐는데 수거 송장번호를 받지 못했어요.",
        )
    return SubmitResult(
        ok=True,
        tracking_nos=trackings,
        requested=request.box_quantity,
        partial=bool(created.get("partial")),
        price=str(created.get("price") or ""),
        pickup_date=request.pickup_date,
        duplicate=bool(created.get("duplicate_guard")),
    )


# ─────────────────────────────────────
# 저장된 주소지 (웹 회수신청의 "저장된 주소지 별칭")
# ─────────────────────────────────────

SAVED_FIELD_KEYS = ("recipient_name", "recipient_phone", "zipcode", "addr1", "addr2")
MAX_LISTED_LABELS = 15


@dataclass
class SavedLookup:
    """저장된 주소지 조회 결과. status: ok | empty | none | ambiguous"""

    status: str
    label: str = ""
    fields: Dict[str, Any] = field(default_factory=dict)
    labels: List[str] = field(default_factory=list)
    message: str = ""


def _label_key(text: str) -> str:
    return "".join(str(text or "").split()).lower()


def _saved_rows() -> List[Dict[str, Any]]:
    """저장된 주소지는 직원 모두가 함께 쓴다(대신 접수해 줄 수 있어야 하므로). 등록한 사람 이름만 함께 가져온다."""
    ensure_pickup_tables()
    cols = "s.label, s.recipient_name, s.recipient_phone, s.zipcode, s.addr1, s.addr2"
    with get_connection() as con:
        try:
            rows = con.execute(
                f"SELECT {cols}, COALESCE(u.nickname, '') FROM saved_recipients s "
                "LEFT JOIN users u ON u.user_id = s.user_id ORDER BY s.label COLLATE NOCASE, s.id"
            ).fetchall()
        except Exception:  # users 테이블이 없는 환경
            rows = [
                tuple(row) + ("",)
                for row in con.execute(f"SELECT {cols} FROM saved_recipients s ORDER BY s.label COLLATE NOCASE, s.id").fetchall()
            ]
    result: List[Dict[str, Any]] = []
    seen: set = set()
    for row in rows:
        item = {
            "label": str(row[0] or ""),
            "recipient_name": str(row[1] or ""),
            "recipient_phone": normalize_phone(str(row[2] or "")),
            "zipcode": str(row[3] or ""),
            "addr1": str(row[4] or ""),
            "addr2": str(row[5] or ""),
            "owner": str(row[6] or ""),
        }
        # 같은 별칭에 이름·연락처·주소가 모두 같은 것은 한 번만 쓴다(직원마다 따로 저장해 둔 중복).
        same = tuple(
            _label_key(item[name]) for name in ("label", "recipient_name", "recipient_phone", "zipcode", "addr1", "addr2")
        )
        if same in seen:
            continue
        seen.add(same)
        result.append(item)
    return result


def _shown_label(row: Dict[str, Any], rows: List[Dict[str, Any]]) -> str:
    """같은 별칭을 여러 사람이 등록했다면 등록자를 붙여 구분한다."""
    same = [r for r in rows if _label_key(r["label"]) == _label_key(row["label"])]
    return f"{row['label']}({row['owner']})" if len(same) > 1 and row.get("owner") else row["label"]


def list_saved() -> SavedLookup:
    """저장된 주소지 별칭 목록(읽기 전용, 전 직원 공용)."""
    rows = _saved_rows()
    if not rows:
        return SavedLookup(
            status="empty",
            message="저장된 주소지가 없어요. 웹의 '저장된 주소지' 화면에서 먼저 등록해 주세요.",
        )
    return SavedLookup(status="ok", labels=[_shown_label(row, rows) for row in rows], fields={"items": rows})


_LABEL_OWNER_TAIL = re.compile(r"^(.*?)\s*[\(（]\s*([^()（）]+?)\s*[\)）]$")


def match_saved_label(name: str) -> Optional[SavedLookup]:
    """이름 칸에 저장된 주소지 별칭이 그대로 들어온 경우만(정확히 일치) 그 주소지를 돌려준다. 아니면 None."""
    text = str(name or "").strip()
    if not text:
        return None
    rows = _saved_rows()
    key = _label_key(text)
    tail = _LABEL_OWNER_TAIL.match(text)
    hits = [row for row in rows if _label_key(row["label"]) == key or _label_key(_shown_label(row, rows)) == key]
    if not hits and tail:
        base_key, owner_key = _label_key(tail.group(1)), _label_key(tail.group(2))
        hits = [row for row in rows if _label_key(row["label"]) == base_key and _label_key(row["owner"]) == owner_key]
    if len(hits) != 1:
        return None
    return load_saved(_shown_label(hits[0], rows))


def load_saved(wanted: str) -> SavedLookup:
    """별칭으로 저장된 주소지를 찾는다. 정확히 같은 별칭을 우선하고, 없으면 하나로 정해질 때만 부분 일치를 쓴다."""
    rows = _saved_rows()
    if not rows:
        return SavedLookup(status="empty", message="저장된 주소지가 없어요. 지금은 주소를 직접 보내 주세요.")
    key = _label_key(wanted)
    labels = [_shown_label(row, rows) for row in rows][:MAX_LISTED_LABELS]
    # 목록에 '별칭(등록자)'로 보였던 이름을 그대로 말한 경우
    shown_exact = [row for row in rows if _label_key(_shown_label(row, rows)) == key]
    if len(shown_exact) == 1:
        row = shown_exact[0]
        return SavedLookup(
            status="ok",
            label=row["label"],
            fields={name: row[name] for name in SAVED_FIELD_KEYS if row.get(name)},
        )
    tail = _LABEL_OWNER_TAIL.match(str(wanted or "").strip())
    if tail:
        base_key, owner_key = _label_key(tail.group(1)), _label_key(tail.group(2))
        owned = [row for row in rows if _label_key(row["label"]) == base_key and _label_key(row["owner"]) == owner_key]
        if len(owned) == 1:
            row = owned[0]
            return SavedLookup(
                status="ok",
                label=row["label"],
                fields={name: row[name] for name in SAVED_FIELD_KEYS if row.get(name)},
            )
        if tail.group(1).strip():
            key = base_key  # 등록자를 못 찾으면 별칭만으로 찾는다.
    exact = [row for row in rows if _label_key(row["label"]) == key]
    pool = exact or [
        row for row in rows if key and (key in _label_key(row["label"]) or _label_key(row["label"]) in key)
    ]
    if len(pool) == 1:
        row = pool[0]
        return SavedLookup(
            status="ok",
            label=row["label"],
            fields={name: row[name] for name in SAVED_FIELD_KEYS if row.get(name)},
        )
    if pool:
        shown = [_shown_label(row, rows) for row in pool][:MAX_LISTED_LABELS]
        return SavedLookup(
            status="ambiguous",
            labels=shown,
            message=f"'{wanted}'와 비슷한 저장된 주소지가 여러 개예요: " + ", ".join(shown) + ". 하나만 골라 말해 주세요.",
        )
    return SavedLookup(
        status="none",
        labels=labels,
        message=f"'{wanted}' 별칭의 저장된 주소지를 찾지 못했어요. 저장된 주소지: " + ", ".join(labels),
    )


def web_link() -> str:
    base = (settings.FRONTEND_URL or "https://tillion.io.kr").rstrip("/")
    return f"{base}/kpost-pickup-list"
