"""배송봇: 직전 접수 취소 (국내출고·회수신청). 확인('네') 전에는 아무것도 취소하지 않는다."""
from __future__ import annotations

import asyncio
import sqlite3

import pytest

from backend.app.api import domestic_shipping as dom
from backend.app.api.kpost_pickup import pickup as pickup_api
from backend.app.api.kpost_pickup import tracking as pickup_tracking
from backend.app.config import settings
from backend.app.services import shipping_bot, shipping_cancel, shipping_domestic, shipping_pickup
from backend.app.services.epost.client import EpostError

UID = "works-user-1"
CID = "room-1"
NAME = "김접수"
PHONE = "010-1234-5678"
STRONG_KEY = "unit-test-secret-key-0123456789abcdef"

DOMESTIC = f"받는분: 홍길동\n연락처: {PHONE}\n주소: 서울시 강남구 테헤란로 152\n우편번호: 06236"
RETURN = f"받는분: 박수거\n연락처: {PHONE}\n우편번호: 06236\n주소: 서울특별시 강남구 테헤란로 123\n상세주소: 201호"


def run(coro):
    return asyncio.run(coro)


def say(text, *, uid=UID, cid=CID, name=NAME):
    return run(shipping_bot.handle_text(uid, cid, text, name, None))


def _draft(uid=UID, cid=CID):
    return shipping_bot.load_draft(uid, shipping_bot.scope_channel(uid, cid))


def _status(db_path, table):
    with sqlite3.connect(db_path) as con:
        return [row[0] for row in con.execute(f"SELECT status FROM {table} ORDER BY id")]


@pytest.fixture
def world(monkeypatch):
    """우체국 접수·취소를 가짜로 바꾼다. cancels에는 취소 요청이 쌓이고, fail에 예외를 넣으면 취소가 실패한다."""
    state = {"inserts": [], "cancels": [], "fail": None}

    def fake_dom_insert(params):
        state["inserts"].append(("dom", dict(params)))
        n = len(state["inserts"])
        return {
            "reqNo": f"REQ{n}", "resNo": f"RES{n}", "regiNo": f"60000000{n:04d}",
            "regiPoNm": "동대구", "resDate": "20261221", "price": "3500", "vTelNo": "0505",
        }

    def fake_pickup_insert(params):
        state["inserts"].append(("pickup", dict(params)))
        n = len(state["inserts"])
        return {
            "reqNo": f"PREQ{n}", "resNo": f"PRES{n}", "regiNo": f"70000000{n:04d}",
            "regiPoNm": "동대구", "resDate": "20261221", "price": "0",
        }

    def fake_cancel(**kwargs):
        state["cancels"].append(kwargs.get("regi_no"))
        if state["fail"]:
            raise state["fail"]
        return {"canceledYn": "Y"}

    monkeypatch.setattr(dom, "has_epost_credentials", lambda: True)
    monkeypatch.setattr(shipping_domestic, "has_epost_credentials", lambda: True)
    monkeypatch.setattr(dom, "insert_order", fake_dom_insert)
    monkeypatch.setattr(dom, "cancel_order", fake_cancel)
    monkeypatch.setattr(pickup_api, "has_epost_credentials", lambda: True)
    monkeypatch.setattr(shipping_pickup, "has_epost_credentials", lambda: True)
    monkeypatch.setattr(pickup_api, "insert_order", fake_pickup_insert)
    monkeypatch.setattr(pickup_tracking, "cancel_order", fake_cancel)
    monkeypatch.setenv("INFRONT_CENTER_PHONE", "0539999999")
    monkeypatch.setenv("KAKAO_REST_API_KEY", "")
    monkeypatch.setattr(settings, "SECRET_KEY", STRONG_KEY)
    monkeypatch.setattr(settings, "FRONTEND_URL", "https://app.example")
    return state


def _order_domestic(text=DOMESTIC, **kw):
    say("택배 접수할게", **kw)
    say(text, **kw)
    return say("네", **kw)


def _order_return(text=RETURN, **kw):
    say("회수 신청할게", **kw)
    say(text, **kw)
    return say("네", **kw)


# ─────────────────────────────────────
# 국내출고
# ─────────────────────────────────────


