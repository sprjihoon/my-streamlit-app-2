"""배송봇 회수신청 어댑터.

웹 '회수신청'과 같은 접수 함수(`create_pickup_for`)를 얇게 감싼다. 검증·중복 방지·우체국 호출·저장은 기존 코드가 한다.
이 파일은 (1) 말하지 않은 값의 기본값, (2) 우편번호·상세주소·수거일 보완, (3) 결과 정리만 맡는다.

- 품명은 의류, 박스는 극소가 기본이다(웹 화면의 기본값과 같다).
- 수거일을 말하지 않으면 웹과 같이 다음 영업일로 제안한다. 요약에서 '(기본)'으로 보여 주고 확인을 받는다.
- 상세주소(동·호수, 층)가 없으면 우체국 수거가 안 되므로 반드시 묻는다.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from fastapi import HTTPException

from backend.app.api.kpost_pickup.common import ensure_pickup_tables
from backend.app.api.kpost_pickup.pickup import SOURCE_BOT, PickupSubmitRequest, create_pickup_for
from backend.app.config import settings
from backend.app.services.epost.client import has_epost_credentials
from backend.app.services.epost.fields import (
    PICKUP_BOX_SIZE_MAP,
    default_ret_visit_iso,
    normalize_phone,
    normalize_ret_visit_ymd,
    split_pickup_address,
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


@dataclass
class Prepared:
    """우편번호·상세주소·수거일을 채운 뒤의 초안."""

    fields: Dict[str, Any]
    missing: List[str] = field(default_factory=list)
    notices: List[str] = field(default_factory=list)
    zip_source: str = ""  # "" | "address" | "history" | "kakao"
    pickup_date: str = ""  # 실제로 접수할 수거일(YYYY-MM-DD). 비어 있으면 아직 정하지 못한 것
    date_defaulted: bool = False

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
    if requested:
        try:
            ymd = normalize_ret_visit_ymd(requested)
            prepared.pickup_date = f"{ymd[:4]}-{ymd[4:6]}-{ymd[6:8]}"
        except ValueError as exc:
            data.pop("pickup_date", None)
            prepared.notices.append(str(exc))
            prepared.missing.append("pickup_date")
    else:
        prepared.pickup_date = default_ret_visit_iso()
        prepared.date_defaulted = True
    return prepared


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


def build_request(prepared: Prepared) -> PickupSubmitRequest:
    fields = prepared.fields
    return PickupSubmitRequest(
        recipient_name=str(fields.get("recipient_name") or ""),
        recipient_phone=str(fields.get("recipient_phone") or ""),
        zipcode=str(fields.get("zipcode") or ""),
        addr1=str(fields.get("addr1") or ""),
        addr2=str(fields.get("addr2") or ""),
        pickup_date=prepared.pickup_date,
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

    request = build_request(prepared)
    name = (actor_name or "").strip() or UNKNOWN_ACTOR_NAME
    try:
        created = create_pickup_for(request, user_name=name, source=SOURCE_BOT)
    except HTTPException as exc:
        detail = str(exc.detail or "").strip()
        if exc.status_code == 400:
            return SubmitResult(ok=False, message=detail or "입력한 내용을 다시 확인해 주세요.")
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
        pickup_date=prepared.pickup_date,
        duplicate=bool(created.get("duplicate_guard")),
    )


# ─────────────────────────────────────
# 저장된 주소지 (웹 회수신청의 "저장된 주소지 별칭")
# ─────────────────────────────────────

SAVED_FIELD_KEYS = ("recipient_name", "recipient_phone", "zipcode", "addr1", "addr2")
MAX_LISTED_LABELS = 15


@dataclass
class SavedLookup:
    """저장된 주소지 조회 결과. status: ok | unlinked | empty | none | ambiguous"""

    status: str
    label: str = ""
    fields: Dict[str, Any] = field(default_factory=dict)
    labels: List[str] = field(default_factory=list)
    message: str = ""


def _label_key(text: str) -> str:
    return "".join(str(text or "").split()).lower()


def _name_key(text: Any) -> str:
    return " ".join(str(text or "").split())


def web_user_id_for_works(works_user_id: str, works_name: str = "") -> Optional[int]:
    """웍스 사용자와 연결된 웹 계정.

    1) users.naver_works_id가 웍스 ID와 정확히 같으면 그 계정(여러 개면 신뢰하지 않는다).
    2) 연결된 계정이 없을 때만, 웍스에 등록된 이름이 웹 이름(nickname) 또는 아이디(username)와
       똑같고 그런 계정이 정확히 한 명일 때 그 계정. 다른 웍스 ID가 이미 연결된 계정은 제외한다.
    """
    works_id = str(works_user_id or "").strip()
    if not works_id:
        return None
    with get_connection() as con:
        try:
            rows = con.execute("SELECT user_id FROM users WHERE naver_works_id = ?", (works_id,)).fetchall()
            if rows:
                # 같은 웍스 ID가 여러 계정에 붙어 있으면 누구 것인지 알 수 없으므로 쓰지 않는다.
                return int(rows[0][0]) if len(rows) == 1 else None
            name = _name_key(works_name)
            if not name:
                return None
            candidates = con.execute(
                "SELECT user_id, username, nickname, naver_works_id FROM users"
            ).fetchall()
        except Exception:
            return None
    matched = []
    for user_id, username, nickname, linked_id in candidates:
        if name not in (_name_key(nickname), _name_key(username)):
            continue
        linked_id = str(linked_id or "").strip()
        # 웹에서 계정을 만들 때 비워 두면 아이디가 대신 들어간다. 그건 '연결'이 아니므로 허용하고,
        # 다른 웍스 ID가 따로 지정된 계정은 다른 사람이므로 제외한다.
        if linked_id and linked_id != str(username or "").strip():
            continue
        matched.append(int(user_id))
    return matched[0] if len(matched) == 1 else None


def _saved_rows(web_user_id: int) -> List[Dict[str, Any]]:
    ensure_pickup_tables()
    with get_connection() as con:
        rows = con.execute(
            """
            SELECT label, recipient_name, recipient_phone, zipcode, addr1, addr2
            FROM saved_recipients WHERE user_id = ? ORDER BY created_at DESC, id DESC
            """,
            (web_user_id,),
        ).fetchall()
    return [
        {
            "label": str(row[0] or ""),
            "recipient_name": str(row[1] or ""),
            "recipient_phone": normalize_phone(str(row[2] or "")),
            "zipcode": str(row[3] or ""),
            "addr1": str(row[4] or ""),
            "addr2": str(row[5] or ""),
        }
        for row in rows
    ]


def _account_hint(web_user_id: int) -> str:
    """연결된 웹 계정을 알려 줘서 '다른 계정에 저장했는지' 바로 확인할 수 있게 한다."""
    try:
        with get_connection() as con:
            row = con.execute("SELECT username, nickname FROM users WHERE user_id = ?", (web_user_id,)).fetchone()
    except Exception:
        return ""
    if not row:
        return ""
    nickname = str(row[1] or "").strip()
    username = str(row[0] or "").strip()
    return f"{nickname}({username})" if nickname and username else (nickname or username)


def _works_id_hint(works_user_id: str) -> str:
    return f" (내 웍스 ID: {str(works_user_id or '').strip()})" if str(works_user_id or "").strip() else ""


def _empty_message(web_user_id: int, works_user_id: str, tail: str) -> str:
    account = _account_hint(web_user_id)
    head = f"연결된 웹 계정 {account}에 저장된 주소지가 없어요." if account else "저장된 주소지가 없어요."
    return (
        f"{head} 저장된 주소지는 웹에 로그인한 계정별로 따로 저장돼요. "
        f"주소지를 저장한 웹 계정의 사용자 정보에 웍스 ID를 연결해 달라고 관리자에게 요청해 주세요{_works_id_hint(works_user_id)}. {tail}"
    )


def _unlinked_message(works_user_id: str) -> str:
    return (
        "웹 계정과 웍스 계정이 연결돼 있지 않아 저장된 주소지를 불러올 수 없어요. "
        "웍스 이름과 똑같은 웹 계정도 찾지 못했어요. "
        f"관리자에게 사용자 정보의 웍스 ID 연결을 요청해 주세요{_works_id_hint(works_user_id)}. 지금은 주소를 직접 보내 주세요."
    )


def list_saved(works_user_id: str, works_name: str = "") -> SavedLookup:
    """내 저장된 주소지 별칭 목록(읽기 전용)."""
    web_id = web_user_id_for_works(works_user_id, works_name)
    if web_id is None:
        return SavedLookup(status="unlinked", message=_unlinked_message(works_user_id))
    rows = _saved_rows(web_id)
    if not rows:
        return SavedLookup(
            status="empty",
            message=_empty_message(web_id, works_user_id, "이 계정으로 웹 회수신청 화면에서 '해당 정보 저장하기'로 먼저 저장해 주세요."),
        )
    return SavedLookup(status="ok", labels=[row["label"] for row in rows], fields={"items": rows})


def load_saved(works_user_id: str, wanted: str, works_name: str = "") -> SavedLookup:
    """별칭으로 내 저장된 주소지를 찾는다. 정확히 같은 별칭을 우선하고, 없으면 하나로 정해질 때만 부분 일치를 쓴다."""
    web_id = web_user_id_for_works(works_user_id, works_name)
    if web_id is None:
        return SavedLookup(status="unlinked", message=_unlinked_message(works_user_id))
    rows = _saved_rows(web_id)
    if not rows:
        return SavedLookup(status="empty", message=_empty_message(web_id, works_user_id, "지금은 주소를 직접 보내 주세요."))
    key = _label_key(wanted)
    labels = [row["label"] for row in rows][:MAX_LISTED_LABELS]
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
        return SavedLookup(
            status="ambiguous",
            labels=[row["label"] for row in pool][:MAX_LISTED_LABELS],
            message=f"'{wanted}'와 비슷한 저장된 주소지가 여러 개예요: " + ", ".join(row["label"] for row in pool[:MAX_LISTED_LABELS]),
        )
    return SavedLookup(
        status="none",
        labels=labels,
        message=f"'{wanted}' 별칭의 저장된 주소지를 찾지 못했어요. 저장된 주소지: " + ", ".join(labels),
    )


def web_link() -> str:
    base = (settings.FRONTEND_URL or "https://tillion.io.kr").rstrip("/")
    return f"{base}/kpost-pickup-list"
