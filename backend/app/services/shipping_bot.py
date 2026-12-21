"""배송봇 대화 흐름 (국내출고·회수신청·해외배송).

작업일지봇과 같은 구조다.
  결정적 게이트(시작·도움말·취소·확인) → GPT 해석(strict JSON) → 서버 검증 → 상태 갱신 → 응답

이번 단계는 접수 초안을 모으는 데까지다. 우체국 접수와 DB 쓰기는 하지 않는다.
실접수는 확인 단계와 기존 접수 함수 adapter를 붙여 다음 단계에서 연결한다.

상태는 ("ship:" + channel_id)로 분리해서 같은 사용자의 작업일지봇 대화와 섞이지 않는다.
"""

from __future__ import annotations

import logging
import re
from typing import Any, Dict, List, Optional

from fastapi import BackgroundTasks, HTTPException

from backend.app.config import settings
from backend.app.services.conversation_state import get_conversation_manager
from backend.app.services.naver_works import get_shipping_works_client
from backend.app.services.shipping_nlu import (
    ACTION_CANCEL,
    ACTION_CLARIFY,
    ACTION_CONFIRM,
    ACTION_CREATE,
    ACTION_HELP,
    ACTION_PROVIDE,
    DOMAIN_DOMESTIC,
    DOMAIN_LABELS,
    DOMAIN_NONE,
    DOMAIN_OVERSEAS,
    DOMAIN_RETURN,
    FIELD_LABELS,
    FIELD_ORDER,
    PICKUP_MAX_DAYS,
    ShippingIntent,
    WORK_DOMAINS,
    collect_context,
    interpret_or_fallback,
    missing_fields,
)

logger = logging.getLogger(__name__)

SCOPE_PREFIX = "ship:"
ENTRY_TYPE = "shipping"
DRAFT_EXPIRE_SECONDS = 1800

WEB_PATHS = {
    DOMAIN_DOMESTIC: "/domestic-shipping",
    DOMAIN_RETURN: "/return-request",
    DOMAIN_OVERSEAS: "/overseas-shipping",
}

_TRAIL = re.compile(r"[\s?!.？！。,，．․｡…·•~～、]+$")
_START = frozenset(("시작하기", "시작", "처음", "안녕", "안녕하세요", "하이", "메뉴"))
_HELP = frozenset((
    "기능설명", "기능", "도움말", "도움", "사용법", "사용법알려줘", "뭐할수있어", "뭐할수있어요", "뭘할수있어", "헬프",
))
_CANCEL = frozenset(("취소", "그만", "처음부터", "초기화", "리셋", "다시", "취소할게", "그만할게"))
_YES = frozenset(("확인", "네", "넵", "예", "응", "어", "맞아", "맞아요", "그래", "좋아", "ㅇㅇ", "ㅇ", "접수", "접수해줘", "접수해"))
_NO = frozenset(("아니", "아니요", "아냐", "아니야", "ㄴㄴ", "노"))

REJECT_HINTS = {
    "recipient_phone": "연락처는 숫자 9~11자리로 보내 주세요.",
    "zipcode": "우편번호는 숫자 5자리로 보내 주세요.",
    "pickup_date": f"회수일은 오늘부터 {PICKUP_MAX_DAYS}일 이내 날짜로 보내 주세요.",
    "goods_qty": "수량은 1~999 사이 숫자로 보내 주세요.",
    "box_quantity": "박스 수는 1~20 사이 숫자로 보내 주세요.",
    "weight_g": "무게는 1g~30kg 사이로 보내 주세요. (예: 1.5kg)",
}


def scope_channel(user_id: str, channel_id: Optional[str]) -> str:
    """배송봇 전용 방 키. 작업일지봇의 (user_id, channel_id) 상태와 겹치지 않게 접두어를 붙인다."""
    base = (channel_id or "").strip() or (user_id or "").strip()
    return f"{SCOPE_PREFIX}{base}"


def _compact(text: str) -> str:
    return _TRAIL.sub("", re.sub(r"\s+", "", (text or "").strip()))


# ─────────────────────────────────────
# 초안 상태
# ─────────────────────────────────────


def load_draft(user_id: str, scoped: str) -> Dict[str, Any]:
    state = get_conversation_manager().get_state(user_id, scoped) or {}
    pending = state.get("pending_data") or {}
    if pending.get("entry_type") != ENTRY_TYPE or pending.get("domain") not in WORK_DOMAINS:
        return {}
    return {"domain": pending["domain"], "fields": dict(pending.get("fields") or {})}


