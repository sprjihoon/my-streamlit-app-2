"""배송봇 국내출고: 확인 후 실접수, 접수목록 '봇' 표시, 송장 출력 링크."""
from __future__ import annotations

import asyncio
import json
import re
import sqlite3
import time
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from backend.app.api import domestic_shipping as dom
from backend.app.api.domestic_shipping import (
    DomesticSubmitRequest,
    create_domestic,
    ensure_domestic_tables,
    issue_label_grant,
    list_domestic,
)
from backend.app.config import settings
from backend.app.services import shipping_bot, shipping_domestic, shipping_nlu
from backend.app.services.epost.client import EpostError

UID = "works-user-1"
CID = "room-1"
NAME = "김접수"
PHONE = "010-1234-5678"
STRONG_KEY = "unit-test-secret-key-0123456789abcdef"
BASE = "https://app.example"

FIELDS = f"받는분: 홍길동\n연락처: {PHONE}\n주소: 서울시 강남구 테헤란로 152\n우편번호: 06236"


def run(coro):
    return asyncio.run(coro)


def say(text, *, name=NAME, event_id=None, uid=UID, cid=CID):
    return run(shipping_bot.handle_text(uid, cid, text, name, event_id))


def _draft(uid=UID, cid=CID):
    return shipping_bot.load_draft(uid, shipping_bot.scope_channel(uid, cid))


def _rows(db_path):
    with sqlite3.connect(db_path) as con:
        con.row_factory = sqlite3.Row
        return [dict(r) for r in con.execute("SELECT * FROM domestic_shipments ORDER BY id")]


@pytest.fixture
def epost(monkeypatch):
    """우체국 호출을 가짜로 바꾸고 실접수 모드로 만든다."""
    calls: list[dict] = []

    def fake_insert(params):
        calls.append(dict(params))
        n = len(calls)
        return {
            "reqNo": f"REQ{n}", "resNo": f"RES{n}", "regiNo": f"60000000{n:04d}",
            "regiPoNm": "동대구", "resDate": "20261221", "price": "3500", "vTelNo": "0505",
        }

    monkeypatch.setattr(dom, "has_epost_credentials", lambda: True)
    monkeypatch.setattr(shipping_domestic, "has_epost_credentials", lambda: True)
    monkeypatch.setattr(dom, "insert_order", fake_insert)
    monkeypatch.setattr(settings, "SECRET_KEY", STRONG_KEY)
    monkeypatch.setattr(settings, "FRONTEND_URL", BASE)
    return calls


def _ready(text=FIELDS):
    """초안을 요약 단계(확인 대기)까지 만든다."""
    say("택배 접수할게")
    return say(text)


# ─────────────────────────────────────
# 접수 흐름
# ─────────────────────────────────────


def test_summary_shows_defaults_and_nothing_is_saved_before_yes(isolated_runtime, epost):
    reply = _ready()
    assert "업체: 스프링풀필먼트" in reply
    assert "품명: 의류 (기본)" in reply
    assert "수량: 1 (기본)" in reply
    assert "박스: 극소 (기본)" in reply
    assert "접수할까요" in reply
    assert _draft()["confirm"] is True
    assert epost == []
    assert _rows(isolated_runtime["db"]) == []


def test_yes_places_the_order_with_default_goods_and_marks_it_as_bot(isolated_runtime, epost):
    _ready()
    reply = say("네")

    assert len(epost) == 1
    params = epost[0]
    assert params["goodsNm"] == "의류"
    assert params["microYn"] == "Y"  # 극소
    assert params["weight"] == 1 and params["volume"] == 45
    assert params["qty"] == 1
    assert params["recNm"] == "홍길동"
    assert params["recMob"] == "01012345678"
    assert params["recZip"] == "06236"
    assert params["reqType"] == "1" and params["payType"] == "1"
    assert params.get("testYn") != "Y"

    rows = _rows(isolated_runtime["db"])
    assert len(rows) == 1
    row = rows[0]
    assert row["source"] == "bot"
    assert row["created_by"] == NAME
    assert row["is_test"] == 0 and row["status"] == "requested"
    assert row["goods_name"] == "의류" and row["box_size"] == "MICRO" and row["goods_qty"] == 1
    assert row["tracking_no"] == "600000000001"

    assert "택배 접수를 마쳤어요" in reply
    assert "600000000001" in reply
    assert "3,500원" in reply
    assert f"{BASE}/domestic-print/{row['id']}?g=" in reply
    assert _draft() == {}


def test_goods_and_qty_given_by_the_user_override_the_defaults(isolated_runtime, epost):
    _ready(FIELDS + "\n품명: 티셔츠\n수량: 3")
    say("네")
    assert epost[0]["goodsNm"] == "티셔츠" and epost[0]["qty"] == 3
    # 박스는 항상 극소 기본값이다.
    assert epost[0]["microYn"] == "Y"
    assert _rows(isolated_runtime["db"])[0]["goods_name"] == "티셔츠"


def test_changing_a_value_after_the_summary_requires_a_new_yes(isolated_runtime, epost):
    _ready()
    reply = say("수량: 4")
    assert "수량: 4" in reply and "접수할까요" in reply
    assert epost == [] and _rows(isolated_runtime["db"]) == []
    say("네")
    assert epost[0]["qty"] == 4


def test_yes_without_a_shown_summary_never_places_an_order(isolated_runtime, epost):
    _ready()
    # 요약을 본 적 없는 상태(예: 예전 초안)를 만든다.
    draft = _draft()
    shipping_bot.save_draft(UID, shipping_bot.scope_channel(UID, CID), draft["domain"], draft["fields"], confirm=False)
    reply = say("네")
    assert "접수할까요" in reply
    assert epost == [] and _rows(isolated_runtime["db"]) == []
    assert _draft()["confirm"] is True
    say("네")
    assert len(epost) == 1


def test_yes_while_fields_are_missing_asks_instead_of_placing_an_order(isolated_runtime, epost):
    say("택배 접수할게")
    say("받는분: 홍길동")
    reply = say("네")
    assert "아직 필요한 정보" in reply
    assert epost == [] and _rows(isolated_runtime["db"]) == []


