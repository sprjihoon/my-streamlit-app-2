"""
네이버 웍스 Bot Webhook API (리팩토링 버전)
───────────────────────────────────────
Function Calling 방식으로 단순화된 버전입니다.
GPT가 직접 적절한 도구를 선택하고 실행합니다.
"""

import os
import json
import logging
import traceback
from datetime import datetime
from typing import Optional, Dict, Any, List

from fastapi import APIRouter, Depends, Request, HTTPException, BackgroundTasks
from pydantic import BaseModel
import pandas as pd
from io import BytesIO

from backend.app.services import get_naver_works_client, get_ai_parser
from backend.app.services.naver_works import is_shipping_bot_id
from backend.app.services.conversation_state import get_conversation_manager
from backend.app.services.bot_mode import (
    MODE_IDLE,
    MODE_JOURNAL,
    MODE_REPAIR,
    MODE_DEFECT,
    MODE_INBOUND,
    apply_mode_command,
    get_mode,
    idle_guide,
    parse_mode_command,
    with_mode_prefix,
)
from backend.app.services.bot_nlu import (
    collect_nlu_context,
    interpret_or_fallback,
    nlu_to_mode_command,
    render_readonly_nlu,
)
from backend.app.services.bot_query import looks_like_query_read, render_query_read
from backend.app.services.repair_bot import (
    handle_user_text,
    is_image_filename,
    receive_photo,
)
from backend.app.services.bot_tools import TRUSTED_EXCEL_UPLOAD, execute_tool
from logic.db import get_connection
from backend.app.api.logs import add_log

# 로깅 설정
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

router = APIRouter(prefix="/naver-works", tags=["naver-works"])


# ═══════════════════════════════════════════════════════════════════
# 디버그 로그 저장
# ═══════════════════════════════════════════════════════════════════

_debug_logs: List[Dict[str, Any]] = []
MAX_DEBUG_LOGS = 50
MAX_DEBUG_ERROR_CHARS = 300

# 메시지 원문·봇 응답·첨부 정보는 로그에 남기지 않는다. 종류와 길이만 남겨 점검은 가능하게 둔다.
_REDACT_TEXT_KEYS = frozenset((
    "text", "reply", "message", "fileName", "file_name", "name",
    "resourceUrl", "url", "fileId", "file_id", "resourceId",
))
# 사용자·방 ID는 같은 사람·방끼리만 묶어 볼 수 있도록 짧은 해시로 바꾼다.
_PSEUDONYMIZE_KEYS = frozenset(("userId", "user_id", "channelId", "channel_id"))


def _pseudonym(value: Any) -> str:
    import hashlib

    digest = hashlib.sha256(str(value or "").encode("utf-8")).hexdigest()[:8]
    return f"#{digest}"


def redact_debug_data(data: Any) -> Any:
    """디버그 로그에 넣기 전에 원문을 가린다. 구조(키)와 길이는 남긴다."""
    if isinstance(data, dict):
        out: Dict[str, Any] = {}
        for key, value in data.items():
            if key in _REDACT_TEXT_KEYS and isinstance(value, (str, int, float)):
                out[key] = f"<redacted len={len(str(value))}>"
            elif key in _PSEUDONYMIZE_KEYS and value not in (None, ""):
                out[key] = _pseudonym(value)
            else:
                out[key] = redact_debug_data(value)
        return out
    if isinstance(data, (list, tuple)):
        return [redact_debug_data(item) for item in data]
    return data


def add_debug_log(event: str, data: Any = None, error: str = None):
    """디버그 로그 추가. 원문은 가려서 메모리와 표준 출력 로그에 같은 내용만 남긴다."""
    safe_data = redact_debug_data(data)
    safe_error = (str(error)[:MAX_DEBUG_ERROR_CHARS] if error else None)
    log_entry = {
        "timestamp": datetime.now().isoformat(),
        "event": event,
        "data": safe_data,
        "error": safe_error
    }
    _debug_logs.append(log_entry)
    if len(_debug_logs) > MAX_DEBUG_LOGS:
        _debug_logs.pop(0)
    
    if safe_error:
        logger.error(f"[{event}] {safe_error}")
    else:
        logger.info(f"[{event}] {safe_data}")


