"""상품명과 공급처상품명을 섞지 않는지 확인한다."""
import pandas as pd

from backend.app.api.inbound.barcode import _match_barcode, _update_barcode_master
from backend.app.api.inbound.db import ensure_inbound_tables
from backend.app.api.repair_log.catalog import _parse_barcode_rows
from backend.app.api.repair_log.common import ensure_repair_tables
from logic.db import get_connection


def test_parse_keeps_sales_name_and_supplier_name_apart():
    df = pd.DataFrame(
        [["자체제작_베으", "[6온스]립 크롭패딩", "립 경량 나일론크롭 패딩자켓", "ON56S156643", ""]],
        columns=["공급처", "상품명", "공급처 상품명", "바코드", "공급처"],
    )
    rows = _parse_barcode_rows(df)
    assert len(rows) == 1
    assert rows[0]["상품명"] == "[6온스]립 크롭패딩"
    assert rows[0]["제품명"] == "[6온스]립 크롭패딩"
    assert rows[0]["공급처상품명"] == "립 경량 나일론크롭 패딩자켓"


def test_empty_supplier_name_does_not_become_sales_name():
    df = pd.DataFrame(
        [["리버문1", "플라워 레이스 튤 드레스", "", "ON56S156647", ""]],
        columns=["공급처", "상품명", "공급처 상품명", "바코드", "공급처"],
    )
    rows = _parse_barcode_rows(df)
    assert rows[0]["상품명"] == "플라워 레이스 튤 드레스"
    assert rows[0]["제품명"] == "플라워 레이스 튤 드레스"
    assert rows[0]["공급처상품명"] is None


def test_janggi_name_updates_supplier_name_only(isolated_runtime):
    ensure_inbound_tables()
    ensure_repair_tables()
    with get_connection() as con:
        con.execute(
            """INSERT INTO repair_barcode
               (바코드, 업체명, 제품명, 상품명, 공급처상품명)
               VALUES ('BC-NAME', '테스트화주', '[판매]상품', '[판매]상품', NULL)"""
        )
        con.commit()
        _update_barcode_master(
            con,
            barcode="BC-NAME",
            wholesale="줄리",
            matched_product="립 경량 패딩",
        )
        con.commit()
        row = con.execute(
            "SELECT 제품명, 상품명, 공급처상품명, 도매처 FROM repair_barcode WHERE 바코드='BC-NAME'"
        ).fetchone()
    assert row[0] == "[판매]상품"
    assert row[1] == "[판매]상품"
    assert row[2] == "립 경량 패딩"
    assert row[3] == "줄리"

    found = _match_barcode("테스트화주", "립 경량 패딩", None, "줄리")
    assert found["matched_barcode"] == "BC-NAME"
    assert found["sales_name"] == "[판매]상품"
    assert found["matched_product"] == "립 경량 패딩"
