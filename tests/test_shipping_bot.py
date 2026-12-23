"""배송봇: 웹훅 분기, 상태 격리, GPT 경계, 쓰기 금지 불변조건."""
from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
import sqlite3
from datetime import timedelta
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.app.api import naver_works_webhook as webhook
from backend.app.services import shipping_bot, shipping_nlu
from backend.app.services.bot_mode import MODE_IDLE, get_mode
from backend.app.services.conversation_state import get_conversation_manager
from backend.app.services.naver_works import (
    DEFAULT_SHIPPING_BOT_ID,
    NaverWorksClient,
    is_shipping_bot_id,
)

UID = "user-1"
CID = "room-1"
PHONE = "010-1234-5678"
SHIPPING_HEADERS = {"X-WORKS-BotId": DEFAULT_SHIPPING_BOT_ID}
WRITE_TABLES = ("domestic_shipments", "kpost_pickup_requests", "overseas_shipments")


def run(coro):
    return asyncio.run(coro)


def say(text, *, uid=UID, cid=CID, event_id=None):
    return run(shipping_bot.handle_text(uid, cid, text, None, event_id))


def _draft(uid=UID, cid=CID):
    return shipping_bot.load_draft(uid, shipping_bot.scope_channel(uid, cid))


def _row_counts(db_path):
    counts = {}
    with sqlite3.connect(db_path) as con:
        existing = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        for name in WRITE_TABLES:
            if name in existing:
                counts[name] = con.execute(f"SELECT COUNT(*) FROM {name}").fetchone()[0]
    return counts


@pytest.fixture(autouse=True)
def overseas_open(monkeypatch):
    """이 파일의 해외배송 초안 흐름 테스트는 해외 기능을 연 상태에서 확인한다. (닫힌 상태는 test_shipping_pickup_bot에서 확인)"""
    monkeypatch.setattr(shipping_bot, "OVERSEAS_READY", True)


@pytest.fixture
def nw(monkeypatch):
    client = MagicMock()
    client.bot_secret = None
    client.send_text_message = AsyncMock()
    monkeypatch.setattr(shipping_bot, "get_shipping_works_client", lambda: client)
    return client


@pytest.fixture
def app_client():
    app = FastAPI()
    app.include_router(webhook.router)
    return TestClient(app)


def _message(text, *, user=UID, channel=CID, event_id=None):
    payload = {
        "type": "message",
        "source": {"userId": user, "domainId": 1},
        "content": {"type": "text", "text": text},
    }
    if channel:
        payload["source"]["channelId"] = channel
    if event_id:
        payload["eventId"] = event_id
    return payload


# ─────────────────────────────────────
# Bot ID 분기
# ─────────────────────────────────────


def test_shipping_bot_id_defaults_and_env_override(monkeypatch):
    assert is_shipping_bot_id(DEFAULT_SHIPPING_BOT_ID)
    assert not is_shipping_bot_id("11582726")
    assert not is_shipping_bot_id("")
    assert not is_shipping_bot_id(None)
    monkeypatch.setenv("NAVER_WORKS_SHIPPING_BOT_ID", "999")
    assert is_shipping_bot_id("999")
    assert not is_shipping_bot_id(DEFAULT_SHIPPING_BOT_ID)


def test_shipping_header_never_reaches_work_log_bot(app_client, nw):
    with patch.object(webhook, "process_message", new=AsyncMock()) as work_log:
        res = app_client.post("/naver-works/webhook", json=_message("시작하기"), headers=SHIPPING_HEADERS)
    assert res.status_code == 200
    work_log.assert_not_awaited()
    sent = nw.send_text_message.await_args_list
    assert len(sent) == 1
    assert "배송봇" in sent[0].args[1]
    assert sent[0].args[0] == CID
    assert sent[0].args[2] == "group"


def test_other_bot_and_missing_header_keep_work_log_flow(app_client, nw):
    for headers in ({}, {"X-WORKS-BotId": "11582726"}):
        with patch.object(webhook, "process_message", new=AsyncMock()) as work_log:
            res = app_client.post("/naver-works/webhook", json=_message("일지모드 시작"), headers=headers)
        assert res.status_code == 200
        work_log.assert_awaited_once()
    nw.send_text_message.assert_not_awaited()


