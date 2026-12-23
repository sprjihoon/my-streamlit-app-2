"""배송봇 회수신청: 확인 후 실접수, 접수목록 '봇' 표시, 저장된 주소지, 박스규격·송장 수·품명·희망일·메모."""
from __future__ import annotations

import asyncio
import sqlite3
from datetime import date, timedelta
from unittest.mock import AsyncMock, MagicMock

import pytest

from backend.app.api.kpost_pickup import common as pickup_common
from backend.app.api.kpost_pickup import pickup as pickup_api
from backend.app.api.kpost_pickup import list_pickups
from backend.app.api.kpost_pickup.common import ensure_pickup_tables
from backend.app.config import settings
from backend.app.services import shipping_bot, shipping_nlu, shipping_pickup
from backend.app.services.epost.client import EpostError
from backend.app.services.epost.fields import default_ret_visit_iso, is_pickup_date_unavailable

UID = "works-user-1"
CID = "room-1"
NAME = "김접수"
PHONE = "010-1234-5678"

RET = f"받는분: 홍길동\n연락처: {PHONE}\n우편번호: 06236\n주소: 서울특별시 강남구 테헤란로 123\n상세주소: 201호"


def run(coro):
    return asyncio.run(coro)


def say(text, *, uid=UID, cid=CID, name=NAME, event_id=None):
    return run(shipping_bot.handle_text(uid, cid, text, name, event_id))


def _draft(uid=UID, cid=CID):
    return shipping_bot.load_draft(uid, shipping_bot.scope_channel(uid, cid))


def _rows(db_path):
    with sqlite3.connect(db_path) as con:
        con.row_factory = sqlite3.Row
        return [dict(r) for r in con.execute("SELECT * FROM kpost_pickup_requests ORDER BY id")]


def _weekday_after(start: str, minimum_gap: int = 1) -> str:
    day = date.fromisoformat(start) + timedelta(days=minimum_gap)
    while is_pickup_date_unavailable(day.isoformat()):
        day += timedelta(days=1)
    return day.isoformat()


def _next_saturday() -> str:
    day = date.today() + timedelta(days=1)
    while day.weekday() != 5:
        day += timedelta(days=1)
    return day.isoformat()


@pytest.fixture
def epost(monkeypatch):
    """우체국 호출을 가짜로 바꾸고 실접수 모드로 만든다."""
    calls: list[dict] = []

    def fake_insert(params):
        calls.append(dict(params))
        n = len(calls)
        return {
            "reqNo": f"REQ{n}", "resNo": f"RES{n}", "regiNo": f"70000000{n:04d}",
            "regiPoNm": "동대구", "resDate": "20261221", "price": "0",
        }

    monkeypatch.setattr(pickup_api, "has_epost_credentials", lambda: True)
    monkeypatch.setattr(shipping_pickup, "has_epost_credentials", lambda: True)
    monkeypatch.setattr(pickup_api, "insert_order", fake_insert)
    monkeypatch.setenv("INFRONT_CENTER_PHONE", "0539999999")
    monkeypatch.setenv("KAKAO_REST_API_KEY", "")
    monkeypatch.setattr(settings, "FRONTEND_URL", "https://app.example")
    return calls


def _ready(text=RET):
    """초안을 요약 단계(확인 대기)까지 만든다."""
    say("회수 신청할게")
    return say(text)


# ─────────────────────────────────────
# 접수 흐름과 기본값
# ─────────────────────────────────────


def test_summary_shows_defaults_and_nothing_is_saved_before_yes(isolated_runtime, epost):
    reply = _ready()
    assert "수거지 고객: 홍길동" in reply and "상세주소: 201호" in reply
    assert f"수거일: {default_ret_visit_iso()} (기본: 다음 영업일)" in reply
    assert "품명: 의류 (기본)" in reply
    assert "박스 규격: 극소 (1kg · 45cm) (기본)" in reply
    assert "박스 수: 1개 (기본)" in reply
    assert "접수할까요" in reply
    assert _draft()["confirm"] is True
    assert epost == [] and _rows(isolated_runtime["db"]) == []


def test_yes_places_the_pickup_with_defaults_and_marks_it_as_bot(isolated_runtime, epost):
    _ready()
    reply = say("네")

    assert len(epost) == 1
    params = epost[0]
    assert params["goodsNm"] == "의류"
    assert params["microYn"] == "Y" and params["weight"] == 1 and params["volume"] == 45  # 극소
    assert params["qty"] == 1
    assert params["recNm"] == "홍길동" and params["recZip"] == "06236"
    assert params["retVisitYmd"] == default_ret_visit_iso().replace("-", "")
    assert params["reqType"] == "2" and params.get("testYn") != "Y"

    rows = _rows(isolated_runtime["db"])
    assert len(rows) == 1
    row = rows[0]
    assert row["source"] == "bot" and row["created_by"] == NAME
    assert row["is_test"] == 0 and row["status"] == "requested" and row["treat_status_name"] == "신청접수"
    assert row["pickup_date"] == default_ret_visit_iso()
    assert row["box_size"] == "MICRO" and row["goods_name"] == "의류" and row["box_quantity"] == 1
    assert row["tracking_no"] == "700000000001"

    assert "회수신청 접수를 마쳤어요" in reply and "700000000001" in reply
    assert default_ret_visit_iso() in reply
    assert "https://app.example/kpost-pickup-list" in reply
    assert _draft() == {}