def test_cancel_and_no_clear_the_draft_without_ordering(isolated_runtime, epost):
    _ready()
    assert "취소했어요" in say("아니")
    assert _draft() == {}
    _ready()
    assert "취소했어요" in say("취소")
    assert epost == [] and _rows(isolated_runtime["db"]) == []


def test_yes_is_handled_without_calling_gpt(isolated_runtime, epost, monkeypatch):
    _ready()
    monkeypatch.delenv("BOT_NLU_DISABLE", raising=False)
    calls = []

    async def fake(messages):
        calls.append(messages)
        raise AssertionError("확인 응답은 GPT 없이 코드가 처리해야 한다")

    monkeypatch.setattr(shipping_nlu, "_complete_chat", fake)
    say("네")
    assert calls == [] and len(epost) == 1


def test_same_event_is_not_ordered_twice(isolated_runtime, epost):
    _ready()
    first = say("네", event_id="evt-yes")
    again = say("네", event_id="evt-yes")
    assert again == first
    assert len(epost) == 1 and len(_rows(isolated_runtime["db"])) == 1


def test_repeated_yes_in_a_new_event_reuses_the_recent_shipment(isolated_runtime, epost):
    _ready()
    first = say("네", event_id="e1")
    # 같은 초안으로 다시 확인(웍스 재전송 등). 20초 안의 같은 접수는 기존 접수 함수가 막는다.
    _ready()
    second = say("네", event_id="e2")
    assert len(epost) == 1 and len(_rows(isolated_runtime["db"])) == 1
    assert "다시 접수하지 않았어요" in second
    link = lambda text: re.search(r"/domestic-print/(\d+)", text).group(1)  # noqa: E731
    assert link(first) == link(second)


def test_access_name_comes_from_works_when_not_given(isolated_runtime, epost, monkeypatch):
    client = MagicMock()
    client.send_text_message = AsyncMock()
    client.get_user_name = AsyncMock(return_value="웍스이름")
    monkeypatch.setattr(shipping_bot, "get_shipping_works_client", lambda: client)
    _ready()
    run(shipping_bot.process_shipping_message(UID, CID, "네", "group", "evt-name"))
    assert _rows(isolated_runtime["db"])[0]["created_by"] == "웍스이름"
    sent = client.send_text_message.await_args_list[-1].args[1]
    assert "/domestic-print/" in sent


def test_unknown_works_name_falls_back_to_a_label(isolated_runtime, epost, monkeypatch):
    client = MagicMock()
    client.get_user_name = AsyncMock(return_value="")
    monkeypatch.setattr(shipping_bot, "get_shipping_works_client", lambda: client)
    _ready()
    say("네", name=None)
    row = _rows(isolated_runtime["db"])[0]
    assert row["created_by"] == shipping_domestic.UNKNOWN_ACTOR_NAME and row["source"] == "bot"


# ─────────────────────────────────────
# 실패 처리
# ─────────────────────────────────────


def test_without_epost_credentials_nothing_is_saved(isolated_runtime, epost, monkeypatch):
    monkeypatch.setattr(shipping_domestic, "has_epost_credentials", lambda: False)
    monkeypatch.setattr(dom, "has_epost_credentials", lambda: False)
    _ready()
    reply = say("네")
    assert "접수할 수 없어요" in reply and "접수 목록" not in reply
    assert epost == [] and _rows(isolated_runtime["db"]) == []
    assert _draft()["domain"] == shipping_nlu.DOMAIN_DOMESTIC


def test_epost_failure_keeps_the_draft_and_warns_about_double_orders(isolated_runtime, epost, monkeypatch):
    def boom(params):
        raise EpostError("timeout", maybe_booked=True)

    monkeypatch.setattr(dom, "insert_order", boom)
    _ready()
    reply = say("네")
    assert "확인되지 않았어요" in reply
    assert f"{BASE}/domestic-shipping-list" in reply
    assert "바로 다시 보내지 말고" in reply
    assert _rows(isolated_runtime["db"]) == []
    assert _draft()["fields"]["recipient_name"] == "홍길동"

    monkeypatch.setattr(dom, "insert_order", lambda params: {
        "reqNo": "R", "resNo": "S", "regiNo": "600000009999", "regiPoNm": "x", "resDate": "20261221",
        "price": "3500", "vTelNo": "",
    })
    assert "택배 접수를 마쳤어요" in say("네")
    assert len(_rows(isolated_runtime["db"])) == 1


def test_validation_error_from_the_api_is_shown_and_not_treated_as_uncertain(isolated_runtime, epost, monkeypatch):
    def reject(*args, **kwargs):
        raise HTTPException(status_code=400, detail="받는 사람 전화는 숫자 9~12자리여야 합니다.")

    monkeypatch.setattr(shipping_domestic, "create_domestic_for", reject)
    _ready()
    reply = say("네")
    assert "받는 사람 전화는 숫자" in reply
    assert "접수는 되지 않았어요" in reply and "접수목록" not in reply
    assert _draft()["domain"] == shipping_nlu.DOMAIN_DOMESTIC


# ─────────────────────────────────────
# 우편번호
# ─────────────────────────────────────


def test_zip_inside_the_address_is_used_and_removed_from_the_address(isolated_runtime, epost):
    say("택배 접수할게")
    reply = say(f"받는분: 홍길동\n연락처: {PHONE}\n주소: [06236] 서울시 강남구 테헤란로 152")
    assert "주소에 적힌 번호를 썼어요" in reply
    fields = _draft()["fields"]
    assert fields["zipcode"] == "06236"
    assert "06236" not in fields["addr1"]
    say("네")
    assert epost[0]["recZip"] == "06236" and "06236" not in epost[0]["recAddr1"]