# ═══════════════════════════════════════════════════════════════════
# 점검용 엔드포인트 접근 제어
# ═══════════════════════════════════════════════════════════════════

DEBUG_SECRET_ENV = "NAVER_WORKS_DEBUG_SECRET"
DEBUG_SECRET_HEADER = "x-debug-secret"


def require_debug_access(request: Request) -> None:
    """점검용 엔드포인트는 Railway의 NAVER_WORKS_DEBUG_SECRET을 X-Debug-Secret 헤더로 보낸 요청만 연다.

    비밀값이 설정되어 있지 않으면 엔드포인트가 없는 것처럼 404로 닫는다(fail closed).
    """
    import hmac

    expected = (os.getenv(DEBUG_SECRET_ENV) or "").strip()
    if not expected:
        raise HTTPException(status_code=404, detail="Not Found")
    provided = (request.headers.get(DEBUG_SECRET_HEADER) or "").strip()
    if not hmac.compare_digest(provided.encode("utf-8"), expected.encode("utf-8")):
        raise HTTPException(status_code=403, detail="Forbidden")


# openapi.json에도 나타나지 않게 하고, 모든 점검용 라우트에 같은 인증을 건다.
_DEBUG_ROUTE = dict(include_in_schema=False, dependencies=[Depends(require_debug_access)])




async def _send_prefixed(nw_client, user_id: str, channel_id: str, text: str, channel_type: str):
    """모든 봇 응답에 모드 접두어를 한 곳에서만 붙인다."""
    mode = get_mode(user_id, channel_id)
    await nw_client.send_text_message(channel_id, with_mode_prefix(text, mode), channel_type)


EXCEL_PREFIX = "[엑셀업로드]"


def _excel_text(body: str) -> str:
    """엑셀은 모드와 무관하므로 [엑셀업로드]만 한 번 붙인다."""
    text = (body or "").strip()
    if text.startswith(EXCEL_PREFIX):
        return text
    return f"{EXCEL_PREFIX} {text}" if text else EXCEL_PREFIX


async def _send_excel(nw_client, channel_id: str, text: str, channel_type: str):
    await nw_client.send_text_message(channel_id, _excel_text(text), channel_type)


# ═══════════════════════════════════════════════════════════════════
# 메시지 처리 메인 로직
# ═══════════════════════════════════════════════════════════════════

