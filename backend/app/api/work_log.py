"""
backend/app/api/work_log.py - 작업일지 API
───────────────────────────────────────
봇 또는 엑셀로 입력된 작업일지를 관리합니다.
"""

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel
from typing import List, Optional
from datetime import datetime
import pandas as pd

from logic.db import get_connection
from backend.app.api.logs import add_log

router = APIRouter(prefix="/work-log", tags=["work-log"])


def _editor_name(token: Optional[str]) -> str:
    if not token:
        return "웹"
    with get_connection() as con:
        row = con.execute(
            "SELECT u.nickname FROM sessions s JOIN users u ON s.user_id = u.user_id WHERE s.token = ?",
            (token,),
        ).fetchone()
    return (row[0] if row and row[0] else None) or "웹"


# ─────────────────────────────────────
# Pydantic Models
# ─────────────────────────────────────

class WorkLogCreate(BaseModel):
    """작업일지 생성 모델"""
    날짜: str
    업체명: str
    분류: str
    단가: int
    수량: int = 1
    비고1: Optional[str] = None
    작성자: Optional[str] = None
    출처: str = "manual"  # 'bot', 'excel', 'manual'
    works_user_id: Optional[str] = None


class MoveWorkLogToRepair(BaseModel):
    """작업일지를 수선일지로 옮길 때 제품바코드에서 고른 정보."""
    바코드: Optional[str] = None
    제품명: Optional[str] = None
    불량명: Optional[str] = None


class WorkLogUpdate(BaseModel):
    """작업일지 수정 모델"""
    날짜: Optional[str] = None
    업체명: Optional[str] = None
    분류: Optional[str] = None
    단가: Optional[int] = None
    수량: Optional[int] = None
    비고1: Optional[str] = None


class WorkLogResponse(BaseModel):
    """작업일지 응답 모델"""
    id: int
    날짜: Optional[str]
    업체명: Optional[str]
    분류: Optional[str]
    단가: Optional[int]
    수량: Optional[int]
    합계: Optional[int]
    비고1: Optional[str]
    작성자: Optional[str]
    저장시간: Optional[str]
    출처: Optional[str]
    수정자: Optional[str] = None
    수정시간: Optional[str] = None


# ─────────────────────────────────────
# Helper Functions
# ─────────────────────────────────────

def ensure_work_log_columns():
    """work_log 테이블에 새 컬럼 추가 (기존 데이터 보존)"""
    with get_connection() as con:
        # 테이블 존재 확인
        table_exists = con.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='work_log'"
        ).fetchone()
        
        if not table_exists:
            return
        
        # 기존 컬럼 확인
        existing_cols = [c[1] for c in con.execute("PRAGMA table_info(work_log);")]
        
        # 새 컬럼 추가
        new_cols = [
            ("작성자", "TEXT"),
            ("저장시간", "TIMESTAMP"),
            ("출처", "TEXT"),
            ("works_user_id", "TEXT"),
            ("수정자", "TEXT"),
            ("수정시간", "TIMESTAMP"),
        ]
        
        for col, coltype in new_cols:
            if col not in existing_cols:
                try:
                    con.execute(f"ALTER TABLE work_log ADD COLUMN [{col}] {coltype};")
                except Exception:
                    pass
        
        con.commit()


def _work_log_where(
    period_from: Optional[str] = None,
    period_to: Optional[str] = None,
    vendor: Optional[str] = None,
    work_type: Optional[str] = None,
    author: Optional[str] = None,
    source: Optional[str] = None,
) -> tuple[str, list]:
    """목록 조회와 엑셀 내보내기가 같은 검색 조건을 쓰도록 한곳에서 만든다."""
    clauses = ["1=1"]
    params: list = []
    if period_from:
        clauses.append("날짜 >= ?")
        params.append(period_from)
    if period_to:
        clauses.append("날짜 <= ?")
        params.append(period_to)
    if vendor:
        clauses.append("업체명 LIKE ?")
        params.append(f"%{vendor}%")
    if work_type:
        clauses.append("분류 LIKE ?")
        params.append(f"%{work_type}%")
    if author:
        clauses.append("작성자 LIKE ?")
        params.append(f"%{author}%")
    if source:
        clauses.append("출처 = ?")
        params.append(source)
    return "WHERE " + " AND ".join(clauses), params