def test_zip_is_taken_from_a_previous_shipment_to_the_same_address(isolated_runtime, epost):
    _ready()
    say("네")
    say("택배 접수할게", cid="room-2")
    reply = say(
        "받는분: 이영희\n연락처: 010-9999-8888\n주소: 서울시 강남구 테헤란로 152", cid="room-2",
    )
    assert "접수했던 기록에서 가져왔어요" in reply
    assert _draft(cid="room-2")["fields"]["zipcode"] == "06236"
    assert "접수할까요" in reply


def test_missing_zip_is_asked_for_and_then_accepted(isolated_runtime, epost):
    say("택배 접수할게")
    reply = say(f"받는분: 홍길동\n연락처: {PHONE}\n주소: 경기도 성남시 분당구 판교로 1")
    assert "우편번호를 주소에서 찾지 못했어요" in reply
    assert _draft()["confirm"] is False
    reply = say("우편번호: 13487")
    assert "접수할까요" in reply and _draft()["confirm"] is True


KAKAO_KEY = "kakao-test-key-123"
NO_ZIP_FIELDS = f"받는분: 홍길동\n연락처: {PHONE}\n주소: 경기도 성남시 분당구 판교로 1"


def _kakao(monkeypatch, handler):
    """카카오 호출을 가짜 서버로 바꾼다. 요청은 handler가 받는다."""
    import types

    import httpx

    real = httpx.Client
    fake_httpx = types.SimpleNamespace(
        Client=lambda **kw: real(transport=httpx.MockTransport(handler), **kw),
    )
    monkeypatch.setattr(shipping_domestic, "httpx", fake_httpx)
    monkeypatch.setenv(shipping_domestic.KAKAO_KEY_ENV, KAKAO_KEY)


def _docs(*zones):
    return {"documents": [{"road_address": {"zone_no": z}} for z in zones]}


def test_kakao_fills_the_zip_and_sends_only_the_address(isolated_runtime, epost, monkeypatch, caplog):
    import httpx

    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, json=_docs("13487", "13487"))

    _kakao(monkeypatch, handler)
    say("택배 접수할게")
    with caplog.at_level("DEBUG"):
        reply = say(NO_ZIP_FIELDS)
    assert _draft()["fields"]["zipcode"] == "13487"
    assert "카카오 주소 검색으로 찾았어요" in reply and "접수할까요" in reply
    assert _draft()["confirm"] is True

    assert len(seen) == 1
    request = seen[0]
    assert request.headers["Authorization"] == f"KakaoAK {KAKAO_KEY}"
    from urllib.parse import unquote_plus

    sent = unquote_plus(str(request.url)) + request.content.decode("utf-8", "ignore")
    assert "판교로" in sent
    assert "홍길동" not in sent and "01012345678" not in sent and PHONE not in sent
    assert KAKAO_KEY not in reply and KAKAO_KEY not in caplog.text
    # 받는 분 주소가 서버 로그(httpx 요청 로그 포함)에 남지 않는다.
    assert "판교" not in unquote_plus(caplog.text) and "EA%B2%BD" not in caplog.text

    say("네")
    assert epost[0]["recZip"] == "13487"


@pytest.mark.parametrize("outcome", ["ambiguous", "forbidden", "timeout", "empty", "bad_zone", "garbage"])
def test_kakao_problems_fall_back_to_asking_the_user(isolated_runtime, epost, monkeypatch, outcome):
    import httpx

    def handler(request):
        if outcome == "ambiguous":
            return httpx.Response(200, json=_docs("13487", "13488"))
        if outcome == "forbidden":
            return httpx.Response(403, json={"errorType": "AccessDeniedError"})
        if outcome == "timeout":
            raise httpx.ReadTimeout("slow", request=request)
        if outcome == "empty":
            return httpx.Response(200, json={"documents": []})
        if outcome == "bad_zone":
            return httpx.Response(200, json=_docs("123"))
        return httpx.Response(200, content=b"not json")

    _kakao(monkeypatch, handler)
    say("택배 접수할게")
    reply = say(NO_ZIP_FIELDS)
    assert "우편번호를 주소에서 찾지 못했어요" in reply
    assert "zipcode" not in _draft()["fields"] and _draft()["confirm"] is False
    assert say("네").count("우편번호를 주소에서 찾지 못했어요") == 1
    assert epost == [] and _rows(isolated_runtime["db"]) == []


def test_kakao_is_not_called_without_a_key_or_when_a_zip_is_already_known(isolated_runtime, epost, monkeypatch):
    import httpx

    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(200, json=_docs("13487"))

    _kakao(monkeypatch, handler)
    monkeypatch.delenv(shipping_domestic.KAKAO_KEY_ENV)
    say("택배 접수할게")
    assert "우편번호를 주소에서 찾지 못했어요" in say(NO_ZIP_FIELDS)
    assert calls == []

    monkeypatch.setenv(shipping_domestic.KAKAO_KEY_ENV, KAKAO_KEY)
    say("취소")
    _ready()  # 주소 옆에 우편번호를 같이 보낸 경우
    assert calls == []
    say("네")  # 같은 주소로 접수한 기록이 생김
    say("택배 접수할게", cid="room-2")
    reply = say("받는분: 이영희\n연락처: 010-9999-8888\n주소: 서울시 강남구 테헤란로 152", cid="room-2")
    assert "접수했던 기록에서 가져왔어요" in reply
    assert calls == []


def test_changing_the_address_drops_the_old_zip(isolated_runtime, epost):
    _ready()
    reply = say("주소: 경기도 성남시 분당구 판교로 1")
    assert "zipcode" not in _draft()["fields"]
    assert "우편번호를 주소에서 찾지 못했어요" in reply
    assert _draft()["confirm"] is False


# ─────────────────────────────────────
# 업체
# ─────────────────────────────────────


def _insert_vendor(db_path, name, office_ser="111222333"):
    with sqlite3.connect(db_path) as con:
        con.execute(
            "INSERT INTO domestic_vendors (name, office_ser, sender_name, sender_phone, sender_zip, sender_addr1,"
            " sender_addr2, created_by, created_at) VALUES (?,?,?,?,?,?,?,?,?)",
            (name, office_ser, name, "01011112222", "41142", "대구광역시 동구 동촌로 1", "", "t", "2026-12-21T00:00:00"),
        )
        con.commit()