def test_all_controls_are_applied_box_size_count_goods_date_and_memo(isolated_runtime, epost):
    wanted = _weekday_after(default_ret_visit_iso())
    reply = _ready(RET + f"\n박스규격: 대형\n박스: 3\n품명: 화장품\n회수일: {wanted}\n메모: 오전 방문 부탁")
    assert "박스 규격: 대형 (20kg · 120cm)" in reply and "(기본)" not in reply.split("박스 규격:")[1].split("\n")[0]
    assert "박스 수: 3개 → 수거 송장 3장" in reply
    assert f"수거일: {wanted}" in reply and "다음 영업일" not in reply
    assert "품명: 화장품" in reply and "수거 메모: 오전 방문 부탁" in reply
    assert epost == []

    reply = say("네")
    assert len(epost) == 3
    for call in epost:
        assert call["weight"] == 20 and call["volume"] == 120 and call["microYn"] == "N"
        assert call["goodsNm"] == "화장품" and call["delivMsg"] == "오전 방문 부탁"
        assert call["retVisitYmd"] == wanted.replace("-", "") and call["qty"] == 1  # 박스 1개당 송장 1장
    rows = _rows(isolated_runtime["db"])
    assert len(rows) == 3 and {row["source"] for row in rows} == {"bot"}
    assert {row["box_size"] for row in rows} == {"LARGE"} and {row["pickup_date"] for row in rows} == {wanted}
    assert len({row["tracking_no"] for row in rows}) == 3
    assert "송장 3장" in reply and all(row["tracking_no"] in reply for row in rows)


@pytest.mark.parametrize(
    "spoken, code, weight",
    [
        ("극소", "MICRO", 1),
        ("극소형", "DEFAULT", 2),
        ("소형", "SMALL", 5),
        ("중형 박스", "MEDIUM", 10),
        ("대형", "LARGE", 20),
        ("특대", "XL", 30),
        ("특대형", "XL", 30),
        ("XL", "XL", 30),
    ],
)
def test_box_size_names_map_to_the_right_spec(isolated_runtime, epost, spoken, code, weight):
    _ready(RET + f"\n박스규격: {spoken}")
    say("네")
    assert _rows(isolated_runtime["db"])[0]["box_size"] == code
    assert epost[0]["weight"] == weight


def test_unknown_box_size_is_rejected_and_never_guessed(isolated_runtime, epost):
    reply = _ready(RET + "\n박스규격: 초대형")
    assert "박스 규격은 극소, 극소형, 소형, 중형, 대형, 특대형 중에서" in reply
    assert "box_size" not in _draft()["fields"]
    assert "박스 규격: 극소 (1kg · 45cm) (기본)" in reply
    say("네")
    assert epost[0]["weight"] == 1


def test_changing_a_value_after_the_summary_needs_a_new_yes(isolated_runtime, epost):
    _ready()
    reply = say("박스규격: 중형")
    assert "박스 규격: 중형" in reply and "접수할까요" in reply
    assert epost == []
    say("박스: 2")
    assert epost == []
    say("네")
    assert len(epost) == 2 and {call["weight"] for call in epost} == {10}


def test_box_count_limit(isolated_runtime, epost):
    reply = _ready(RET + f"\n박스: {shipping_pickup.MAX_BOXES + 1}")
    assert f"1~{shipping_pickup.MAX_BOXES} 사이" in reply
    assert "box_quantity" not in _draft()["fields"]
    say("네")
    assert len(epost) == 1


def test_memo_can_be_cleared(isolated_runtime, epost):
    _ready(RET + "\n메모: 오전")
    assert _draft()["fields"]["notes"] == "오전"
    reply = say("메모 삭제")
    assert "notes" not in _draft()["fields"] and "수거 메모" not in reply
    say("네")
    assert not epost[0].get("delivMsg")


def test_fresh_start_does_not_ask_for_a_zip_before_any_address_and_shows_a_guide(isolated_runtime, epost):
    reply = say("회수신청")
    assert "우편번호를 주소에서 찾지 못했어요" not in reply
    assert "아직 필요한 정보" in reply and "주소(상세주소 포함)" in reply
    assert "이렇게 보내 주세요" in reply and "본사에서 회수 신청할게" in reply
    assert "수거일: " in reply and "(기본" in reply  # 기본값은 그대로 보여 준다.
    # 일부라도 보냈으면 안내문은 빠진다.
    reply = say("받는분: 홍길동")
    assert "이렇게 보내 주세요" not in reply


def test_yes_without_a_shown_summary_never_places_an_order(isolated_runtime, epost):
    say("회수 신청할게")
    reply = say("네")
    assert epost == [] and _rows(isolated_runtime["db"]) == []
    assert "아직 필요한 정보" in reply


def test_cancel_clears_the_draft_without_ordering(isolated_runtime, epost):
    _ready()
    say("취소")
    assert _draft() == {}
    say("네")
    assert epost == []


# ─────────────────────────────────────
# 수거일
# ─────────────────────────────────────


def test_weekend_date_is_refused_and_asked_again(isolated_runtime, epost):
    reply = _ready(RET + f"\n회수일: {_next_saturday()}")
    assert "토·일·공휴일" in reply
    assert "수거일을 다시 알려 주세요" in reply
    assert "접수할까요" not in reply
    assert _draft()["confirm"] is False
    say("네")
    assert epost == []


def test_today_is_not_a_valid_pickup_date(isolated_runtime, epost):
    reply = _ready(RET + f"\n회수일: {date.today().isoformat()}")
    assert epost == []
    assert "접수할까요" not in reply or "수거일: " + date.today().isoformat() not in reply


def test_relative_date_words_work_without_gpt(isolated_runtime, epost):
    tomorrow = (date.today() + timedelta(days=1)).isoformat()
    if is_pickup_date_unavailable(tomorrow):
        pytest.skip("내일이 휴무일이라 '내일'은 수거일이 될 수 없다.")
    reply = _ready(RET + "\n회수일: 내일")
    assert f"수거일: {tomorrow}" in reply and "(기본" not in reply.split("수거일:")[1].split("\n")[0]