def test_shipping_one_to_one_room_replies_to_user(app_client, nw):
    res = app_client.post(
        "/naver-works/webhook", json=_message("시작하기", channel=None), headers=SHIPPING_HEADERS
    )
    assert res.status_code == 200
    args = nw.send_text_message.await_args_list[0].args
    assert args[0] == UID
    assert args[2] == "user"


def test_shipping_images_are_answered_but_never_downloaded(app_client, nw):
    payload = {
        "type": "message",
        "source": {"userId": UID, "channelId": CID},
        "content": {"type": "image", "resourceUrl": "https://example.invalid/x.jpg", "fileId": "f1"},
    }
    nw.download_attachment = AsyncMock()
    nw.download_url = AsyncMock()
    with patch.object(webhook, "process_image_upload", new=AsyncMock()) as repair_photo:
        res = app_client.post("/naver-works/webhook", json=payload, headers=SHIPPING_HEADERS)
    assert res.status_code == 200
    repair_photo.assert_not_awaited()
    nw.download_attachment.assert_not_awaited()
    nw.download_url.assert_not_awaited()
    assert "받을 수 없어요" in nw.send_text_message.await_args_list[0].args[1]


def test_shipping_welcome_on_join_and_begin(app_client, nw):
    for event in ("join", "begin"):
        nw.send_text_message.reset_mock()
        res = app_client.post(
            "/naver-works/webhook",
            json={"type": event, "source": {"userId": UID, "channelId": CID}},
            headers=SHIPPING_HEADERS,
        )
        assert res.status_code == 200
        assert "배송봇" in nw.send_text_message.await_args_list[0].args[1]


def test_shipping_body_is_not_exposed_in_public_debug_logs(app_client, nw):
    webhook._debug_logs.clear()
    app_client.post(
        "/naver-works/webhook",
        json=_message(f"택배 접수 연락처: {PHONE}"),
        headers=SHIPPING_HEADERS,
    )
    dump = json.dumps(webhook._debug_logs, ensure_ascii=False)
    assert PHONE not in dump
    assert "01012345678" not in dump


# ─────────────────────────────────────
# 서명 검증
# ─────────────────────────────────────


def _signed_client(secret):
    client = NaverWorksClient(bot_id=DEFAULT_SHIPPING_BOT_ID, bot_secret=secret)
    client.send_text_message = AsyncMock()
    return client


def _signature(secret, body: bytes):
    return base64.b64encode(hmac.new(secret.encode(), body, hashlib.sha256).digest()).decode()


def test_signature_required_when_secret_is_configured(app_client, monkeypatch):
    client = _signed_client("test-secret")
    monkeypatch.setattr(shipping_bot, "get_shipping_works_client", lambda: client)
    body = json.dumps(_message("시작하기")).encode()
    headers = {**SHIPPING_HEADERS, "Content-Type": "application/json"}

    assert app_client.post("/naver-works/webhook", content=body, headers=headers).status_code == 401
    bad = {**headers, "X-WORKS-Signature": _signature("other-secret", body)}
    assert app_client.post("/naver-works/webhook", content=body, headers=bad).status_code == 401
    client.send_text_message.assert_not_awaited()

    good = {**headers, "X-WORKS-Signature": _signature("test-secret", body)}
    assert app_client.post("/naver-works/webhook", content=body, headers=good).status_code == 200
    client.send_text_message.assert_awaited_once()


def test_client_without_secret_never_passes_signature():
    client = NaverWorksClient(bot_id="1", bot_secret=None)
    client.bot_secret = None
    assert client.verify_signature(b"{}", "anything") is False


# ─────────────────────────────────────
# 대화 흐름과 상태 격리
# ─────────────────────────────────────


def test_start_and_help_gates_do_not_create_drafts():
    assert "배송봇" in say("시작하기")
    assert "택배접수" in say("기능설명")
    assert _draft() == {}


