"""작업일지를 수선일지로 옮길 때는 제품바코드에서 고른 제품만 붙인다."""
from __future__ import annotations

from datetime import datetime

from fastapi import FastAPI
from fastapi.testclient import TestClient

from logic.db import get_connection


def _client() -> TestClient:
    from backend.app.api.repair_log import router as repair_router
    from backend.app.api.repair_log.common import ensure_repair_tables
    from backend.app.api.work_log import router as work_router

    ensure_repair_tables()
    app = FastAPI()
    app.include_router(work_router)
    app.include_router(repair_router)
    return TestClient(app)


def _work_log(**kwargs) -> int:
    payload = {
        "날짜": "2026-12-11",
        "업체명": "베으",
        "분류": "박음질수선",
        "단가": 700,
        "수량": 2,
        "비고1": "",
        "작성자": "윤혜준",
        "출처": "bot",
    }
    payload.update(kwargs)
    payload["합계"] = int(payload["단가"]) * int(payload["수량"])
    with get_connection() as con:
        cur = con.execute(
            """INSERT INTO work_log
               (날짜, 업체명, 분류, 단가, 수량, 합계, 비고1, 작성자, 저장시간, 출처)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                payload["날짜"], payload["업체명"], payload["분류"], payload["단가"],
                payload["수량"], payload["합계"], payload["비고1"], payload["작성자"],
                datetime.now().isoformat(), payload["출처"],
            ),
        )
        con.commit()
        return int(cur.lastrowid)


def _barcode(code: str, product: str, vendor: str = "자체제작_베으", option: str = "블랙") -> None:
    with get_connection() as con:
        con.execute(
            """INSERT INTO repair_barcode (바코드, 업체명, 제품명, 옵션, 상품명)
               VALUES (?, ?, ?, ?, ?)""",
            (code, vendor, product, option, product),
        )
        con.commit()


def test_barcode_moves_the_work_log_onto_the_catalog_product(isolated_runtime):
    client = _client()
    _barcode("BC1", "립패딩")
    log_id = _work_log()

    moved = client.post(f"/work-log/{log_id}/move-to-repair", json={"바코드": "BC1", "불량명": "올풀림"})
    assert moved.status_code == 200
    body = moved.json()
    assert body["업체명"] == "베으"
    assert body["제품명"] == "립패딩"
    assert body["바코드"] == "BC1"
    assert body["작업"] == "박음질수선"
    assert body["수량"] == 2
    assert body["비용"] == 700

    with get_connection() as con:
        assert con.execute("SELECT COUNT(*) FROM work_log WHERE id=?", (log_id,)).fetchone()[0] == 0
        repair = con.execute(
            "SELECT 날짜, 업체명, 제품명, 옵션, 바코드, 불량명, 작업, 수량, 비용, 작성자 FROM repair_work_log"
        ).fetchone()
        history = con.execute(
            "SELECT action, 변경사유 FROM work_log_history WHERE log_id=?",
            (log_id,),
        ).fetchone()
    assert repair == ("2026-12-11", "베으", "립패딩", "블랙", "BC1", "올풀림", "박음질수선", 2, 700, "윤혜준")
    assert history[0] == "delete"
    assert "수선작업일지" in history[1]


def test_unique_product_name_matches_without_typing_the_barcode(isolated_runtime):
    client = _client()
    _barcode("BC9", "립패딩")
    log_id = _work_log()

    moved = client.post(f"/work-log/{log_id}/move-to-repair", json={"제품명": "립패딩"})
    assert moved.status_code == 200
    assert moved.json()["바코드"] == "BC9"
    with get_connection() as con:
        assert con.execute("SELECT COUNT(*) FROM work_log").fetchone()[0] == 0


def test_ambiguous_product_name_does_not_move(isolated_runtime):
    client = _client()
    _barcode("BC1", "티셔츠", option="빨강")
    _barcode("BC2", "티셔츠", option="파랑")
    log_id = _work_log()

    moved = client.post(f"/work-log/{log_id}/move-to-repair", json={"제품명": "티셔츠"})
    assert moved.status_code == 409
    detail = moved.json()["detail"]
    assert "바코드" in detail["message"]
    assert {item["바코드"] for item in detail["candidates"]} == {"BC1", "BC2"}
    with get_connection() as con:
        assert con.execute("SELECT COUNT(*) FROM work_log WHERE id=?", (log_id,)).fetchone()[0] == 1
        assert con.execute("SELECT COUNT(*) FROM repair_work_log").fetchone()[0] == 0


def test_unknown_barcode_and_empty_request_keep_the_work_log(isolated_runtime):
    client = _client()
    log_id = _work_log()

    empty = client.post(f"/work-log/{log_id}/move-to-repair", json={})
    unknown = client.post(f"/work-log/{log_id}/move-to-repair", json={"바코드": "없는코드"})
    assert empty.status_code == 400
    assert unknown.status_code == 400
    with get_connection() as con:
        assert con.execute("SELECT COUNT(*) FROM work_log WHERE id=?", (log_id,)).fetchone()[0] == 1
        assert con.execute("SELECT COUNT(*) FROM repair_work_log").fetchone()[0] == 0


def test_repair_log_moves_back_with_the_same_work_fields(isolated_runtime):
    client = _client()
    _barcode("BC1", "립패딩")
    log_id = _work_log(비고1="메모")

    moved = client.post(f"/work-log/{log_id}/move-to-repair", json={"바코드": "BC1"})
    assert moved.status_code == 200
    repair_id = moved.json()["repair_id"]

    back = client.post(f"/repair-log/{repair_id}/move-to-work")
    assert back.status_code == 200
    body = back.json()
    assert body["업체명"] == "베으"
    assert body["분류"] == "박음질수선"
    assert body["단가"] == 700
    assert body["수량"] == 2
    assert body["합계"] == 1400

    with get_connection() as con:
        assert con.execute("SELECT COUNT(*) FROM repair_work_log").fetchone()[0] == 0
        row = con.execute(
            "SELECT 날짜, 업체명, 분류, 단가, 수량, 합계, 비고1, 작성자, 출처 FROM work_log"
        ).fetchone()
        reason = con.execute(
            "SELECT action, 변경사유 FROM work_log_history WHERE log_id=?",
            (body["work_log_id"],),
        ).fetchone()
    assert row == ("2026-12-11", "베으", "박음질수선", 700, 2, 1400, "메모", "윤혜준", "bot")
    assert reason[0] == "create"
    assert f"수선작업일지 {repair_id}에서 이동" == reason[1]


def test_repair_without_work_type_stays_put(isolated_runtime):
    client = _client()
    with get_connection() as con:
        cur = con.execute(
            """INSERT INTO repair_work_log (날짜, 업체명, 제품명, 작업, 수량, 비용)
               VALUES ('2026-12-11', '베으', '립패딩', '', 1, 700)"""
        )
        con.commit()
        repair_id = int(cur.lastrowid)

    moved = client.post(f"/repair-log/{repair_id}/move-to-work")
    assert moved.status_code == 400
    with get_connection() as con:
        assert con.execute("SELECT COUNT(*) FROM repair_work_log WHERE id=?", (repair_id,)).fetchone()[0] == 1
        assert con.execute("SELECT COUNT(*) FROM work_log").fetchone()[0] == 0