def test_domestic_cancel_shows_the_order_first_and_cancels_only_after_yes(isolated_runtime, world):
    _order_domestic()
    db = isolated_runtime["db"]
    reply = say("직전 접수 취소")
    assert "직전 접수를 취소할까요" in reply and "국내출고(택배접수)" in reply
    assert "600000000001" in reply and "홍길동" in reply and "'네'" in reply
    assert world["cancels"] == [] and _status(db, "domestic_shipments") == ["requested"]  # 확인 전에는 그대로

    reply = say("네")
    assert "취소했어요" in reply and "600000000001" in reply
    assert world["cancels"] == ["600000000001"]
    assert _status(db, "domestic_shipments") == ["canceled"]
    with sqlite3.connect(db) as con:
        assert con.execute("SELECT canceled_by FROM domestic_shipments").fetchone()[0] == NAME
    # 한 번 취소한 접수는 다시 취소 대상이 아니다.
    assert "취소할 직전 접수가 없어요" in say("직전 접수 취소")
    assert say("네") and len(world["cancels"]) == 1


def test_multi_box_domestic_order_is_cancelled_as_a_whole(isolated_runtime, world):
    say("택배 접수할게")
    say(DOMESTIC + "\n박스: 3")
    say("네")
    assert len(world["inserts"]) == 3
    reply = say("방금 접수한 거 취소해줘")
    assert "송장 3장" in reply
    reply = say("네")
    assert len(world["cancels"]) == 3 and "취소된 송장" in reply
    assert _status(isolated_runtime["db"], "domestic_shipments") == ["canceled"] * 3


def test_no_keeps_the_order_and_a_later_yes_does_not_cancel(isolated_runtime, world):
    _order_domestic()
    say("마지막 접수 취소")
    assert "그대로 두었어요" in say("아니")
    say("네")
    assert world["cancels"] == [] and _status(isolated_runtime["db"], "domestic_shipments") == ["requested"]


def test_any_other_message_withdraws_the_cancel_request(isolated_runtime, world):
    _order_domestic()
    say("직전 접수 취소")
    say("택배 접수할게")  # 다른 일을 시작하면 취소 확인은 거둬진다.
    say("네")
    assert world["cancels"] == []
    assert _status(isolated_runtime["db"], "domestic_shipments") == ["requested"]


def test_epost_refusal_is_reported_and_nothing_is_marked_cancelled(isolated_runtime, world):
    _order_domestic()
    world["fail"] = EpostError("이미 집하되어 취소할 수 없습니다")
    say("직전 접수 취소")
    reply = say("네")
    assert "취소하지 못했어요" in reply and "접수는 그대로" in reply and "domestic-shipping-list" in reply
    assert _status(isolated_runtime["db"], "domestic_shipments") == ["requested"]
    # 기록은 남아 있어 다시 시도할 수 있다.
    world["fail"] = None
    say("직전 접수 취소")
    assert "취소했어요" in say("네")
    assert _status(isolated_runtime["db"], "domestic_shipments") == ["canceled"]


# ─────────────────────────────────────
# 회수신청
# ─────────────────────────────────────


def test_return_pickup_cancel_flow(isolated_runtime, world):
    _order_return()
    db = isolated_runtime["db"]
    reply = say("직전 접수 취소해줘")
    assert "회수신청" in reply and "700000000001" in reply and "박수거" in reply
    assert world["cancels"] == []
    reply = say("네")
    assert "취소했어요" in reply and world["cancels"] == ["700000000001"]
    assert _status(db, "kpost_pickup_requests") == ["canceled"]
    with sqlite3.connect(db) as con:
        assert con.execute("SELECT canceled_by FROM kpost_pickup_requests").fetchone()[0] == NAME


def test_return_pickup_boxes_are_all_cancelled(isolated_runtime, world):
    say("회수 신청할게")
    say(RETURN + "\n박스: 2")
    say("네")
    assert say("직전 접수 취소").count("•") == 2
    say("네")
    assert len(world["cancels"]) == 2
    assert _status(isolated_runtime["db"], "kpost_pickup_requests") == ["canceled", "canceled"]


def test_pickup_cancel_refused_by_epost_is_not_faked(isolated_runtime, world):
    """웹은 우체국이 '취소 불가'라고 해도 목록에서 취소로 바꾸지만, 봇은 그렇게 말하지 않는다."""
    _order_return()
    world["fail"] = Exception("취소 미완료 canceledYn=N")
    say("직전 접수 취소")
    reply = say("네")
    assert "취소하지 못했어요" in reply and "이미 수거가 시작됐을 수 있어요" in reply
    assert _status(isolated_runtime["db"], "kpost_pickup_requests") == ["requested"]