async def process_message(
    user_id: str,
    channel_id: str,
    text: str,
    channel_type: str = "group",
    user_name: str = None,
    event_id: str = None,
):
    """
    메시지 처리 메인 로직 (Function Calling + 멀티턴 대화 방식)
    
    GPT가 직접 적절한 도구를 선택하고 실행합니다.
    불완전한 정보는 대화 상태에 저장되고, 후속 메시지에서 보완됩니다.
    """
    add_debug_log("process_message_start", {
        "user_id": user_id,
        "channel_id": channel_id,
        "text": text,
        "channel_type": channel_type
    })
    
    try:
        nw_client = get_naver_works_client()
    except Exception as e:
        add_debug_log("nw_client_error", error=str(e))
        return
    
    # 사용자 이름 조회
    if not user_name:
        try:
            user_name = await nw_client.get_user_name(user_id)
        except:
            user_name = None
    
    conv_manager = get_conversation_manager()
    if event_id:
        prior = conv_manager.get_webhook_event(event_id)
        if prior is not None:
            await _send_prefixed(nw_client, user_id, channel_id, prior or "이미 처리한 메시지입니다.", channel_type)
            return
    # NLU 컨텍스트는 현재 문장 저장 전에 읽는다. 이름은 metadata만.
    nlu_context = collect_nlu_context(user_id, channel_id, text, user_name=user_name)
    conv_manager.add_message(user_id, channel_id, "user", text)

    command = parse_mode_command(text)
    nlu = None
    if not command:
        nlu = await interpret_or_fallback(user_id, channel_id, text, context=nlu_context)
        command = nlu_to_mode_command(nlu)
        if command and command.get("action") == "start" and looks_like_query_read(text):
            command = None
    if command:
        reply = apply_mode_command(user_id, channel_id, command)
        conv_manager.add_message(user_id, channel_id, "assistant", reply)
        conv_manager.remember_webhook_event(event_id, user_id, channel_id, reply)
        await _send_prefixed(nw_client, user_id, channel_id, reply, channel_type)
        return

    readonly = render_readonly_nlu(nlu, text)
    if readonly:
        conv_manager.add_message(user_id, channel_id, "assistant", readonly)
        conv_manager.remember_webhook_event(event_id, user_id, channel_id, readonly)
        await _send_prefixed(nw_client, user_id, channel_id, readonly, channel_type)
        return

    mode = get_mode(user_id, channel_id)
    if mode == MODE_IDLE:
        if nlu and nlu.action == "unknown" and nlu.clarification:
            reply = nlu.clarification
        else:
            reply = idle_guide()
        conv_manager.add_message(user_id, channel_id, "assistant", reply)
        conv_manager.remember_webhook_event(event_id, user_id, channel_id, reply)
        await _send_prefixed(nw_client, user_id, channel_id, reply, channel_type)
        return

    if mode == MODE_REPAIR:
        try:
            reply = await handle_user_text(user_id, channel_id, text, user_name, nlu_intent=nlu)
            add_debug_log("repair_text_handled", {"reply": (reply or "")[:200]})
            if reply:
                conv_manager.add_message(user_id, channel_id, "assistant", reply)
                conv_manager.remember_webhook_event(event_id, user_id, channel_id, reply)
                await _send_prefixed(nw_client, user_id, channel_id, reply, channel_type)
            return
        except Exception as e:
            add_debug_log("repair_text_error", error=str(e))
            await _send_prefixed(nw_client, user_id, channel_id, "수선 처리 중 문제가 났어요. 다시 시도해 주세요.", channel_type)
            return

    if mode == MODE_DEFECT:
        try:
            from backend.app.services.defect_bot import handle_user_text as handle_defect_text
            reply = await handle_defect_text(user_id, channel_id, text, user_name, nlu_intent=nlu)
            add_debug_log("defect_text_handled", {"reply": (reply or "")[:200]})
            if reply:
                conv_manager.add_message(user_id, channel_id, "assistant", reply)
                conv_manager.remember_webhook_event(event_id, user_id, channel_id, reply)
                await _send_prefixed(nw_client, user_id, channel_id, reply, channel_type)
            return
        except Exception as e:
            add_debug_log("defect_text_error", error=str(e))
            await _send_prefixed(nw_client, user_id, channel_id, "불량 처리 중 문제가 났어요. 다시 시도해 주세요.", channel_type)
            return

    if mode == MODE_INBOUND:
        try:
            from backend.app.services.inbound_bot import handle_user_text as handle_inbound_text
            reply = await handle_inbound_text(user_id, channel_id, text, user_name)
            add_debug_log("inbound_text_handled", {"reply": (reply or "")[:200]})
            if reply:
                conv_manager.add_message(user_id, channel_id, "assistant", reply)
                conv_manager.remember_webhook_event(event_id, user_id, channel_id, reply)
                await _send_prefixed(nw_client, user_id, channel_id, reply, channel_type)
            return
        except Exception as e:
            add_debug_log("inbound_text_error", error=str(e))
            await _send_prefixed(nw_client, user_id, channel_id, "입고 처리 중 문제가 났어요. 다시 시도해 주세요.", channel_type)
            return

    if mode == MODE_JOURNAL:
        try:
            from backend.app.services.journal_bot import handle_user_text as handle_journal_text

            reply = await handle_journal_text(
                user_id, channel_id, text, user_name, nlu_intent=nlu, event_id=event_id,
            )
            add_debug_log("journal_text_handled", {"reply": (reply or "")[:200]})
            if reply:
                conv_manager.add_message(user_id, channel_id, "assistant", reply)
                conv_manager.remember_webhook_event(event_id, user_id, channel_id, reply)
                await _send_prefixed(nw_client, user_id, channel_id, reply, channel_type)
            return
        except Exception as e:
            add_debug_log("journal_text_error", error=str(e))
            await _send_prefixed(
                nw_client, user_id, channel_id,
                "일지 처리 중 문제가 났어요. 다시 시도해 주세요.",
                channel_type,
            )
            return

    try:
        reply = render_query_read(nlu, text, user_id, channel_id, user_name)
        add_debug_log("query_text_handled", {"reply": (reply or "")[:200]})
        conv_manager.add_message(user_id, channel_id, "assistant", reply)
        conv_manager.remember_webhook_event(event_id, user_id, channel_id, reply)
        await _send_prefixed(nw_client, user_id, channel_id, reply, channel_type)
    except Exception as e:
        add_debug_log("query_text_error", error=str(e))
        await _send_prefixed(
            nw_client, user_id, channel_id,
            "조회 중 문제가 생겼어요. 조건을 바꿔 다시 요청해주세요.",
            channel_type,
        )