def test_with_several_vendors_the_bot_asks_which_one(isolated_runtime, epost):
    ensure_domestic_tables()
    _insert_vendor(isolated_runtime["db"], "두번째업체")
    reply = _ready()
    assert "어느 업체로 접수할지" in reply
    assert "스프링풀필먼트" in reply and "두번째업체" in reply
    assert _draft()["confirm"] is False
    assert say("네").count("어느 업체로 접수할지") == 1
    assert epost == []

    reply = say("업체: 두번째")
    assert "업체: 두번째업체" in reply and "접수할까요" in reply
    say("네")
    assert epost[0]["officeSer"] == "111222333"
    assert _rows(isolated_runtime["db"])[0]["vendor_name"] == "두번째업체"


def test_unknown_vendor_is_never_replaced_by_another_one(isolated_runtime, epost):
    """업체가 하나뿐이어도, 사용자가 다른 이름을 말했다면 조용히 바꿔 접수하지 않는다."""
    reply = _ready(FIELDS + "\n업체: 없는업체")
    assert "'없는업체' 업체는 등록된 업체에서 찾지 못했어요" in reply
    assert "접수할까요" not in reply
    assert _draft()["confirm"] is False
    say("네")
    assert epost == [] and _rows(isolated_runtime["db"]) == []
    assert "접수할까요" in say("업체: 스프링")
    say("네")
    assert _rows(isolated_runtime["db"])[0]["vendor_name"] == "스프링풀필먼트"


def test_unknown_vendor_with_many_vendors_blocks_the_order(isolated_runtime, epost):
    ensure_domestic_tables()
    _insert_vendor(isolated_runtime["db"], "두번째업체")
    reply = _ready(FIELDS + "\n업체: 없는업체")
    assert "찾지 못했어요" in reply and _draft()["confirm"] is False
    say("네")
    assert epost == []


# ─────────────────────────────────────
# 접수목록 '봇' 표시와 기존 웹 접수
# ─────────────────────────────────────


def _seed_user(db_path, token="tok-web"):
    with sqlite3.connect(db_path) as con:
        con.execute(
            "CREATE TABLE IF NOT EXISTS users (user_id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT UNIQUE NOT NULL,"
            " password_hash TEXT NOT NULL, nickname TEXT NOT NULL, is_admin INTEGER DEFAULT 0, department TEXT)"
        )
        con.execute(
            "CREATE TABLE IF NOT EXISTS sessions (token TEXT PRIMARY KEY, user_id INTEGER,"
            " created_at DATETIME DEFAULT CURRENT_TIMESTAMP)"
        )
        con.execute("INSERT OR IGNORE INTO users (username, password_hash, nickname, is_admin) VALUES ('w','x','웹담당',0)")
        con.execute("INSERT OR IGNORE INTO sessions (token, user_id) VALUES (?, 1)", (token,))
        con.commit()
    return token


def test_list_marks_bot_shipments_and_leaves_web_shipments_unmarked(isolated_runtime, epost):
    token = _seed_user(isolated_runtime["db"])
    _ready()
    say("네")
    web = create_domestic(
        DomesticSubmitRequest(
            vendor_id=1, recipient_name="웹수취인", recipient_phone="01077776666", recipient_zip="06236",
            recipient_addr1="서울특별시 강남구 테헤란로 152", goods_name="의류", box_size="MICRO", confirm=True,
        ),
        token,
    )
    items = {item["recipient_name"]: item for item in list_domestic(token)["items"]}
    assert items["홍길동"]["source"] == "bot" and items["홍길동"]["created_by"] == NAME
    assert items["웹수취인"]["source"] == ""
    assert items["웹수취인"]["created_by"] == "웹담당"
    assert web["success"] is True


def test_existing_database_without_the_source_column_is_upgraded(isolated_runtime):
    ensure_domestic_tables()
    with sqlite3.connect(isolated_runtime["db"]) as con:
        con.execute(
            "INSERT INTO domestic_shipments (recipient_name, status, created_at, goods_qty) VALUES ('옛접수','requested','2026-01-01T00:00:00',1)"
        )
        con.execute("ALTER TABLE domestic_shipments DROP COLUMN source")
        con.commit()
    ensure_domestic_tables()
    token = _seed_user(isolated_runtime["db"])
    item = list_domestic(token)["items"][0]
    assert item["recipient_name"] == "옛접수" and item["source"] == ""
    assert item["treat_status"] == "신청접수" or item["treat_status"] is None


# ─────────────────────────────────────
# 송장 링크 권한
# ─────────────────────────────────────


@pytest.fixture
def api(isolated_runtime, epost):
    _seed_user(isolated_runtime["db"])  # 로그인 세션 테이블이 있어야 잘못된 토큰이 401로 끝난다.
    app = FastAPI()
    app.include_router(dom.router)
    return TestClient(app)


def _make_shipment(isolated_runtime):
    _ready()
    reply = say("네")
    match = re.search(r"/domestic-print/(\d+)\?g=([^\s]+)", reply)
    assert match, reply
    return int(match.group(1)), match.group(2)


def test_signed_link_opens_only_that_shipments_label(isolated_runtime, api):
    shipment_id, grant = _make_shipment(isolated_runtime)
    pdf = api.get(f"/domestic-shipping/{shipment_id}/label", params={"token": grant, "format": "pdf"})
    assert pdf.status_code == 200 and pdf.headers["content-type"] == "application/pdf"
    assert pdf.content.startswith(b"%PDF")
    info = api.get(f"/domestic-shipping/{shipment_id}", params={"token": grant})
    assert info.status_code == 200 and info.json()["source"] == "bot"

    other = api.get(f"/domestic-shipping/{shipment_id + 1}/label", params={"token": grant, "format": "pdf"})
    assert other.status_code in (403, 404)
    assert api.get(f"/domestic-shipping/{shipment_id + 1}", params={"token": grant}).status_code in (403, 404)


