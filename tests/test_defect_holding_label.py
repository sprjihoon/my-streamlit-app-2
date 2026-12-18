"""처리결과가 비어 있는 불량일지는 보관이다."""
from __future__ import annotations

import asyncio

from backend.app.api.defect_log import ensure_defect_tables, get_stats, list_logs
from logic.db import get_connection


def _seed():
    ensure_defect_tables()
    with get_connection() as con:
        con.execute(
            """INSERT INTO defect_log (날짜, 업체명, 제품명, 불량명, 수량, 처리결과)
               VALUES ('2026-12-11', '베으', '립패딩', '오염', 1, NULL)"""
        )
        con.execute(
            """INSERT INTO defect_log (날짜, 업체명, 제품명, 불량명, 수량, 처리결과)
               VALUES ('2026-12-11', '베으', '티셔츠', '구멍', 1, '반품')"""
        )
        con.commit()


def test_empty_result_is_labeled_and_filtered_as_holding(isolated_runtime):
    _seed()
    stats = asyncio.run(get_stats())
    assert stats["unresolved"] == 1
    assert {row["처리결과"]: row["count"] for row in stats["by_result"]} == {"보관": 1, "반품": 1}

    holding = asyncio.run(list_logs(result="보관", limit=20))
    assert holding["total"] == 1
    assert holding["logs"][0]["제품명"] == "립패딩"
    assert holding["logs"][0]["처리결과"] in (None, "")

    returned = asyncio.run(list_logs(result="반품", limit=20))
    assert returned["total"] == 1
    assert returned["logs"][0]["제품명"] == "티셔츠"