# ─────────────────────────────────────
# 상세주소·우편번호
# ─────────────────────────────────────


def test_detail_address_is_required_and_asked_for(isolated_runtime, epost):
    reply = _ready("받는분: 홍길동\n연락처: 010-1234-5678\n우편번호: 06236\n주소: 서울특별시 강남구 테헤란로 123")
    assert "상세주소(동·호수, 층)를 알려 주세요" in reply
    assert "접수할까요" not in reply and _draft()["confirm"] is False
    assert say("네").count("상세주소") >= 1
    assert epost == []

    reply = say("상세주소: 3층")
    assert "접수할까요" in reply
    say("네")
    assert _rows(isolated_runtime["db"])[0]["addr2"] == "3층"


def test_single_digit_detail_is_not_enough(isolated_runtime, epost):
    reply = _ready("받는분: 홍길동\n연락처: 010-1234-5678\n우편번호: 06236\n주소: 서울특별시 강남구 테헤란로 123\n상세주소: 3")
    assert "접수할까요" not in reply and "3" in reply
    assert epost == []


def test_missing_zip_is_asked_for(isolated_runtime, epost):
    reply = _ready("받는분: 홍길동\n연락처: 010-1234-5678\n주소: 서울특별시 강남구 테헤란로 123\n상세주소: 201호")
    assert "우편번호를 주소에서 찾지 못했어요" in reply and "접수할까요" not in reply
    reply = say("우편번호: 06236")
    assert "접수할까요" in reply


def test_zip_inside_the_address_is_used(isolated_runtime, epost):
    reply = _ready("받는분: 홍길동\n연락처: 010-1234-5678\n주소: [06236] 서울특별시 강남구 테헤란로 123\n상세주소: 201호")
    assert "주소에 적힌 번호를 썼어요" in reply
    say("네")
    assert epost[0]["recZip"] == "06236" and "06236" not in epost[0]["recAddr1"]


def test_changing_the_address_drops_the_old_zip(isolated_runtime, epost):
    _ready()
    reply = say("주소: 부산광역시 해운대구 센텀로 1")
    assert "우편번호를 주소에서 찾지 못했어요" in reply
    assert "• 우편번호: 06236" not in reply and "zipcode" not in _draft()["fields"]


# ─────────────────────────────────────
# 실패와 안전장치
# ─────────────────────────────────────


def test_without_epost_credentials_nothing_is_saved(isolated_runtime, epost, monkeypatch):
    monkeypatch.setattr(shipping_pickup, "has_epost_credentials", lambda: False)
    monkeypatch.setattr(pickup_api, "has_epost_credentials", lambda: False)
    _ready()
    reply = say("네")
    assert "우체국 연결 설정이 없어" in reply
    assert epost == [] and _rows(isolated_runtime["db"]) == []
    assert _draft()["fields"]["recipient_name"] == "홍길동"


def test_epost_failure_keeps_the_draft_and_warns_about_double_orders(isolated_runtime, epost, monkeypatch):
    def boom(params):
        raise EpostError("timeout")

    monkeypatch.setattr(pickup_api, "insert_order", boom)
    monkeypatch.setattr(pickup_api, "get_res_info", lambda *a, **k: {})
    _ready()
    reply = say("네")
    assert "접수가 됐는지 확인되지 않았어요" in reply and "바로 다시 보내지 말고" in reply
    assert _rows(isolated_runtime["db"]) == []
    assert _draft()["fields"]["recipient_name"] == "홍길동"


def test_partial_placement_reports_the_rest_and_clears_the_draft(isolated_runtime, epost, monkeypatch):
    original = pickup_api.insert_order
    state = {"n": 0}

    def flaky(params):
        state["n"] += 1
        if state["n"] == 3:
            raise EpostError("일시 오류")
        return original(params)

    monkeypatch.setattr(pickup_api, "insert_order", flaky)
    monkeypatch.setattr(pickup_api, "get_res_info", lambda *a, **k: {})
    _ready(RET + "\n박스: 4")
    reply = say("네")
    rows = _rows(isolated_runtime["db"])
    assert len(rows) == 2
    assert "4장 중 2장만" in reply and "나머지 2장" in reply
    assert _draft() == {}


def test_every_success_reply_carries_the_tracking_numbers(isolated_runtime, epost):
    _ready(RET + "\n박스: 2")
    reply = say("네")
    rows = _rows(isolated_runtime["db"])
    assert len(rows) == 2 and all(row["tracking_no"] and row["tracking_no"] in reply for row in rows)
    # 중복으로 기존 건을 돌려줄 때도 송장번호를 알려 준다.
    _ready(RET + "\n박스: 2")
    again = say("네")
    assert "새로 접수하지 않았어요" in again and all(row["tracking_no"] in again for row in rows)


def test_success_without_a_tracking_number_is_never_reported_as_done(isolated_runtime, epost, monkeypatch):
    monkeypatch.setattr(
        shipping_pickup, "create_pickup_for",
        lambda *a, **k: {"success": True, "id": 1, "tracking_no": "", "tracking_nos": [], "is_test": False},
    )
    _ready()
    reply = say("네")
    assert "접수를 마쳤어요" not in reply and "송장번호를 받지 못했어요" in reply
    assert "먼저 접수목록에서" in reply
    assert _draft()["fields"]["recipient_name"] == "홍길동"


def test_a_repeated_yes_does_not_order_again(isolated_runtime, epost):
    _ready(RET + "\n박스: 2")
    say("네")
    say("네")
    assert len(epost) == 2 and len(_rows(isolated_runtime["db"])) == 2


def test_same_event_is_not_ordered_twice(isolated_runtime, epost):
    _ready()
    say("네", event_id="evt-1")
    say("네", event_id="evt-1")
    assert len(epost) == 1


