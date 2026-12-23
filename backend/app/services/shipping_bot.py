"""배송봇 대화 흐름 (국내출고·회수신청·해외배송).

작업일지봇과 같은 구조다.
  결정적 게이트(시작·도움말·취소·확인) → GPT 해석(strict JSON) → 서버 검증 → 상태 갱신 → 응답

국내출고는 실접수까지 연결돼 있다.
  초안 완성 → 요약을 보여 주고 '네'를 기다림 → '네'를 받으면 기존 국내출고 접수 함수로 접수
  → 접수 목록에 '봇' 접수로 저장 → 송장 출력 링크를 채팅으로 회신
회수신청·해외배송은 아직 초안을 모으고 웹 화면으로 안내하는 데까지만 한다.

상태는 ("ship:" + channel_id)로 분리해서 같은 사용자의 작업일지봇 대화와 섞이지 않는다.
"""

from __future__ import annotations

import asyncio
import logging
import os
import re
from typing import Any, Dict, List, Optional, Tuple

from fastapi import BackgroundTasks, HTTPException

from backend.app.config import settings
from backend.app.services import shipping_cancel, shipping_domestic, shipping_pickup
from backend.app.services.conversation_state import get_conversation_manager
from backend.app.services.naver_works import get_shipping_works_client
from logic.db import get_connection
from backend.app.services.shipping_nlu import (
    ACTION_CANCEL,
    ACTION_CLARIFY,
    ACTION_CONFIRM,
    ACTION_CREATE,
    ACTION_HELP,
    ACTION_LIST_SAVED,
    ACTION_PROVIDE,
    ACTION_UNKNOWN,
    DOMAIN_DOMESTIC,
    DOMAIN_LABELS,
    DOMAIN_NONE,
    DOMAIN_OVERSEAS,
    DOMAIN_RETURN,
    FIELD_LABELS,
    FIELD_ORDER,
    PICKUP_MAX_DAYS,
    SENDER_FIELDS,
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
    "명령어", "명령어보기", "모드설명", "사용법알려주세요",
))
# 작업일지봇처럼 모드를 분명히 시작·종료·확인하는 짧은 명령. 업무 문장은 건드리지 않고 이 문구와 정확히 같을 때만 쓴다.
_MODE_START = {
    DOMAIN_DOMESTIC: frozenset((
        "택배모드", "택배모드시작", "택배접수모드", "택배접수모드시작", "택배시작", "택배접수시작",
        "출고모드", "출고모드시작", "국내출고모드", "국내출고모드시작", "국내출고시작", "국내모드시작",
    )),
    DOMAIN_RETURN: frozenset((
        "회수모드", "회수모드시작", "회수신청모드", "회수신청모드시작", "회수시작", "회수신청시작",
    )),
    DOMAIN_OVERSEAS: frozenset((
        "해외모드", "해외모드시작", "해외배송모드", "해외배송모드시작", "해외시작", "해외배송시작",
    )),
}
# 직전 접수 취소. '취소'만 보내면 진행 중인 초안 취소이므로, '직전/방금/마지막' 같은 말이 붙은 문장만 쓴다.
_LAST_CANCEL = re.compile(
    r"^(직전|방금|마지막|아까|바로전)(접수|주문|신청)?(한)?(택배|회수신청|회수|출고|거|것|건)?(을|를)?(접수)?"
    r"(취소|철회)(요청)?(해줘|해주세요|해|할게|할게요|할래|해줄래|부탁해|부탁드려요|요)?$"
)
# 초안이 없을 때만 '접수취소'를 직전 접수 취소로 본다(초안이 있으면 그 초안을 취소하는 말일 수 있다).
_LAST_CANCEL_BARE = frozenset(("접수취소", "접수취소해줘", "접수취소해주세요", "접수취소할게", "접수취소요"))
_MODE_END = frozenset(("모드종료", "종료", "끝", "모드끝", "모드해제", "모드그만", "모드끝내기"))
_MODE_STATUS = frozenset(("현재모드", "모드확인", "모드", "지금모드", "지금무슨모드"))
# 해외배송은 아직 봇으로 접수하지 않는다. 열 때는 환경변수 SHIPPING_OVERSEAS_READY=1.
OVERSEAS_READY = (os.getenv("SHIPPING_OVERSEAS_READY") or "").strip().lower() in ("1", "true", "yes")


def overseas_not_ready() -> str:
    base = (settings.FRONTEND_URL or "https://tillion.io.kr").rstrip("/")
    return f"해외배송 모드는 현재 준비중입니다. 해외배송은 웹 화면에서 접수해 주세요.\n{base}{WEB_PATHS[DOMAIN_OVERSEAS]}"


MODE_LABELS = {DOMAIN_DOMESTIC: "택배모드", DOMAIN_RETURN: "회수모드", DOMAIN_OVERSEAS: "해외모드"}
MODE_START_WORDS = {DOMAIN_DOMESTIC: "택배모드 시작", DOMAIN_RETURN: "회수모드 시작", DOMAIN_OVERSEAS: "해외모드 시작"}
_MODE_HINTS = {
    DOMAIN_DOMESTIC: "받는분: 홍길동\n연락처: 010-1234-5678\n주소: 서울시 강남구 …",
    DOMAIN_RETURN: "받는분: 홍길동\n연락처: 010-1234-5678\n주소: 대구시 동구 …\n상세주소: 3층",
    DOMAIN_OVERSEAS: "국가: 미국\n받는분: John Smith\n주소: 123 Main St, New York\n품명: T-shirt\n무게: 1.5kg",
}
_CANCEL = frozenset((
    "취소", "그만", "처음부터", "초기화", "리셋", "다시", "취소할게", "그만할게",
    "접수취소", "접수취소해줘", "접수취소할게", "접수취소해주세요",
))
_YES = frozenset(("확인", "네", "넵", "예", "응", "어", "맞아", "맞아요", "그래", "좋아", "ㅇㅇ", "ㅇ", "접수", "접수해줘", "접수해"))
_NO = frozenset(("아니", "아니요", "아냐", "아니야", "ㄴㄴ", "노"))
# 바꿔 둔 보내는 분을 업체 기본값으로 되돌린다. 값이 아닌 '비우기'는 GPT가 표현할 수 없어 코드가 처리한다.
_NOTES_CLEAR = frozenset((
    "메모삭제", "메모지워", "메모지워줘", "메모없음", "메모없애줘", "수거메모삭제", "수거메모지워줘", "수거메모없음",
))
# 기간 접수를 하루 접수로 되돌린다(종료일을 비운다). 값이 아닌 '비우기'는 GPT가 표현할 수 없어 코드가 처리한다.
_RANGE_CLEAR = frozenset((
    "종료일삭제", "종료일지워", "종료일지워줘", "종료일없음", "기간삭제", "기간해제", "기간취소", "하루만", "하루만접수", "하루만해줘",
))
_SENDER_RESET = frozenset((
    "보내는분기본", "보내는분기본값", "보내는분기본으로", "보내는분원래대로", "보내는분업체기본", "보내는분업체기본값",
    "보내는분초기화", "보내는분리셋", "보내는사람기본", "보내는사람기본값", "보내는사람원래대로",
))