async def process_excel_upload(
    user_id: str,
    channel_id: str,
    file_url: str,
    file_name: str,
    channel_type: str
):
    """엑셀 파일 업로드 처리. 저장 경로는 기존과 같고 응답만 [엑셀업로드]를 붙인다."""
    import httpx
    
    add_debug_log("excel_upload_start", {"file_name": file_name})
    
    try:
        nw_client = get_naver_works_client()
        
        await _send_excel(nw_client, channel_id, f"📊 '{file_name}' 처리 중...", channel_type)
        
        # 파일 다운로드
        token = await nw_client._get_access_token()
        async with httpx.AsyncClient(timeout=30.0) as client:
            headers = {"Authorization": f"Bearer {token}"}
            response = await client.get(file_url, headers=headers)
            
            if response.status_code != 200:
                await _send_excel(
                    nw_client,
                    channel_id,
                    f"❌ 파일 다운로드 실패 (상태: {response.status_code})",
                    channel_type,
                )
                return
        
        # 엑셀 읽기
        df = pd.read_excel(BytesIO(response.content))
        
        # 필수 컬럼 확인
        required_cols = ["날짜", "업체명", "분류", "단가"]
        missing_cols = [c for c in required_cols if c not in df.columns]
        
        if missing_cols:
            await _send_excel(
                nw_client,
                channel_id,
                f"❌ 필수 컬럼 누락: {', '.join(missing_cols)}",
                channel_type,
            )
            return
        
        # 데이터 처리
        saved_count = 0
        failed_count = 0
        total_amount = 0
        user_name = await nw_client.get_user_name(user_id) if user_id else None
        
        for _, row in df.iterrows():
            try:
                날짜 = row.get("날짜")
                if pd.isna(날짜):
                    continue
                
                if hasattr(날짜, 'strftime'):
                    날짜 = 날짜.strftime("%Y-%m-%d")
                else:
                    날짜 = str(날짜)[:10]
                
                업체명 = str(row.get("업체명", "")).strip()
                분류 = str(row.get("분류", "")).strip()
                단가 = int(row.get("단가", 0) or 0)
                수량 = int(row.get("수량", 1) or 1)
                비고 = str(row.get("비고", "") or row.get("비고1", "") or "")
                
                if not 업체명 or not 분류:
                    continue
                
                합계 = 단가 * 수량
                
                # 저장
                result = execute_tool(
                    "save_work_log",
                    {
                        "vendor": 업체명,
                        "work_type": 분류,
                        "unit_price": 단가,
                        "qty": 수량,
                        "date": 날짜,
                        "remark": f"[엑셀] {비고}".strip()
                    },
                    user_id,
                    user_name,
                    trusted_source=TRUSTED_EXCEL_UPLOAD,
                )
                
                if result.get("success"):
                    saved_count += 1
                    total_amount += 합계
                else:
                    failed_count += 1
            
            except Exception as e:
                failed_count += 1
                add_debug_log("excel_row_error", error=str(e))
        
        if saved_count == 0 and failed_count > 0:
            status = "❌ 엑셀 업로드 전체 실패"
        elif failed_count > 0:
            status = "⚠️ 엑셀 업로드 일부 실패"
        else:
            status = "📊 엑셀 업로드 완료"
        result_msg = f"{status}\n━━━━━━━━━━━━━━━━━━━━\n\n"
        result_msg += f"📎 파일: {file_name}\n"
        result_msg += f"✅ 저장: {saved_count}건\n"
        if failed_count:
            result_msg += f"❌ 실패: {failed_count}건\n"
        result_msg += f"💰 합계: {total_amount:,}원"
        
        await _send_excel(nw_client, channel_id, result_msg, channel_type)
    
    except Exception as e:
        add_debug_log("excel_upload_error", error=str(e))
        try:
            nw_client = get_naver_works_client()
            await _send_excel(nw_client, channel_id, f"❌ 엑셀 처리 오류: {str(e)}", channel_type)
        except:
            pass