def test_signed_link_cannot_do_anything_else(isolated_runtime, api):
    shipment_id, grant = _make_shipment(isolated_runtime)
    assert api.get("/domestic-shipping", params={"token": grant}).status_code == 401
    assert api.get("/domestic-shipping/vendors", params={"token": grant}).status_code == 401
    assert api.get("/domestic-shipping/meta", params={"token": grant}).status_code == 401
    assert api.get("/domestic-shipping/labels", params={"token": "bad", "ids": str(shipment_id)}).status_code == 401
    assert api.post(f"/domestic-shipping/{shipment_id}/cancel", params={"token": grant, "confirm": "true"}).status_code == 401
    assert api.delete(f"/domestic-shipping/{shipment_id}", params={"token": grant}).status_code == 401
    assert _rows(isolated_runtime["db"])[0]["status"] == "requested"


def test_other_shipment_of_the_same_user_is_not_reachable_with_a_link(isolated_runtime, api):
    first_id, grant = _make_shipment(isolated_runtime)
    shipping_bot.clear_draft(UID, shipping_bot.scope_channel(UID, CID))
    say("택배 접수할게")
    say("받는분: 박두번\n연락처: 010-5555-4444\n주소: 서울시 강남구 테헤란로 152\n우편번호: 06236")
    second = say("네")
    second_id = int(re.search(r"/domestic-print/(\d+)", second).group(1))
    assert second_id != first_id
    assert api.get(f"/domestic-shipping/{second_id}/label", params={"token": grant, "format": "pdf"}).status_code == 403


def test_tampered_or_foreign_signatures_are_rejected(isolated_runtime, api):
    shipment_id, grant = _make_shipment(isolated_runtime)
    raw, sig = grant.split(".")
    tampered_sig = raw + "." + ("0" * len(sig))
    other_id_payload = issue_label_grant(shipment_id + 5, UID, NAME).split(".")[0]
    for bad in (tampered_sig, other_id_payload + "." + sig, raw, "garbage.garbage", ""):
        res = api.get(f"/domestic-shipping/{shipment_id}/label", params={"token": bad, "format": "pdf"})
        assert res.status_code == 401, bad

    # 입고 링크 서명(같은 SECRET_KEY, 다른 용도)은 통하지 않는다.
    from backend.app.api.inbound.utils import issue_inbound_link_grant

    inbound = issue_inbound_link_grant("batch-1", UID, NAME, "2999-01-01")
    assert api.get(f"/domestic-shipping/{shipment_id}/label", params={"token": inbound}).status_code == 401


def test_link_expires(isolated_runtime, api):
    shipment_id, _ = _make_shipment(isolated_runtime)
    old = issue_label_grant(shipment_id, UID, NAME, now=time.time() - dom.LABEL_GRANT_TTL_SECONDS - 60)
    res = api.get(f"/domestic-shipping/{shipment_id}/label", params={"token": old, "format": "pdf"})
    assert res.status_code == 410 and "만료" in res.json()["detail"]
    fresh = issue_label_grant(shipment_id, UID, NAME, now=time.time() - dom.LABEL_GRANT_TTL_SECONDS + 600)
    assert api.get(f"/domestic-shipping/{shipment_id}/label", params={"token": fresh, "format": "pdf"}).status_code == 200


def test_logged_in_session_still_works_for_label_and_detail(isolated_runtime, api):
    token = _seed_user(isolated_runtime["db"])
    shipment_id, _ = _make_shipment(isolated_runtime)
    assert api.get(f"/domestic-shipping/{shipment_id}/label", params={"token": token, "format": "pdf"}).status_code == 200
    assert api.get(f"/domestic-shipping/{shipment_id}", params={"token": token}).status_code == 200
    assert api.get(f"/domestic-shipping/{shipment_id}", params={"token": "nope"}).status_code == 401


def test_default_secret_key_never_signs_links(isolated_runtime, epost, monkeypatch):
    monkeypatch.setattr(settings, "SECRET_KEY", "change-this-in-production")
    with pytest.raises(RuntimeError):
        issue_label_grant(1, UID, NAME)
    _ready()
    reply = say("네")
    shipment_id = _rows(isolated_runtime["db"])[0]["id"]
    assert f"{BASE}/domestic-print/{shipment_id}" in reply
    assert "?g=" not in reply
    assert "로그인이 필요한 링크" in reply


def test_reply_never_prints_the_secret_key_or_other_people(isolated_runtime, epost):
    _ready()
    reply = say("네")
    assert STRONG_KEY not in reply
    assert "스프링풀필먼트" not in reply  # 보내는 사람 주소 등 업체 정보는 링크 안내문에 넣지 않는다.
    assert "01012345678" not in reply


# ─────────────────────────────────────
# 박스 여러 개 (같은 받는 사람, 송장 N장)
# ─────────────────────────────────────


def _make_boxes(count, text_extra=None):
    say("택배 접수할게")
    say(FIELDS + (text_extra if text_extra is not None else f"\n박스: {count}"))
    return say("네")


def test_fresh_start_does_not_ask_for_a_zip_before_any_address(isolated_runtime, epost):
    reply = say("택배 접수할게")
    assert "우편번호를 주소에서 찾지 못했어요" not in reply
    assert "아직 필요한 정보" in reply
    reply = say("받는분: 홍길동\n연락처: 010-1234-5678\n주소: 서울시 강남구 테헤란로 152")
    assert "우편번호를 주소에서 찾지 못했어요" in reply  # 주소를 받은 뒤에는 그대로 묻는다.


def test_box_count_is_not_confused_with_goods_qty(isolated_runtime, epost):
    reply = _ready(FIELDS + "\n박스: 3\n수량: 2")
    assert "송장 3장" in reply
    assert "수량: 2" in reply
    say("네")
    assert len(epost) == 3
    assert all(call["qty"] == 2 for call in epost)  # 상품 개수는 박스 수와 별개