def test_same_customer_and_date_returns_the_existing_pickup_instead_of_a_duplicate(isolated_runtime, epost):
    _ready()
    say("네")
    _ready()
    reply = say("네")
    assert len(epost) == 1 and len(_rows(isolated_runtime["db"])) == 1
    assert "이미 접수된 회수신청이 있어서 새로 접수하지 않았어요" in reply
    assert "700000000001" in reply


def test_access_name_comes_from_works_when_not_given(isolated_runtime, epost, monkeypatch):
    client = MagicMock()
    client.get_user_name = AsyncMock(return_value="이웍스")
    monkeypatch.setattr(shipping_bot, "get_shipping_works_client", lambda: client)
    say("회수 신청할게", name=None)
    say(RET, name=None)
    say("네", name=None)
    assert _rows(isolated_runtime["db"])[0]["created_by"] == "이웍스"


# ─────────────────────────────────────
# 접수목록 '봇' 표시 / 기존 DB
# ─────────────────────────────────────


def test_list_marks_bot_pickups_and_leaves_web_pickups_unmarked(isolated_runtime, epost, monkeypatch):
    token = _seed_users(isolated_runtime["db"])["token"]
    _ready()
    say("네")
    web = pickup_api.PickupSubmitRequest(
        recipient_name="웹고객", recipient_phone="010-2222-3333", zipcode="06236",
        addr1="서울특별시 강남구 테헤란로 123", addr2="3층",
        pickup_date=_weekday_after(default_ret_visit_iso(), 2), confirm=True,
    )
    pickup_api.create_pickup(web, token)
    items = {item["recipient_name"]: item for item in list_pickups(token)["items"]}
    assert items["홍길동"]["source"] == "bot" and items["홍길동"]["created_by"] == NAME
    assert items["웹고객"]["source"] == "" and items["웹고객"]["created_by"] == "웹담당"


def test_existing_database_without_the_source_column_is_upgraded(isolated_runtime):
    with sqlite3.connect(isolated_runtime["db"]) as con:
        con.execute(
            """CREATE TABLE kpost_pickup_requests (
                id INTEGER PRIMARY KEY AUTOINCREMENT, vendor TEXT NOT NULL DEFAULT 'infront', order_no TEXT NOT NULL,
                recipient_name TEXT NOT NULL, recipient_phone TEXT NOT NULL, zipcode TEXT NOT NULL,
                addr1 TEXT NOT NULL, addr2 TEXT NOT NULL, pickup_date TEXT NOT NULL, goods_name TEXT,
                box_size TEXT, box_quantity INTEGER NOT NULL DEFAULT 1, notes TEXT, tracking_no TEXT, req_no TEXT,
                res_no TEXT, res_date TEXT, price TEXT, post_office TEXT, treat_status TEXT, treat_status_name TEXT,
                status TEXT NOT NULL DEFAULT 'requested', is_test INTEGER NOT NULL DEFAULT 0, insert_snapshot TEXT,
                created_by TEXT, created_at TEXT NOT NULL, canceled_at TEXT, canceled_by TEXT)"""
        )
        con.execute(
            "INSERT INTO kpost_pickup_requests (order_no, recipient_name, recipient_phone, zipcode, addr1, addr2,"
            " pickup_date, created_at) VALUES ('O1','옛고객','01011112222','06236','서울','3층','2026-01-05','2026-01-01')"
        )
        con.commit()
    ensure_pickup_tables()
    ensure_pickup_tables()  # 두 번 불러도 안전하다.
    rows = _rows(isolated_runtime["db"])
    assert rows[0]["recipient_name"] == "옛고객" and rows[0]["source"] == ""


# ─────────────────────────────────────
# 저장된 주소지
# ─────────────────────────────────────

WORKS_ID = "works-id-kim"


def _seed_users(db_path):
    with sqlite3.connect(db_path) as con:
        con.execute(
            """CREATE TABLE IF NOT EXISTS users (
                user_id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT UNIQUE NOT NULL,
                password_hash TEXT NOT NULL, nickname TEXT NOT NULL, is_admin INTEGER DEFAULT 0,
                department TEXT, naver_works_id TEXT)"""
        )
        con.execute(
            """CREATE TABLE IF NOT EXISTS sessions (token TEXT PRIMARY KEY, user_id INTEGER,
               created_at DATETIME DEFAULT CURRENT_TIMESTAMP)"""
        )
        con.execute("INSERT OR IGNORE INTO users (username, password_hash, nickname, naver_works_id) VALUES ('web', 'x', '웹담당', NULL)")
        con.execute("INSERT OR IGNORE INTO sessions (token, user_id) VALUES ('tok-web', (SELECT user_id FROM users WHERE username='web'))")
        con.execute(
            "INSERT OR IGNORE INTO users (username, password_hash, nickname, naver_works_id) VALUES ('kim', 'x', '김접수', ?)",
            (WORKS_ID,),
        )
        con.execute(
            "INSERT OR IGNORE INTO users (username, password_hash, nickname, naver_works_id) VALUES ('park', 'x', '박다른', 'works-id-park')"
        )
        con.commit()
        ids = {row[0]: row[1] for row in con.execute("SELECT username, user_id FROM users")}
    return {"token": "tok-web", **ids}


def _save_address(db_path, username, label, name="저장고객", phone="010-7777-6666", zipcode="04524",
                  addr1="서울특별시 중구 세종대로 110", addr2="3층"):
    ensure_pickup_tables()
    with sqlite3.connect(db_path) as con:
        user_id = con.execute("SELECT user_id FROM users WHERE username=?", (username,)).fetchone()[0]
        con.execute(
            "INSERT INTO saved_recipients (user_id, label, recipient_name, recipient_phone, zipcode, addr1, addr2, created_at)"
            " VALUES (?,?,?,?,?,?,?, '2026-01-01T00:00:00')",
            (user_id, label, name, phone, zipcode, addr1, addr2),
        )
        con.commit()


