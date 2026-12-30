"""관리자용 백업 목록과 확인 후 복원."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from backend.app.api.auth import ensure_users_table
from backend.app.services import backup
from logic.db import get_connection

router = APIRouter(prefix="/backup", tags=["backup"])


class RestoreIn(BaseModel):
    key: str = Field(min_length=1)
    confirm: bool = False
    confirm_text: str = ""


def _require_admin(token: str | None) -> dict:
    if not token:
        raise HTTPException(status_code=401, detail="로그인이 필요합니다.")
    ensure_users_table()
    with get_connection() as con:
        row = con.execute(
            """SELECT u.user_id, u.nickname, u.is_admin
               FROM sessions s
               JOIN users u ON s.user_id = u.user_id
               WHERE s.token = ?""",
            (token,),
        ).fetchone()
    if not row:
        raise HTTPException(status_code=401, detail="유효하지 않은 토큰입니다.")
    if not row[2]:
        raise HTTPException(status_code=403, detail="관리자만 백업을 다룰 수 있습니다.")
    return {"user_id": row[0], "nickname": row[1], "is_admin": True}


@router.get("/status")
def backup_status(token: str | None = None):
    _require_admin(token)
    return {
        "configured": backup.backup_configured(),
        "restore_in_progress": backup.restore_in_progress(),
    }


@router.get("/list")
def backup_list(token: str | None = None):
    _require_admin(token)
    if not backup.backup_configured():
        return {"configured": False, "items": []}
    try:
        items = backup.list_backups()
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"백업 목록을 불러오지 못했습니다: {exc}") from exc
    return {"configured": True, "items": items}


@router.post("/restore")
def backup_restore(body: RestoreIn, token: str | None = None):
    actor = _require_admin(token)
    if not body.confirm or body.confirm_text.strip() != "복원":
        raise HTTPException(status_code=400, detail="복원하려면 확인 후 '복원'을 입력해야 합니다.")
    if not backup.valid_backup_key(body.key):
        raise HTTPException(status_code=400, detail="복원할 백업을 다시 선택해 주세요.")
    try:
        result = backup.restore_backup(body.key)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"복원에 실패했습니다: {exc}") from exc

    try:
        from backend.app.api.logs import add_log

        add_log(
            "데이터 복원",
            target_type="backup",
            target_id=body.key,
            target_name=body.key,
            user_nickname=actor["nickname"],
            details=f"safety={result.get('safety_key')}",
        )
    except Exception:
        pass
    return {
        "ok": True,
        "key": result["key"],
        "safety_key": result.get("safety_key"),
        "relogin": True,
    }