async def process_image_upload(
    user_id: str,
    channel_id: str,
    channel_type: str,
    file_url: Optional[str],
    file_id: Optional[str],
    file_name: str,
    event_id: Optional[str] = None,
):
    """수선/불량용 사진 수신 → 해당 모드에서만 처리한다."""
    add_debug_log("repair_image_start", {"file_name": file_name, "has_url": bool(file_url), "file_id": file_id})
    try:
        nw_client = get_naver_works_client()
        current_mode = get_mode(user_id, channel_id)
        if current_mode not in (MODE_REPAIR, MODE_DEFECT, MODE_INBOUND):
            await _send_prefixed(
                nw_client, user_id, channel_id,
                "사진은 수선모드, 불량모드, 또는 입고모드에서만 받아요. 해당 모드를 먼저 시작해주세요.",
                channel_type,
            )
            return
        user_name = None
        try:
            user_name = await nw_client.get_user_name(user_id)
        except Exception:
            pass
        data = None
        last_error = None
        # 이미지는 fileId가 정식 경로. resourceUrl이 있으면 보조로 쓴다.
        if file_id:
            try:
                data = await nw_client.download_attachment(file_id)
            except Exception as e:
                last_error = e
                add_debug_log("repair_image_fileid_fail", {"file_id": file_id, "error": str(e)})
        if data is None and file_url:
            try:
                data = await nw_client.download_url(file_url)
            except Exception as e:
                last_error = e
                add_debug_log("repair_image_url_fail", {"error": str(e)})
        if data is None:
            await _send_prefixed(nw_client, user_id, channel_id, "사진을 받지 못했어요. 다시 보내주세요.", channel_type)
            return

        async def send_fn(ch_id, msg, ch_type="group"):
            await _send_prefixed(nw_client, user_id, ch_id, msg, ch_type)

        event_key = ":".join(part for part in ((event_id or "").strip(), (file_id or "").strip()) if part) or None
        # 입고모드: 장끼 이미지 처리
        if current_mode == MODE_INBOUND:
            from backend.app.services.inbound_bot import handle_image as handle_inbound_image, pending_is_inbound
            if pending_is_inbound(user_id, channel_id):
                reply = await handle_inbound_image(
                    user_id=user_id,
                    channel_id=channel_id,
                    image_data=data,
                    filename=file_name or "janggi.jpg",
                    user_name=user_name,
                )
                if reply:
                    await _send_prefixed(nw_client, user_id, channel_id, reply, channel_type)
                # reply가 None이면 현재 단계에서 사진이 불필요 → 별도 안내 없음
            else:
                await _send_prefixed(nw_client, user_id, channel_id, "입고모드에서 장끼 사진을 받으려면 먼저 `입고`를 입력해 화주사를 설정해주세요.", channel_type)
            return

        await receive_photo(
            user_id=user_id,
            channel_id=channel_id,
            channel_type=channel_type,
            data=data,
            name=file_name or "photo.jpg",
            user_name=user_name,
            send_fn=send_fn,
            event_key=event_key,
        )
    except Exception as e:
        add_debug_log("repair_image_error", error=str(e))
        try:
            nw_client = get_naver_works_client()
            await _send_prefixed(
                nw_client, user_id, channel_id,
                "❌ 사진을 받지 못했어요. 바코드와 사진을 다시 보내주세요.",
                channel_type,
            )
        except Exception:
            pass


