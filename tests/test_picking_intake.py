"""PC 주문 엑셀·PDF·긴급 등록이 태블릿 피킹과 같은 테이블을 쓰는지 확인한다."""
from __future__ import annotations

import io
import sqlite3

import fitz
import pandas as pd
from fastapi.testclient import TestClient

from backend.app.main import app
from backend.app.services.picking.intake import invoice_from_label_text, parse_order_rows, read_order_excel
from tests.test_picking import _seed_user


def _excel_bytes() -> bytes:
    frame = pd.DataFrame(
        [
            {
                "송장번호": "689012345678",
                "바코드": "880111",
                "상품명": "티셔츠",
                "수량": "2",
                "로케이션": "3A-1-5-1",
                "수령자": "김긴급",
                "연락처": "010-1111-2222",
                "주문일": "2026-12-20",
            },
            {
                "송장번호": "689012345678",
                "바코드": "880222",
                "상품명": "바지",
                "수량": "1",
                "로케이션": "3A-1-5-2",
                "수령자": "김긴급",
                "연락처": "010-1111-2222",
                "주문일": "2026-12-20",
            },
            {
                "송장번호": "689012345679",
                "바코드": "880333",
                "상품명": "양말",
                "수량": "1",
                "로케이션": "3A-1-6-1",
                "수령자": "이단건",
                "연락처": "010-3333-4444",
                "주문일": "2026-12-21",
            },
        ]
    )
    buffer = io.BytesIO()
    frame.to_excel(buffer, index=False)
    return buffer.getvalue()


def _pdf_bytes(invoices: list[str]) -> bytes:
    doc = fitz.open()
    for invoice in invoices:
        page = doc.new_page()
        page.insert_text((72, 72), f"등기번호 {invoice}")
    data = doc.tobytes()
    doc.close()
    return data