def save_draft(user_id: str, scoped: str, domain: str, fields: Dict[str, Any], question: str = "") -> None:
    get_conversation_manager().set_state(
        user_id,
        scoped,
        {"entry_type": ENTRY_TYPE, "domain": domain, "fields": fields},
        missing_fields(domain, fields),
        question,
        expire_seconds=DRAFT_EXPIRE_SECONDS,
    )


def clear_draft(user_id: str, scoped: str) -> None:
    get_conversation_manager().clear_state(user_id, scoped)


# ─────────────────────────────────────
# 응답 문구
# ─────────────────────────────────────


def greeting() -> str:
    return (
        "안녕하세요, 배송봇이에요. 어떤 업무를 접수할까요?\n"
        "• 택배접수 (국내출고)\n"
        "• 회수신청\n"
        "• 해외배송\n\n"
        "접수 중에 '취소'라고 보내면 처음부터 다시 시작해요. 자세한 방법은 '기능설명'이라고 보내 주세요."
    )


_HELP_BODY = {
    DOMAIN_DOMESTIC: (
        "[택배접수 (국내출고)]\n"
        "'택배 접수할게'라고 말하고 아래처럼 보내 주세요.\n"
        "받는분: 홍길동\n연락처: 010-1234-5678\n주소: 서울시 강남구 …\n품명: 티셔츠\n수량: 2\n"
        "말로 풀어 써도 돼요. 빠진 항목은 제가 물어볼게요."
    ),
    DOMAIN_RETURN: (
        "[회수신청]\n"
        "'회수 신청할게'라고 말하고 아래처럼 보내 주세요.\n"
        "회수일: 내일\n받는분: 홍길동\n연락처: 010-1234-5678\n주소: 대구시 동구 …\n품명: 반품 상품\n박스: 1\n"
        f"회수일은 오늘부터 {PICKUP_MAX_DAYS}일 이내예요."
    ),
    DOMAIN_OVERSEAS: (
        "[해외배송]\n"
        "'해외배송 접수할게'라고 말하고 아래처럼 보내 주세요.\n"
        "국가: 미국\n받는분: John Smith\n주소: 123 Main St, New York\n품명: T-shirt\n무게: 1.5kg\n"
        "연락처와 우편번호가 있으면 같이 보내 주세요."
    ),
}


def render_help(topic: str = "all") -> str:
    if topic in _HELP_BODY:
        return _HELP_BODY[topic]
    return (
        "배송봇은 세 가지 접수를 도와요.\n\n"
        + "\n\n".join(_HELP_BODY[d] for d in WORK_DOMAINS)
        + "\n\n접수 중에는 '취소'로 처음부터 다시 시작할 수 있어요."
    )


def _display(key: str, value: Any) -> str:
    if key == "weight_g":
        return f"{int(value):,}g"
    return str(value)


def render_draft(domain: str, fields: Dict[str, Any]) -> str:
    lines = [f"[{DOMAIN_LABELS[domain]}] 접수 내용"]
    for key in FIELD_ORDER[domain]:
        if fields.get(key) not in (None, ""):
            lines.append(f"• {FIELD_LABELS[key]}: {_display(key, fields[key])}")
    return "\n".join(lines)


def web_link(domain: str) -> str:
    base = (settings.FRONTEND_URL or "https://tillion.io.kr").rstrip("/")
    return f"{base}{WEB_PATHS[domain]}"


def render_status(domain: str, fields: Dict[str, Any], rejected: List[str], *, switched: bool = False) -> str:
    parts: List[str] = []
    if switched:
        parts.append(f"진행 중이던 내용은 비우고 [{DOMAIN_LABELS[domain]}] 접수를 새로 시작할게요.")
    parts.append(render_draft(domain, fields))
    if rejected:
        hints = [REJECT_HINTS.get(key) or f"{FIELD_LABELS[key]} 값을 다시 확인해 주세요." for key in rejected]
        parts.append("확인이 필요해요.\n" + "\n".join(f"- {hint}" for hint in hints))
    missing = missing_fields(domain, fields)
    if missing:
        names = ", ".join(FIELD_LABELS[key] for key in missing)
        parts.append(f"아직 필요한 정보: {names}\n이어서 보내 주세요.")
    else:
        parts.append(
            "필수 정보가 모두 모였어요.\n"
            "아직 봇에서는 우체국 접수를 하지 않아요. 아래 화면에서 이 내용으로 접수해 주세요.\n"
            f"{web_link(domain)}"
        )
    return "\n\n".join(parts)