async def send_welcome_message(channel_id: str):
    """봇 초대 시 환영 메시지"""
    try:
        nw_client = get_naver_works_client()
        
        welcome_msg = (
            "👋 안녕하세요! 작업일지봇입니다!\n\n"
            "먼저 모드를 선택해주세요.\n"
            "• 일지모드 시작\n"
            "• 수선모드 시작\n"
            "• 조회모드 시작\n"
            "• 모드 종료 / 현재 모드 / 기능설명"
        )
        
        await nw_client.send_text_message(channel_id, welcome_msg, "group")
        add_debug_log("welcome_message_sent", {"channel_id": channel_id})
    
    except Exception as e:
        add_debug_log("welcome_message_error", error=str(e))


# ═══════════════════════════════════════════════════════════════════
# API Endpoints
# ═══════════════════════════════════════════════════════════════════

@router.post("/webhook")
async def naver_works_webhook(
    request: Request,
    background_tasks: BackgroundTasks
):
    """네이버 웍스 Bot Webhook 엔드포인트"""
    body = await request.body()

    # 같은 콜백 URL을 여러 봇이 쓴다. X-WORKS-BotId가 배송봇이면 배송봇 처리로 분리한다.
    # 배송봇 본문에는 받는 분 연락처·주소가 있으므로 공개 debug-logs에는 본문을 남기지 않는다.
    # 헤더가 없거나 다른 봇이면 아래 기존 작업일지봇 흐름이 그대로 실행된다.
    if is_shipping_bot_id(request.headers.get("x-works-botid")):
        from backend.app.services.shipping_bot import handle_shipping_webhook

        add_debug_log("shipping_webhook_received", {"body_length": len(body)})
        try:
            shipping_payload = json.loads(body)
        except json.JSONDecodeError:
            raise HTTPException(status_code=400, detail="Invalid JSON")
        return await handle_shipping_webhook(shipping_payload, body, request.headers, background_tasks)

    add_debug_log("webhook_received", {"body_length": len(body)})
    
    try:
        payload = json.loads(body)
        add_debug_log("webhook_payload", payload)
    except json.JSONDecodeError as e:
        add_debug_log("webhook_json_error", error=str(e))
        raise HTTPException(status_code=400, detail="Invalid JSON")

    event_type = payload.get("type")
    
    # URL 검증
    if event_type == "url_verification":
        return {"type": "url_verification"}
    
    # 봇 초대
    if event_type == "join":
        source = payload.get("source", {})
        channel_id = source.get("channelId", "")
        if channel_id:
            background_tasks.add_task(send_welcome_message, channel_id)
        return {"status": "ok"}
    
    # 메시지 이벤트
    if event_type == "message":
        source = payload.get("source", {})
        content = payload.get("content", {})
        
        user_id = source.get("userId", "")
        channel_id = source.get("channelId", "")
        channel_type = "group" if channel_id else "user"
        if not channel_id:
            channel_id = user_id
        
        content_type = content.get("type", "")
        
        if content_type == "text":
            text = content.get("text", "")
            if text:
                event_id = str(payload.get("eventId") or payload.get("id") or "")
                background_tasks.add_task(
                    process_message,
                    user_id, channel_id, text, channel_type, None, event_id,
                )
        
        elif content_type in ("file", "image"):
            file_info = content.get("file") or {}
            file_name = file_info.get("name") or content.get("fileName") or "photo.jpg"
            file_url = file_info.get("resourceUrl") or content.get("resourceUrl") or ""
            file_id = (
                file_info.get("fileId")
                or content.get("fileId")
                or content.get("resourceId")
                or ""
            )

            if content_type == "image" or is_image_filename(file_name):
                event_id = str(payload.get("eventId") or payload.get("id") or "")
                background_tasks.add_task(
                    process_image_upload,
                    user_id, channel_id, channel_type, file_url, file_id, file_name, event_id,
                )
            elif file_name.endswith((".xlsx", ".xls")):
                background_tasks.add_task(
                    process_excel_upload,
                    user_id, channel_id, file_url, file_name, channel_type
                )
            else:
                nw_client = get_naver_works_client()
                background_tasks.add_task(
                    nw_client.send_text_message,
                    channel_id,
                    f"📎 파일 수신: {file_name}\n\n📊 엑셀(.xlsx) 또는 수선 사진 2장 이상을 보내주세요.",
                    channel_type
                )
    
    return {"status": "ok"}


