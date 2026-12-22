"""Saved pickup recipient CRUD. Independent of pickup create."""
from __future__ import annotations

from datetime import datetime

from fastapi import HTTPException
from pydantic import BaseModel

from backend.app.api.logs import add_log
from backend.app.services.epost.fields import normalize_phone, normalize_zip
from logic.db import get_connection

from .common import KST, _get_user, ensure_pickup_tables
from .router import router


class SavedRecipientRequest(BaseModel):
    label: str
    recipient_name: str
    recipient_phone: str
    zipcode: str
    addr1: str
    addr2: str = ""


@router.get("/saved-recipients")
def list_saved_recipients(token: str):
    user = _get_user(token)
    ensure_pickup_tables()
    # 저장된 주소지는 직원 모두가 함께 쓴다(누구든 대신 접수해 줄 수 있어야 하므로). 수정·삭제만 등록자/관리자로 제한한다.
    with get_connection() as con:
        rows = con.execute(
            """
            SELECT s.id, s.label, s.recipient_name, s.recipient_phone, s.zipcode, s.addr1, s.addr2,
                   s.created_at, s.user_id, COALESCE(u.nickname, '')
            FROM saved_recipients s LEFT JOIN users u ON u.user_id = s.user_id
            ORDER BY s.label COLLATE NOCASE, s.id
            """
        ).fetchall()
    return {
        "items": [
            {
                "id": row[0],
                "label": row[1],
                "recipient_name": row[2],
                "recipient_phone": row[3],
                "zipcode": row[4],
                "addr1": row[5],
                "addr2": row[6] or "",
                "created_at": row[7],
                "owner_name": row[9],
                "mine": row[8] == user["user_id"],
                "can_edit": row[8] == user["user_id"] or user["is_admin"],
            }
            for row in rows
        ]
    }


@router.post("/saved-recipients")
def save_recipient(req: SavedRecipientRequest, token: str):
    user = _get_user(token)
    ensure_pickup_tables()
    label = (req.label or "").strip()
    if len(label) < 1:
        raise HTTPException(status_code=400, detail="라벨을 입력해주세요.")
    if len(label) > 50:
        raise HTTPException(status_code=400, detail="라벨은 50자 이하여야 합니다.")
    name = (req.recipient_name or "").strip()
    if len(name) < 1:
        raise HTTPException(status_code=400, detail="수취인 이름을 입력해주세요.")
    phone = normalize_phone(req.recipient_phone)
    if len(phone) < 9:
        raise HTTPException(status_code=400, detail="전화번호를 입력해주세요.")
    zipcode = normalize_zip(req.zipcode)
    if len(zipcode) != 5:
        raise HTTPException(status_code=400, detail="우편번호 5자리가 필요합니다.")
    addr1 = (req.addr1 or "").strip()
    if len(addr1) < 2:
        raise HTTPException(status_code=400, detail="주소를 입력해주세요.")
    addr2 = (req.addr2 or "").strip()
    created_at = datetime.now(KST).isoformat(timespec="seconds")
    with get_connection() as con:
        # 내가 이미 같은 별칭으로 저장했으면 기존 레코드 반환 (1회만 저장)
        existing = con.execute(
            "SELECT id FROM saved_recipients WHERE user_id=? AND label=?",
            (user["user_id"], label),
        ).fetchone()
        if existing:
            return {"success": True, "id": existing[0], "label": label,
                    "recipient_name": name, "recipient_phone": phone,
                    "zipcode": zipcode, "addr1": addr1, "addr2": addr2}
        # 주소지는 모두가 함께 쓰므로 다른 사람이 쓰는 별칭과는 겹치면 안 된다(봇이 별칭으로 찾는다).
        taken = con.execute(
            "SELECT 1 FROM saved_recipients WHERE label = ? COLLATE NOCASE LIMIT 1", (label,)
        ).fetchone()
        if taken:
            raise HTTPException(status_code=400, detail=f"'{label}' 별칭은 이미 다른 사용자가 사용 중입니다. 다른 별칭을 써 주세요.")
        try:
            cur = con.execute(
                """
                INSERT INTO saved_recipients (user_id, label, recipient_name, recipient_phone, zipcode, addr1, addr2, created_at)
                VALUES (?,?,?,?,?,?,?,?)
                """,
                (user["user_id"], label, name, phone, zipcode, addr1, addr2, created_at),
            )
            recipient_id = cur.lastrowid
            con.commit()
        except Exception as exc:
            if "UNIQUE constraint" in str(exc):
                row = con.execute(
                    "SELECT id FROM saved_recipients WHERE user_id=? AND label=?",
                    (user["user_id"], label),
                ).fetchone()
                if row:
                    return {"success": True, "id": row[0], "label": label,
                            "recipient_name": name, "recipient_phone": phone,
                            "zipcode": zipcode, "addr1": addr1, "addr2": addr2}
            raise
    return {
        "success": True,
        "id": recipient_id,
        "label": label,
        "recipient_name": name,
        "recipient_phone": phone,
        "zipcode": zipcode,
        "addr1": addr1,
        "addr2": addr2,
    }