def test_domestic_flow_collects_fields_and_waits_for_the_zip(isolated_runtime):
    from backend.app.api.domestic_shipping import ensure_domestic_tables

    ensure_domestic_tables()  # 기존 API가 하는 테이블 준비. 접수 행 수만 비교한다.
    before = _row_counts(isolated_runtime["db"])
    first = say("택배 접수할게")
    assert "택배접수" in first
    assert "받는 분" in first and "연락처" in first
    assert _draft()["domain"] == shipping_nlu.DOMAIN_DOMESTIC

    second = say(f"받는분: 홍길동\n연락처: {PHONE}\n주소: 서울시 강남구 테헤란로 1\n품명: 티셔츠\n수량: 2")
    assert "우편번호를 주소에서 찾지 못했어요" in second
    fields = _draft()["fields"]
    assert fields["recipient_phone"] == "01012345678"
    assert fields["goods_qty"] == 2
    assert _draft()["confirm"] is False

    # 모자란 상태에서 '네'는 접수가 아니라 다시 묻기다.
    third = say("네")
    assert "우편번호를 주소에서 찾지 못했어요" in third
    assert _draft()["domain"] == shipping_nlu.DOMAIN_DOMESTIC
    assert _row_counts(isolated_runtime["db"]) == before


def test_return_pickup_validates_date_window():
    say("회수 신청할게")
    past = (shipping_nlu.today_kst() - timedelta(days=1)).isoformat()
    far = (shipping_nlu.today_kst() + timedelta(days=shipping_nlu.PICKUP_MAX_DAYS + 1)).isoformat()
    for bad in (past, far):
        reply = say(f"회수일: {bad}")
        # 오늘 이전·기간 밖 날짜는 '내일'로 바꿔 접수하지 않고, 이유와 가능한 기간을 알려 준 뒤 다시 묻는다.
        assert "수거 희망일은" in reply and "신청할 수 있어요" in reply and "접수할까요" not in reply
        assert "pickup_date" not in _draft()["fields"]
    reply = say("회수일: 내일")
    assert "pickup_date" in _draft()["fields"]
    assert _draft()["fields"]["pickup_date"] == (shipping_nlu.today_kst() + timedelta(days=1)).isoformat()
    assert "확인이 필요해요" not in reply


def test_invalid_values_are_rejected_not_stored():
    say("택배 접수할게")
    reply = say("연락처: 123\n우편번호: 12")
    fields = _draft()["fields"]
    assert "recipient_phone" not in fields
    assert "zipcode" not in fields
    assert "숫자 9~11자리" in reply
    assert "숫자 5자리" in reply


def test_switching_domain_starts_a_fresh_draft():
    say("택배 접수할게")
    say("받는분: 홍길동")
    assert _draft()["fields"]["recipient_name"] == "홍길동"
    reply = say("해외배송 접수할게")
    assert "새로 시작할게요" in reply
    assert "홍길동" not in reply
    draft = _draft()
    assert draft["domain"] == shipping_nlu.DOMAIN_OVERSEAS
    assert draft["fields"] == {}


def test_cancel_clears_only_the_draft():
    say("회수 신청할게")
    assert _draft()
    assert "취소했어요" in say("취소")
    assert _draft() == {}
    assert "취소할 접수가 없어요" in say("취소")


def test_state_is_isolated_from_work_log_bot_in_the_same_room():
    mgr = get_conversation_manager()
    mgr.set_state(UID, CID, {"entry_type": "journal", "step": "awaiting_fields"}, ["qty"], "수량?")
    mgr.add_message(UID, CID, "user", "작업일지 내용")

    say("택배 접수할게")

    work_state = mgr.get_state(UID, CID)
    assert work_state["pending_data"]["entry_type"] == "journal"
    assert [m["content"] for m in mgr.get_history(UID, channel_id=CID)] == ["작업일지 내용"]
    assert get_mode(UID, CID) == MODE_IDLE
    ship_state = mgr.get_state(UID, f"ship:{CID}")
    assert ship_state["pending_data"]["entry_type"] == "shipping"

    # 배송봇 취소가 작업일지 초안을 지우지 않는다.
    say("취소")
    assert mgr.get_state(UID, CID)["pending_data"]["entry_type"] == "journal"