def render_confirm_not_connected(domain: str, fields: Dict[str, Any]) -> str:
    missing = missing_fields(domain, fields)
    if missing:
        names = ", ".join(FIELD_LABELS[key] for key in missing)
        return f"아직 필요한 정보가 있어요: {names}\n이어서 보내 주세요."
    return (
        "봇에서 바로 접수하는 기능은 아직 연결되지 않았어요. 접수는 되지 않았고 내용은 그대로 두었어요.\n"
        f"이 화면에서 접수해 주세요: {web_link(domain)}"
    )


def default_clarification() -> str:
    return "어떤 업무인지 알려 주세요. 택배접수(국내출고), 회수신청, 해외배송 중에서 말씀해 주세요."


# ─────────────────────────────────────
# 메인 처리
# ─────────────────────────────────────


def _event_key(event_id: Optional[str]) -> Optional[str]:
    value = str(event_id or "").strip()
    return f"{SCOPE_PREFIX}{value}" if value else None


async def handle_text(
    user_id: str,
    channel_id: Optional[str],
    text: str,
    user_name: Optional[str] = None,
    event_id: Optional[str] = None,
) -> Optional[str]:
    """텍스트 한 건을 처리하고 응답 문장을 돌려준다. 전송은 호출자가 한다. DB·우체국에는 쓰지 않는다."""
    text = (text or "").strip()
    if not text:
        return None
    scoped = scope_channel(user_id, channel_id)
    mgr = get_conversation_manager()

    key = _event_key(event_id)
    if key:
        prior = mgr.get_webhook_event(key)
        if prior is not None:
            return prior or "이미 처리한 메시지예요."

    draft = load_draft(user_id, scoped)
    draft_domain = draft.get("domain", DOMAIN_NONE)
    draft_fields: Dict[str, Any] = dict(draft.get("fields") or {})

    # 초안은 서버가 들고 있다. GPT에는 필드 이름만 주고, 연락처·주소가 담긴 대화 이력은
    # GPT에 보내지도, DB에 쌓지도 않는다. 중복 이벤트 방지용 응답만 남긴다.
    context = collect_context(text, draft_domain=draft_domain, fields=draft_fields)

    reply = await _decide_reply(user_id, scoped, text, context, draft_domain, draft_fields)

    mgr.remember_webhook_event(key, user_id, scoped, reply)
    return reply


async def _decide_reply(
    user_id: str,
    scoped: str,
    text: str,
    context: Dict[str, Any],
    draft_domain: str,
    draft_fields: Dict[str, Any],
) -> str:
    compact = _compact(text)

    # 1) 결정적 게이트: 결과가 명확한 명령은 GPT보다 먼저 코드가 처리한다.
    if compact in _START:
        return greeting()
    if compact in _HELP:
        return render_help("all")
    if compact in _CANCEL:
        if draft_domain in WORK_DOMAINS:
            clear_draft(user_id, scoped)
            return f"{DOMAIN_LABELS[draft_domain]} 접수를 취소했어요. 처음부터 다시 시작할 수 있어요."
        return "취소할 접수가 없어요. " + greeting()
    if draft_domain in WORK_DOMAINS and compact in _YES:
        return render_confirm_not_connected(draft_domain, draft_fields)
    if draft_domain in WORK_DOMAINS and compact in _NO:
        clear_draft(user_id, scoped)
        return f"{DOMAIN_LABELS[draft_domain]} 접수를 취소했어요. 처음부터 다시 시작할 수 있어요."

    # 2) GPT 해석 (실패하면 결정적 fallback)
    intent = await interpret_or_fallback(text, context)
    return _apply_intent(user_id, scoped, text, intent, draft_domain, draft_fields)


def _apply_intent(
    user_id: str,
    scoped: str,
    text: str,
    intent: ShippingIntent,
    draft_domain: str,
    draft_fields: Dict[str, Any],
) -> str:
    action = intent.action

    if action == ACTION_HELP:
        return render_help(intent.help_topic if intent.help_topic in (*WORK_DOMAINS, "all") else "all")

    if action == ACTION_CANCEL:
        if draft_domain in WORK_DOMAINS:
            clear_draft(user_id, scoped)
            return f"{DOMAIN_LABELS[draft_domain]} 접수를 취소했어요. 처음부터 다시 시작할 수 있어요."
        return "취소할 접수가 없어요. " + greeting()

    if action == ACTION_CONFIRM:
        if draft_domain in WORK_DOMAINS:
            return render_confirm_not_connected(draft_domain, draft_fields)
        return default_clarification()

    if action in (ACTION_CREATE, ACTION_PROVIDE) and intent.domain in WORK_DOMAINS:
        switched = bool(draft_domain in WORK_DOMAINS and intent.domain != draft_domain)
        if action == ACTION_CREATE and draft_domain == intent.domain and not intent.fields:
            # 같은 업무를 다시 시작하자고 말한 경우: 진행 중인 초안을 이어서 보여 준다.
            return render_status(draft_domain, draft_fields, intent.rejected)
        base_fields: Dict[str, Any] = {} if (switched or draft_domain not in WORK_DOMAINS) else dict(draft_fields)
        merged = {**base_fields, **intent.fields}
        save_draft(user_id, scoped, intent.domain, merged, "")
        return render_status(intent.domain, merged, intent.rejected, switched=switched)

    # 모호하거나 업무 밖인 문장은 초안을 만들지 않고 되묻는다. 키워드만 보고 추측하지 않는다.
    if action == ACTION_CLARIFY and intent.clarification:
        return intent.clarification
    return default_clarification()


