"""일지 이동을 되돌릴 수 있도록 옮기기 전 행을 보관한다."""
from __future__ import annotations

import json
from datetime import datetime
from typing import Any, Optional

from fastapi import APIRouter, HTTPException, Query

from backend.app.api.logs import add_log
from logic.db import get_connection

router = APIRouter(prefix="/journal-moves", tags=["journal-moves"])

KIND_TABLE = {
    "work_log": "work_log",
    "repair_work_log": "repair_work_log",
    "defect_log": "defect_log",
}

KIND_LABEL = {
    "work_log": "작업일지",
    "repair_work_log": "수선작업일지",
    "defect_log": "불량일지",
}


def ensure_journal_move_table(con) -> None:
    con.execute(
        """CREATE TABLE IF NOT EXISTS journal_move (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            source_kind TEXT NOT NULL,
            source_id INTEGER NOT NULL,
            source_row TEXT NOT NULL,
            dest_kind TEXT NOT NULL,
            dest_id INTEGER NOT NULL,
            created_at TEXT NOT NULL,
            reverted_at TEXT
        )"""
    )


def record_journal_move(con, *, source_kind: str, source_row: dict, dest_kind: str, dest_id: int) -> int:
    ensure_journal_move_table(con)
    cur = con.execute(
        """INSERT INTO journal_move
           (source_kind, source_id, source_row, dest_kind, dest_id, created_at)
           VALUES (?, ?, ?, ?, ?, ?)""",
        (
            source_kind,
            int(source_row.get("id") or 0),
            json.dumps(source_row, ensure_ascii=False, default=str),
            dest_kind,
            int(dest_id),
            datetime.now().isoformat(),
        ),
    )
    return int(cur.lastrowid)


def attach_move_ids(logs: list[dict], dest_kind: str) -> None:
    ids = [int(log["id"]) for log in logs if log.get("id") is not None]
    if not ids:
        return
    with get_connection() as con:
        ensure_journal_move_table(con)
        marks = ",".join("?" for _ in ids)
        rows = con.execute(
            f"""SELECT dest_id, id FROM journal_move
                WHERE dest_kind = ? AND reverted_at IS NULL AND dest_id IN ({marks})
                ORDER BY id""",
            [dest_kind, *ids],
        ).fetchall()
    mapping = {int(dest): int(move_id) for dest, move_id in rows}
    for log in logs:
        if log.get("id") is None:
            continue
        move_id = mapping.get(int(log["id"]))
        if move_id:
            log["move_id"] = move_id


def _restore_row(con, table: str, snapshot: dict) -> int:
    cols = [c[1] for c in con.execute(f"PRAGMA table_info({table})").fetchall()]
    payload = {key: snapshot.get(key) for key in cols if key in snapshot}
    if "id" in payload:
        taken = con.execute(f"SELECT 1 FROM {table} WHERE id = ?", (payload["id"],)).fetchone()
        if taken:
            payload.pop("id")
    keys = list(payload.keys())
    if not keys:
        raise HTTPException(status_code=400, detail="되돌릴 내용이 없습니다.")
    names = ", ".join(f"[{key}]" for key in keys)
    marks = ", ".join("?" for _ in keys)
    cur = con.execute(
        f"INSERT INTO {table} ({names}) VALUES ({marks})",
        [payload[key] for key in keys],
    )
    return int(payload.get("id") or cur.lastrowid)


def _editor_name(token: Optional[str]) -> str:
    if not token:
        return "웹"
    with get_connection() as con:
        row = con.execute(
            "SELECT u.nickname FROM sessions s JOIN users u ON s.user_id = u.user_id WHERE s.token = ?",
            (token,),
        ).fetchone()
    return (row[0] if row and row[0] else None) or "웹"


@router.post("/{move_id}/revert")
async def revert_journal_move(move_id: int, token: Optional[str] = Query(None)):
    """이동으로 생긴 줄을 지우고 옮기기 전 일지를 다시 넣는다."""
    editor = _editor_name(token)
    with get_connection() as con:
        ensure_journal_move_table(con)
        row = con.execute("SELECT * FROM journal_move WHERE id = ?", (move_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="이동 기록을 찾을 수 없습니다.")
        cols = [c[1] for c in con.execute("PRAGMA table_info(journal_move)").fetchall()]
        move = dict(zip(cols, row))
        if move.get("reverted_at"):
            raise HTTPException(status_code=400, detail="이미 되돌린 이동입니다.")
        source_kind = move["source_kind"]
        dest_kind = move["dest_kind"]
        source_table = KIND_TABLE.get(source_kind)
        dest_table = KIND_TABLE.get(dest_kind)
        if not source_table or not dest_table:
            raise HTTPException(status_code=400, detail="되돌릴 수 없는 이동입니다.")
        dest_id = int(move["dest_id"])
        exists = con.execute(f"SELECT 1 FROM {dest_table} WHERE id = ?", (dest_id,)).fetchone()
        if not exists:
            raise HTTPException(status_code=400, detail="옮겨진 일지가 없어 되돌릴 수 없습니다.")
        snapshot: dict[str, Any] = json.loads(move["source_row"])
        restored_id = _restore_row(con, source_table, snapshot)
        con.execute(f"DELETE FROM {dest_table} WHERE id = ?", (dest_id,))
        con.execute(
            "UPDATE journal_move SET reverted_at = ? WHERE id = ?",
            (datetime.now().isoformat(), move_id),
        )
        con.commit()

    add_log(
        action_type="일지_이동되돌리기",
        target_type=source_kind,
        target_id=str(restored_id),
        target_name=KIND_LABEL.get(source_kind, source_kind),
        user_nickname=editor,
        details=f"{KIND_LABEL.get(dest_kind, dest_kind)} {dest_id} → {KIND_LABEL.get(source_kind, source_kind)} {restored_id}",
    )
    return {
        "success": True,
        "message": f"{KIND_LABEL.get(source_kind, source_kind)}로 되돌렸습니다.",
        "source_kind": source_kind,
        "source_id": restored_id,
    }