def test_excel_pdf_urgent_feed_tablet_batch(isolated_runtime, tmp_path):
    db_path = tmp_path / "billing.db"
    token = _seed_user(db_path)
    client = TestClient(app)

    excel = client.post(
        f"/picking/orders/excel?token={token}",
        files={"file": ("orders.xlsx", _excel_bytes(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    )
    assert excel.status_code == 200, excel.text
    assert excel.json()["invoices"] == 2

    pdf = client.post(
        f"/picking/orders/pdf?token={token}",
        files={"file": ("invoices.pdf", _pdf_bytes(["689012345678", "689012345679"]), "application/pdf")},
    )
    assert pdf.status_code == 200, pdf.text
    assert pdf.json()["matched"] == 2

    search = client.post(
        f"/picking/urgent/search?token={token}",
        json={"name": "김긴급", "phone": "01011112222", "barcode": "880111", "invoiceNo": ""},
    )
    assert search.status_code == 200
    assert search.json()["candidates"][0]["invoiceNo"] == "689012345678"

    for query in ("김긴급", "010-1111-2222", "880111", "689012345678"):
        found = client.post(f"/picking/urgent/search?token={token}", json={"query": query})
        assert found.status_code == 200, found.text
        assert found.json()["candidates"][0]["invoiceNo"] == "689012345678"

    urgent = client.post(
        f"/picking/urgent?token={token}",
        json={"name": "김긴급", "phone": "01011112222", "barcode": "880111", "invoiceNo": "689012345678"},
    )
    assert urgent.status_code == 200

    dashboard = client.get(f"/picking/dashboard?token={token}")
    assert dashboard.json()["openOrders"] == 2
    assert dashboard.json()["urgentOrders"] == 1
    assert dashboard.json()["missingPdf"] == 0

    marked = client.post(f"/picking/marks/assign?token={token}")
    assert marked.status_code == 200, marked.text
    assert marked.json()["assignedCount"] == 1
    assert marked.json()["markMin"] == 1

    printed = client.post(
        f"/picking/marks/print?token={token}",
        json={"startNo": 1, "endNo": 1},
    )
    assert printed.status_code == 200, printed.text
    printed_invoices = [item["invoiceNo"] for item in printed.json()["invoices"]]
    assert printed_invoices == ["689012345678"]
    assert "689012345679" not in printed_invoices
    pdf_file = client.get(f"/picking/marks/pdf?startNo=1&endNo=1&token={token}")
    assert pdf_file.status_code == 200
    assert pdf_file.content[:4] == b"%PDF"

    preview = client.post(
        f"/picking/preview?token={token}",
        json={
            "cartId": "A01",
            "mode": "multi_single",
            "markStart": 1,
            "markEnd": 1,
            "singleToteCount": 2,
            "singleToteCapacity": 50,
        },
    )
    assert preview.status_code == 200
    assert preview.json()["invoices"] == 1
    assert preview.json()["singles"] == 1

    start = client.post(
        f"/picking/batches?token={token}",
        json={
            "cartId": "A01",
            "mode": "multi_single",
            "markStart": 1,
            "markEnd": 1,
            "singleToteCount": 2,
            "singleToteCapacity": 50,
            "requestId": "pc-start-1",
        },
    )
    assert start.status_code == 200, start.text
    snap = start.json()
    assert snap["stage"] == "print_ready"
    assert snap["bins"][0]["urgent"] is True
    assert snap["bins"][0]["markNo"] == 1

    restored = client.get(f"/picking/batches/{snap['batchId']}?token={token}")
    assert restored.json()["stage"] == "print_ready"

    with sqlite3.connect(db_path) as con:
        assigned = con.execute("SELECT COUNT(*) FROM wh_order WHERE status = 'assigned'").fetchone()[0]
    assert assigned == 2


def test_urgent_list_delete_and_order_paging(isolated_runtime, tmp_path):
    db_path = tmp_path / "billing.db"
    token = _seed_user(db_path)
    client = TestClient(app)

    excel = client.post(
        f"/picking/orders/excel?token={token}",
        files={"file": ("orders.xlsx", _excel_bytes(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    )
    assert excel.status_code == 200, excel.text

    urgent = client.post(
        f"/picking/urgent?token={token}",
        json={"name": "김긴급", "phone": "01011112222", "barcode": "880111", "invoiceNo": "689012345678"},
    )
    assert urgent.status_code == 200, urgent.text
    listed = client.get(f"/picking/urgent?token={token}")
    assert listed.status_code == 200
    assert [item["invoiceNo"] for item in listed.json()["items"]] == ["689012345678"]

    page1 = client.get(f"/picking/orders?token={token}&page=1&pageSize=1")
    assert page1.status_code == 200
    body = page1.json()
    assert body["total"] == 2
    assert body["page"] == 1
    assert body["pageSize"] == 1
    assert len(body["orders"]) == 1
    combo = next(item for item in client.get(f"/picking/orders?token={token}").json()["orders"] if item["invoiceNo"] == "689012345678")
    assert combo["locations"] == ["3A-1-5-1", "3A-1-5-2"]

    deleted = client.delete(f"/picking/urgent/689012345678?token={token}")
    assert deleted.status_code == 200, deleted.text
    assert deleted.json()["items"] == []
    dashboard = client.get(f"/picking/dashboard?token={token}")
    assert dashboard.json()["urgentOrders"] == 0
    missing = client.delete(f"/picking/urgent/689012345678?token={token}")
    assert missing.status_code == 400


def test_easyadmin_html_excel_uses_recipient_and_registered_mail():
    html = """<meta http-equiv='Content-Type' content='text/html; charset=utf-8'>
    <html><body><table>
    <tr><th>판매처</th><th>주문번호</th><th>상품코드</th><th>바코드</th><th>상품명</th><th>주문수량</th><th>상품수량</th><th>송장번호</th><th>수령자우편번호</th><th>주문자휴대폰</th><th>수령자이름</th><th>수령자휴대폰</th><th>로케이션</th></tr>
    <tr><td>노타겟노플랜</td><td>20260129-0000036</td><td>136124</td><td>ON56136124</td><td>BAG</td><td>1</td><td>2</td><td>6091489916351</td><td>18338</td><td>010-0000-0000</td><td>이솔비</td><td>010-6210-9174</td><td>3J-2-4-3</td></tr>
    </table></body></html>"""
    frame = read_order_excel(html.encode("utf-8"), "orders.xls")
    rows, errors = parse_order_rows(frame)
    assert errors == []
    assert rows[0]["invoice_no"] == "6091489916351"
    assert rows[0]["recipient_name"] == "이솔비"
    assert rows[0]["phone"] == "01062109174"
    assert rows[0]["vendor_name"] == "노타겟노플랜"
    assert rows[0]["qty"] == 2
    assert rows[0]["location"] == "3J-2-4-3"


def test_invoice_with_blank_location_is_saved_and_warned():
    frame = read_order_excel(
        (
            "송장번호,바코드,상품명,수량,로케이션\n"
            "6091489921283,ON56131069,티셔츠,1,3J-2-4-1\n"
            "6091489921283,ON56S131143,패치,1,\n"
        ).encode("utf-8"),
        "orders.csv",
    )
    rows, errors = parse_order_rows(frame)
    assert len(rows) == 2
    assert rows[1]["location"] == ""
    assert any("로케이션이 비어 있습니다" in item for item in errors)


def test_globox_label_uses_registered_number_not_phone():
    text = "주문인: 김혜란\n01047658108\n등기번호: 60914-8992-1234\n01047658108"
    assert invoice_from_label_text(text) == "6091489921234"
