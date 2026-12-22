"""배송봇 회수신청 날짜: 휴무일 안내(이유·가까운 수거 가능일)와 기간 접수(하루 1건씩), 2027년 공휴일."""
from __future__ import annotations

import asyncio
import sqlite3
import sys
from datetime import date

import pytest

from backend.app.api.kpost_pickup import pickup as pickup_api
from backend.app.api.kpost_pickup import tracking as pickup_tracking
from backend.app.config import settings
from backend.app.services import holidays, shipping_bot, shipping_nlu, shipping_pickup
from backend.app.services.epost import fields as epost_fields
from backend.app.services.epost.client import EpostError

UID = "works-user-1"
CID = "room-1"
NAME = "김접수"
TODAY = date(2026, 12, 22)  # 화요일. 수거 신청 가능 범위: 12/23(수) ~ 2027-01-12(화)

BASE = "받는분: 박수거\n연락처: 010-1234-5678\n우편번호: 06236\n주소: 서울특별시 강남구 테헤란로 123\n상세주소: 201호"


def run(coro):
    return asyncio.run(coro)


def say(text, *, uid=UID, cid=CID):
    return run(shipping_bot.handle_text(uid, cid, text, NAME, None))


def _draft():
    return shipping_bot.load_draft(UID, shipping_bot.scope_channel(UID, CID))


def _statuses(db_path):
    with sqlite3.connect(db_path) as con:
        return [row[0] for row in con.execute("SELECT status FROM kpost_pickup_requests ORDER BY id")]


@pytest.fixture
def env(monkeypatch):
    """오늘을 2026-12-22로 고정하고, 우체국 접수·취소를 가짜로 바꾼다."""
    for name, module in list(sys.modules.items()):
        if name.startswith("backend.app") and module is not None and hasattr(module, "today_kst"):
            monkeypatch.setattr(module, "today_kst", lambda: TODAY)
    state = {"inserts": [], "cancels": [], "fail_at": None}

    def fake_insert(params):
        state["inserts"].append(dict(params))
        n = len(state["inserts"])
        if state["fail_at"] == n:
            raise EpostError(state.get("fail_msg") or "우체국 접수 오류")
        return {
            "reqNo": f"PREQ{n}", "resNo": f"PRES{n}", "regiNo": f"70000000{n:04d}",
            "regiPoNm": "동대구", "resDate": "20261222", "price": "0",
        }

    def fake_cancel(**kwargs):
        state["cancels"].append(kwargs.get("regi_no"))
        return {"canceledYn": "Y"}

    monkeypatch.setattr(pickup_api, "has_epost_credentials", lambda: True)
    monkeypatch.setattr(shipping_pickup, "has_epost_credentials", lambda: True)
    monkeypatch.setattr(pickup_api, "insert_order", fake_insert)
    monkeypatch.setattr(pickup_tracking, "cancel_order", fake_cancel)
    monkeypatch.setenv("INFRONT_CENTER_PHONE", "0539999999")
    monkeypatch.setenv("KAKAO_REST_API_KEY", "")
    monkeypatch.setattr(settings, "FRONTEND_URL", "https://app.example")
    return state


def _start(extra=""):
    say("회수 신청할게")
    return say(BASE + (("\n" + extra) if extra else ""))


# ─────────────────────────────────────
# 공휴일 목록(2027년까지)
# ─────────────────────────────────────


def test_pickup_rules_use_the_company_holiday_calendar_including_2027(isolated_runtime):
    assert epost_fields.EPOST_PICKUP_KR_HOLIDAYS == {day for day, _ in holidays.PUBLIC_HOLIDAYS}
    for day in ("2027-01-01", "2027-02-09", "2027-05-03", "2027-09-15", "2027-10-04", "2027-12-27"):
        assert epost_fields.is_pickup_date_unavailable(day), day
    assert epost_fields.pickup_block_reason("2027-01-01") == "공휴일(신정)"
    assert epost_fields.pickup_block_reason("2026-12-26") == "토요일"
    assert epost_fields.pickup_block_reason("2026-12-27") == "일요일"
    assert epost_fields.pickup_block_reason("2026-12-28") is None
    # 예전 목록에 없던 2026년 대체공휴일도 이제 막힌다.
    assert epost_fields.is_pickup_date_unavailable("2026-10-05")


