"""배송봇 국내출고 adapter.

대화에서 모은 값을 기존 국내출고 접수 함수(domestic_shipping.create_domestic_for)에 넘긴다.
검증·중복 방지·우체국 호출·저장은 웹 접수와 같은 코드를 쓰고, 여기서는 아래만 한다.
  - 업체 확인 (등록된 업체 중 하나여야 한다)
  - 우편번호 보완 (주소에 적힌 5자리, 같은 주소의 이전 접수 기록)
  - 상품 기본값 (품명 '의류', 박스 '극소(MICRO)', 수량 1)
  - 접수 결과와 송장 출력 링크 만들기
"""

from __future__ import annotations

import logging
import os
import re
import sqlite3
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

import httpx
from fastapi import HTTPException

from backend.app.api.domestic_shipping import (
    SOURCE_BOT,
    LABEL_GRANT_TTL_SECONDS,
    DomesticSubmitRequest,
    create_domestic_for,
    ensure_domestic_tables,
    issue_label_grant,
    _load_vendor,
)
from backend.app.services.shipping_nlu import SENDER_FIELDS
from backend.app.config import settings
from backend.app.services.epost.client import has_epost_credentials
from backend.app.services.epost.fields import extract_zip_from_address, normalize_addr1
from logic.db import get_connection

logger = logging.getLogger(__name__)
# httpx는 INFO에서 요청 URL 전체를 남긴다. 카카오 주소 조회 URL에는 받는 분 주소가 들어 있으므로 끈다.
logging.getLogger("httpx").setLevel(logging.WARNING)

DEFAULT_GOODS_NAME = "의류"
DEFAULT_BOX_SIZE = "MICRO"
DEFAULT_BOX_LABEL = "극소"
DEFAULT_GOODS_QTY = 1
MAX_LABELS = 20  # 봇에서 한 번에 접수할 수 있는 송장 수. 웹은 99장까지.
UNKNOWN_ACTOR_NAME = "웍스 사용자"
LABEL_LINK_HOURS = LABEL_GRANT_TTL_SECONDS // 3600


@dataclass
class Prepared:
    """우편번호·업체를 채운 뒤의 초안."""

    fields: Dict[str, Any]
    missing: List[str] = field(default_factory=list)
    notices: List[str] = field(default_factory=list)
    vendor: Optional[Dict[str, Any]] = None
    zip_source: str = ""  # "" | "address" | "history" | "kakao"
    sender_zip_source: str = ""  # 보내는 분 주소의 우편번호를 찾은 방법(같은 값)

    @property
    def complete(self) -> bool:
        return not self.missing and self.vendor is not None


# ─────────────────────────────────────
# 업체
# ─────────────────────────────────────


def _key(text: str) -> str:
    return re.sub(r"\s+", "", str(text or "")).lower()


def list_vendors() -> List[Dict[str, Any]]:
    """공급지번호가 있어 접수할 수 있는 업체만."""
    ensure_domestic_tables()
    with get_connection() as con:
        rows = con.execute(
            "SELECT id, name, office_ser FROM domestic_vendors ORDER BY id ASC"
        ).fetchall()
    return [
        {"id": int(row[0]), "name": str(row[1] or ""), "office_ser": str(row[2] or "")}
        for row in rows
        if str(row[2] or "").strip() and str(row[1] or "").strip()
    ]


def match_vendor(name: str, vendors: List[Dict[str, Any]]) -> Tuple[Optional[Dict[str, Any]], str]:
    """이름이 정확히 같은 업체, 없으면 하나만 포함되는 업체. 결과 상태: ok / none / ambiguous."""
    wanted = _key(name)
    if not wanted:
        return None, "none"
    exact = [v for v in vendors if _key(v["name"]) == wanted]
    if len(exact) == 1:
        return exact[0], "ok"
    if len(exact) > 1:
        return None, "ambiguous"
    partial = [v for v in vendors if wanted in _key(v["name"]) or _key(v["name"]) in wanted]
    if len(partial) == 1:
        return partial[0], "ok"
    return None, "ambiguous" if partial else "none"


# ─────────────────────────────────────
# 우편번호
# ─────────────────────────────────────