@router.put("/saved-recipients/{recipient_id}")
def update_saved_recipient(recipient_id: int, req: SavedRecipientRequest, token: str):
    user = _get_user(token)
    ensure_pickup_tables()
    label = (req.label or "").strip()
    if len(label) < 1:
        raise HTTPException(status_code=400, detail="라벨을 입력해주세요.")
    if len(label) > 50:
        raise HTTPException(status_code=400, detail="라벨은 50자 이하여야 합니다.")
    name = (req.recipient_name or "").strip()
    if len(name) < 1:
        raise HTTPException(status_code=400, detail="수취인 이름을 입력해주세요.")
    phone = normalize_phone(req.recipient_phone)
    if len(phone) < 9:
        raise HTTPException(status_code=400, detail="전화번호를 입력해주세요.")
    zipcode = normalize_zip(req.zipcode)
    if len(zipcode) != 5:
        raise HTTPException(status_code=400, detail="우편번호 5자리가 필요합니다.")
    addr1 = (req.addr1 or "").strip()
    if len(addr1) < 2:
        raise HTTPException(status_code=400, detail="주소를 입력해주세요.")
    addr2 = (req.addr2 or "").strip()

    with get_connection() as con:
        row = con.execute(
            "SELECT id, user_id FROM saved_recipients WHERE id = ?",
            (recipient_id,),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="저장된 수취인을 찾을 수 없습니다.")
        if row[1] != user["user_id"] and not user["is_admin"]:
            raise HTTPException(status_code=403, detail="다른 사용자가 등록한 수취인 정보는 수정할 수 없습니다.")

        # 별칭은 모두가 함께 쓰므로 전체에서 겹치지 않아야 한다(자기 자신 제외).
        existing = con.execute(
            "SELECT id FROM saved_recipients WHERE label = ? COLLATE NOCASE AND id != ?",
            (label, recipient_id),
        ).fetchone()
        if existing:
            raise HTTPException(status_code=400, detail=f"'{label}' 라벨은 이미 사용 중입니다.")

        con.execute(
            """
            UPDATE saved_recipients
            SET label = ?, recipient_name = ?, recipient_phone = ?,
                zipcode = ?, addr1 = ?, addr2 = ?
            WHERE id = ?
            """,
            (label, name, phone, zipcode, addr1, addr2, recipient_id),
        )
        con.commit()
    add_log(
        action_type="저장된주소지 수정",
        target_type="saved_recipient",
        target_id=str(recipient_id),
        target_name=label,
        user_nickname=user["nickname"],
        details=f"{name} / {zipcode}",
    )
    return {"success": True, "id": recipient_id, "label": label}


@router.delete("/saved-recipients/{recipient_id}")
def delete_saved_recipient(recipient_id: int, token: str):
    user = _get_user(token)
    ensure_pickup_tables()
    with get_connection() as con:
        row = con.execute(
            "SELECT id, user_id FROM saved_recipients WHERE id = ?",
            (recipient_id,),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="저장된 수취인을 찾을 수 없습니다.")
        if row[1] != user["user_id"] and not user["is_admin"]:
            raise HTTPException(status_code=403, detail="다른 사용자가 등록한 수취인 정보는 삭제할 수 없습니다.")
        con.execute("DELETE FROM saved_recipients WHERE id = ?", (recipient_id,))
        con.commit()
    return {"success": True, "id": recipient_id}