@pytest.fixture
def linked(isolated_runtime, epost):
    users = _seed_users(isolated_runtime["db"])
    _save_address(isolated_runtime["db"], "kim", "본사")
    _save_address(isolated_runtime["db"], "kim", "경기창고", name="창고담당", addr1="경기도 용인시 처인구 중부대로 1", zipcode="17000", addr2="B동 1층")
    _save_address(isolated_runtime["db"], "park", "박네집", name="박다른고객", addr1="서울특별시 송파구 올림픽로 1", zipcode="05500", addr2="101호")
    return users


def _start_with_alias(text):
    return say(text, uid=WORKS_ID)


def test_saved_address_is_loaded_by_alias_and_ordered(isolated_runtime, linked):
    reply = _start_with_alias("회수 신청할게\n저장주소: 본사")
    assert "저장된 주소지 '본사'를 불러왔어요" in reply
    assert "수거지 고객: 저장고객" in reply and "연락처: 01077776666" in reply
    assert "우편번호: 04524" in reply and "주소: 서울특별시 중구 세종대로 110" in reply and "상세주소: 3층" in reply
    assert "saved_label" not in shipping_bot.load_draft(WORKS_ID, shipping_bot.scope_channel(WORKS_ID, CID))["fields"]
    assert "접수할까요" in reply

    say("네", uid=WORKS_ID)
    call = _rows_epost(linked)
    row = _rows(isolated_runtime["db"])[0]
    assert row["recipient_name"] == "저장고객" and row["zipcode"] == "04524" and row["addr2"] == "3층"
    assert row["recipient_phone"] == "01077776666" and row["source"] == "bot"


def _rows_epost(_):
    return None


def test_saved_address_controls_still_apply(isolated_runtime, linked, epost):
    wanted = _weekday_after(default_ret_visit_iso())
    _start_with_alias(f"회수 신청할게\n저장주소: 경기창고\n박스규격: 소형\n박스: 2\n품명: 악세사리\n회수일: {wanted}\n메모: 1층 경비실")
    say("네", uid=WORKS_ID)
    assert len(epost) == 2
    assert {call["recNm"] for call in epost} == {"창고담당"} and {call["recZip"] for call in epost} == {"17000"}
    assert {call["weight"] for call in epost} == {5} and {call["goodsNm"] for call in epost} == {"악세사리"}
    assert {call["retVisitYmd"] for call in epost} == {wanted.replace("-", "")}
    assert {call["delivMsg"] for call in epost} == {"1층 경비실"}


def test_explicit_values_override_the_saved_ones(isolated_runtime, linked):
    _start_with_alias("회수 신청할게\n저장주소: 본사\n연락처: 010-5555-4444")
    fields = shipping_bot.load_draft(WORKS_ID, shipping_bot.scope_channel(WORKS_ID, CID))["fields"]
    assert fields["recipient_phone"] == "01055554444" and fields["recipient_name"] == "저장고객"
    assert fields["addr1"] == "서울특별시 중구 세종대로 110" and fields["zipcode"] == "04524"


def test_explicit_address_is_never_mixed_with_the_saved_zip_or_detail(isolated_runtime, linked):
    reply = _start_with_alias("회수 신청할게\n저장주소: 본사\n주소: 부산광역시 해운대구 센텀로 1")
    fields = shipping_bot.load_draft(WORKS_ID, shipping_bot.scope_channel(WORKS_ID, CID))["fields"]
    assert fields["addr1"] == "부산광역시 해운대구 센텀로 1"
    assert "zipcode" not in fields and "addr2" not in fields  # 저장된 04524 / 3층을 이어 쓰지 않는다.
    assert "이름·연락처만 불러왔어요" in reply
    assert "접수할까요" not in reply


def test_saved_address_can_be_loaded_in_the_middle_of_a_draft(isolated_runtime, linked):
    _start_with_alias("회수 신청할게\n받는분: 임시고객\n연락처: 010-1111-2222")
    reply = say("저장주소: 경기창고", uid=WORKS_ID)
    fields = shipping_bot.load_draft(WORKS_ID, shipping_bot.scope_channel(WORKS_ID, CID))["fields"]
    assert fields["recipient_name"] == "창고담당" and fields["zipcode"] == "17000"
    assert "경기창고" in reply


def test_partial_alias_is_accepted_only_when_it_is_unique(isolated_runtime, linked):
    reply = _start_with_alias("회수 신청할게\n저장주소: 창고")
    assert "저장된 주소지 '경기창고'를 불러왔어요" in reply
    shipping_bot.clear_draft(WORKS_ID, shipping_bot.scope_channel(WORKS_ID, CID))
    _save_address(isolated_runtime["db"], "kim", "경기본사")
    reply = _start_with_alias("회수 신청할게\n저장주소: 경기")
    assert "비슷한 저장된 주소지가 여러 개" in reply and "경기창고" in reply and "경기본사" in reply
    fields = shipping_bot.load_draft(WORKS_ID, shipping_bot.scope_channel(WORKS_ID, CID)).get("fields", {})
    assert "recipient_name" not in fields  # 하나로 정해지지 않으면 아무것도 채우지 않는다.


def test_unknown_alias_lists_every_shared_label(isolated_runtime, linked):
    reply = _start_with_alias("회수 신청할게\n저장주소: 없는곳")
    assert "찾지 못했어요" in reply and "본사" in reply and "경기창고" in reply and "박네집" in reply
    fields = shipping_bot.load_draft(WORKS_ID, shipping_bot.scope_channel(WORKS_ID, CID))["fields"]
    assert "recipient_name" not in fields