def test_one_to_one_room_state_does_not_collide_with_work_log_bot():
    mgr = get_conversation_manager()
    mgr.set_state(UID, UID, {"entry_type": "journal"}, [], "")
    run(shipping_bot.handle_text(UID, None, "회수 신청할게"))
    assert mgr.get_state(UID, UID)["pending_data"]["entry_type"] == "journal"
    assert shipping_bot.load_draft(UID, shipping_bot.scope_channel(UID, None))["domain"] == shipping_nlu.DOMAIN_RETURN


def test_same_user_in_two_rooms_keeps_separate_drafts():
    say("택배 접수할게", cid="room-a")
    say("회수 신청할게", cid="room-b")
    assert _draft(cid="room-a")["domain"] == shipping_nlu.DOMAIN_DOMESTIC
    assert _draft(cid="room-b")["domain"] == shipping_nlu.DOMAIN_RETURN


def test_duplicate_webhook_event_is_applied_once(monkeypatch):
    calls = _gpt(monkeypatch, _payload(domain="domestic", fields={"recipient_name": "홍길동"}))
    first = say("택배 접수할게 받는분 홍길동", event_id="evt-1")
    assert len(calls) == 1
    say("취소")
    again = say("택배 접수할게 받는분 홍길동", event_id="evt-1")
    assert again == first
    assert len(calls) == 1
    assert _draft() == {}


def test_shipping_bot_stores_no_conversation_history():
    say("택배 접수할게")
    say(f"받는분: 홍길동\n연락처: {PHONE}\n주소: 서울시 강남구 테헤란로 1")
    mgr = get_conversation_manager()
    assert mgr.get_history(UID, channel_id=f"ship:{CID}") == []
    assert mgr.get_history(UID, channel_id=CID) == []


def test_event_id_does_not_collide_with_work_log_bot_events():
    mgr = get_conversation_manager()
    mgr.remember_webhook_event("evt-9", UID, CID, "작업일지 응답")
    reply = say("시작하기", event_id="evt-9")
    assert "배송봇" in reply


def test_unrelated_text_is_clarified_without_a_draft():
    reply = say("오늘 점심 뭐 먹지")
    assert "택배접수" in reply and "회수신청" in reply and "해외배송" in reply
    assert _draft() == {}


# ─────────────────────────────────────
# GPT 경계
# ─────────────────────────────────────


def _gpt(monkeypatch, body):
    monkeypatch.delenv("BOT_NLU_DISABLE", raising=False)
    calls = []

    async def fake(messages):
        calls.append(messages)
        if isinstance(body, Exception):
            raise body
        return body if isinstance(body, str) else json.dumps(body, ensure_ascii=False)

    monkeypatch.setattr(shipping_nlu, "_complete_chat", fake)
    return calls


def _payload(**overrides):
    fields = {key: None for key in shipping_nlu.FIELD_KEYS}
    fields.update(overrides.pop("fields", {}))
    base = {
        "schema_version": "1.0",
        "domain": "overseas",
        "action": "create",
        "fields": fields,
        "confidence": 0.95,
        "clarification": None,
        "help_topic": "none",
    }
    base.update(overrides)
    return base


def test_json_schema_is_strict_everywhere():
    def check(node):
        if node.get("type") == "object":
            assert node["additionalProperties"] is False
            assert set(node["required"]) == set(node["properties"])
            for child in node["properties"].values():
                check(child)

    check(shipping_nlu.SHIPPING_JSON_SCHEMA)


def test_gpt_intent_is_applied_and_revalidated(monkeypatch):
    _gpt(monkeypatch, _payload(fields={
        "country": "미국", "recipient_name": "John Smith", "addr1": "123 Main St",
        "goods_name": "T-shirt", "weight_g": 1500,
        "vendor_name": "허용되지 않는 필드", "pickup_date": "2099-01-01",
    }))
    reply = say("미국에 티셔츠 1.5kg 보낼게. 받는분 John Smith 123 Main St")
    fields = _draft()["fields"]
    assert _draft()["domain"] == "overseas"
    assert fields["weight_g"] == 1500
    assert "vendor_name" not in fields and "pickup_date" not in fields
    assert "1,500g" in reply
    assert "/overseas-shipping" in reply