def zip_from_history(addr1: str) -> str:
    """같은 도로명 주소로 접수한 적이 있으면 그때의 우편번호."""
    road = normalize_addr1(addr1)
    if not road:
        return ""
    # 국내출고 기록과 회수신청 기록 모두에서 찾는다. 한쪽 테이블이 아직 없어도 다른 쪽 조회는 계속한다.
    queries = (
        "SELECT recipient_zip FROM domestic_shipments WHERE recipient_addr1 = ? "
        "AND recipient_zip IS NOT NULL AND length(recipient_zip) = 5 ORDER BY id DESC LIMIT 1",
        "SELECT zipcode FROM kpost_pickup_requests WHERE addr1 = ? "
        "AND zipcode IS NOT NULL AND length(zipcode) = 5 AND is_test = 0 ORDER BY id DESC LIMIT 1",
    )
    for sql in queries:
        try:
            with get_connection() as con:
                row = con.execute(sql, (road,)).fetchone()
        except sqlite3.OperationalError:
            continue
        if row and re.fullmatch(r"\d{5}", str(row[0] or "")):
            return str(row[0])
    return ""


KAKAO_KEY_ENV = "KAKAO_REST_API_KEY"
KAKAO_ADDRESS_URL = "https://dapi.kakao.com/v2/local/search/address.json"
KAKAO_TIMEOUT_SEC = 3.0


def kakao_zip(addr1: str) -> str:
    """카카오 로컬 주소 검색으로 우편번호(5자리)를 찾는다.

    키가 없거나, 실패하거나, 결과가 하나로 정해지지 않으면 빈 값을 돌려주고 호출자가 사용자에게 묻는다.
    카카오에는 주소 문장만 보낸다. 받는 분 이름·연락처는 보내지 않고, 키와 주소는 로그에 남기지 않는다.
    """
    key = (os.getenv(KAKAO_KEY_ENV) or "").strip()
    query = re.sub(r"\s+", " ", str(addr1 or "")).strip()[:200]
    if not key or len(query) < 4:
        return ""
    try:
        with httpx.Client(timeout=KAKAO_TIMEOUT_SEC) as client:
            response = client.get(
                KAKAO_ADDRESS_URL,
                params={"query": query},
                headers={"Authorization": f"KakaoAK {key}"},
            )
        if response.status_code != 200:
            logger.warning("kakao address lookup rejected: status=%s", response.status_code)
            return ""
        documents = (response.json() or {}).get("documents") or []
    except Exception as exc:
        logger.warning("kakao address lookup failed: %s", type(exc).__name__)
        return ""
    zones = {
        str((doc.get("road_address") or {}).get("zone_no") or "")
        for doc in documents
        if isinstance(doc, dict)
    }
    zones = {zone for zone in zones if re.fullmatch(r"\d{5}", zone)}
    # 같은 주소 문장이 서로 다른 우편번호로 나오면 추측하지 않고 사용자에게 묻는다.
    return next(iter(zones)) if len(zones) == 1 else ""


def _strip_zip(addr: str, zipcode: str) -> str:
    cleaned = re.sub(rf"[\[\(]?\b{zipcode}\b[\]\)]?", " ", addr, count=1)
    return re.sub(r"\s+", " ", cleaned).strip()


def find_zip(addr1: str) -> Tuple[str, str, str]:
    """주소로 우편번호를 찾는다. (우편번호, 우편번호를 뗀 주소, 출처). 못 찾으면 ("", 주소, "").

    순서: 주소에 적힌 번호 → 같은 주소로 접수한 기록 → 카카오 주소 검색.
    """
    found = extract_zip_from_address(addr1)
    if found:
        return found, _strip_zip(addr1, found) or addr1, "address"
    history = zip_from_history(addr1)
    if history:
        return history, addr1, "history"
    looked_up = kakao_zip(addr1)
    if looked_up:
        return looked_up, addr1, "kakao"
    return "", addr1, ""


# ─────────────────────────────────────
# 초안 준비
# ─────────────────────────────────────