def test_saved_addresses_are_shared_with_every_employee(isolated_runtime, linked):
    # 다른 직원이 등록한 주소지도, 웹 계정과 연결되지 않은 웍스 사용자도 별칭으로 쓸 수 있다(대신 접수).
    reply = say("회수 신청할게\n저장주소: 박네집", uid="works-unknown")
    assert "저장된 주소지 '박네집'을 불러왔어요" in reply or "저장된 주소지 '박네집'를 불러왔어요" in reply
    fields = shipping_bot.load_draft("works-unknown", shipping_bot.scope_channel("works-unknown", CID))["fields"]
    assert fields["recipient_name"] == "박다른고객" and fields["zipcode"] == "05500" and fields["addr2"] == "101호"


def test_a_shared_address_can_be_ordered_end_to_end_by_someone_else(isolated_runtime, linked, epost):
    _start_with_alias("회수 신청할게\n저장주소: 박네집\n회수일: " + _next_pickup_day())
    say("네", uid=WORKS_ID)
    assert epost and epost[0]["recNm"] == "박다른고객"


def test_same_label_from_two_people_is_never_guessed(isolated_runtime, linked):
    _save_address(isolated_runtime["db"], "park", "본사", name="박본사담당", addr1="서울특별시 송파구 올림픽로 2", zipcode="05501")
    reply = _start_with_alias("회수 신청할게\n저장주소: 본사")
    assert "비슷한 저장된 주소지가 여러 개" in reply and "본사(김접수)" in reply and "본사(박다른)" in reply
    fields = shipping_bot.load_draft(WORKS_ID, shipping_bot.scope_channel(WORKS_ID, CID)).get("fields", {})
    assert "recipient_name" not in fields  # 어느 쪽인지 정해지지 않으면 아무것도 채우지 않는다.


def test_listing_saved_addresses_is_read_only_and_hides_phones(isolated_runtime, linked):
    before = _snapshot(isolated_runtime["db"])
    reply = run(
        shipping_bot._apply_intent(
            "works-unknown", shipping_bot.scope_channel("works-unknown", CID), "저장된 주소지 보여줘",
            shipping_nlu.ShippingIntent(domain="return_pickup", action=shipping_nlu.ACTION_LIST_SAVED, confidence=1.0),
            {}, NAME,
        )
    )
    assert "본사" in reply and "경기창고" in reply and "박네집" in reply
    assert "01077776666" not in reply and "010-7777-6666" not in reply  # 연락처는 목록에 넣지 않는다.
    assert _snapshot(isolated_runtime["db"]) == before


def _snapshot(db_path):
    with sqlite3.connect(db_path) as con:
        return {
            table: con.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            for table in ("saved_recipients", "kpost_pickup_requests", "users")
        }


def test_user_without_saved_addresses_gets_a_helpful_message(isolated_runtime, epost):
    _seed_users(isolated_runtime["db"])
    ensure_pickup_tables()
    reply = say("회수 신청할게\n저장주소: 본사", uid=WORKS_ID)
    assert "저장된 주소지가 없어요" in reply


# ─────────────────────────────────────
# NLU 계약
# ─────────────────────────────────────


def test_new_fields_belong_to_the_return_domain_only(isolated_runtime):
    fields, rejected = shipping_nlu.clean_fields(
        "return_pickup", {"box_size": "중형", "saved_label": "본사", "box_quantity": 2, "notes": "메모"}
    )
    assert fields == {"box_size": "MEDIUM", "saved_label": "본사", "box_quantity": 2, "notes": "메모"} and not rejected
    for domain in ("domestic", "overseas"):
        fields, _ = shipping_nlu.clean_fields(domain, {"box_size": "중형", "saved_label": "본사"})
        assert "box_size" not in fields and "saved_label" not in fields


def test_list_saved_is_a_valid_action_and_the_schema_allows_it(isolated_runtime):
    intent = shipping_nlu.parse_shipping_payload(
        {"domain": "return_pickup", "action": "list_saved", "fields": {}, "confidence": 0.9,
         "clarification": None, "help_topic": "none"}
    )
    assert intent.action == shipping_nlu.ACTION_LIST_SAVED
    assert "list_saved" in shipping_nlu.SHIPPING_JSON_SCHEMA["properties"]["action"]["enum"]
    props = shipping_nlu.SHIPPING_JSON_SCHEMA["properties"]["fields"]["properties"]
    assert "box_size" in props and "saved_label" in props


def test_gpt_payload_keeps_values_out_for_the_return_flow(isolated_runtime):
    payload = shipping_nlu.gpt_payload(
        shipping_nlu.collect_context(
            "본사로 회수", draft_domain="return_pickup",
            fields={"recipient_name": "비밀이름", "recipient_phone": "01012345678", "saved_label": "본사"},
        )
    )
    text = str(payload)
    assert "비밀이름" not in text and "01012345678" not in text
    assert "recipient_name" in payload["filled_fields"]


def test_return_help_mentions_every_control(isolated_runtime):
    help_text = shipping_bot.render_help("return_pickup")
    for word in ("박스규격", "박스", "품명", "회수일", "메모", "저장해 둔 주소지", "상세주소"):
        assert word in help_text