def test_web_rule_also_refuses_new_year_2027(isolated_runtime, env):
    with pytest.raises(ValueError, match="토·일·공휴일"):
        epost_fields.normalize_ret_visit_ymd("2027-01-01")
    assert epost_fields.normalize_ret_visit_ymd("2027-01-04") == "20270104"


# ─────────────────────────────────────────────
# 휴무일을 고르면 이유와 가까운 날짜를 알려 준다
# ─────────────────────────────────────


def test_holiday_is_named_and_neighbouring_days_are_offered(isolated_runtime, env):
    reply = _start("회수일: 2026-12-25")
    assert "12/25(금)은 공휴일(크리스마스)이에요" in reply
    assert "토·일·공휴일에는 수거할 수 없어요" in reply
    assert "가까운 수거 가능일은 12/24(목) 또는 12/28(월)이에요" in reply
    assert "수거일을 다시 알려 주세요" in reply and "접수할까요" not in reply
    assert _draft()["confirm"] is False and "pickup_date" not in _draft()["fields"]
    say("네")
    assert env["inserts"] == []
    # 안내받은 날짜로 바로 고치면 접수 단계로 간다.
    reply = say("회수일: 2026-12-28")
    assert "수거일: 2026-12-28" in reply and "접수할까요" in reply


def test_weekend_and_new_year_2027_are_explained(isolated_runtime, env):
    reply = _start("회수일: 2026-12-26")
    assert "12/26(토)은 토요일이에요" in reply and "12/24(목) 또는 12/28(월)" in reply
    reply = say("회수일: 2027-01-01")
    assert "1/1(금)은 공휴일(신정)이에요" in reply and "12/31(목) 또는 1/4(월)" in reply


def test_a_holiday_at_the_edge_of_the_window_offers_only_one_side(isolated_runtime, env):
    assert epost_fields.nearest_pickup_days("2026-12-23") == (None, "2026-12-24")  # 오늘 이전은 제안하지 않는다.
    first, last = epost_fields.pickup_window()
    assert (first, last) == ("2026-12-23", "2027-01-05")  # 기본 14일: 12/22 + 14일 = 1/5(화)


# ─────────────────────────────────────────────
# 기간 접수(하루 1건씩)
# ─────────────────────────────────────────────

RANGE_DAYS = ["2026-12-28", "2026-12-29", "2026-12-30", "2026-12-31", "2027-01-04", "2027-01-05"]


def test_range_expands_to_business_days_and_skips_holidays(isolated_runtime, env):
    reply = _start("회수일: 12/28~1/5")
    assert "수거일: 12/28(월) ~ 1/5(화) 중 6일" in reply
    assert "12/28(월), 12/29(화), 12/30(수), 12/31(목), 1/4(월), 1/5(화)" in reply
    assert "건너뛴 날: 1/1(금) 공휴일(신정), 1/2(토) 토요일, 1/3(일) 일요일" in reply
    assert "하루 1개 × 6일 → 수거 송장 6장" in reply and "접수할까요" in reply
    assert _draft()["confirm"] is True
    assert env["inserts"] == []  # 확인 전에는 접수하지 않는다.


def test_range_places_one_pickup_per_day_and_reports_each_tracking_number(isolated_runtime, env):
    _start("회수일: 12/28부터 1/5까지")
    reply = say("네")
    assert [call["retVisitYmd"] for call in env["inserts"]] == [day.replace("-", "") for day in RANGE_DAYS]
    assert "회수신청 접수를 마쳤어요. (6일, 송장 6장)" in reply
    assert "12/28(월): 700000000001" in reply and "1/5(화): 700000000006" in reply
    assert "건너뛴 날: 1/1(금) 공휴일(신정)" in reply
    assert _draft() == {}
    with sqlite3.connect(isolated_runtime["db"]) as con:
        rows = con.execute("SELECT pickup_date, source, created_by FROM kpost_pickup_requests ORDER BY id").fetchall()
    assert [r[0] for r in rows] == RANGE_DAYS and {r[1] for r in rows} == {"bot"} and {r[2] for r in rows} == {NAME}


