"""웍스 점검용 엔드포인트: 비밀값 없이는 열리지 않고, 로그에는 원문이 남지 않는다."""
from __future__ import annotations

import asyncio
import json
import logging
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.app.api import naver_works_webhook as webhook

SECRET = "unit-test-debug-secret"
HEADER = {"X-Debug-Secret": SECRET}

# (method, path, kwargs) — 점검용 6종
DEBUG_ROUTES = [
    ("get", "/naver-works/debug-logs", {}),
    ("delete", "/naver-works/debug-logs", {}),
    ("get", "/naver-works/test", {}),
    ("get", "/naver-works/test-token", {}),
    ("post", "/naver-works/test-send", {"params": {"channel_id": "c1", "message": "hi"}}),
    ("post", "/naver-works/test-repair", {"json": {"text": "수선모드"}}),
]


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv(webhook.DEBUG_SECRET_ENV, SECRET)
    app = FastAPI()
    app.include_router(webhook.router)
    webhook._debug_logs.clear()
    return TestClient(app)


def _call(client, method, path, kwargs, headers=None):
    return getattr(client, method)(path, headers=headers or {}, **kwargs)


# ─────────────────────────────────────
# 접근 제어
# ─────────────────────────────────────


@pytest.mark.parametrize("method,path,kwargs", DEBUG_ROUTES)
def test_debug_routes_reject_missing_and_wrong_secret(client, method, path, kwargs):
    assert _call(client, method, path, kwargs).status_code == 403
    assert _call(client, method, path, kwargs, {"X-Debug-Secret": "wrong"}).status_code == 403
    assert _call(client, method, path, kwargs, {"X-Debug-Secret": ""}).status_code == 403


@pytest.mark.parametrize("method,path,kwargs", DEBUG_ROUTES)
def test_debug_routes_are_closed_when_no_secret_is_configured(monkeypatch, method, path, kwargs):
    monkeypatch.delenv(webhook.DEBUG_SECRET_ENV, raising=False)
    app = FastAPI()
    app.include_router(webhook.router)
    c = TestClient(app)
    assert _call(c, method, path, kwargs).status_code == 404
    # 헤더에 빈 값이나 임의 값을 보내도 열리지 않는다.
    assert _call(c, method, path, kwargs, {"X-Debug-Secret": ""}).status_code == 404
    assert _call(c, method, path, kwargs, {"X-Debug-Secret": "anything"}).status_code == 404


def test_rejected_requests_never_reach_the_handlers(client):
    nw = MagicMock()
    nw.send_text_message = AsyncMock()
    nw._get_access_token = AsyncMock()
    with patch.object(webhook, "get_naver_works_client", return_value=nw), patch(
        "backend.app.services.repair_bot.handle_user_text", new=AsyncMock()
    ) as repair:
        client.post("/naver-works/test-send", params={"channel_id": "c1", "message": "x"})
        client.post("/naver-works/test-repair", json={"text": "수선모드"})
        client.get("/naver-works/test-token")
    nw.send_text_message.assert_not_awaited()
    nw._get_access_token.assert_not_awaited()
    repair.assert_not_awaited()


def test_correct_secret_opens_the_routes(client):
    webhook.add_debug_log("probe", {"type": "message"})
    res = client.get("/naver-works/debug-logs", headers=HEADER)
    assert res.status_code == 200
    assert res.json()["count"] == 1
    assert client.delete("/naver-works/debug-logs", headers=HEADER).json() == {"status": "cleared"}
    assert client.get("/naver-works/debug-logs", headers=HEADER).json()["count"] == 0
    assert client.get("/naver-works/test", headers=HEADER).status_code == 200


def test_webhook_and_health_stay_open(client):
    assert client.get("/naver-works/health").status_code == 200
    res = client.post("/naver-works/webhook", json={"type": "url_verification"})
    assert res.status_code == 200
    assert res.json() == {"type": "url_verification"}


def test_debug_routes_are_not_listed_in_openapi(client):
    paths = client.app.openapi()["paths"]
    assert "/naver-works/webhook" in paths
    assert "/naver-works/health" in paths
    for path in ("debug-logs", "test", "test-send", "test-repair", "test-token"):
        assert f"/naver-works/{path}" not in paths