def test_gpt_out_of_range_values_are_rejected(monkeypatch):
    _gpt(monkeypatch, _payload(fields={"country": "미국", "weight_g": 999999, "recipient_phone": "12"}))
    reply = say("해외배송 접수")
    assert "weight_g" not in _draft()["fields"]
    assert "recipient_phone" not in _draft()["fields"]
    assert "30kg" in reply


def test_low_confidence_never_writes_a_draft(monkeypatch):
    _gpt(monkeypatch, _payload(
        domain="domestic", confidence=0.3, fields={"recipient_name": "홍길동"},
        clarification="택배를 보내시려는 건가요?",
    ))
    reply = say("택배 왔어?")
    assert _draft() == {}
    assert "택배" in reply


@pytest.mark.parametrize(
    "failure",
    [RuntimeError("nlu_no_key"), TimeoutError(), "not json", json.dumps({"domain": "evil", "action": "drop"})],
)
def test_gpt_failure_falls_back_without_writing(monkeypatch, failure, isolated_runtime):
    before = _row_counts(isolated_runtime["db"])
    _gpt(monkeypatch, failure)
    reply = say("해외배송 접수할게")
    assert _draft()["domain"] == "overseas"
    assert reply
    assert _row_counts(isolated_runtime["db"]) == before


def test_gpt_never_sees_draft_values(monkeypatch):
    say("택배 접수할게")
    say(f"받는분: 홍길동\n연락처: {PHONE}\n주소: 서울시 강남구 테헤란로 1")
    calls = _gpt(monkeypatch, _payload(domain="domestic", action="provide_field", fields={"goods_name": "티셔츠"}))
    say("품명은 티셔츠")
    sent = json.dumps(calls[0], ensure_ascii=False)
    payload = json.loads(calls[0][1]["content"])
    assert {"recipient_name", "recipient_phone", "addr1"} <= set(payload["filled_fields"])
    assert payload["missing_fields"] == ["zipcode"]
    assert payload["user_message"] == "품명은 티셔츠"
    assert "recent_turns" not in payload and "last_assistant_reply" not in payload
    for secret in ("01012345678", PHONE, "홍길동", "테헤란로"):
        assert secret not in sent
    assert _draft()["fields"]["goods_name"] == "티셔츠"


def test_gpt_cannot_confirm_without_a_draft(monkeypatch):
    _gpt(monkeypatch, _payload(domain="domestic", action="confirm"))
    reply = say("접수 진행해줘")
    assert _draft() == {}
    assert "택배접수" in reply


def test_gpt_request_uses_strict_schema_and_shared_nlu_settings(monkeypatch):
    seen = {}

    class FakeCompletions:
        async def create(self, **kwargs):
            seen.update(kwargs)
            message = MagicMock(refusal=None, content=json.dumps(_payload()))
            return MagicMock(choices=[MagicMock(message=message)], usage=None)

    class FakeClient:
        def __init__(self, **_):
            self.chat = MagicMock(completions=FakeCompletions())

    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    monkeypatch.setattr("openai.AsyncOpenAI", FakeClient)
    out = run(shipping_nlu._complete_chat([{"role": "user", "content": "{}"}]))
    assert json.loads(out)["domain"] == "overseas"
    assert seen["response_format"]["json_schema"]["strict"] is True
    assert seen["response_format"]["json_schema"]["name"] == "shipping_bot_intent"
    assert seen["timeout"] == shipping_nlu.NLU_TIMEOUT_SEC


def test_gpt_refusal_is_a_normal_failure(monkeypatch):
    class FakeCompletions:
        async def create(self, **kwargs):
            message = MagicMock(refusal="cannot", content="")
            return MagicMock(choices=[MagicMock(message=message)], usage=None)

    class FakeClient:
        def __init__(self, **_):
            self.chat = MagicMock(completions=FakeCompletions())

    monkeypatch.delenv("BOT_NLU_DISABLE", raising=False)
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    monkeypatch.setattr("openai.AsyncOpenAI", FakeClient)
    reply = say("회수 신청할게")
    assert _draft()["domain"] == "return_pickup"
    assert reply