# ─────────────────────────────────────
# API Endpoints
# ─────────────────────────────────────

@router.get("")
@router.get("/")
async def get_work_logs(
    period_from: Optional[str] = None,
    period_to: Optional[str] = None,
    vendor: Optional[str] = None,
    work_type: Optional[str] = None,
    author: Optional[str] = None,
    source: Optional[str] = None,
    limit: int = Query(default=500, le=2000),
    offset: int = 0,
):
    """
    작업일지 목록 조회
    
    Args:
        period_from: 시작일 (YYYY-MM-DD)
        period_to: 종료일 (YYYY-MM-DD)
        vendor: 업체명 필터
        work_type: 작업 종류 필터
        author: 작성자 필터
        source: 출처 필터 ('bot', 'excel', 'manual')
        limit: 조회 건수 제한
        offset: 오프셋
    """
    ensure_work_log_columns()
    where, where_params = _work_log_where(
        period_from, period_to, vendor, work_type, author, source
    )
    
    with get_connection() as con:
        query = (
            f"SELECT * FROM work_log {where} "
            "ORDER BY COALESCE(저장시간, 날짜) DESC LIMIT ? OFFSET ?"
        )
        df = pd.read_sql(query, con, params=[*where_params, limit, offset])
        total = con.execute(
            f"SELECT COUNT(*) FROM work_log {where}", where_params
        ).fetchone()[0]
        
        # 필터 옵션들
        vendors = pd.read_sql(
            "SELECT DISTINCT 업체명 FROM work_log WHERE 업체명 IS NOT NULL ORDER BY 업체명", con
        )['업체명'].tolist()
        
        work_types = pd.read_sql(
            "SELECT DISTINCT 분류 FROM work_log WHERE 분류 IS NOT NULL ORDER BY 분류", con
        )['분류'].tolist()
        
        authors = pd.read_sql(
            "SELECT DISTINCT 작성자 FROM work_log WHERE 작성자 IS NOT NULL ORDER BY 작성자", con
        )['작성자'].tolist()
    
    # 응답 구성
    logs = []
    for _, row in df.iterrows():
        logs.append({
            "id": int(row['id']) if 'id' in row else None,
            "날짜": row.get('날짜'),
            "업체명": row.get('업체명'),
            "분류": row.get('분류'),
            "단가": int(row['단가']) if pd.notna(row.get('단가')) else None,
            "수량": int(row['수량']) if pd.notna(row.get('수량')) else None,
            "합계": int(row['합계']) if pd.notna(row.get('합계')) else None,
            "비고1": row.get('비고1') if pd.notna(row.get('비고1')) else None,
            "작성자": row.get('작성자') if pd.notna(row.get('작성자')) else None,
            "저장시간": str(row['저장시간']) if pd.notna(row.get('저장시간')) else None,
            "출처": row.get('출처') if pd.notna(row.get('출처')) else None,
            "수정자": row.get('수정자') if pd.notna(row.get('수정자')) else None,
            "수정시간": str(row['수정시간']) if pd.notna(row.get('수정시간')) else None,
        })

    from backend.app.services.journal_move import attach_move_ids
    attach_move_ids(logs, "work_log")

    return {
        "logs": logs,
        "total": total,
        "filters": {
            "vendors": vendors,
            "work_types": work_types,
            "authors": authors,
            "sources": ["bot", "excel", "manual"],
        }
    }