def test_goods_qty_alone_never_makes_more_labels(isolated_runtime, epost):
    reply = _ready(FIELDS + "\n수량: 5")
    assert "송장" not in reply.split("접수할까요")[0].split("박스:")[1].split("\n")[0]
    say("네")
    assert len(epost) == 1 and epost[0]["qty"] == 5


def test_several_boxes_create_one_bot_shipment_per_box_with_one_link(isolated_runtime, epost):
    reply = _make_boxes(3)

    assert len(epost) == 3
    rows = _rows(isolated_runtime["db"])
    assert len(rows) == 3
    assert {row["source"] for row in rows} == {"bot"}
    assert {row["created_by"] for row in rows} == {NAME}
    assert {row["recipient_name"] for row in rows} == {"홍길동"}
    assert len({row["tracking_no"] for row in rows}) == 3
    assert all(row["goods_name"] == "의류" and row["box_size"] == "MICRO" for row in rows)

    assert "송장 3장" in reply
    for row in rows:
        assert row["tracking_no"] in reply
    ids = ",".join(str(row["id"]) for row in rows)
    assert f"{BASE}/domestic-print/batch?ids={ids}&g=" in reply
    assert "1장당" in reply
    assert _draft() == {}


def test_summary_for_several_boxes_needs_a_yes_first(isolated_runtime, epost):
    reply = _ready(FIELDS + "\n박스: 4")
    assert "극소 4개 → 송장 4장" in reply
    assert epost == [] and _rows(isolated_runtime["db"]) == []


def test_single_box_keeps_the_single_label_link(isolated_runtime, epost):
    reply = _make_boxes(1)
    assert "/domestic-print/batch" not in reply
    assert re.search(r"/domestic-print/\d+\?g=", reply)


def test_more_than_the_limit_is_rejected_and_the_summary_stays_at_one_box(isolated_runtime, epost):
    say("택배 접수할게")
    reply = say(FIELDS + f"\n박스: {shipping_domestic.MAX_LABELS + 1}")
    assert f"1~{shipping_domestic.MAX_LABELS} 사이" in reply
    assert "박스: 극소 (기본)" in reply and "송장" not in reply.split("확인이 필요해요")[0]
    assert "box_quantity" not in _draft()["fields"]
    assert epost == []
    say("네")
    assert len(epost) == 1  # 초과 값은 버려졌고, 사용자가 본 요약(박스 1개)대로만 접수된다.

def test_exactly_the_limit_is_accepted(isolated_runtime, epost):
    _make_boxes(shipping_domestic.MAX_LABELS)
    assert len(epost) == shipping_domestic.MAX_LABELS


def test_partial_placement_reports_the_rest_and_clears_the_draft(isolated_runtime, epost, monkeypatch):
    original = dom.insert_order
    state = {"n": 0}

    def flaky(params):
        state["n"] += 1
        if state["n"] == 3:
            raise EpostError("일시 오류")
        return original(params)

    monkeypatch.setattr(dom, "insert_order", flaky)
    reply = _make_boxes(4)

    rows = _rows(isolated_runtime["db"])
    assert len(rows) == 2
    assert "4장 중 2장만" in reply
    assert "나머지 2장" in reply
    for row in rows:
        assert row["tracking_no"] in reply
    assert _draft() == {}  # 같은 내용을 다시 접수해 중복이 생기지 않게 한다.


def test_a_repeated_yes_does_not_order_the_boxes_again(isolated_runtime, epost):
    _make_boxes(3)
    say("네")
    assert len(epost) == 3
    assert len(_rows(isolated_runtime["db"])) == 3


def test_batch_link_opens_only_its_own_labels(isolated_runtime, api):
    reply = _make_boxes(3)
    match = re.search(r"/domestic-print/batch\?ids=([\d,]+)&g=([^\s]+)", reply)
    assert match, reply
    ids = [int(item) for item in match.group(1).split(",")]
    grant = match.group(2)

    pdf = api.get("/domestic-shipping/labels", params={"token": grant, "ids": match.group(1), "format": "pdf"})
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    for one in ids:
        assert api.get(f"/domestic-shipping/{one}", params={"token": grant}).status_code == 200
        assert api.get(f"/domestic-shipping/{one}/label", params={"token": grant, "format": "pdf"}).status_code == 200

    # 링크에 없는 접수는 같은 사용자 것이라도 열리지 않는다.
    shipping_bot.clear_draft(UID, shipping_bot.scope_channel(UID, CID))
    say("택배 접수할게")
    say("받는분: 박두번\n연락처: 010-5555-4444\n주소: 서울시 강남구 테헤란로 152\n우편번호: 06236")
    other_id = int(re.search(r"/domestic-print/(\d+)", say("네")).group(1))
    assert other_id not in ids
    assert api.get("/domestic-shipping/labels", params={"token": grant, "ids": str(other_id), "format": "pdf"}).status_code == 403
    mixed = ",".join(str(item) for item in ids + [other_id])
    assert api.get("/domestic-shipping/labels", params={"token": grant, "ids": mixed, "format": "pdf"}).status_code == 403
    assert api.get(f"/domestic-shipping/{other_id}", params={"token": grant}).status_code == 403
    assert api.get("/domestic-shipping/labels", params={"token": grant, "ids": ""}).status_code in (400, 403, 422)


def test_batch_link_cannot_do_anything_else(isolated_runtime, api):
    reply = _make_boxes(2)
    match = re.search(r"ids=([\d,]+)&g=([^\s]+)", reply)
    first_id = int(match.group(1).split(",")[0])
    grant = match.group(2)
    assert api.get("/domestic-shipping", params={"token": grant}).status_code == 401
    assert api.post(f"/domestic-shipping/{first_id}/cancel", params={"token": grant, "confirm": "true"}).status_code == 401
    assert api.delete(f"/domestic-shipping/{first_id}", params={"token": grant}).status_code == 401
    assert {row["status"] for row in _rows(isolated_runtime["db"])} == {"requested"}