def test_range_with_boxes_per_day(isolated_runtime, env):
    reply = _start("회수일: 12/28\n회수종료일: 12/30\n박스: 2")
    assert "하루 2개 × 3일 → 수거 송장 6장" in reply
    say("네")
    assert len(env["inserts"]) == 6
    assert sorted({call["retVisitYmd"] for call in env["inserts"]}) == ["20261228", "20261229", "20261230"]


def test_range_without_a_start_begins_at_the_first_available_day(isolated_runtime, env):
    reply = _start("회수종료일: 12/30")
    assert "12/23(수), 12/24(목), 12/28(월), 12/29(화), 12/30(수)" in reply
    assert "건너뛴 날: 12/25(금) 공휴일(크리스마스), 12/26(토) 토요일, 12/27(일) 일요일" in reply


def test_range_that_collapses_to_one_day_is_a_normal_single_order(isolated_runtime, env):
    reply = _start("회수일: 12/26~12/28")
    assert "수거일: 2026-12-28" in reply and "건너뛴 날: 12/26(토) 토요일, 12/27(일) 일요일" in reply
    reply = say("네")
    assert len(env["inserts"]) == 1 and "건너뛴 날" in reply


@pytest.mark.parametrize(
    "extra, expected",
    [
        ("회수일: 12/30\n회수종료일: 12/28", "종료일(12/28(월))이 시작일(12/30(수))보다 빨라요"),
        ("회수일: 12/26\n회수종료일: 12/27", "수거할 수 있는 평일이 없어요"),
        ("회수일: 12/23\n회수종료일: 1/12", "1/5(화)까지만 신청할 수 있어요"),
        ("회수일: 12/28\n회수종료일: 1/5\n박스: 6", "송장 36장"),
    ],
)
def test_bad_ranges_are_explained_and_nothing_is_placed(isolated_runtime, env, extra, expected):
    reply = _start(extra)
    assert expected in reply and "접수할까요" not in reply
    assert _draft()["confirm"] is False
    say("네")
    assert env["inserts"] == []


def test_range_can_be_fixed_by_resending_only_the_end_or_cleared_with_one_day_only(isolated_runtime, env):
    _start("회수일: 12/23\n회수종료일: 1/12")
    reply = say("회수종료일: 12/30")
    assert "접수할까요" in reply and "5일" in reply
    reply = say("하루만")
    assert "회수종료일" not in str(_draft()["fields"]) and "수거일: 2026-12-23" in reply


def test_a_failure_midway_keeps_the_rest_for_a_safe_retry(isolated_runtime, env):
    _start("회수일: 12/28~1/5")
    env["fail_at"] = 3
    reply = say("네")
    assert "6일 중 2일만 접수됐어요" in reply and "12/30(수)부터는 접수되지 않았어요" in reply
    assert "12/28(월): 700000000001" in reply and "12/29(화): 700000000002" in reply
    assert "남은 날짜만 접수" in reply
    assert _draft()["confirm"] is True  # 초안은 남아 있다.

    env["fail_at"] = None
    reply = say("네")
    # 이미 접수된 두 날은 새로 접수하지 않고, 남은 네 날만 접수한다.
    new_days = [call["retVisitYmd"] for call in env["inserts"][3:]]
    assert new_days == ["20261230", "20261231", "20270104", "20270105"]
    assert "회수신청 접수를 마쳤어요. (6일, 송장 6장)" in reply and "이미 접수돼 있던 날" in reply
    assert _draft() == {}
    assert len(_statuses(isolated_runtime["db"])) == 6


def test_the_whole_range_can_be_cancelled_as_the_last_order(isolated_runtime, env):
    _start("회수일: 12/28~12/30")
    say("네")
    reply = say("직전 접수 취소")
    assert "송장 3장" in reply
    reply = say("네")
    assert len(env["cancels"]) == 3 and "취소했어요" in reply
    assert _statuses(isolated_runtime["db"]) == ["canceled"] * 3


