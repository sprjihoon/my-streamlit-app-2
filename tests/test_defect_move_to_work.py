"""불량일지를 작업일지로 옮길 때는 작업명이 필요하다."""
from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from logic.db import get_connection


def _client() -> TestClient:
    from backend.app.api.defect_log import ensure_defect_tables, router
    from backend.app.services.repair_catalog import ensure_catalog_tables

    ensure_catalog_tables()
    ensure_defect_tables()
    app = FastAPI()
    app.include_router(router)
    return TestClient(app)


def _defect(**kwargs) -> int:
    payload = {
        "날짜": "2026-12-11",
        "업체명": "베으",
        "제품명": "립패딩",
        "바코드": "BC1",
        "불량명": "올풀림",
        "수량": 2,
        "비고": "메모",
        "작성자": "윤혜준",
        "저장시간": "2026-12-11T03:54:32",
        "출처": "bot",
    }
    payload.update(kwargs)
    with get_connection() as con:
        cur = con.execute(
            """INSERT INTO defect_log
               (날짜, 업체명, 제품명, 바코드, 불량명, 수량, 비고, 작성자, 저장시간, 출처)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                payload["날짜"], payload["업체명"], payload["제품명"], payload["바코드"],
                payload["불량명"], payload["수량"], payload["비고"], payload["작성자"],
                payload["저장시간"], payload["출처"],
            ),
        )
        con.commit()
        return int(cur.lastrowid)


def test_work_name_moves_the_defect_log_at_the_catalog_price(isolated_runtime):
    client = _client()
    defect_id = _defect()

    moved = client.post(f"/defect-log/{defect_id}/move-to-work", json={"작업명": "스팀"})
    assert moved.status_code == 200
    body = moved.json()
    assert body["분류"] == "스팀작업"
    assert body["단가"] == 700
    assert body["수량"] == 2
    assert body["합계"] == 1400

    with get_connection() as con:
        assert con.execute("SELECT COUNT(*) FROM defect_log").fetchone()[0] == 0
        row = con.execute(
            "SELECT 날짜, 업체명, 분류, 단가, 수량, 합계, 비고1, 작성자, 출처 FROM work_log"
        ).fetchone()
        reason = con.execute(
            "SELECT action, 변경사유 FROM work_log_history WHERE log_id=?",
            (body["work_log_id"],),
        ).fetchone()
    assert row == ("2026-12-11", "베으", "스팀작업", 700, 2, 1400, "메모", "윤혜준", "bot")
    assert reason[0] == "create"
    assert reason[1] == f"불량일지 {defect_id}에서 이동"


def test_typed_price_overrides_the_catalog_price(isolated_runtime):
    client = _client()
    defect_id = _defect()

    moved = client.post(
        f"/defect-log/{defect_id}/move-to-work",
        json={"작업명": "스팀작업", "단가": 900},
    )
    assert moved.status_code == 200
    assert moved.json()["단가"] == 900
    assert moved.json()["합계"] == 1800


def test_missing_work_name_or_price_keeps_the_defect_log(isolated_runtime):
    client = _client()
    defect_id = _defect()

    blank = client.post(f"/defect-log/{defect_id}/move-to-work", json={"작업명": "  "})
    unknown = client.post(
        f"/defect-log/{defect_id}/move-to-work",
        json={"작업명": "박음질수선"},
    )
    assert blank.status_code == 400
    assert unknown.status_code == 400
    with get_connection() as con:
        assert con.execute("SELECT COUNT(*) FROM defect_log WHERE id=?", (defect_id,)).fetchone()[0] == 1
        assert con.execute("SELECT COUNT(*) FROM work_log").fetchone()[0] == 0
