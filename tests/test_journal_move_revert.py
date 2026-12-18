"""일지 이동은 원본 행을 보관했다가 그대로 되돌릴 수 있다."""
from __future__ import annotations

from datetime import datetime

from fastapi import FastAPI
from fastapi.testclient import TestClient

from logic.db import get_connection


def _client() -> TestClient:
    from backend.app.api.defect_log import ensure_defect_tables, router as defect_router
    from backend.app.api.repair_log import router as repair_router
    from backend.app.api.repair_log.common import ensure_repair_tables
    from backend.app.api.work_log import router as work_router
    from backend.app.services.journal_move import router as move_router
    from backend.app.services.repair_catalog import ensure_catalog_tables

    ensure_repair_tables()
    ensure_defect_tables()
    ensure_catalog_tables()
    app = FastAPI()
    app.include_router(work_router)
    app.include_router(repair_router)
    app.include_router(defect_router)
    app.include_router(move_router)
    return TestClient(app)


def _work_log() -> int:
    with get_connection() as con:
        cur = con.execute(
            """INSERT INTO work_log
               (날짜, 업체명, 분류, 단가, 수량, 합계, 비고1, 작성자, 저장시간, 출처)
               VALUES ('2026-12-11', '베으', '박음질수선', 700, 2, 1400, '메모', '윤혜준', ?, 'bot')""",
            (datetime.now().isoformat(),),
        )
        con.commit()
        return int(cur.lastrowid)


def _barcode() -> None:
    with get_connection() as con:
        con.execute(
            """INSERT INTO repair_barcode (바코드, 업체명, 제품명, 옵션, 상품명)
               VALUES ('BC1', '자체제작_베으', '립패딩', '블랙', '립패딩')"""
        )
        con.commit()


def test_work_log_move_can_be_restored(isolated_runtime):
    client = _client()
    _barcode()
    log_id = _work_log()

    moved = client.post(f"/work-log/{log_id}/move-to-repair", json={"바코드": "BC1"})
    assert moved.status_code == 200
    move_id = moved.json()["move_id"]

    listed = client.get("/repair-log")
    assert listed.status_code == 200
    assert listed.json()["logs"][0]["move_id"] == move_id

    restored = client.post(f"/journal-moves/{move_id}/revert")
    assert restored.status_code == 200
    assert restored.json()["source_id"] == log_id

    with get_connection() as con:
        assert con.execute("SELECT COUNT(*) FROM repair_work_log").fetchone()[0] == 0
        row = con.execute(
            "SELECT id, 업체명, 분류, 단가, 수량, 비고1, 작성자 FROM work_log"
        ).fetchone()
    assert row == (log_id, "베으", "박음질수선", 700, 2, "메모", "윤혜준")

    again = client.post(f"/journal-moves/{move_id}/revert")
    assert again.status_code == 400


def test_repair_move_restores_the_product_and_photo(isolated_runtime):
    client = _client()
    with get_connection() as con:
        cur = con.execute(
            """INSERT INTO repair_work_log
               (날짜, 업체명, 제품명, 옵션, 바코드, 불량명, 작업, 수량, 비용, 비고, 작성자, 출처, before_image)
               VALUES ('2026-12-11', '베으', '립패딩', '블랙', 'BC1', '올풀림', '스팀작업', 2, 700, '메모', '윤혜준', 'bot', 'before.jpg')"""
        )
        con.commit()
        repair_id = int(cur.lastrowid)

    moved = client.post(f"/repair-log/{repair_id}/move-to-work")
    assert moved.status_code == 200
    move_id = moved.json()["move_id"]

    restored = client.post(f"/journal-moves/{move_id}/revert")
    assert restored.status_code == 200
    with get_connection() as con:
        assert con.execute("SELECT COUNT(*) FROM work_log").fetchone()[0] == 0
        row = con.execute(
            "SELECT id, 제품명, 바코드, 불량명, before_image FROM repair_work_log"
        ).fetchone()
    assert row == (repair_id, "립패딩", "BC1", "올풀림", "before.jpg")


def test_defect_move_restores_the_original_row(isolated_runtime):
    client = _client()
    with get_connection() as con:
        cur = con.execute(
            """INSERT INTO defect_log
               (날짜, 업체명, 제품명, 바코드, 불량명, 수량, 비고, 작성자, 출처, 처리결과)
               VALUES ('2026-12-11', '베으', '립패딩', 'BC1', '올풀림', 2, '메모', '윤혜준', 'bot', '반품')"""
        )
        con.commit()
        defect_id = int(cur.lastrowid)

    moved = client.post(
        f"/defect-log/{defect_id}/move-to-work",
        json={"작업명": "스팀작업", "단가": 700},
    )
    assert moved.status_code == 200
    restored = client.post(f"/journal-moves/{moved.json()['move_id']}/revert")
    assert restored.status_code == 200
    assert restored.json()["source_id"] == defect_id
    with get_connection() as con:
        assert con.execute("SELECT COUNT(*) FROM work_log").fetchone()[0] == 0
        row = con.execute(
            "SELECT 제품명, 바코드, 불량명, 처리결과 FROM defect_log WHERE id = ?",
            (defect_id,),
        ).fetchone()
    assert row == ("립패딩", "BC1", "올풀림", "반품")