def test_web_pickup_cancel_keeps_its_lenient_behaviour(isolated_runtime, world):
    """웹 화면 취소는 그대로다(우체국이 취소 불가여도 목록에서는 취소로 표시)."""
    _order_return()
    world["fail"] = Exception("취소 미완료 canceledYn=N")
    with sqlite3.connect(isolated_runtime["db"]) as con:
        pickup_id = con.execute("SELECT id FROM kpost_pickup_requests").fetchone()[0]
    out = pickup_tracking.cancel_pickup_for(pickup_id, user_name="웹사용자")
    assert out["status"] == "canceled"
    assert _status(isolated_runtime["db"], "kpost_pickup_requests") == ["canceled"]


# ─────────────────────────────────────
# 대상 범위·말투
# ─────────────────────────────────────


def test_only_the_latest_order_is_the_target(isolated_runtime, world):
    _order_domestic()
    _order_return()
    reply = say("직전 접수 취소")
    assert "회수신청" in reply and "600000000001" not in reply
    say("네")
    assert world["cancels"] == ["700000000002"]
    assert _status(isolated_runtime["db"], "domestic_shipments") == ["requested"]


def test_other_users_cannot_cancel_my_order(isolated_runtime, world):
    _order_domestic()
    assert "취소할 직전 접수가 없어요" in say("직전 접수 취소", uid="other-user")
    say("네", uid="other-user")
    assert world["cancels"] == []
    assert _status(isolated_runtime["db"], "domestic_shipments") == ["requested"]


def test_no_order_and_expired_order(isolated_runtime, world, monkeypatch):
    assert "취소할 직전 접수가 없어요" in say("직전 접수 취소")
    _order_domestic()
    later = shipping_cancel._now() + 25 * 3600
    monkeypatch.setattr(shipping_cancel, "_now", lambda: later)
    reply = say("직전 접수 취소")
    assert "24시간" in reply and "접수목록" in reply
    assert world["cancels"] == []


def test_confirmation_times_out(isolated_runtime, world, monkeypatch):
    _order_domestic()
    say("직전 접수 취소")
    later = shipping_cancel._now() + 10 * 60
    monkeypatch.setattr(shipping_cancel, "_now", lambda: later)
    say("네")
    assert world["cancels"] == []


def test_plain_cancel_still_means_the_draft_not_the_last_order(isolated_runtime, world):
    _order_domestic()
    reply = say("취소")
    assert "취소할 접수가 없어요" in reply and "직전 접수 취소" in reply
    assert world["cancels"] == []
    say("직전 접수 취소")
    assert "취소했어요" in say("네")


def test_bare_order_cancel_cancels_the_draft_when_one_is_in_progress(isolated_runtime, world):
    _order_domestic()
    say("택배 접수할게")
    assert _draft()["domain"] == "domestic"
    say("접수취소")
    assert _draft() == {} and world["cancels"] == []  # 진행 중이던 초안만 취소
    assert "직전 접수를 취소할까요" in say("접수취소")  # 초안이 없으면 직전 접수


@pytest.mark.parametrize(
    "text, expected",
    [
        ("직전 접수 취소", True),
        ("직전접수취소해줘", True),
        ("방금 접수한 거 취소해줘", True),
        ("방금 한 거 취소할게", True),
        ("마지막 접수 취소해 주세요", True),
        ("아까 접수한 택배 취소해줘!", True),
        ("취소", False),
        ("접수 취소", True),  # 초안이 없을 때
        ("방금 접수했어", False),
        ("직전 접수 확인해줘", False),
        ("홍길동에게 방금 보낸 택배 어디쯤이야", False),
    ],
)
def test_cancel_phrasing(text, expected):
    assert shipping_bot._is_last_cancel_request(shipping_bot._compact(text), "none") is expected


def test_help_and_greeting_mention_the_cancel_command(isolated_runtime):
    assert "직전 접수 취소" in say("안녕하세요")
    assert "직전 접수 취소" in say("기능설명")


def test_cancel_works_inside_a_mode(isolated_runtime, world):
    say("택배모드 시작")
    say(DOMESTIC)
    say("네")
    assert "직전 접수를 취소할까요" in say("직전 접수 취소")
    assert "취소했어요" in say("네")
    assert shipping_bot.get_mode(UID, shipping_bot.scope_channel(UID, CID)) == "domestic"