def handle_attachment(kind: str, name: str = "") -> str:
    """사진·파일은 받지 않는다. 다운로드도 하지 않는다."""
    return "사진과 파일은 아직 받을 수 없어요. 접수 내용을 글로 보내 주세요. 사용법은 '기능설명'이라고 보내면 알려 드려요."


# ─────────────────────────────────────
# 웹훅 연결 (작업일지봇과 같은 URL, X-WORKS-BotId로 구분)
# ─────────────────────────────────────


async def _send(client, channel_id: str, text: str, channel_type: str) -> None:
    await client.send_text_message(channel_id, text, channel_type)


async def process_shipping_message(
    user_id: str,
    channel_id: str,
    text: str,
    channel_type: str,
    event_id: Optional[str] = None,
) -> None:
    client = get_shipping_works_client()
    try:
        reply = await handle_text(user_id, channel_id, text, None, event_id)
    except Exception:
        logger.exception("shipping bot text error")
        reply = "처리 중 문제가 났어요. 잠시 후 다시 보내 주세요."
    if not reply:
        return
    try:
        await _send(client, channel_id, reply, channel_type)
    except Exception:
        logger.exception("shipping bot send error")


async def process_shipping_attachment(
    user_id: str,
    channel_id: str,
    channel_type: str,
    kind: str,
    name: str,
) -> None:
    client = get_shipping_works_client()
    try:
        await _send(client, channel_id, handle_attachment(kind, name), channel_type)
    except Exception:
        logger.exception("shipping bot attachment reply error")


async def send_shipping_welcome(channel_id: str, channel_type: str) -> None:
    try:
        await _send(get_shipping_works_client(), channel_id, greeting(), channel_type)
    except Exception:
        logger.exception("shipping bot welcome error")


_warned_no_secret = False


def _check_signature(body: bytes, headers) -> None:
    """배송봇 Secret이 설정돼 있으면 X-WORKS-Signature를 반드시 검증한다."""
    global _warned_no_secret
    client = get_shipping_works_client()
    if not client.bot_secret:
        if not _warned_no_secret:
            logger.warning("NAVER_WORKS_SHIPPING_BOT_SECRET 이 없어 배송봇 웹훅 서명을 검증하지 않습니다.")
            _warned_no_secret = True
        return
    signature = headers.get("x-works-signature") or ""
    if not client.verify_signature(body, signature):
        raise HTTPException(status_code=401, detail="Invalid signature")


async def handle_shipping_webhook(
    payload: Dict[str, Any],
    body: bytes,
    headers,
    background_tasks: BackgroundTasks,
) -> Dict[str, Any]:
    """배송봇 콜백. 작업일지봇 로직(모드·일지·수선·입고·엑셀)으로는 절대 넘기지 않는다."""
    _check_signature(body, headers)

    event_type = payload.get("type")
    source = payload.get("source") or {}
    user_id = source.get("userId", "") or ""
    group_channel = source.get("channelId", "") or ""
    channel_type = "group" if group_channel else "user"
    channel_id = group_channel or user_id

    if event_type == "url_verification":
        return {"type": "url_verification"}

    if event_type in ("join", "begin"):
        if channel_id:
            background_tasks.add_task(send_shipping_welcome, channel_id, channel_type)
        return {"status": "ok"}

    if event_type == "message" and user_id:
        content = payload.get("content") or {}
        content_type = content.get("type", "")
        if content_type == "text":
            text = content.get("text", "")
            if text:
                event_id = str(payload.get("eventId") or payload.get("id") or "")
                background_tasks.add_task(
                    process_shipping_message, user_id, channel_id, text, channel_type, event_id,
                )
        elif content_type in ("image", "file"):
            file_info = content.get("file") or {}
            name = file_info.get("name") or content.get("fileName") or ""
            background_tasks.add_task(
                process_shipping_attachment, user_id, channel_id, channel_type, content_type, name,
            )
    return {"status": "ok"}