# ─────────────────────────────────────────────
# GPT 없이도 읽는 양식과 GPT 계약
# ─────────────────────────────────────────────


def test_date_range_text_is_parsed_without_gpt(isolated_runtime, env):
    assert shipping_nlu.split_date_range("12/28~1/5") == ("2026-12-28", "2027-01-05")
    assert shipping_nlu.split_date_range("12/28 부터 1/5 까지") == ("2026-12-28", "2027-01-05")
    assert shipping_nlu.split_date_range("내일") is None
    assert shipping_nlu.split_date_range("12/28~아무때나") is None
    raw = shipping_nlu.parse_labeled_fields("회수일: 12/28~1/5", shipping_nlu.DOMAIN_RETURN)
    assert raw["pickup_date"] == "2026-12-28" and raw["pickup_date_end"] == "2027-01-05"


def test_end_date_belongs_to_the_return_domain_only(isolated_runtime):
    assert "pickup_date_end" in shipping_nlu.DOMAIN_FIELDS[shipping_nlu.DOMAIN_RETURN]
    assert "pickup_date_end" not in shipping_nlu.DOMAIN_FIELDS[shipping_nlu.DOMAIN_DOMESTIC]
    fields, rejected = shipping_nlu.clean_fields(
        shipping_nlu.DOMAIN_RETURN, {"pickup_date": "2026-12-28", "pickup_date_end": "2027-01-05"}
    )
    assert fields == {"pickup_date": "2026-12-28", "pickup_date_end": "2027-01-05"} and rejected == []
    fields, rejected = shipping_nlu.clean_fields(shipping_nlu.DOMAIN_RETURN, {"pickup_date_end": "2027-03-01"})
    # 범위 판단은 접수 단계에서 이유와 함께 한다(조용히 버리면 다른 날짜로 접수될 수 있다).
    assert fields == {"pickup_date_end": "2027-03-01"} and rejected == []
    fields, rejected = shipping_nlu.clean_fields(shipping_nlu.DOMAIN_RETURN, {"pickup_date_end": "내일모레"})
    assert fields == {} and rejected == ["pickup_date_end"]


def test_gpt_flow_builds_a_range_from_structured_dates(isolated_runtime, env, monkeypatch):
    async def fake_complete(messages):
        payload = messages[-1]["content"]
        assert "2026-12-28" not in payload  # 값은 GPT에 보내지 않는다(오늘 날짜만).
        keys = [k for k in shipping_nlu.FIELD_KEYS if k not in ("pickup_date", "pickup_date_end", "box_quantity")]
        return (
            '{"schema_version":"1.0","domain":"return_pickup","action":"provide_field","confidence":0.95,'
            '"clarification":null,"help_topic":"none","fields":{'
            + ",".join(f'"{key}":null' for key in keys)
            + ',"pickup_date":"2026-12-28","pickup_date_end":"2026-12-30","box_quantity":1}}'
        )

    say("회수 신청할게")
    say(BASE)
    monkeypatch.delenv("BOT_NLU_DISABLE", raising=False)
    monkeypatch.setattr(shipping_nlu, "nlu_disabled", lambda: False)
    monkeypatch.setattr(shipping_nlu, "_complete_chat", fake_complete)
    reply = say("다음 주 월요일부터 수요일까지 하루에 하나씩 수거해 주세요")
    assert "수거일: 12/28(월) ~ 12/30(수) 중 3일" in reply and "수거 송장 3장" in reply


def test_help_mentions_range_and_holiday_behaviour(isolated_runtime):
    text = shipping_bot.render_help("return_pickup")
    assert "회수종료일" in text and "건너뛰어요" in text and "가까운 수거 가능일" in text

# ─────────────────────────────────────────────
# 당일·과거 날짜는 막는다
# ─────────────────────────────────────────────