def prepare(fields: Dict[str, Any]) -> Prepared:
    """우편번호와 업체를 채우고, 아직 모자란 것을 알려 준다. 접수 행은 만들지 않는다(테이블 준비는 기존 API와 같다)."""
    ensure_domestic_tables()
    data = dict(fields)
    prepared = Prepared(fields=data)

    addr1 = str(data.get("addr1") or "").strip()
    if addr1 and not data.get("zipcode"):
        found, cleaned, source = find_zip(addr1)
        if found:
            data["zipcode"] = found
            data["addr1"] = cleaned
            prepared.zip_source = source

    # 보내는 분 주소를 바꾼 경우에도 우편번호가 있어야 한다(옛 우편번호를 새 주소에 붙이지 않는다).
    sender_addr1 = str(data.get("sender_addr1") or "").strip()
    if sender_addr1 and not data.get("sender_zipcode"):
        found, cleaned, source = find_zip(sender_addr1)
        if found:
            data["sender_zipcode"] = found
            data["sender_addr1"] = cleaned
            prepared.sender_zip_source = source
    if sender_addr1 and not data.get("sender_zipcode"):
        prepared.missing.append("sender_zipcode")

    vendors = list_vendors()
    requested = str(data.get("vendor_name") or "").strip()
    if not vendors:
        prepared.notices.append("접수할 수 있는 출고 업체가 없어요. 웹의 '업체 등록'에서 먼저 등록해 주세요.")
    elif requested:
        vendor, state = match_vendor(requested, vendors)
        if vendor:
            prepared.vendor = vendor
            data["vendor_name"] = vendor["name"]
        else:
            data.pop("vendor_name", None)
            names = ", ".join(v["name"] for v in vendors)
            why = "여러 업체와 겹쳐서 하나로 정하지 못했어요" if state == "ambiguous" else "등록된 업체에서 찾지 못했어요"
            prepared.notices.append(f"'{requested}' 업체는 {why}. 등록된 업체: {names}")
    elif len(vendors) == 1:
        prepared.vendor = vendors[0]
        data["vendor_name"] = vendors[0]["name"]
    else:
        names = ", ".join(v["name"] for v in vendors)
        prepared.notices.append(f"어느 업체로 접수할지 알려 주세요. 등록된 업체: {names}")

    if prepared.vendor is None and vendors:
        prepared.missing.append("vendor_name")
    return prepared


# ─────────────────────────────────────
# 접수
# ─────────────────────────────────────


@dataclass
class SubmitResult:
    ok: bool
    shipment_id: int = 0
    tracking_no: str = ""
    shipment_ids: List[int] = field(default_factory=list)
    tracking_nos: List[str] = field(default_factory=list)
    requested: int = 1
    # 요청한 송장 수보다 적게 접수된 경우. 이때는 같은 내용을 다시 접수하면 중복이 생기므로 초안을 비운다.
    partial: bool = False
    price: str = ""  # 송장 1장당 요금
    duplicate: bool = False
    message: str = ""
    # True면 우체국에는 접수됐을 수 있다. 같은 내용을 바로 다시 보내지 않게 안내한다.
    uncertain: bool = False
    print_url: str = ""
    print_url_signed: bool = False


def label_count(fields: Dict[str, Any]) -> int:
    """접수할 송장 장수(박스 수). 말하지 않으면 1장."""
    try:
        count = int(fields.get("box_quantity") or 1)
    except (TypeError, ValueError):
        count = 1
    return max(1, min(count, MAX_LABELS))


def has_sender_override(fields: Dict[str, Any]) -> bool:
    return any(str(fields.get(key) or "").strip() for key in SENDER_FIELDS)


def sender_print_fields(fields: Dict[str, Any], vendor: Dict[str, Any]) -> Dict[str, str]:
    """송장에 찍을 보내는 사람. 말하지 않은 항목은 업체 저장값을 쓴다(웹의 '출력용 보내는 사람'과 같다).

    우체국에 등록되는 보내는 사람과 업체 정보는 바꾸지 않는다. 바꾸지 않았다면 빈 값을 돌려준다.
    """
    if not has_sender_override(fields):
        return {}
    saved = _load_vendor(int(vendor["id"]))

    def given(key: str) -> str:
        return str(fields.get(key) or "").strip()

    address_changed = bool(given("sender_addr1"))
    return {
        "print_sender_name": given("sender_name") or saved["sender_name"],
        "print_sender_phone": given("sender_phone") or saved["sender_phone"],
        "print_sender_zip": given("sender_zipcode") or saved["sender_zip"],
        "print_sender_addr1": given("sender_addr1") or saved["sender_addr1"],
        # 주소를 새로 말했다면 옛 상세주소는 이어 쓰지 않는다.
        "print_sender_addr2": given("sender_addr2") or ("" if address_changed else saved["sender_addr2"]),
    }