def test_batch_link_expires_and_cannot_be_forged(isolated_runtime, api):
    reply = _make_boxes(2)
    ids = re.search(r"ids=([\d,]+)&g=", reply).group(1)
    id_list = [int(item) for item in ids.split(",")]
    old = issue_label_grant(id_list, UID, NAME, now=time.time() - dom.LABEL_GRANT_TTL_SECONDS - 60)
    assert api.get("/domestic-shipping/labels", params={"token": old, "ids": ids, "format": "pdf"}).status_code == 410
    good = issue_label_grant(id_list, UID, NAME)
    raw, sig = good.split(".")
    assert api.get("/domestic-shipping/labels", params={"token": raw + "." + "0" * len(sig), "ids": ids}).status_code == 401
    wider = issue_label_grant(id_list + [id_list[-1] + 1], UID, NAME).split(".")[0]
    assert api.get("/domestic-shipping/labels", params={"token": wider + "." + sig, "ids": ids}).status_code == 401


def test_grant_for_a_single_id_and_legacy_integer_grants_still_work(isolated_runtime, api):
    shipment_id, grant = _make_shipment(isolated_runtime)
    assert api.get(f"/domestic-shipping/{shipment_id}/label", params={"token": grant, "format": "pdf"}).status_code == 200
    # 이미 보낸 예전 링크는 번호가 숫자 하나로 들어 있다.
    legacy = _legacy_grant(shipment_id)
    assert api.get(f"/domestic-shipping/{shipment_id}/label", params={"token": legacy, "format": "pdf"}).status_code == 200
    assert api.get(f"/domestic-shipping/{shipment_id + 1}/label", params={"token": legacy, "format": "pdf"}).status_code == 403


def _legacy_grant(shipment_id):
    import base64
    import hashlib
    import hmac

    payload = {"k": dom._LABEL_GRANT_KIND, "s": int(shipment_id), "u": UID, "n": NAME, "e": int(time.time()) + 600}
    raw = base64.urlsafe_b64encode(json.dumps(payload, separators=(",", ":")).encode()).decode().rstrip("=")
    key = dom._label_grant_key()
    sig = hmac.new(key, raw.encode(), hashlib.sha256).hexdigest()
    return f"{raw}.{sig}"


def test_grant_limits(isolated_runtime, epost):
    with pytest.raises(ValueError):
        issue_label_grant([], UID, NAME)
    with pytest.raises(ValueError):
        issue_label_grant(list(range(1, dom.LABEL_GRANT_MAX_IDS + 2)), UID, NAME)
    assert issue_label_grant(list(range(1, dom.LABEL_GRANT_MAX_IDS + 1)), UID, NAME)


# ─────────────────────────────────────
# 보내는 사람(송장 표시용) 수정
# ─────────────────────────────────────

NEW_SENDER = "보내는분: 김철수\n보내는분연락처: 010-9999-8888\n보내는분우편번호: 04524\n보내는분주소: 서울시 중구 세종대로 110\n보내는분상세주소: 3층"


def _vendor(db_path):
    with sqlite3.connect(db_path) as con:
        con.row_factory = sqlite3.Row
        return dict(con.execute("SELECT * FROM domestic_vendors ORDER BY id LIMIT 1").fetchone())


def test_without_sender_changes_the_vendors_saved_sender_is_printed(isolated_runtime, epost):
    reply = _ready()
    assert "보내는 분: 업체 저장값 (기본)" in reply
    say("네")
    row, vendor = _rows(isolated_runtime["db"])[0], _vendor(isolated_runtime["db"])
    assert row["print_sender_name"] == vendor["sender_name"] == row["api_sender_name"]
    assert row["print_sender_phone"] == row["api_sender_phone"]
    assert row["print_sender_addr1"] == row["api_sender_addr1"]


def test_all_sender_fields_change_only_the_printed_sender(isolated_runtime, epost):
    reply = _ready(FIELDS + "\n" + NEW_SENDER)
    assert "보내는 분(송장 표시): 김철수" in reply
    assert "보내는 분 연락처: 01099998888" in reply
    assert "보내는 분 우편번호: 04524" in reply
    assert "보내는 분 주소: 서울시 중구 세종대로 110" in reply
    assert "보내는 분 상세주소: 3층" in reply
    assert epost == [] and _rows(isolated_runtime["db"]) == []

    say("네")
    vendor = _vendor(isolated_runtime["db"])
    row = _rows(isolated_runtime["db"])[0]
    assert row["print_sender_name"] == "김철수"
    assert row["print_sender_phone"] == "01099998888"
    assert row["print_sender_zip"] == "04524"
    assert row["print_sender_addr1"] == "서울시 중구 세종대로 110"
    assert row["print_sender_addr2"] == "3층"
    # 우체국에 등록되는 보내는 사람과 업체 정보는 그대로다.
    assert row["api_sender_name"] == vendor["sender_name"] != "김철수"
    assert epost[0]["ordNm"] == vendor["sender_name"]
    assert epost[0]["ordZip"] == vendor["sender_zip"]
    assert vendor["sender_name"] != "김철수" and vendor["sender_phone"] != "01099998888"
    # 받는 분 정보와 섞이지 않는다.
    assert row["recipient_name"] == "홍길동" and row["recipient_zip"] == "06236"


def test_changing_only_the_sender_phone_keeps_the_rest_of_the_vendor_sender(isolated_runtime, epost):
    _ready(FIELDS + "\n보내는분연락처: 010-7777-6666")
    say("네")
    vendor, row = _vendor(isolated_runtime["db"]), _rows(isolated_runtime["db"])[0]
    assert row["print_sender_phone"] == "01077776666"
    assert row["print_sender_name"] == vendor["sender_name"]
    assert row["print_sender_zip"] == vendor["sender_zip"]
    assert row["print_sender_addr1"] == vendor["sender_addr1"]
    assert (row["print_sender_addr2"] or "") == (vendor["sender_addr2"] or "")