# ─────────────────────────────────────
# 로그 가리기
# ─────────────────────────────────────

PRIVATE = {
    "text": "베으 립패딩 구멍 3장 단가 4500원",
    "reply": "저장했어요 베으 단가 4500원",
    "file": "견적_베으_영업비밀.xlsx",
    "url": "https://apis-storage.worksmobile.com/secret-file-url",
}


def _dump():
    return json.dumps(webhook._debug_logs, ensure_ascii=False)


def test_redact_hides_text_replies_and_attachments_but_keeps_structure():
    payload = {
        "type": "message",
        "source": {"userId": "user-abc", "channelId": "chan-xyz", "domainId": 300067330},
        "content": {
            "type": "file",
            "text": PRIVATE["text"],
            "file": {"name": PRIVATE["file"], "resourceUrl": PRIVATE["url"], "fileId": "F123"},
        },
    }
    out = webhook.redact_debug_data(payload)
    dump = json.dumps(out, ensure_ascii=False)
    for secret in (PRIVATE["text"], PRIVATE["file"], PRIVATE["url"], "F123", "user-abc", "chan-xyz"):
        assert secret not in dump
    assert out["type"] == "message"
    assert out["content"]["type"] == "file"
    assert out["source"]["domainId"] == 300067330
    assert out["content"]["text"] == f"<redacted len={len(PRIVATE['text'])}>"
    # 같은 사람은 같은 가명으로 묶인다.
    again = webhook.redact_debug_data({"user_id": "user-abc"})
    assert out["source"]["userId"] == again["user_id"]
    assert out["source"]["userId"] != webhook.redact_debug_data({"user_id": "user-other"})["user_id"]
    # 원본은 바뀌지 않는다.
    assert payload["content"]["text"] == PRIVATE["text"]


def test_add_debug_log_stores_and_prints_only_redacted_data(caplog):
    webhook._debug_logs.clear()
    with caplog.at_level(logging.INFO):
        webhook.add_debug_log("webhook_payload", {"content": {"type": "text", "text": PRIVATE["text"]}})
        webhook.add_debug_log("journal_text_handled", {"reply": PRIVATE["reply"]})
        webhook.add_debug_log("repair_image_start", {"file_name": PRIVATE["file"], "has_url": True})
    assert PRIVATE["text"] not in _dump()
    assert PRIVATE["reply"] not in _dump()
    assert PRIVATE["file"] not in _dump()
    for private in PRIVATE.values():
        assert private not in caplog.text
    assert webhook._debug_logs[2]["data"]["has_url"] is True


def test_error_text_is_truncated():
    webhook._debug_logs.clear()
    webhook.add_debug_log("boom", error="x" * 5000)
    assert len(webhook._debug_logs[0]["error"]) == webhook.MAX_DEBUG_ERROR_CHARS


def test_work_log_bot_message_flow_leaves_no_message_text_in_logs(client):
    webhook._debug_logs.clear()
    nw = MagicMock()
    nw.send_text_message = AsyncMock()
    nw.get_user_name = AsyncMock(return_value="")
    body = {
        "type": "message",
        "source": {"userId": "u-real-id", "channelId": "c-real-id"},
        "content": {"type": "text", "text": "일지모드 시작"},
    }
    with patch.object(webhook, "get_naver_works_client", return_value=nw):
        res = client.post("/naver-works/webhook", json=body)
    assert res.status_code == 200
    dump = _dump()
    assert "일지모드 시작" not in dump
    assert "u-real-id" not in dump and "c-real-id" not in dump
    events = {e["event"] for e in webhook._debug_logs}
    assert {"webhook_received", "webhook_payload", "process_message_start"} <= events


def test_process_message_logs_replies_without_content():
    webhook._debug_logs.clear()
    nw = MagicMock()
    nw.send_text_message = AsyncMock()
    nw.get_user_name = AsyncMock(return_value="")

    async def run():
        with patch.object(webhook, "get_naver_works_client", return_value=nw):
            await webhook.process_message("u-1", "c-1", "수선모드 시작", "group", "장지훈")

    asyncio.run(run())
    dump = _dump()
    assert "수선모드 시작" not in dump
    assert "장지훈" not in dump
    assert nw.send_text_message.await_count >= 1