@router.get("/stats")
async def get_work_log_stats(
    period_from: Optional[str] = None,
    period_to: Optional[str] = None,
):
    """작업일지 통계"""
    ensure_work_log_columns()
    
    with get_connection() as con:
        # 기간 조건
        where = "WHERE 1=1"
        params = []
        if period_from:
            where += " AND 날짜 >= ?"
            params.append(period_from)
        if period_to:
            where += " AND 날짜 <= ?"
            params.append(period_to)
        
        # 전체 건수
        total = con.execute(f"SELECT COUNT(*) FROM work_log {where}", params).fetchone()[0]
        
        # 전체 금액
        total_amount = con.execute(
            f"SELECT COALESCE(SUM(합계), 0) FROM work_log {where}", params
        ).fetchone()[0]
        
        # 오늘 건수
        today = con.execute(
            f"SELECT COUNT(*) FROM work_log {where} AND 날짜 = date('now')", params
        ).fetchone()[0]
        
        # 업체별 통계
        by_vendor = pd.read_sql(
            f"""SELECT 업체명, COUNT(*) as count, SUM(합계) as total_amount 
                FROM work_log {where} AND 업체명 IS NOT NULL
                GROUP BY 업체명 ORDER BY total_amount DESC LIMIT 10""",
            con, params=params
        ).to_dict(orient='records')
        
        # 작업 종류별 통계
        by_work_type = pd.read_sql(
            f"""SELECT 분류, COUNT(*) as count, SUM(합계) as total_amount 
                FROM work_log {where} AND 분류 IS NOT NULL
                GROUP BY 분류 ORDER BY total_amount DESC LIMIT 10""",
            con, params=params
        ).to_dict(orient='records')
        
        # 출처별 통계
        by_source = pd.read_sql(
            f"""SELECT COALESCE(출처, 'unknown') as 출처, COUNT(*) as count 
                FROM work_log {where}
                GROUP BY 출처 ORDER BY count DESC""",
            con, params=params
        ).to_dict(orient='records')
    
    return {
        "total": total,
        "total_amount": int(total_amount) if total_amount else 0,
        "today": today,
        "by_vendor": by_vendor,
        "by_work_type": by_work_type,
        "by_source": by_source,
    }