def test_new_sender_address_does_not_inherit_the_old_detail_address(isolated_runtime, epost):
    _ready(FIELDS + "\n보내는분주소: 서울시 중구 세종대로 110\n보내는분우편번호: 04524")
    say("네")
    row = _rows(isolated_runtime["db"])[0]
    assert row["print_sender_addr1"] == "서울시 중구 세종대로 110"
    assert (row["print_sender_addr2"] or "") == ""
    assert row["print_sender_zip"] == "04524"


def test_sender_address_without_zip_is_asked_for_and_never_mixed_with_the_old_zip(isolated_runtime, epost):
    reply = _ready(FIELDS + "\n보내는분주소: 서울시 중구 세종대로 110")
    assert "보내는 분 우편번호를 주소에서 찾지 못했어요" in reply
    assert "접수할까요" not in reply
    assert _draft()["confirm"] is False
    assert say("네").count("보내는 분 우편번호") >= 1
    assert epost == [] and _rows(isolated_runtime["db"]) == []

    reply = say("보내는분우편번호: 04524")
    assert "접수할까요" in reply
    say("네")
    assert _rows(isolated_runtime["db"])[0]["print_sender_zip"] == "04524"


def test_sender_zip_inside_the_address_is_used(isolated_runtime, epost):
    reply = _ready(FIELDS + "\n보내는분주소: [04524] 서울시 중구 세종대로 110")
    assert "보내는 분 우편번호는 주소에 적힌 번호를 썼어요" in reply
    say("네")
    row = _rows(isolated_runtime["db"])[0]
    assert row["print_sender_zip"] == "04524" and "04524" not in row["print_sender_addr1"]


def test_sender_zip_is_found_by_kakao_with_only_the_address(isolated_runtime, epost, monkeypatch):
    import httpx
    from urllib.parse import unquote_plus

    seen = []

    def handler(request):
        seen.append(unquote_plus(str(request.url)))
        return httpx.Response(200, json=_docs("04524"))

    _kakao(monkeypatch, handler)
    reply = _ready(FIELDS + "\n보내는분: 김철수\n보내는분연락처: 010-9999-8888\n보내는분주소: 서울시 중구 세종대로 110")
    assert "보내는 분 우편번호는 카카오 주소 검색으로 찾았어요" in reply
    sender_queries = [url for url in seen if "세종대로" in url]
    assert len(sender_queries) == 1
    assert all("김철수" not in url and "9999" not in url and "홍길동" not in url for url in seen)

def test_changing_the_sender_address_drops_the_old_sender_zip(isolated_runtime, epost):
    _ready(FIELDS + "\n보내는분주소: 서울시 중구 세종대로 110\n보내는분우편번호: 04524")
    reply = say("보내는분주소: 부산시 해운대구 센텀로 1")
    assert "보내는 분 우편번호를 주소에서 찾지 못했어요" in reply
    assert "04524" not in reply


def test_sender_phone_and_zip_are_validated(isolated_runtime, epost):
    reply = _ready(FIELDS + "\n보내는분연락처: 12\n보내는분우편번호: 123")
    assert "보내는 분 연락처는 숫자 9~11자리" in reply
    assert "보내는 분 우편번호는 숫자 5자리" in reply
    say("네")
    row = _rows(isolated_runtime["db"])[0]
    assert row["print_sender_name"] == row["api_sender_name"]  # 잘못된 값은 버려지고 기본값이 쓰인다.


def test_sender_can_be_reset_to_the_vendor_default(isolated_runtime, epost):
    _ready(FIELDS + "\n" + NEW_SENDER)
    reply = say("보내는분 기본")
    assert "보내는 분: 업체 저장값 (기본)" in reply
    assert not any(key.startswith("sender_") for key in _draft()["fields"])
    assert "접수할까요" in reply
    say("네")
    row = _rows(isolated_runtime["db"])[0]
    assert row["print_sender_name"] == row["api_sender_name"] != "김철수"


def test_a_sender_change_after_the_summary_needs_a_new_yes(isolated_runtime, epost):
    _ready()
    say("보내는분: 박발송")
    assert epost == []
    assert _draft()["confirm"] is True
    say("네")
    assert _rows(isolated_runtime["db"])[0]["print_sender_name"] == "박발송"


def test_every_box_label_carries_the_changed_sender(isolated_runtime, epost):
    say("택배 접수할게")
    say(FIELDS + "\n박스: 3\n보내는분: 박발송")
    say("네")
    rows = _rows(isolated_runtime["db"])
    assert len(rows) == 3 and {row["print_sender_name"] for row in rows} == {"박발송"}


def test_sender_labels_never_fill_the_recipient(isolated_runtime):
    parsed = shipping_nlu.parse_labeled_fields(NEW_SENDER + "\n받는분: 홍길동\n주소: 서울시 강남구 테헤란로 152", "domestic")
    assert parsed["sender_name"] == "김철수" and parsed["recipient_name"] == "홍길동"
    assert parsed["sender_addr1"] == "서울시 중구 세종대로 110" and parsed["addr1"] == "서울시 강남구 테헤란로 152"
    assert parsed["sender_phone"] == "010-9999-8888" and "recipient_phone" not in parsed
    assert parsed["sender_zipcode"] == "04524" and "zipcode" not in parsed
    fields, rejected = shipping_nlu.clean_fields("domestic", parsed)
    assert fields["sender_phone"] == "01099998888" and not rejected


def test_sender_fields_are_not_accepted_for_other_domains(isolated_runtime):
    fields, _ = shipping_nlu.clean_fields("return_pickup", {"sender_name": "x", "recipient_name": "홍길동"})
    assert "sender_name" not in fields
    fields, _ = shipping_nlu.clean_fields("overseas", {"sender_name": "x"})
    assert fields == {}


def test_gpt_prompt_and_payload_keep_sender_values_out(isolated_runtime):
    payload = shipping_nlu.gpt_payload(
        shipping_nlu.collect_context("보내는분주소: 비밀로 12", draft_domain="domestic", fields={"sender_phone": "01099998888", "sender_name": "김철수"})
    )
    text = json.dumps(payload, ensure_ascii=False)
    assert "01099998888" not in text and "김철수" not in text
    assert "sender_name" in payload["filled_fields"]