def test_gpt_flow_loads_a_saved_address_without_sending_values(isolated_runtime, linked, monkeypatch):
    """GPT가 별칭만 구조화해도 서버가 주소지를 채운다."""
    seen = {}

    async def fake_complete(messages):
        seen["payload"] = messages[-1]["content"]
        return (
            '{"schema_version":"1.0","domain":"return_pickup","action":"create","confidence":0.95,'
            '"clarification":null,"help_topic":"none","fields":{'
            + ",".join(f'"{key}":null' for key in shipping_nlu.FIELD_KEYS if key not in ("saved_label", "box_size", "box_quantity"))
            + ',"saved_label":"본사","box_size":"중형","box_quantity":2}}'
        )

    monkeypatch.delenv("BOT_NLU_DISABLE", raising=False)
    monkeypatch.setattr(shipping_nlu, "nlu_disabled", lambda: False)
    monkeypatch.setattr(shipping_nlu, "_complete_chat", fake_complete)
    reply = say("본사에서 중형 박스 두 개 회수해줘", uid=WORKS_ID)
    assert "저장고객" not in seen["payload"] and "세종대로" not in seen["payload"]
    assert "수거지 고객: 저장고객" in reply and "박스 규격: 중형" in reply and "박스 수: 2개" in reply


def _next_pickup_day():
    from backend.app.services.epost.fields import default_ret_visit_iso

    return default_ret_visit_iso()


# ─────────────────────────────────────
# 모드 시작·종료·확인·설명 (작업일지봇과 같은 명령 방식)
# ─────────────────────────────────────


def _mode(uid=UID, cid=CID):
    return shipping_bot.get_mode(uid, shipping_bot.scope_channel(uid, cid))


@pytest.mark.parametrize(
    "command, domain, label",
    [
        ("택배모드 시작", "domestic", "택배모드"),
        ("택배모드시작", "domestic", "택배모드"),
        ("국내출고모드 시작", "domestic", "택배모드"),
        ("회수모드 시작", "return_pickup", "회수모드"),
        ("회수 모드", "return_pickup", "회수모드"),
        ("회수신청모드 시작!", "return_pickup", "회수모드"),
    ],
)
def test_mode_start_commands(isolated_runtime, command, domain, label):
    reply = say(command)
    assert f"{label}를 시작했어요" in reply and "모드종료" in reply and "기능설명" in reply
    assert "받는분: " in reply or "국가: " in reply  # 바로 보낼 양식 예시
    assert _mode() == domain


def test_natural_sentences_do_not_start_a_mode(isolated_runtime, epost):
    for text in ("회수 신청할게", "택배 접수할게", "회수신청", "해외배송 접수할게"):
        say(text)
        assert _mode() == "none", text
        shipping_bot.clear_draft(UID, shipping_bot.scope_channel(UID, CID))


def test_in_return_mode_the_form_can_be_sent_without_naming_the_task(isolated_runtime, epost):
    say("회수모드 시작")
    reply = say(RET)
    assert _draft()["domain"] == "return_pickup"
    assert "수거지 고객: 홍길동" in reply and "접수할까요" in reply
    reply = say("네")
    assert len(epost) == 1 and "송장번호" in reply
    assert _mode() == "return_pickup"  # 접수가 끝나도 모드는 유지돼 연달아 접수할 수 있다.
    assert _draft() == {}


def test_in_domestic_mode_form_goes_to_the_domestic_flow(isolated_runtime, epost):
    say("택배모드 시작")
    say("받는분: 홍길동\n연락처: 010-1234-5678")
    assert _draft()["domain"] == "domestic"


def test_other_task_is_not_started_inside_a_mode(isolated_runtime, epost):
    say("택배모드 시작")
    reply = say("회수 신청할게")
    assert "지금은 택배모드예요" in reply and "회수모드 시작" in reply and "모드종료" in reply
    assert _draft() == {} and _mode() == "domestic"


def test_mode_switch_cancels_the_running_draft_and_says_so(isolated_runtime, epost):
    say("회수모드 시작")
    say(RET)
    assert _draft()["domain"] == "return_pickup"
    reply = say("택배모드 시작")
    assert "택배모드를 시작했어요" in reply and "회수신청 접수는 취소했어요" in reply
    assert _draft() == {} and _mode() == "domestic"


def test_mode_end_clears_mode_and_draft_and_repeating_is_harmless(isolated_runtime, epost):
    say("회수모드 시작")
    say(RET)
    reply = say("모드종료")
    assert "회수모드를 종료했어요" in reply and "접수는 취소했어요" in reply and "택배모드 시작" in reply
    assert _mode() == "none" and _draft() == {} and epost == []
    assert "이미 기본상태" in say("모드 종료")


@pytest.mark.parametrize("word", ["모드종료", "모드 종료", "종료", "끝"])
def test_mode_end_wordings(isolated_runtime, word):
    say("택배모드 시작")
    assert "종료했어요" in say(word) and _mode() == "none"


def test_current_mode_reports_mode_and_running_task(isolated_runtime, epost):
    assert "기본상태" in say("현재모드")
    say("회수모드 시작")
    assert "회수모드입니다" in say("현재모드") and "진행 중인 접수는 없어요" in say("현재 모드")
    say(RET)
    assert "진행 중인 접수: 회수신청" in say("현재모드")


def test_help_inside_and_outside_a_mode_lists_the_commands(isolated_runtime):
    outside = say("기능설명")
    assert "[모드]" in outside and "택배모드 시작" in outside and "모드종료" in outside and "현재모드" in outside
    say("회수모드 시작")
    inside = say("기능설명")
    assert "[회수모드]" in inside and "박스규격" in inside and "모드종료" in inside and "택배모드 시작" in inside
    assert "명령어" and "택배모드 시작" in say("명령어")


def test_unclear_text_in_a_mode_shows_the_form_instead_of_guessing(isolated_runtime):
    say("회수모드 시작")
    reply = say("ㅁㄴㅇㄹ")
    assert "회수모드예요" in reply and "받는분: 홍길동" in reply and "모드종료" in reply
    assert _draft() == {}