@pytest.mark.parametrize("day", ["2026-12-22", "2026-12-21", "2026-12-01", "2025-12-23"])
def test_same_day_and_past_dates_are_refused_everywhere(isolated_runtime, env, day):
    with pytest.raises(ValueError, match="오늘 이후"):
        epost_fields.normalize_ret_visit_ymd(day)
    reply = _start(f"회수일: {day}")
    assert "접수할까요" not in reply and "수거일을 다시 알려 주세요" in reply
    assert "pickup_date" not in _draft()["fields"]
    say("네")
    assert env["inserts"] == []


def test_range_starting_today_or_in_the_past_is_refused(isolated_runtime, env):
    for start in ("2026-12-22", "2026-12-15"):
        reply = _start(f"회수일: {start}\n회수종료일: 2026-12-30")
        assert "접수할까요" not in reply and "오늘 이후" in reply
        say("취소")
    assert env["inserts"] == []


# ─────────────────────────────────────────────
# 접수 가능 기간은 한 값(EPOST_PICKUP_MAX_DAYS)으로 웹·봇이 함께 따른다
# ─────────────────────────────────────────────


def test_pickup_window_follows_a_single_configurable_limit(isolated_runtime, env, monkeypatch):
    assert epost_fields.pickup_max_days() == 14  # 우체국 허용 기간이 확인될 때까지 안전하게 2주
    monkeypatch.setenv("EPOST_PICKUP_MAX_DAYS", "14")
    assert epost_fields.pickup_window() == ("2026-12-23", "2027-01-05")  # 12/22 + 14일 = 1/5(화)
    with pytest.raises(ValueError, match="14일 이내"):
        epost_fields.normalize_ret_visit_ymd("2027-01-06")
    assert epost_fields.normalize_ret_visit_ymd("2027-01-05") == "20270105"
    reply = _start("회수일: 2027-01-06")
    assert "접수할까요" not in reply and "12/23(수)부터 1/5(화)까지 신청할 수 있어요" in reply
    # 기간 접수도 같은 한도를 따른다.
    reply = say("회수종료일: 2027-01-12")
    assert "접수할까요" not in reply and "1/5(화)까지만 신청할 수 있어요" in reply
    monkeypatch.setenv("EPOST_PICKUP_MAX_DAYS", "abc")
    assert epost_fields.pickup_max_days() == 14
    # 환경변수로 늘리면 웹·봇이 함께 따라간다.
    monkeypatch.setenv("EPOST_PICKUP_MAX_DAYS", "21")
    assert epost_fields.pickup_window() == ("2026-12-23", "2027-01-12")
    assert epost_fields.normalize_ret_visit_ymd("2027-01-12") == "20270112"


def test_range_limits_on_days_and_invoices_when_the_window_is_wider(isolated_runtime, env, monkeypatch):
    monkeypatch.setenv("EPOST_PICKUP_MAX_DAYS", "30")
    reply = _start("회수일: 12/23\n회수종료일: 1/20")
    assert "한 번에 최대 10일" in reply and "접수할까요" not in reply


def test_far_weekend_date_gets_the_window_message_not_a_weekend_one(isolated_runtime, env):
    reply = _start("회수일: 2027-03-06")  # 토요일이지만 기간 밖
    assert "수거 희망일은 오늘부터 14일 이내" in reply and "12/23(수)부터 1/5(화)까지 신청할 수 있어요" in reply
    assert "토요일이에요" not in reply


def test_epost_rejection_is_reported_as_not_booked_with_the_possible_dates(isolated_runtime, env):
    _start("회수일: 2026-12-28")
    env["fail_at"] = 1
    env["fail_msg"] = "EPost Error ERR-300: 수거희망일이 허용 범위를 벗어났습니다."
    reply = say("네")
    assert "우체국이 접수를 받지 않았어요" in reply and "12/23(수)~1/5(화)" in reply
    assert "확인되지 않았어요" not in reply  # '접수됐는지 모름'으로 안내하지 않는다.
    assert _draft()["fields"]["pickup_date"] == "2026-12-28"  # 초안은 남아 다시 고칠 수 있다.