class RepairBotTestBody(BaseModel):
    user_id: str = "repair-test"
    channel_id: str = "repair-test"
    text: Optional[str] = None
    barcode: Optional[str] = None
    user_name: Optional[str] = "테스트"


@router.post("/test-repair", **_DEBUG_ROUTE)
async def test_repair_flow(data: RepairBotTestBody):
    """로컬에서 수선 봇 텍스트/바코드 흐름을 확인한다."""
    from backend.app.services.repair_bot import (
        BufferedPhoto,
        finalize_photo_set,
        handle_user_text,
    )
    replies = []
    if data.text:
        replies.append(await handle_user_text(data.user_id, data.channel_id, data.text, data.user_name))
    if data.barcode:
        dummy = b"\xff\xd8\xff\xd9"
        photos = [
            BufferedPhoto(data=dummy, name="barcode.jpg"),
            BufferedPhoto(data=dummy, name="before.jpg"),
            BufferedPhoto(data=dummy, name="after.jpg"),
        ]
        replies.append(await finalize_photo_set(
            user_id=data.user_id,
            channel_id=data.channel_id,
            photos=photos,
            user_name=data.user_name,
            classified={
                "barcode": data.barcode,
                "barcode_index": 0,
                "before_index": 1,
                "after_index": 2,
                "decoded": [(data.barcode, 0.9), None, None],
                "ambiguous": False,
                "hit_count": 1,
            },
        ))
    return {"replies": replies}


@router.get("/health")
async def webhook_health():
    """상태 확인"""
    return {
        "status": "healthy",
        "service": "naver-works-webhook",
        "timestamp": datetime.now().isoformat()
    }


@router.get("/test", **_DEBUG_ROUTE)
async def test_bot():
    """봇 설정 테스트"""
    try:
        nw_client = get_naver_works_client()
        
        return {
            "status": "ok",
            "domain_id": nw_client.domain_id,
            "bot_id": nw_client.bot_id,
            "client_id": nw_client.client_id,
            "openai_key_set": bool(os.getenv("OPENAI_API_KEY")),
        }
    except Exception as e:
        return {
            "status": "error",
            "error": str(e),
            "traceback": traceback.format_exc()
        }


@router.get("/debug-logs", **_DEBUG_ROUTE)
async def get_debug_logs():
    """디버그 로그 조회"""
    return {
        "count": len(_debug_logs),
        "logs": _debug_logs
    }


@router.delete("/debug-logs", **_DEBUG_ROUTE)
async def clear_debug_logs():
    """디버그 로그 초기화"""
    global _debug_logs
    _debug_logs = []
    return {"status": "cleared"}


@router.post("/test-send", **_DEBUG_ROUTE)
async def test_send_message(channel_id: str, message: str = "테스트 메시지입니다"):
    """테스트 메시지 전송"""
    try:
        nw_client = get_naver_works_client()
        result = await nw_client.send_text_message(channel_id, message, "group")
        return {"status": "ok", "result": result}
    except Exception as e:
        return {"status": "error", "error": str(e)}


@router.get("/test-token", **_DEBUG_ROUTE)
async def test_token():
    """액세스 토큰 발급 테스트"""
    try:
        nw_client = get_naver_works_client()
        token = await nw_client._get_access_token()
        return {
            "status": "ok",
            "token_received": bool(token),
            "token_length": len(token) if token else 0
        }
    except Exception as e:
        return {"status": "error", "error": str(e)}