def test_greeting_and_idle_guide_name_the_mode_commands(isolated_runtime):
    reply = say("안녕하세요")
    assert "택배모드 시작" in reply and "회수모드 시작" in reply and "해외모드 시작" in reply and "모드종료" in reply


def test_modes_are_separate_per_user_and_room(isolated_runtime):
    say("택배모드 시작")
    assert _mode("other-user", CID) == "none" and _mode(UID, "room-2") == "none"
    say("회수모드 시작", uid="other-user")
    assert _mode() == "domestic" and _mode("other-user") == "return_pickup"

# ─────────────────────────────────────────────
# 중복 별칭 / '별칭(등록자)' 이름으로 말한 경우
# ─────────────────────────────────────────────


def test_identical_duplicates_from_several_people_collapse_into_one(isolated_runtime, linked):
    # 직원마다 같은 내용을 따로 저장해 두었어도 한 개로 보고, 되묻지 않는다.
    _save_address(isolated_runtime["db"], "park", "본사")
    listing = shipping_pickup.list_saved()
    assert listing.labels.count("본사") == 1 and "본사(김접수)" not in listing.labels
    reply = _start_with_alias("회수 신청할게\n저장주소: 본사")
    assert "저장된 주소지 '본사'" in reply and "불러왔어요" in reply
    assert "여러 개" not in reply and "수거지 고객: 저장고객" in reply


def test_label_with_owner_shown_in_the_list_can_be_said_back(isolated_runtime, linked):
    _save_address(isolated_runtime["db"], "park", "본사", name="박본사담당", addr1="서울특별시 송파구 올림픽로 2", zipcode="05501")
    for said, name in (("본사(김접수)", "저장고객"), ("본사(박다른)", "박본사담당")):
        shipping_bot.clear_draft(WORKS_ID, shipping_bot.scope_channel(WORKS_ID, CID))
        reply = _start_with_alias(f"회수 신청할게\n저장주소: {said}")
        assert f"수거지 고객: {name}" in reply and "여러 개" not in reply, said


@pytest.mark.parametrize("said, name", [("박네집", "박다른고객"), ("본사(김접수)", "저장고객")])
def test_alias_sent_as_the_customer_name_is_resolved_to_the_saved_address(isolated_runtime, linked, said, name):
    _save_address(isolated_runtime["db"], "park", "본사", name="박본사담당", addr1="서울특별시 송파구 올림픽로 2", zipcode="05501")
    reply = _start_with_alias(f"회수 신청할게\n받는분: {said}")
    assert f"수거지 고객: {name}" in reply and "접수할까요" in reply
    assert "아직 필요한 정보" not in reply


def test_alias_already_in_the_draft_as_name_is_resolved_on_the_next_message(isolated_runtime, linked):
    shipping_bot.save_draft(
        WORKS_ID,
        shipping_bot.scope_channel(WORKS_ID, CID),
        shipping_nlu.DOMAIN_RETURN,
        {"recipient_name": "박네집"},
        "",
    )
    reply = _start_with_alias("회수 신청할게")
    assert "수거지 고객: 박다른고객" in reply and "우편번호: 05500" in reply and "접수할까요" in reply


def test_a_real_customer_name_is_not_replaced_by_an_unrelated_saved_address(isolated_runtime, linked):
    reply = _start_with_alias("회수 신청할게\n받는분: 홍길동")
    assert "수거지 고객: 홍길동" in reply and "아직 필요한 정보" in reply
    # 연락처·주소가 이미 있으면 별칭과 이름이 같아도 사용자가 말한 값을 그대로 쓴다.
    shipping_bot.clear_draft(WORKS_ID, shipping_bot.scope_channel(WORKS_ID, CID))
    reply = _start_with_alias("회수 신청할게\n받는분: 박네집\n연락처: 010-1234-5678")
    assert "수거지 고객: 박네집" in reply and "01012345678" in reply

# ─────────────────────────────────────────────
# 해외배송은 준비중
# ─────────────────────────────────────────────


@pytest.mark.parametrize("command", ["해외모드 시작", "해외배송모드 시작", "해외모드시작", "해외시작"])
def test_overseas_mode_says_it_is_not_ready_and_changes_nothing(isolated_runtime, epost, command):
    say("회수 신청할게\n받는분: 홍길동")
    reply = say(command)
    assert "해외배송 모드는 현재 준비중입니다" in reply and "/overseas-shipping" in reply
    assert _mode() == "none"
    assert _draft()["domain"] == "return_pickup" and _draft()["fields"]["recipient_name"] == "홍길동"  # 진행 중인 접수는 그대로


def test_overseas_requests_are_not_drafted_while_it_is_not_ready(isolated_runtime, epost):
    reply = say("해외배송 접수할게")
    assert "해외배송 모드는 현재 준비중입니다" in reply
    assert _draft() == {}
    say("국가: 미국\n받는분: John Smith\n주소: 123 Main St\n품명: T-shirt\n무게: 1.5kg")
    assert _draft() == {}


def test_guides_mark_overseas_as_coming_soon_and_other_modes_are_unaffected(isolated_runtime, epost):
    assert "해외모드 시작 (준비중)" in say("명령어") or "해외모드 시작 (준비중)" in shipping_bot.mode_guide()
    assert "택배모드 시작 (국내출고·택배접수)" in shipping_bot.mode_guide()
    assert "준비중" in shipping_bot.render_help("overseas")
    say("회수모드 시작")
    assert _mode() == "return_pickup"


def test_overseas_can_be_opened_with_the_switch(isolated_runtime, epost, monkeypatch):
    monkeypatch.setattr(shipping_bot, "OVERSEAS_READY", True)
    reply = say("해외모드 시작")
    assert "해외모드를 시작했어요" in reply and _mode() == "overseas"
    assert "준비중" not in shipping_bot.mode_guide()