def build_request(fields: Dict[str, Any], vendor: Dict[str, Any]) -> DomesticSubmitRequest:
    return DomesticSubmitRequest(
        vendor_id=int(vendor["id"]),
        **sender_print_fields(fields, vendor),
        recipient_name=str(fields.get("recipient_name") or ""),
        recipient_phone=str(fields.get("recipient_phone") or ""),
        recipient_zip=str(fields.get("zipcode") or ""),
        recipient_addr1=str(fields.get("addr1") or ""),
        recipient_addr2=str(fields.get("addr2") or ""),
        goods_name=str(fields.get("goods_name") or "").strip() or DEFAULT_GOODS_NAME,
        goods_qty=int(fields.get("goods_qty") or DEFAULT_GOODS_QTY),
        box_size=DEFAULT_BOX_SIZE,
        label_count=label_count(fields),
        notes=str(fields.get("notes") or ""),
        confirm=True,
        test_mode=False,
    )


def frontend_base() -> str:
    return (settings.FRONTEND_URL or "https://tillion.io.kr").rstrip("/")


def print_link(shipment_ids: List[int], works_user_id: str, actor_name: str) -> Tuple[str, bool]:
    """송장 출력 화면 링크. 서명이 붙은 링크는 로그인 없이 이번에 접수한 송장들만 열린다.

    1장이면 단건 출력 화면, 여러 장이면 한 번에 출력하는 묶음 화면이다.
    """
    ids = [int(item) for item in shipment_ids]
    if len(ids) == 1:
        base = f"{frontend_base()}/domestic-print/{ids[0]}"
        joiner = "?"
    else:
        base = f"{frontend_base()}/domestic-print/batch?ids={','.join(str(item) for item in ids)}"
        joiner = "&"
    try:
        grant = issue_label_grant(ids, works_user_id, actor_name)
    except (RuntimeError, ValueError):
        logger.warning("송장 링크 서명을 만들지 못해 로그인이 필요한 링크를 보냅니다.")
        return base, False
    return f"{base}{joiner}g={grant}", True


def submit(fields: Dict[str, Any], *, works_user_id: str, actor_name: str) -> SubmitResult:
    """확인이 끝난 초안을 접수한다. 동기 함수이므로 호출자는 스레드에서 실행한다."""
    if not has_epost_credentials():
        # 연결이 없으면 기존 함수가 '테스트 접수'로 저장하는데, 봇에서는 실접수처럼 보이면 안 된다.
        return SubmitResult(ok=False, message="우체국 연결 설정이 없어 접수할 수 없어요. 관리자에게 알려 주세요.")

    prepared = prepare(fields)
    if not prepared.complete or prepared.vendor is None:
        return SubmitResult(ok=False, message="접수에 필요한 정보가 아직 모자라요. 내용을 다시 확인해 주세요.")

    try:
        request = build_request(prepared.fields, prepared.vendor)
    except HTTPException:
        return SubmitResult(ok=False, message="업체 정보를 찾지 못했어요. 처음부터 다시 접수해 주세요.")
    name = (actor_name or "").strip() or UNKNOWN_ACTOR_NAME
    try:
        created = create_domestic_for(request, user_name=name, source=SOURCE_BOT)
    except HTTPException as exc:
        detail = str(exc.detail or "").strip()
        if exc.status_code == 400:
            return SubmitResult(ok=False, message=detail or "입력한 내용을 다시 확인해 주세요.")
        logger.warning("shipping bot domestic submit failed: status=%s", exc.status_code)
        return SubmitResult(
            ok=False,
            uncertain=True,
            message="우체국 접수 중 문제가 생겼어요. 접수가 됐는지 확인되지 않았어요.",
        )
    except Exception:
        logger.exception("shipping bot domestic submit error")
        return SubmitResult(
            ok=False,
            uncertain=True,
            message="접수 중 문제가 생겼어요. 접수가 됐는지 확인되지 않았어요.",
        )

    if created.get("is_test"):
        # 위에서 연결을 확인했으므로 일어나면 안 되는 경우. 실접수처럼 안내하지 않는다.
        return SubmitResult(ok=False, message="테스트로만 저장돼 실접수가 되지 않았어요. 관리자에게 알려 주세요.")

    ids = [int(item) for item in (created.get("ids") or [created["id"]])]
    trackings = [str(item or "") for item in (created.get("tracking_nos") or [created.get("tracking_no")])]
    url, signed = print_link(ids, works_user_id, name)
    return SubmitResult(
        ok=True,
        shipment_id=ids[0],
        tracking_no=trackings[0] if trackings else "",
        shipment_ids=ids,
        tracking_nos=trackings,
        requested=request.label_count,
        partial=bool(created.get("partial")),
        price=str(created.get("price") or ""),
        duplicate=bool(created.get("duplicate_guard")),
        print_url=url,
        print_url_signed=signed,
    )