@router.post("")
async def create_work_log(log: WorkLogCreate):
    """작업일지 생성"""
    ensure_work_log_columns()
    
    합계 = log.단가 * log.수량
    저장시간 = datetime.now().isoformat()
    
    with get_connection() as con:
        cursor = con.execute(
            """INSERT INTO work_log 
               (날짜, 업체명, 분류, 단가, 수량, 합계, 비고1, 작성자, 저장시간, 출처, works_user_id)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (log.날짜, log.업체명, log.분류, log.단가, log.수량, 합계, 
             log.비고1, log.작성자, 저장시간, log.출처, log.works_user_id)
        )
        con.commit()
        log_id = cursor.lastrowid
    
    # 활동 로그 기록
    출처_label = {"bot": "봇", "excel": "엑셀", "manual": "수동"}.get(log.출처, log.출처)
    add_log(
        action_type="작업일지_생성",
        target_type="work_log",
        target_id=str(log_id),
        target_name=f"{log.업체명} {log.분류}",
        user_nickname=log.작성자 or "시스템",
        details=f"날짜: {log.날짜}, 합계: {합계:,}원 ({출처_label})"
    )
    
    return {
        "success": True,
        "id": log_id,
        "message": "작업일지가 저장되었습니다."
    }


@router.put("/{log_id}")
async def update_work_log(log_id: int, log: WorkLogUpdate, token: Optional[str] = Query(None)):
    """작업일지 수정"""
    ensure_work_log_columns()
    
    with get_connection() as con:
        # 기존 레코드 확인
        existing = con.execute(
            "SELECT * FROM work_log WHERE id = ?", (log_id,)
        ).fetchone()
        
        if not existing:
            raise HTTPException(status_code=404, detail="작업일지를 찾을 수 없습니다.")
        
        # 컬럼 정보 가져오기 (수정 전 데이터 기록용)
        cols = [c[0] for c in con.execute("PRAGMA table_info(work_log);").fetchall()]
        existing_data = dict(zip(cols, existing))
        
        # 업데이트할 필드 구성
        update_fields = []
        params = []
        changed_fields = []
        
        if log.날짜 is not None:
            update_fields.append("날짜 = ?")
            params.append(log.날짜)
            changed_fields.append(f"날짜: {existing_data.get('날짜')} → {log.날짜}")
        
        if log.업체명 is not None:
            update_fields.append("업체명 = ?")
            params.append(log.업체명)
            changed_fields.append(f"업체명: {existing_data.get('업체명')} → {log.업체명}")
        
        if log.분류 is not None:
            update_fields.append("분류 = ?")
            params.append(log.분류)
            changed_fields.append(f"분류: {existing_data.get('분류')} → {log.분류}")
        
        if log.단가 is not None:
            update_fields.append("단가 = ?")
            params.append(log.단가)
            old_단가 = existing_data.get('단가')
            old_str = f"{old_단가:,}원" if old_단가 is not None else "-"
            changed_fields.append(f"단가: {old_str} → {log.단가:,}원")
        
        if log.수량 is not None:
            update_fields.append("수량 = ?")
            params.append(log.수량)
            changed_fields.append(f"수량: {existing_data.get('수량')} → {log.수량}")
        
        if log.비고1 is not None:
            update_fields.append("비고1 = ?")
            params.append(log.비고1)
        
        # 합계 재계산
        if log.단가 is not None or log.수량 is not None:
            new_단가 = log.단가 if log.단가 is not None else existing_data.get('단가', 0)
            new_수량 = log.수량 if log.수량 is not None else existing_data.get('수량', 1)
            update_fields.append("합계 = ?")
            params.append(new_단가 * new_수량)
        
        if not update_fields:
            raise HTTPException(status_code=400, detail="수정할 내용이 없습니다.")

        editor = _editor_name(token)
        edited_at = datetime.now().isoformat()
        update_fields.append("수정자 = ?")
        params.append(editor)
        update_fields.append("수정시간 = ?")
        params.append(edited_at)
        
        params.append(log_id)
        query = f"UPDATE work_log SET {', '.join(update_fields)} WHERE id = ?"
        con.execute(query, params)
        con.commit()
    
    # 활동 로그 기록
    add_log(
        action_type="작업일지_수정",
        target_type="work_log",
        target_id=str(log_id),
        target_name=f"{log.업체명 or existing_data.get('업체명')} {log.분류 or existing_data.get('분류')}",
        user_nickname=editor,
        details=", ".join(changed_fields) if changed_fields else "수정됨"
    )
    
    return {"success": True, "message": "작업일지가 수정되었습니다."}


# ─────────────────────────────────────
# DB 정리 (관리자용) - /{log_id} 보다 반드시 앞에 위치해야 함
# ─────────────────────────────────────

@router.delete("/cleanup-null")
async def cleanup_null_worklog():
    """업체명 또는 날짜가 없는 work_log 행 일괄 삭제."""
    with get_connection() as con:
        cols = [c[1] for c in con.execute("PRAGMA table_info(work_log)")]
        if "업체명" not in cols or "날짜" not in cols:
            raise HTTPException(status_code=400, detail="work_log 테이블 구조 오류")

        before = con.execute("SELECT COUNT(*) FROM work_log").fetchone()[0]
        con.execute(
            "DELETE FROM work_log WHERE [업체명] IS NULL OR TRIM([업체명]) = '' OR [날짜] IS NULL OR TRIM([날짜]) = ''"
        )
        con.commit()
        after = con.execute("SELECT COUNT(*) FROM work_log").fetchone()[0]

    deleted = before - after
    return {"deleted": deleted, "before": before, "after": after}


@router.delete("/cleanup-uploads")
async def cleanup_null_uploads():
    """work_log 관련 업로드 기록 전체 삭제 (재업로드 허용용)."""
    with get_connection() as con:
        con.execute("CREATE TABLE IF NOT EXISTS uploads (filename TEXT)")
        before = con.execute(
            "SELECT COUNT(*) FROM uploads WHERE table_name='work_log'"
        ).fetchone()[0]
        con.execute("DELETE FROM uploads WHERE table_name='work_log'")
        con.commit()

    return {"deleted": before, "message": "work_log 업로드 기록 삭제 완료. 이제 같은 파일 재업로드 가능."}


def _catalog_match(con, query: str) -> tuple[Optional[dict], list]:
    """바코드는 정확히, 제품명은 하나만 같을 때 매칭한다. 여러 개면 후보만 돌려준다."""
    from backend.app.api.repair_log.common import _lookup_barcode

    text = (query or "").strip()
    if not text:
        return None, []
    exact = _lookup_barcode(con, text)
    if exact:
        return exact, []
    like = f"%{text}%"
    rows = con.execute(
        """SELECT 바코드 FROM repair_barcode
           WHERE IFNULL(바코드,'') LIKE ?
              OR IFNULL(제품명,'') LIKE ?
              OR IFNULL(상품명,'') LIKE ?
              OR IFNULL(공급처상품명,'') LIKE ?
              OR IFNULL(옵션,'') LIKE ?
           ORDER BY 저장시간 DESC, 바코드
           LIMIT 8""",
        (like, like, like, like, like),
    ).fetchall()
    found = []
    for row in rows:
        item = _lookup_barcode(con, row[0])
        if item:
            found.append(item)
    folded = text.casefold()
    named = [
        item for item in found
        if folded in {
            (item.get("제품명") or "").strip().casefold(),
            (item.get("상품명") or "").strip().casefold(),
            (item.get("공급처상품명") or "").strip().casefold(),
        }
    ]
    pool = named or found
    if len(pool) == 1:
        return pool[0], []
    return None, pool


def _public_product(item: dict) -> dict:
    return {
        "바코드": item.get("바코드"),
        "업체명": item.get("업체명"),
        "제품명": item.get("제품명"),
        "상품명": item.get("상품명"),
        "옵션": item.get("옵션"),
        "공급처상품명": item.get("공급처상품명"),
    }


@router.post("/{log_id}/move-to-repair")
async def move_work_log_to_repair(
    log_id: int,
    body: MoveWorkLogToRepair,
    token: Optional[str] = Query(None),
):
    """작업일지 한 건을 제품바코드에 맞춰 수선일지로 옮기고 작업일지에서는 뺀다."""
    from backend.app.api.repair_log.common import ensure_repair_tables
    from backend.app.services.repair_catalog import resolve_defect, resolve_work_type

    ensure_work_log_columns()
    ensure_repair_tables()
    barcode = (body.바코드 or "").strip()
    product_query = (body.제품명 or "").strip()
    if not barcode and not product_query:
        raise HTTPException(status_code=400, detail="바코드 또는 제품명을 입력하세요.")

    editor = _editor_name(token)
    with get_connection() as con:
        cols = [c[1] for c in con.execute("PRAGMA table_info(work_log)").fetchall()]
        existing = con.execute("SELECT * FROM work_log WHERE id = ?", (log_id,)).fetchone()
        if not existing:
            raise HTTPException(status_code=404, detail="작업일지를 찾을 수 없습니다.")
        source = dict(zip(cols, existing))
        work_name = (source.get("분류") or "").strip()
        if not work_name:
            raise HTTPException(status_code=400, detail="작업 종류가 없는 일지는 옮길 수 없습니다.")
        if source.get("단가") is None:
            raise HTTPException(status_code=400, detail="단가가 없는 일지는 옮길 수 없습니다.")

        if barcode:
            from backend.app.api.repair_log.common import _lookup_barcode
            matched = _lookup_barcode(con, barcode)
            if not matched:
                raise HTTPException(status_code=400, detail="등록되지 않은 바코드입니다. 제품바코드에서 선택하세요.")
        else:
            matched, choices = _catalog_match(con, product_query)
            if choices:
                raise HTTPException(
                    status_code=409,
                    detail={
                        "message": "같은 제품이 여러 개입니다. 바코드를 선택하세요.",
                        "candidates": [_public_product(item) for item in choices],
                    },
                )
            if not matched:
                raise HTTPException(status_code=400, detail="제품바코드에서 찾을 수 없습니다.")

        vendor = (source.get("업체명") or matched.get("업체명") or "").strip()
        product = (matched.get("제품명") or matched.get("상품명") or "").strip()
        if not vendor or not product:
            raise HTTPException(status_code=400, detail="제품바코드에 업체명과 제품명이 없습니다.")
        resolved = resolve_work_type(work_name)
        if resolved:
            work_name = resolved["작업명"]
        defect = (body.불량명 or "").strip() or None
        resolved_defect = resolve_defect(defect)
        if resolved_defect:
            defect = resolved_defect["불량명"]
        qty = int(source.get("수량") or 1)
        cost = int(source.get("단가") or 0)
        saved_at = source.get("저장시간") or datetime.now().isoformat()
        cur = con.execute(
            """INSERT INTO repair_work_log
               (날짜, 업체명, 제품명, 옵션, 바코드, 불량명, 작업, 수량, 비용, 비고, 작성자, 저장시간, 출처)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                source.get("날짜"),
                vendor,
                product,
                matched.get("옵션"),
                matched.get("바코드"),
                defect,
                work_name,
                qty,
                cost,
                source.get("비고1"),
                source.get("작성자"),
                saved_at,
                source.get("출처") or "manual",
            ),
        )
        repair_id = cur.lastrowid
        from backend.app.services.journal_move import record_journal_move
        move_id = record_journal_move(
            con,
            source_kind="work_log",
            source_row=source,
            dest_kind="repair_work_log",
            dest_id=int(repair_id),
        )
        con.execute(
            """INSERT INTO work_log_history
               (log_id, action, 날짜, 업체명, 분류, 단가, 수량, 합계, 작성자, 변경자, 변경시간, 변경사유, works_user_id)
               VALUES (?, 'delete', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                log_id,
                source.get("날짜"),
                source.get("업체명"),
                source.get("분류"),
                source.get("단가"),
                source.get("수량"),
                source.get("합계"),
                source.get("작성자"),
                editor,
                datetime.now().isoformat(),
                f"수선작업일지 {repair_id}로 이동",
                source.get("works_user_id"),
            ),
        )
        con.execute("DELETE FROM work_log WHERE id = ?", (log_id,))
        con.commit()

    add_log(
        action_type="작업일지_수선이동",
        target_type="repair_work_log",
        target_id=str(repair_id),
        target_name=f"{vendor} {product}",
        user_nickname=editor,
        details=f"작업일지 {log_id} → 수선일지 {repair_id}",
    )
    return {
        "success": True,
        "repair_id": repair_id,
        "message": "수선작업일지로 옮겼습니다.",
        "업체명": vendor,
        "제품명": product,
        "옵션": matched.get("옵션"),
        "바코드": matched.get("바코드"),
        "작업": work_name,
        "수량": qty,
        "비용": cost,
        "move_id": move_id,
    }


@router.delete("/{log_id}")
async def delete_work_log(log_id: int):
    """작업일지 삭제"""
    with get_connection() as con:
        # 삭제 전 데이터 조회 (로그용)
        existing = con.execute(
            "SELECT id, 날짜, 업체명, 분류, 합계 FROM work_log WHERE id = ?", (log_id,)
        ).fetchone()
        
        if not existing:
            raise HTTPException(status_code=404, detail="작업일지를 찾을 수 없습니다.")
        
        날짜 = existing[1]
        업체명 = existing[2]
        분류 = existing[3]
        합계 = existing[4] or 0
        
        con.execute("DELETE FROM work_log WHERE id = ?", (log_id,))
        con.commit()
    
    # 활동 로그 기록
    add_log(
        action_type="작업일지_삭제",
        target_type="work_log",
        target_id=str(log_id),
        target_name=f"{업체명} {분류}",
        user_nickname="웹",
        details=f"날짜: {날짜}, 합계: {합계:,}원"
    )
    
    return {"success": True, "message": "작업일지가 삭제되었습니다."}


@router.get("/check-duplicate")
async def check_duplicate(
    날짜: str,
    업체명: str,
    분류: str,
    수량: int,
    단가: int,
):
    """중복 작업일지 확인"""
    with get_connection() as con:
        row = con.execute(
            """SELECT id, 날짜, 업체명, 분류, 수량, 단가, 합계, 저장시간 
               FROM work_log 
               WHERE 날짜 = ? AND 업체명 = ? AND 분류 = ? AND 수량 = ? AND 단가 = ?
               ORDER BY 저장시간 DESC LIMIT 1""",
            (날짜, 업체명, 분류, 수량, 단가)
        ).fetchone()
        
        if row:
            return {
                "is_duplicate": True,
                "existing": {
                    "id": row[0],
                    "날짜": row[1],
                    "업체명": row[2],
                    "분류": row[3],
                    "수량": row[4],
                    "단가": row[5],
                    "합계": row[6],
                    "저장시간": str(row[7]) if row[7] else None,
                }
            }
        
        return {"is_duplicate": False, "existing": None}


_SOURCE_LABELS = {"bot": "봇", "excel": "엑셀", "manual": "수동"}


@router.get("/export")
async def export_work_logs(
    start_date: str = Query(..., description="시작일 (YYYY-MM-DD)"),
    end_date: str = Query(..., description="종료일 (YYYY-MM-DD)"),
    vendor: Optional[str] = None,
    work_type: Optional[str] = None,
    author: Optional[str] = None,
    source: Optional[str] = None,
    format: str = Query("excel", description="출력 형식 (excel, csv, json)"),
):
    """
    검색 조건에 맞는 작업일지 엑셀.

    목록 조회와 같은 필터(기간, 업체명, 작업 종류, 작성자, 출처)를 쓰고
    화면 페이지와 관계없이 조건에 맞는 전체를 담는다.
    """
    from fastapi.responses import StreamingResponse
    import io

    from logic.work_log_excel import EXCEL_LOG_LIMIT, create_work_log_xlsx

    where, params = _work_log_where(
        start_date, end_date, vendor, work_type, author, source
    )

    ensure_work_log_columns()
    with get_connection() as con:
        rows = con.execute(
            f"""SELECT 날짜, 업체명, 분류, 수량, 단가, 합계, 비고1, 작성자, 출처, 저장시간, 수정자, 수정시간
               FROM work_log
               {where}
               ORDER BY 업체명, 날짜, id""",
            params,
        ).fetchall()

    if not rows:
        raise HTTPException(status_code=404, detail="해당 조건의 작업일지가 없습니다.")

    if format not in ("csv", "json") and len(rows) > EXCEL_LOG_LIMIT:
        raise HTTPException(
            status_code=400,
            detail=f"엑셀은 한 번에 {EXCEL_LOG_LIMIT}건까지입니다. 업체나 기간을 더 좁혀 주세요. (현재 {len(rows)}건)",
        )

    logs = []
    for r in rows:
        raw_source = r[8] if r[8] else None
        logs.append({
            "날짜": r[0],
            "업체명": r[1],
            "분류": r[2],
            "수량": r[3],
            "단가": r[4],
            "합계": r[5],
            "비고": r[6],
            "작성자": r[7],
            "출처": _SOURCE_LABELS.get(raw_source, raw_source or ""),
            "저장시간": str(r[9]) if r[9] else None,
            "수정자": r[10],
            "수정시간": str(r[11]) if r[11] else None,
        })

    if format == "json":
        return {
            "period": f"{start_date} ~ {end_date}",
            "total_count": len(logs),
            "total_amount": int(sum(int(item["합계"] or 0) for item in logs)),
            "data": logs,
        }

    if format == "csv":
        df = pd.DataFrame(logs)
        output = io.StringIO()
        df.to_csv(output, index=False, encoding="utf-8-sig")
        output.seek(0)
        return StreamingResponse(
            io.BytesIO(output.getvalue().encode("utf-8-sig")),
            media_type="text/csv",
            headers={
                "Content-Disposition": f"attachment; filename=work_log_{start_date}_{end_date}.csv"
            },
        )

    output = io.BytesIO(create_work_log_xlsx(logs))
    return StreamingResponse(
        output,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": f"attachment; filename=work_log_{start_date}_{end_date}.xlsx"
        },
    )


# ─────────────────────────────────────
# /{log_id} 엔드포인트는 /export, /check-duplicate 보다 뒤에 위치해야 함
# ─────────────────────────────────────

@router.get("/{log_id}")
async def get_work_log(log_id: int):
    """작업일지 상세 조회"""
    ensure_work_log_columns()
    
    with get_connection() as con:
        row = con.execute(
            "SELECT * FROM work_log WHERE id = ?", (log_id,)
        ).fetchone()
        
        if not row:
            raise HTTPException(status_code=404, detail="작업일지를 찾을 수 없습니다.")
        
        cols = [c[0] for c in con.execute("PRAGMA table_info(work_log);").fetchall()]
        data = dict(zip(cols, row))
    
    return {
        "id": data.get('id'),
        "날짜": data.get('날짜'),
        "업체명": data.get('업체명'),
        "분류": data.get('분류'),
        "단가": data.get('단가'),
        "수량": data.get('수량'),
        "합계": data.get('합계'),
        "비고1": data.get('비고1'),
        "작성자": data.get('작성자'),
        "저장시간": str(data['저장시간']) if data.get('저장시간') else None,
        "출처": data.get('출처'),
        "수정자": data.get('수정자'),
        "수정시간": str(data['수정시간']) if data.get('수정시간') else None,
    }