REJECT_HINTS = {
    "recipient_phone": "연락처는 숫자 9~11자리로 보내 주세요.",
    "zipcode": "우편번호는 숫자 5자리로 보내 주세요.",
    "sender_phone": "보내는 분 연락처는 숫자 9~11자리로 보내 주세요.",
    "sender_zipcode": "보내는 분 우편번호는 숫자 5자리로 보내 주세요.",
    "pickup_date": f"회수일은 오늘부터 {PICKUP_MAX_DAYS}일 이내 날짜로 보내 주세요.",
    "pickup_date_end": f"회수 종료일은 오늘부터 {PICKUP_MAX_DAYS}일 이내 날짜로 보내 주세요.",
    "goods_qty": "수량은 1~999 사이 숫자로 보내 주세요.",
    "box_quantity": "박스 수는 1~20 사이 숫자로 보내 주세요.",
    "box_size": "박스 규격은 극소, 극소형, 소형, 중형, 대형, 특대형 중에서 골라 주세요.",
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
    return {
        "domain": pending["domain"],
        "fields": dict(pending.get("fields") or {}),
        # 사용자가 요약을 보고 '네'를 보낼 수 있는 상태인가. 값이 바뀌면 다시 요약을 보여 주며 갱신된다.
        "confirm": bool(pending.get("confirm")),
    }


def save_draft(
    user_id: str,
    scoped: str,
    domain: str,
    fields: Dict[str, Any],
    question: str = "",
    *,
    confirm: bool = False,
    missing: Optional[List[str]] = None,
) -> None:
    get_conversation_manager().set_state(
        user_id,
        scoped,
        {"entry_type": ENTRY_TYPE, "domain": domain, "fields": fields, "confirm": confirm},
        missing if missing is not None else missing_fields(domain, fields),
        question,
        expire_seconds=DRAFT_EXPIRE_SECONDS,
    )


def clear_draft(user_id: str, scoped: str) -> None:
    get_conversation_manager().clear_state(user_id, scoped)


# ─────────────────────────────────────
# 모드 (작업일지봇의 '○○모드 시작 / 모드종료 / 현재모드 / 기능설명'과 같은 방식)
# ─────────────────────────────────────


def _ensure_mode_table() -> None:
    with get_connection() as con:
        con.execute(
            """
            CREATE TABLE IF NOT EXISTS shipping_bot_modes (
                user_id TEXT NOT NULL,
                scope TEXT NOT NULL,
                domain TEXT NOT NULL,
                updated_at TEXT,
                PRIMARY KEY (user_id, scope)
            )
            """
        )
        con.commit()


def get_mode(user_id: str, scoped: str) -> str:
    """현재 모드의 업무. 모드가 없으면 DOMAIN_NONE(기본상태)."""
    try:
        _ensure_mode_table()
        with get_connection() as con:
            row = con.execute(
                "SELECT domain FROM shipping_bot_modes WHERE user_id = ? AND scope = ?", (user_id, scoped)
            ).fetchone()
    except Exception:
        logger.warning("shipping bot mode read failed")
        return DOMAIN_NONE
    domain = row[0] if row else DOMAIN_NONE
    return domain if domain in WORK_DOMAINS else DOMAIN_NONE


def set_mode(user_id: str, scoped: str, domain: str) -> None:
    _ensure_mode_table()
    with get_connection() as con:
        if domain in WORK_DOMAINS:
            con.execute(
                """
                INSERT INTO shipping_bot_modes (user_id, scope, domain, updated_at) VALUES (?, ?, ?, datetime('now'))
                ON CONFLICT(user_id, scope) DO UPDATE SET domain = excluded.domain, updated_at = excluded.updated_at
                """,
                (user_id, scoped, domain),
            )
        else:
            con.execute("DELETE FROM shipping_bot_modes WHERE user_id = ? AND scope = ?", (user_id, scoped))
        con.commit()


def parse_mode_command(compact: str) -> Optional[Dict[str, Any]]:
    """'택배모드 시작', '모드종료', '현재모드'처럼 짧고 분명한 명령만 코드가 확정한다."""
    for domain, words in _MODE_START.items():
        if compact in words:
            return {"action": "start", "domain": domain}
    if compact in _MODE_END:
        return {"action": "end"}
    if compact in _MODE_STATUS:
        return {"action": "status"}
    return None


def mode_guide() -> str:
    return (
        "모드를 정하면 업무 이름을 매번 말하지 않고 바로 내용을 보내면 돼요.\n"
        f"• {MODE_START_WORDS[DOMAIN_DOMESTIC]} (국내출고·택배접수)\n"
        f"• {MODE_START_WORDS[DOMAIN_RETURN]}\n"
        f"• {MODE_START_WORDS[DOMAIN_OVERSEAS]}" + ("" if OVERSEAS_READY else " (준비중)") + "\n"
        "• 현재모드 (지금 모드 확인)\n"
        "• 모드종료 (진행 중인 접수도 함께 취소)\n"
        + cancel_guide()
        + "\n• 기능설명 (사용법)"
    )


def cancel_guide() -> str:
    return "• 직전 접수 취소 (봇으로 접수한 직전 건, 24시간 안)"


def idle_guide() -> str:
    return "사용할 모드를 선택해주세요.\n" + mode_guide()


def apply_mode_command(user_id: str, scoped: str, command: Dict[str, Any], draft_domain: str) -> str:
    action = command.get("action")
    current = get_mode(user_id, scoped)
    if action == "start":
        domain = command["domain"]
        if domain == DOMAIN_OVERSEAS and not OVERSEAS_READY:
            return overseas_not_ready()  # 모드·초안은 그대로 둔다.
        had_other = draft_domain in WORK_DOMAINS
        clear_draft(user_id, scoped)  # 새 모드는 깨끗한 상태에서 시작한다.
        set_mode(user_id, scoped, domain)
        lines = [f"{MODE_LABELS[domain]}를 시작했어요."]
        if had_other:
            lines.append(f"진행 중이던 {DOMAIN_LABELS[draft_domain]} 접수는 취소했어요.")
        lines.append(f"이제 {DOMAIN_LABELS[domain]} 내용을 바로 보내 주세요. 예)\n{_MODE_HINTS[domain]}")
        lines.append("끝낼 때는 '모드종료', 사용법은 '기능설명'이라고 보내 주세요.")
        return "\n".join(lines)
    if action == "end":
        if current == DOMAIN_NONE and draft_domain not in WORK_DOMAINS:
            return "이미 기본상태입니다. " + idle_guide()
        clear_draft(user_id, scoped)
        set_mode(user_id, scoped, DOMAIN_NONE)
        cancelled = f" 진행 중이던 {DOMAIN_LABELS[draft_domain]} 접수는 취소했어요." if draft_domain in WORK_DOMAINS else ""
        label = f"{MODE_LABELS[current]}를 종료했어요." if current in MODE_LABELS else "모드를 종료했어요."
        return label + cancelled + "\n" + idle_guide()
    # status
    if current == DOMAIN_NONE:
        draft_line = f"\n진행 중인 접수: {DOMAIN_LABELS[draft_domain]}" if draft_domain in WORK_DOMAINS else ""
        return "지금은 기본상태예요." + draft_line + "\n" + mode_guide()
    draft_line = (
        f"진행 중인 접수: {DOMAIN_LABELS[draft_domain]}" if draft_domain in WORK_DOMAINS else "진행 중인 접수는 없어요."
    )
    return f"지금은 {MODE_LABELS[current]}입니다. {draft_line}\n끝내려면 '모드종료', 사용법은 '기능설명'이라고 보내 주세요."


def _bend_to_mode(intent: ShippingIntent, mode_domain: str, draft_domain: str) -> Any:
    """모드 안에서는 업무 이름 없이 보낸 내용도 그 모드의 업무로 받는다. 다른 업무를 새로 시작하려는 말은 막고 안내한다."""
    if intent.action == ACTION_CREATE and intent.domain in WORK_DOMAINS and intent.domain != mode_domain:
        return (
            f"지금은 {MODE_LABELS[mode_domain]}예요. {DOMAIN_LABELS[intent.domain]}은 "
            f"'{MODE_START_WORDS[intent.domain]}'을 보내거나, '모드종료' 후에 시작해 주세요."
        )
    if intent.action in (ACTION_CREATE, ACTION_PROVIDE) and intent.domain != mode_domain:
        intent.domain = mode_domain
    elif intent.action in (ACTION_CLARIFY, ACTION_UNKNOWN):
        if intent.fields:
            intent.action = ACTION_PROVIDE
            intent.domain = mode_domain
        elif draft_domain not in WORK_DOMAINS:
            return (
                f"{MODE_LABELS[mode_domain]}예요. {DOMAIN_LABELS[mode_domain]} 내용을 아래처럼 보내 주세요.\n"
                f"{_MODE_HINTS[mode_domain]}\n끝내려면 '모드종료', 사용법은 '기능설명'이라고 보내 주세요."
            )
    return intent


# ─────────────────────────────────────
# 응답 문구
# ─────────────────────────────────────


def greeting() -> str:
    return (
        "안녕하세요, 배송봇이에요. 어떤 업무를 접수할까요?\n"
        "• 택배접수 (국내출고)\n"
        "• 회수신청\n"
        "• 해외배송" + ("" if OVERSEAS_READY else " (준비중)") + "\n\n"
        + mode_guide()
        + "\n\n접수 중에 '취소'라고 보내면 처음부터 다시 시작해요."
    )


_HELP_BODY = {
    DOMAIN_DOMESTIC: (
        "[택배접수 (국내출고)]\n"
        "'택배 접수할게'라고 말하고 아래처럼 보내 주세요.\n"
        "받는분: 홍길동\n연락처: 010-1234-5678\n주소: 서울시 강남구 …\n"
        "말로 풀어 써도 돼요. 빠진 항목은 제가 물어볼게요.\n"
        f"품명·수량을 말하지 않으면 {shipping_domestic.DEFAULT_GOODS_NAME} {shipping_domestic.DEFAULT_GOODS_QTY}개, "
        f"{shipping_domestic.DEFAULT_BOX_LABEL} 박스로 접수해요.\n"
        f"같은 분께 박스가 여러 개면 '박스 3개'처럼 보내 주세요. 박스 1개당 송장 1장이고, 한 번에 {shipping_domestic.MAX_LABELS}장까지예요. "
        "받는 분이 여러 명이면 한 명씩 접수해 주세요.\n"
        "송장에 찍히는 보내는 분을 바꾸려면 '보내는분: 이름', '보내는분연락처: 010-…', '보내는분주소: …'처럼 보내 주세요. "
        "말하지 않은 항목은 업체 저장값이고, 업체 정보 자체는 바뀌지 않아요. 기본으로 되돌리려면 '보내는분 기본'이라고 보내세요.\n"
        "우편번호는 주소에서 찾아 보고, 못 찾으면 물어볼게요.\n"
        "내용을 보여 드리면 '네'라고 보내 주세요. 접수가 끝나면 송장 출력 링크를 바로 보내 드려요."
    ),
    DOMAIN_RETURN: (
        "[회수신청]\n"
        "'회수 신청할게'라고 말하고 아래처럼 보내 주세요.\n"
        "받는분: 홍길동\n연락처: 010-1234-5678\n주소: 대구시 동구 …\n상세주소: 3층\n"
        "회수일: 내일\n품명: 반품 상품\n박스규격: 중형\n박스: 2\n메모: 오전 방문 부탁\n"
        f"회수일·품명·박스규격·박스 수·메모는 말하지 않으면 다음 영업일, {shipping_pickup.DEFAULT_GOODS_NAME}, "
        f"{shipping_pickup.DEFAULT_BOX_LABEL} 박스 1개로 접수해요. 회수일은 평일 기준 오늘 이후 {PICKUP_MAX_DAYS}일 이내예요.\n"
        "주말·공휴일을 고르면 이유와 가까운 수거 가능일을 알려 드려요. "
        "기간으로도 접수할 수 있어요. '회수일: 12/28, 회수종료일: 1/5'(또는 '12/28부터 1/5까지')라고 보내면 "
        "평일마다 한 건씩 접수하고(하루 박스 수는 '박스'로), 휴무일은 건너뛰어요. 한 번에 "
        f"{shipping_pickup.MAX_RANGE_DAYS}일·송장 {shipping_pickup.MAX_RANGE_INVOICES}장까지예요. "
        "기간을 하루로 되돌리려면 '하루만'이라고 보내세요.\n"
        "박스규격은 극소, 극소형, 소형, 중형, 대형, 특대형 중에서 골라요. 박스 1개당 송장 1장이고, "
        f"한 번에 {shipping_pickup.MAX_BOXES}장까지예요. 상세주소(동·호수, 층)는 꼭 필요해요.\n"
        "웹에 저장해 둔 주소지는 직원 모두가 함께 써요. '본사에서 회수 신청할게'처럼 별칭으로 불러오고, "
        "'저장된 주소지 보여줘'라고 하면 목록을 알려 드려요.\n"
        "우편번호는 주소에서 찾아 보고, 못 찾으면 물어볼게요. 내용을 보여 드리면 '네'라고 보내 주세요. "
        "수거 송장번호는 접수가 끝나면 바로 알려 드려요."
    ),
    DOMAIN_OVERSEAS: (
        "[해외배송]\n"
        "해외배송 모드는 현재 준비중입니다. 지금은 웹 화면에서 접수해 주세요.\n"
        "(열리면 '해외배송 접수할게'라고 말하고 아래처럼 보내 주세요.)\n"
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
        + "\n\n[모드]\n"
        + mode_guide()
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


def _won(price: str) -> str:
    digits = re.sub(r"\D", "", price or "")
    return f"{int(digits):,}원" if digits else ""


def domestic_missing(prepared: "shipping_domestic.Prepared") -> List[str]:
    return [*prepared.missing, *missing_fields(DOMAIN_DOMESTIC, prepared.fields)]


def render_domestic_summary(prepared: "shipping_domestic.Prepared") -> str:
    fields = prepared.fields
    lines = [f"[{DOMAIN_LABELS[DOMAIN_DOMESTIC]}] 접수 내용"]
    if prepared.vendor:
        lines.append(f"• 업체: {prepared.vendor['name']}")
    for key in ("recipient_name", "recipient_phone", "zipcode", "addr1", "addr2"):
        if fields.get(key) not in (None, ""):
            lines.append(f"• {FIELD_LABELS[key]}: {fields[key]}")
    sender_lines = [
        f"• {FIELD_LABELS[key]}: {fields[key]}"
        for key in ("sender_name", "sender_phone", "sender_zipcode", "sender_addr1", "sender_addr2")
        if fields.get(key) not in (None, "")
    ]
    if sender_lines:
        lines.extend(sender_lines)
        lines.append("  (말하지 않은 보내는 분 항목은 업체에 저장된 값으로 송장에 찍혀요.)")
    else:
        lines.append("• 보내는 분: 업체 저장값 (기본)")
    goods = str(fields.get("goods_name") or "").strip()
    qty = fields.get("goods_qty")
    lines.append(f"• 품명: {goods or shipping_domestic.DEFAULT_GOODS_NAME + ' (기본)'}")
    lines.append(f"• 수량: {qty if qty else str(shipping_domestic.DEFAULT_GOODS_QTY) + ' (기본)'}")
    sheets = shipping_domestic.label_count(fields)
    if sheets > 1:
        lines.append(f"• 박스: {shipping_domestic.DEFAULT_BOX_LABEL} {sheets}개 → 송장 {sheets}장")
    else:
        lines.append(f"• 박스: {shipping_domestic.DEFAULT_BOX_LABEL} (기본)")
    if fields.get("notes"):
        lines.append(f"• {FIELD_LABELS['notes']}: {fields['notes']}")
    return "\n".join(lines)


def render_domestic_status(
    prepared: "shipping_domestic.Prepared",
    rejected: List[str],
    *,
    switched: bool = False,
) -> str:
    parts: List[str] = []
    if switched:
        parts.append(f"진행 중이던 내용은 비우고 [{DOMAIN_LABELS[DOMAIN_DOMESTIC]}] 접수를 새로 시작할게요.")
    parts.append(render_domestic_summary(prepared))
    if rejected:
        hints = [REJECT_HINTS.get(key) or f"{FIELD_LABELS[key]} 값을 다시 확인해 주세요." for key in rejected]
        parts.append("확인이 필요해요.\n" + "\n".join(f"- {hint}" for hint in hints))
    if prepared.zip_source == "address":
        parts.append("우편번호는 주소에 적힌 번호를 썼어요. 맞는지 확인해 주세요.")
    elif prepared.zip_source == "history":
        parts.append("우편번호는 같은 주소로 접수했던 기록에서 가져왔어요. 맞는지 확인해 주세요.")
    elif prepared.zip_source == "kakao":
        parts.append("우편번호는 카카오 주소 검색으로 찾았어요. 맞는지 확인해 주세요.")
    sender_zip_notes = {
        "address": "보내는 분 우편번호는 주소에 적힌 번호를 썼어요. 맞는지 확인해 주세요.",
        "history": "보내는 분 우편번호는 같은 주소로 접수했던 기록에서 가져왔어요. 맞는지 확인해 주세요.",
        "kakao": "보내는 분 우편번호는 카카오 주소 검색으로 찾았어요. 맞는지 확인해 주세요.",
    }
    if prepared.sender_zip_source in sender_zip_notes:
        parts.append(sender_zip_notes[prepared.sender_zip_source])
    parts.extend(prepared.notices)
    missing = domestic_missing(prepared)
    if missing:
        names = ", ".join(FIELD_LABELS[key] for key in missing if key not in ("zipcode", "sender_zipcode"))
        lines: List[str] = []
        if "zipcode" in missing and prepared.fields.get("addr1"):
            lines.append("우편번호를 주소에서 찾지 못했어요. 5자리 우편번호도 보내 주세요. (예: 우편번호: 06236)")
        if "sender_zipcode" in missing:
            lines.append(
                "보내는 분 우편번호를 주소에서 찾지 못했어요. 5자리 우편번호도 보내 주세요. "
                "(예: 보내는분우편번호: 06236)"
            )
        if names:
            lines.append(f"아직 필요한 정보: {names}\n이어서 보내 주세요.")
        parts.append("\n".join(lines))
    elif prepared.complete:
        parts.append(
            "이 내용으로 우체국에 접수할까요?\n"
            "맞으면 '네'라고 보내 주세요. 고칠 내용은 그대로 보내 주시면 바꿔요. '취소'라고 하면 그만둘게요."
        )
    return "\n\n".join(parts)


def render_domestic_done(fields: Dict[str, Any], result: "shipping_domestic.SubmitResult") -> str:
    count = len(result.shipment_ids) or 1
    trackings = [item for item in result.tracking_nos if item] or ([result.tracking_no] if result.tracking_no else [])
    lines = []
    if result.duplicate:
        lines.append("방금 같은 내용으로 접수된 건이 있어서 다시 접수하지 않았어요. 그 송장을 알려 드릴게요.")
    elif result.partial:
        lines.append(
            f"송장 {result.requested}장 중 {count}장만 접수됐어요. 나머지 {result.requested - count}장은 접수되지 않았어요."
        )
    else:
        lines.append("택배 접수를 마쳤어요." if count == 1 else f"택배 접수를 마쳤어요. (송장 {count}장)")
    lines.append(f"• 받는 분: {fields.get('recipient_name', '')}")
    if len(trackings) == 1:
        lines.append(f"• 송장번호: {trackings[0]}")
    elif trackings:
        lines.append("• 송장번호:")
        lines.extend(f"  {index}. {number}" for index, number in enumerate(trackings, start=1))
    price = _won(result.price)
    if price:
        lines.append(f"• 요금: {price}" if count == 1 else f"• 요금: 송장 1장당 {price}")
    lines.append("\n송장 출력은 여기서 하세요." if count == 1 else f"\n송장 {count}장을 한 번에 출력하는 링크예요.")
    lines.append(result.print_url)
    if result.print_url_signed:
        scope = "이 송장 한 건만" if count == 1 else f"이번에 접수한 송장 {count}장만"
        lines.append(
            f"(이 링크는 로그인 없이 열리고, {shipping_domestic.LABEL_LINK_HOURS}시간 안에 {scope} 볼 수 있어요.)"
        )
    else:
        lines.append("(로그인이 필요한 링크예요.)")
    if result.partial and not result.duplicate:
        lines.append(
            f"나머지 {result.requested - count}장은 접수목록에서 확인한 뒤 따로 접수해 주세요. "
            "같은 내용을 다시 보내면 중복될 수 있어서 초안은 비웠어요."
        )
    lines.append("\n접수 목록에는 '봇' 접수로 남았어요. 다른 택배는 '택배 접수할게'라고 보내 주세요.")
    return "\n".join(lines)


def render_domestic_failure(result: "shipping_domestic.SubmitResult") -> str:
    if result.uncertain:
        return (
            f"{result.message}\n"
            f"같은 내용을 바로 다시 보내지 말고, 먼저 접수목록에서 방금 건이 있는지 확인해 주세요.\n"
            f"{shipping_domestic.frontend_base()}/domestic-shipping-list\n"
            "목록에 없으면 '네'를 다시 보내 주세요. 내용은 그대로 두었어요."
        )
    return f"{result.message}\n접수는 되지 않았어요. 고칠 내용을 보내 주시거나, 그대로 다시 하려면 '네'를 보내 주세요."


def pickup_missing(prepared: "shipping_pickup.Prepared") -> List[str]:
    keys = [*prepared.missing, *missing_fields(DOMAIN_RETURN, prepared.fields)]
    return list(dict.fromkeys(keys))


def render_pickup_summary(prepared: "shipping_pickup.Prepared") -> str:
    fields = prepared.fields
    lines = [f"[{DOMAIN_LABELS[DOMAIN_RETURN]}] 접수 내용"]
    for key, label in (
        ("recipient_name", "수거지 고객"),
        ("recipient_phone", "연락처"),
        ("zipcode", "우편번호"),
        ("addr1", "주소"),
        ("addr2", "상세주소"),
    ):
        if fields.get(key) not in (None, ""):
            lines.append(f"• {label}: {fields[key]}")
    boxes = shipping_pickup.box_count(fields)
    if prepared.is_range:
        days = prepared.pickup_dates
        fmt = shipping_pickup.fmt_day
        lines.append(f"• 수거일: {fmt(days[0])} ~ {fmt(days[-1])} 중 {len(days)}일 (날짜마다 따로 접수)")
        lines.append("  " + ", ".join(fmt(day) for day in days))
    elif prepared.pickup_date:
        lines.append(f"• 수거일: {prepared.pickup_date}" + (" (기본: 다음 영업일)" if prepared.date_defaulted else ""))
    if prepared.skipped and prepared.pickup_dates:
        lines.append(
            "• 건너뛴 날: " + ", ".join(f"{shipping_pickup.fmt_day(day)} {reason}" for day, reason in prepared.skipped)
        )
    goods = str(fields.get("goods_name") or "").strip()
    lines.append(f"• 품명: {goods or shipping_pickup.DEFAULT_GOODS_NAME + ' (기본)'}")
    spec = shipping_pickup.box_spec(fields)
    size_given = bool(fields.get("box_size"))
    lines.append(
        f"• 박스 규격: {spec['label']} ({spec['weight']}kg · {spec['volume']}cm)" + ("" if size_given else " (기본)")
    )
    if prepared.is_range:
        days_n = len(prepared.pickup_dates)
        lines.append(f"• 박스 수: 하루 {boxes}개 × {days_n}일 → 수거 송장 {boxes * days_n}장")
    else:
        lines.append(f"• 박스 수: {boxes}개 → 수거 송장 {boxes}장" if boxes > 1 else "• 박스 수: 1개 (기본)")
    if fields.get("notes"):
        lines.append(f"• 수거 메모: {fields['notes']}")
    return "\n".join(lines)


def render_pickup_status(
    prepared: "shipping_pickup.Prepared",
    rejected: List[str],
    *,
    notes: Optional[List[str]] = None,
    switched: bool = False,
) -> str:
    parts: List[str] = []
    if switched:
        parts.append(f"진행 중이던 내용은 비우고 [{DOMAIN_LABELS[DOMAIN_RETURN]}] 접수를 새로 시작할게요.")
    parts.extend(notes or [])
    parts.append(render_pickup_summary(prepared))
    if rejected:
        hints = [REJECT_HINTS.get(key) or f"{FIELD_LABELS[key]} 값을 다시 확인해 주세요." for key in rejected]
        parts.append("확인이 필요해요.\n" + "\n".join(f"- {hint}" for hint in hints))
    zip_notes = {
        "address": "우편번호는 주소에 적힌 번호를 썼어요. 맞는지 확인해 주세요.",
        "history": "우편번호는 같은 주소로 접수했던 기록에서 가져왔어요. 맞는지 확인해 주세요.",
        "kakao": "우편번호는 카카오 주소 검색으로 찾았어요. 맞는지 확인해 주세요.",
    }
    if prepared.zip_source in zip_notes:
        parts.append(zip_notes[prepared.zip_source])
    parts.extend(prepared.notices)
    missing = pickup_missing(prepared)
    if missing:
        lines: List[str] = []
        if "zipcode" in missing and prepared.fields.get("addr1"):
            lines.append("우편번호를 주소에서 찾지 못했어요. 5자리 우편번호도 보내 주세요. (예: 우편번호: 06236)")
        if "addr2" in missing:
            lines.append("상세주소(동·호수, 층)를 알려 주세요. 우체국 수거에 꼭 필요해요. (예: 상세주소: 3층)")
        if "pickup_date" in missing:
            lines.append("수거일을 다시 알려 주세요. (예: 회수일: 내일 / 기간이면 회수일: 12/28, 회수종료일: 1/5)")
        shown = {"addr1": "주소(상세주소 포함)", "recipient_name": "받는 분(수거지 고객)"}
        names = ", ".join(
            shown.get(key) or FIELD_LABELS[key]
            for key in missing
            if key not in ("zipcode", "addr2", "pickup_date")
        )
        if names:
            lines.append(f"아직 필요한 정보: {names}\n이어서 보내 주세요.")
        if not any(prepared.fields.get(key) for key in ("recipient_name", "recipient_phone", "addr1")):
            lines.append(
                "이렇게 보내 주세요.\n"
                "받는분: 홍길동\n연락처: 010-1234-5678\n주소: 대구시 동구 …\n상세주소: 3층\n"
                "(선택) 회수일 / 품명 / 박스규격 / 박스 / 메모\n"
                "웹에 저장해 둔 주소지가 있으면 '본사에서 회수 신청할게'처럼 별칭만 말해도 돼요. "
                "'저장된 주소지 보여줘'라고 하면 목록을 알려 드려요."
            )
        parts.append("\n".join(lines))
    elif prepared.complete:
        parts.append(
            "이 내용으로 우체국에 회수신청을 접수할까요?\n"
            "맞으면 '네'라고 보내 주세요. 고칠 내용은 그대로 보내 주시면 바꿔요. '취소'라고 하면 그만둘게요."
        )
    return "\n\n".join(parts)


def render_saved_list(lookup: "shipping_pickup.SavedLookup") -> str:
    if lookup.status != "ok":
        return lookup.message
    items = lookup.fields.get("items") or []
    lines = ["저장된 주소지예요."]
    for item in items[: shipping_pickup.MAX_LISTED_LABELS]:
        lines.append(f"• {item['label']}: {item['recipient_name']} / {item['addr1']} {item['addr2']}".rstrip())
    if len(items) > shipping_pickup.MAX_LISTED_LABELS:
        lines.append(f"… 외 {len(items) - shipping_pickup.MAX_LISTED_LABELS}개")
    lines.append("\n별칭을 말하면 불러와요. 예: '본사에서 회수 신청할게'")
    return "\n".join(lines)


def render_pickup_range_done(fields: Dict[str, Any], result: "shipping_pickup.SubmitResult") -> str:
    fmt = shipping_pickup.fmt_day
    done_days = len(result.by_day)
    lines = []
    if result.failed_day:
        lines.append(f"{result.days_requested}일 중 {done_days}일만 접수됐어요. (송장 {len(result.tracking_nos)}장)")
    elif result.duplicate:
        lines.append("같은 수거일·연락처로 이미 접수된 건이라 새로 접수하지 않았어요. 기존 송장을 알려 드릴게요.")
    else:
        lines.append(f"회수신청 접수를 마쳤어요. ({done_days}일, 송장 {len(result.tracking_nos)}장)")
    lines.append(f"• 수거지 고객: {fields.get('recipient_name', '')}")
    lines.append("• 수거일별 송장번호:")
    for day, numbers in result.by_day.items():
        mark = " (이미 접수돼 있던 날)" if day in result.duplicate_days and not result.duplicate else ""
        lines.append(f"  {fmt(day)}: {', '.join(numbers)}{mark}")
    if result.skipped:
        lines.append("• 건너뛴 날: " + ", ".join(f"{fmt(day)} {reason}" for day, reason in result.skipped))
    price = _won(result.price)
    if price and price != "0원":
        lines.append(f"• 요금: 송장 1장당 {price}")
    if result.failed_day:
        lines.append(
            f"\n{fmt(result.failed_day)}부터는 접수되지 않았어요. {result.failed_message}\n"
            "같은 내용에서 '네'를 다시 보내면 남은 날짜만 접수해요(이미 접수된 날은 건너뛰어요). "
            "그만두려면 '취소'라고 보내 주세요."
        )
        if result.uncertain:
            lines.append(
                f"마지막 날짜는 우체국에 접수됐을 수 있어요. 먼저 접수목록에서 확인해 주세요: {shipping_pickup.web_link()}"
            )
    lines.append("\n우체국이 수거일마다 방문해서 가져가요. 상태 확인·취소는 접수목록에서 하세요.")
    lines.append(shipping_pickup.web_link())
    lines.append("\n접수목록에는 '봇' 접수로 남았어요. 방금 접수한 건을 취소하려면 '직전 접수 취소'라고 보내 주세요.")
    return "\n".join(lines)


def render_pickup_done(fields: Dict[str, Any], result: "shipping_pickup.SubmitResult") -> str:
    if result.days_requested > 1 or len(result.by_day) > 1:
        return render_pickup_range_done(fields, result)
    count = len(result.tracking_nos) or 1
    lines = []
    if result.duplicate:
        lines.append(
            "같은 수거일·연락처로 이미 접수된 회수신청이 있어서 새로 접수하지 않았어요. 기존 송장을 알려 드릴게요.\n"
            "다른 건이라면 수거일이나 연락처를 바꿔서 다시 접수해 주세요."
        )
    elif result.partial:
        lines.append(
            f"송장 {result.requested}장 중 {count}장만 접수됐어요. 나머지 {result.requested - count}장은 접수되지 않았어요."
        )
    else:
        lines.append("회수신청 접수를 마쳤어요." if count == 1 else f"회수신청 접수를 마쳤어요. (송장 {count}장)")
    lines.append(f"• 수거지 고객: {fields.get('recipient_name', '')}")
    if result.pickup_date:
        lines.append(f"• 수거일: {result.pickup_date}")
    if result.skipped:
        lines.append("• 건너뛴 날: " + ", ".join(f"{shipping_pickup.fmt_day(day)} {reason}" for day, reason in result.skipped))
    if len(result.tracking_nos) == 1:
        lines.append(f"• 수거 송장번호: {result.tracking_nos[0]}")
    elif result.tracking_nos:
        lines.append("• 수거 송장번호:")
        lines.extend(f"  {index}. {number}" for index, number in enumerate(result.tracking_nos, start=1))
    price = _won(result.price)
    if price and price != "0원":
        lines.append(f"• 요금: {price}" if count == 1 else f"• 요금: 송장 1장당 {price}")
    lines.append("\n우체국이 수거일에 방문해서 가져가요. 상태 확인·취소는 접수목록에서 하세요.")
    lines.append(shipping_pickup.web_link())
    if result.partial and not result.duplicate:
        lines.append(
            f"나머지 {result.requested - count}장은 접수목록에서 확인한 뒤 따로 접수해 주세요. "
            "같은 내용을 다시 보내면 중복될 수 있어서 초안은 비웠어요."
        )
    lines.append("\n접수목록에는 '봇' 접수로 남았어요. 다른 접수는 '회수 신청할게'처럼 보내 주세요.")
    return "\n".join(lines)


def render_pickup_failure(result: "shipping_pickup.SubmitResult") -> str:
    if result.uncertain:
        return (
            f"{result.message}\n"
            "같은 내용을 바로 다시 보내지 말고, 먼저 접수목록에서 방금 건이 있는지 확인해 주세요.\n"
            f"{shipping_pickup.web_link()}\n"
            "목록에 없으면 '네'를 다시 보내 주세요. 내용은 그대로 두었어요."
        )
    return f"{result.message}\n접수는 되지 않았어요. 고칠 내용을 보내 주시거나, 그대로 다시 하려면 '네'를 보내 주세요."


def default_clarification() -> str:
    return (
        ("어떤 업무인지 알려 주세요. 택배접수(국내출고), 회수신청 중에서 말씀해 주세요.\n" if not OVERSEAS_READY else "어떤 업무인지 알려 주세요. 택배접수(국내출고), 회수신청, 해외배송 중에서 말씀해 주세요.\n")
        + ("모드로 시작하려면 '택배모드 시작', '회수모드 시작'이라고 보내도 돼요. (해외배송은 준비중이에요.)" if not OVERSEAS_READY else "모드로 시작하려면 '택배모드 시작', '회수모드 시작', '해외모드 시작'이라고 보내도 돼요.")
    )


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
    """텍스트 한 건을 처리하고 응답 문장을 돌려준다. 전송은 호출자가 한다.

    DB·우체국에 쓰는 것은 국내출고 접수를 사용자가 '네'로 확인한 순간 하나뿐이다.
    """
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
    mode_domain = get_mode(user_id, scoped)
    context = collect_context(
        text,
        draft_domain=draft_domain if draft_domain in WORK_DOMAINS else mode_domain,
        fields=draft_fields,
    )

    reply = await _decide_reply(user_id, scoped, text, context, draft, user_name)

    mgr.remember_webhook_event(key, user_id, scoped, reply)
    return reply


async def _lookup_user_name(user_id: str) -> str:
    """접수자 이름. 웍스에서 못 가져오면 빈 값."""
    try:
        return str(await get_shipping_works_client().get_user_name(user_id) or "").strip()
    except Exception:
        logger.warning("shipping bot user name lookup failed")
        return ""


async def _domestic_progress(
    user_id: str,
    scoped: str,
    fields: Dict[str, Any],
    rejected: List[str],
    *,
    switched: bool = False,
) -> str:
    """국내출고 초안을 업체·우편번호까지 채워 저장하고, 모자라면 묻고, 다 모였으면 요약과 확인을 보여 준다."""
    prepared = await asyncio.to_thread(shipping_domestic.prepare, fields)
    missing = domestic_missing(prepared)
    save_draft(
        user_id, scoped, DOMAIN_DOMESTIC, prepared.fields, "",
        confirm=prepared.complete and not missing, missing=missing,
    )
    return render_domestic_status(prepared, rejected, switched=switched)


async def _saved_from_name(fields: Dict[str, Any]) -> Optional[Tuple[Dict[str, Any], str]]:
    """연락처·주소가 없고 이름이 저장된 주소지 별칭과 정확히 같으면 그 주소지의 값을 돌려준다.

    사용자가 목록에 보인 '별칭(등록자)'를 이름처럼 보내도 되돌려 받을 수 있게 하는 안전장치다.
    """
    name = str(fields.get("recipient_name") or "").strip()
    if not name or any(fields.get(key) for key in ("recipient_phone", "zipcode", "addr1")):
        return None
    lookup = await asyncio.to_thread(shipping_pickup.match_saved_label, name)
    if lookup is None or lookup.status != "ok":
        return None
    return dict(lookup.fields), lookup.label


async def _pickup_progress(
    user_id: str,
    scoped: str,
    fields: Dict[str, Any],
    rejected: List[str],
    *,
    notes: Optional[List[str]] = None,
    switched: bool = False,
) -> str:
    """회수신청 초안을 우편번호·상세주소·수거일까지 정리해 저장하고, 모자라면 묻고, 다 모였으면 요약과 확인을 보여 준다."""
    prepared = await asyncio.to_thread(shipping_pickup.prepare, fields)
    missing = pickup_missing(prepared)
    save_draft(
        user_id, scoped, DOMAIN_RETURN, prepared.fields, "",
        confirm=prepared.complete and not missing, missing=missing,
    )
    return render_pickup_status(prepared, rejected, notes=notes, switched=switched)


async def _confirm_pickup(
    user_id: str,
    scoped: str,
    draft: Dict[str, Any],
    user_name: Optional[str],
) -> str:
    fields: Dict[str, Any] = dict(draft.get("fields") or {})
    prepared = await asyncio.to_thread(shipping_pickup.prepare, fields)
    if pickup_missing(prepared) or not prepared.complete or not draft.get("confirm"):
        # 요약을 보여 준 적 없거나 모자란 상태에서는 접수하지 않는다. 내용을 다시 보여 주고 확인받는다.
        return await _pickup_progress(user_id, scoped, prepared.fields, [])

    actor = (user_name or "").strip() or await _lookup_user_name(user_id)
    result = await asyncio.to_thread(shipping_pickup.submit, prepared.fields, actor_name=actor)
    if not result.ok:
        return render_pickup_failure(result)
    # 기간 접수가 중간에 멈췄으면 초안을 남겨 둔다. 다시 '네'를 보내면 이미 접수된 날은 건너뛰고 남은 날만 접수한다.
    if not result.failed_day:
        clear_draft(user_id, scoped)
    if not result.duplicate:  # 이미 있던 접수를 돌려준 경우는 '직전 접수'가 아니다.
        shipping_cancel.record_last_order(user_id, scoped, shipping_cancel.KIND_PICKUP, list(result.tracking_nos))
    return render_pickup_done(prepared.fields, result)


async def _confirm(
    user_id: str,
    scoped: str,
    draft: Dict[str, Any],
    user_name: Optional[str],
) -> str:
    """'네'를 받았을 때. 국내출고만 실제로 접수하고, 나머지는 웹 화면으로 안내한다."""
    domain = draft.get("domain", DOMAIN_NONE)
    fields: Dict[str, Any] = dict(draft.get("fields") or {})
    if domain == DOMAIN_RETURN:
        return await _confirm_pickup(user_id, scoped, draft, user_name)
    if domain != DOMAIN_DOMESTIC:
        return render_confirm_not_connected(domain, fields)

    prepared = await asyncio.to_thread(shipping_domestic.prepare, fields)
    missing = domestic_missing(prepared)
    if missing or not prepared.complete or not draft.get("confirm"):
        # 요약을 보여 준 적 없거나 모자란 상태에서는 접수하지 않는다. 내용을 다시 보여 주고 확인받는다.
        return await _domestic_progress(user_id, scoped, prepared.fields, [])

    actor = (user_name or "").strip() or await _lookup_user_name(user_id)
    result = await asyncio.to_thread(
        shipping_domestic.submit, prepared.fields, works_user_id=user_id, actor_name=actor,
    )
    if not result.ok:
        return render_domestic_failure(result)
    clear_draft(user_id, scoped)
    shipping_cancel.record_last_order(user_id, scoped, shipping_cancel.KIND_DOMESTIC, list(result.shipment_ids))
    return render_domestic_done(prepared.fields, result)


def _is_last_cancel_request(compact: str, draft_domain: str) -> bool:
    if _LAST_CANCEL.match(compact):
        return True
    return compact in _LAST_CANCEL_BARE and draft_domain not in WORK_DOMAINS


async def _request_cancel_last(user_id: str, scoped: str) -> str:
    """직전 접수를 보여 주고 '네'를 기다린다. 여기서는 아무것도 취소하지 않는다."""
    last = await asyncio.to_thread(shipping_cancel.get_last, user_id, scoped)
    if not last:
        return shipping_cancel.NO_LAST
    if last["expired"]:
        await asyncio.to_thread(shipping_cancel.clear_last, user_id, scoped)
        return shipping_cancel.NO_LAST
    items = await asyncio.to_thread(shipping_cancel.load_items, last)
    if not items:
        await asyncio.to_thread(shipping_cancel.clear_last, user_id, scoped)
        return shipping_cancel.NO_LAST
    live = [item for item in items if not item.canceled]
    if not live:
        await asyncio.to_thread(shipping_cancel.clear_last, user_id, scoped)
        return "직전 접수는 이미 취소돼 있어요."
    await asyncio.to_thread(shipping_cancel.set_pending, user_id, scoped)
    return shipping_cancel.render_confirm(last["kind"], live, last["created_ts"])


async def _cancel_last_confirmed(user_id: str, scoped: str, user_name: Optional[str]) -> str:
    """'네'를 받았을 때만 부른다. 확인 시점의 접수 상태를 다시 읽어서 취소한다."""
    last = await asyncio.to_thread(shipping_cancel.get_last, user_id, scoped)
    await asyncio.to_thread(shipping_cancel.clear_pending, user_id, scoped)
    if not last or last["expired"]:
        return shipping_cancel.NO_LAST
    items = await asyncio.to_thread(shipping_cancel.load_items, last)
    if not items or all(item.canceled for item in items):
        await asyncio.to_thread(shipping_cancel.clear_last, user_id, scoped)
        return "직전 접수는 이미 취소돼 있어요."
    actor = (user_name or "").strip() or await _lookup_user_name(user_id)
    result = await asyncio.to_thread(shipping_cancel.cancel_items, last["kind"], items, actor_name=actor)
    if not result.failed:
        await asyncio.to_thread(shipping_cancel.clear_last, user_id, scoped)
    return shipping_cancel.render_result(last["kind"], result)


async def _decide_reply(
    user_id: str,
    scoped: str,
    text: str,
    context: Dict[str, Any],
    draft: Dict[str, Any],
    user_name: Optional[str] = None,
) -> str:
    draft_domain = draft.get("domain", DOMAIN_NONE)
    draft_fields: Dict[str, Any] = dict(draft.get("fields") or {})
    compact = _compact(text)

    # 1) 결정적 게이트: 결과가 명확한 명령은 GPT보다 먼저 코드가 처리한다.
    # 직전 접수 취소 확인 대기 중: '네'만 취소로 이어지고, 다른 말은 취소 요청을 거두고 평소처럼 처리한다.
    if await asyncio.to_thread(shipping_cancel.pending_active, user_id, scoped):
        if compact in _YES:
            return await _cancel_last_confirmed(user_id, scoped, user_name)
        await asyncio.to_thread(shipping_cancel.clear_pending, user_id, scoped)
        if compact in _NO or compact in _CANCEL:
            return "직전 접수는 그대로 두었어요."
    if _is_last_cancel_request(compact, draft_domain):
        return await _request_cancel_last(user_id, scoped)
    mode_command = parse_mode_command(compact)
    if mode_command:
        return apply_mode_command(user_id, scoped, mode_command, draft_domain)
    mode_domain = get_mode(user_id, scoped)
    if compact in _START:
        return greeting()
    if compact in _HELP:
        if mode_domain in WORK_DOMAINS:
            return (
                f"[{MODE_LABELS[mode_domain]}]\n{_HELP_BODY[mode_domain]}\n\n"
                "끝내려면 '모드종료', 지금 모드는 '현재모드'로 확인해요.\n\n" + mode_guide()
            )
        return render_help("all")
    if compact in _CANCEL:
        if draft_domain in WORK_DOMAINS:
            clear_draft(user_id, scoped)
            return f"{DOMAIN_LABELS[draft_domain]} 접수를 취소했어요. 처음부터 다시 시작할 수 있어요."
        return "취소할 접수가 없어요. 방금 접수한 건을 취소하려면 '직전 접수 취소'라고 보내 주세요.\n\n" + greeting()
    if draft_domain in WORK_DOMAINS and compact in _YES:
        return await _confirm(user_id, scoped, draft, user_name)
    if draft_domain in WORK_DOMAINS and compact in _NO:
        clear_draft(user_id, scoped)
        return f"{DOMAIN_LABELS[draft_domain]} 접수를 취소했어요. 처음부터 다시 시작할 수 있어요."

    if draft_domain in (DOMAIN_DOMESTIC, DOMAIN_RETURN) and compact in _NOTES_CLEAR:
        kept = {key: value for key, value in draft_fields.items() if key != "notes"}
        if draft_domain == DOMAIN_RETURN:
            return await _pickup_progress(user_id, scoped, kept, [])
        return await _domestic_progress(user_id, scoped, kept, [])
    if draft_domain == DOMAIN_RETURN and compact in _RANGE_CLEAR:
        kept = {key: value for key, value in draft_fields.items() if key != "pickup_date_end"}
        return await _pickup_progress(user_id, scoped, kept, [])
    if draft_domain == DOMAIN_DOMESTIC and compact in _SENDER_RESET:
        kept = {key: value for key, value in draft_fields.items() if key not in SENDER_FIELDS}
        return await _domestic_progress(user_id, scoped, kept, [])

    # 2) GPT 해석 (실패하면 결정적 fallback)
    intent = await interpret_or_fallback(text, context)
    if mode_domain in WORK_DOMAINS:
        bent = _bend_to_mode(intent, mode_domain, draft_domain)
        if isinstance(bent, str):
            return bent
        intent = bent
    return await _apply_intent(user_id, scoped, text, intent, draft, user_name)


async def _apply_intent(
    user_id: str,
    scoped: str,
    text: str,
    intent: ShippingIntent,
    draft: Dict[str, Any],
    user_name: Optional[str] = None,
) -> str:
    action = intent.action
    draft_domain = draft.get("domain", DOMAIN_NONE)
    draft_fields: Dict[str, Any] = dict(draft.get("fields") or {})

    if action == ACTION_HELP:
        return render_help(intent.help_topic if intent.help_topic in (*WORK_DOMAINS, "all") else "all")

    if action == ACTION_CANCEL:
        if draft_domain in WORK_DOMAINS:
            clear_draft(user_id, scoped)
            return f"{DOMAIN_LABELS[draft_domain]} 접수를 취소했어요. 처음부터 다시 시작할 수 있어요."
        return "취소할 접수가 없어요. 방금 접수한 건을 취소하려면 '직전 접수 취소'라고 보내 주세요.\n\n" + greeting()

    if action == ACTION_CONFIRM:
        if draft_domain in WORK_DOMAINS:
            return await _confirm(user_id, scoped, draft, user_name)
        return default_clarification()

    if action == ACTION_LIST_SAVED:
        lookup = await asyncio.to_thread(shipping_pickup.list_saved)
        return render_saved_list(lookup)

    if action in (ACTION_CREATE, ACTION_PROVIDE) and intent.domain == DOMAIN_OVERSEAS and not OVERSEAS_READY:
        return overseas_not_ready()  # 초안을 만들지 않는다.

    if action in (ACTION_CREATE, ACTION_PROVIDE) and intent.domain in WORK_DOMAINS:
        switched = bool(draft_domain in WORK_DOMAINS and intent.domain != draft_domain)
        if action == ACTION_CREATE and draft_domain == intent.domain and not intent.fields:
            # 같은 업무를 다시 시작하자고 말한 경우: 진행 중인 초안을 이어서 보여 준다.
            if draft_domain == DOMAIN_DOMESTIC:
                return await _domestic_progress(user_id, scoped, draft_fields, intent.rejected)
            if draft_domain == DOMAIN_RETURN:
                filled = await _saved_from_name(draft_fields)
                if filled is not None:
                    saved_fields, label = filled
                    draft_fields = {**{k: v for k, v in draft_fields.items() if k != "recipient_name"}, **saved_fields}
                    return await _pickup_progress(
                        user_id, scoped, draft_fields, intent.rejected, notes=[f"저장된 주소지 '{label}'를 불러왔어요."]
                    )
                return await _pickup_progress(user_id, scoped, draft_fields, intent.rejected)
            return render_status(draft_domain, draft_fields, intent.rejected)
        base_fields: Dict[str, Any] = {} if (switched or draft_domain not in WORK_DOMAINS) else dict(draft_fields)
        if intent.domain in (DOMAIN_DOMESTIC, DOMAIN_RETURN) and "addr1" in intent.fields and "zipcode" not in intent.fields:
            # 주소를 고쳤는데 예전 우편번호가 남아 있으면 틀린 번호로 접수된다. 다시 찾게 비운다.
            base_fields.pop("zipcode", None)
        if intent.domain == DOMAIN_DOMESTIC and "sender_addr1" in intent.fields and "sender_zipcode" not in intent.fields:
            base_fields.pop("sender_zipcode", None)
        explicit = dict(intent.fields)
        saved_fields: Dict[str, Any] = {}
        notes: List[str] = []
        wanted_label = explicit.pop("saved_label", None)
        if intent.domain == DOMAIN_RETURN and wanted_label:
            lookup = await asyncio.to_thread(shipping_pickup.load_saved, str(wanted_label))
            if lookup.status == "ok":
                saved_fields = dict(lookup.fields)
                if "addr1" in explicit:
                    # 주소를 따로 말했다면 저장된 주소지의 우편번호·주소·상세주소와 섞지 않는다.
                    for key in ("zipcode", "addr1", "addr2"):
                        saved_fields.pop(key, None)
                    notes.append(f"저장된 주소지 '{lookup.label}'의 이름·연락처만 불러왔어요. 주소는 말씀하신 대로 썼어요.")
                else:
                    notes.append(f"저장된 주소지 '{lookup.label}'를 불러왔어요.")
            else:
                notes.append(lookup.message)
        elif intent.domain == DOMAIN_RETURN and not saved_fields:
            # 별칭을 이름 칸에 넣어 보낸 경우(예: 목록에 보인 '레인디어(관리자)' 그대로). 연락처·주소가 아직 없고
            # 이름이 저장된 주소지 별칭과 정확히 같을 때만 그 주소지로 채운다.
            filled = await _saved_from_name({**base_fields, **explicit})
            if filled is not None:
                saved_fields, label = filled
                explicit.pop("recipient_name", None)
                base_fields.pop("recipient_name", None)
                notes.append(f"저장된 주소지 '{label}'를 불러왔어요.")
        merged = {**base_fields, **saved_fields, **explicit}
        if intent.domain == DOMAIN_DOMESTIC:
            return await _domestic_progress(user_id, scoped, merged, intent.rejected, switched=switched)
        if intent.domain == DOMAIN_RETURN:
            return await _pickup_progress(user_id, scoped, merged, intent.rejected, notes=notes, switched=switched)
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
