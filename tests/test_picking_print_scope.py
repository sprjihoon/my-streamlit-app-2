"""합포장 마킹은 동선 순, 출력은 마킹 번호 순이며 차수·업체로 한 번에 뽑는다."""
from __future__ import annotations

import io
import sqlite3

import fitz
import pandas as pd
from fastapi.testclient import TestClient

from backend.app.main import app
from backend.app.services.picking.marking import mark_ranges
from tests.test_picking import _seed_user


def test_mark_ranges_split_every_thirty():
    assert mark_ranges(1, 45) == [
        {"startNo": 1, "endNo": 30, "count": 30},
        {"startNo": 31, "endNo": 45, "count": 15},
    ]
    assert mark_ranges(None, None) == []


def _excel_bytes() -> bytes:
    frame = pd.DataFrame(
        [
            {
                "송장번호": "689000000001",
                "바코드": "880001",
                "상품명": "티셔츠",
                "수량": "2",
                "로케이션": "3C-9-1-1",
                "업체명": "봄날",
                "수령자": "김합포",
            },
            {
                "송장번호": "689000000001",
                "바코드": "880002",
                "상품명": "바지",
                "수량": "1",
                "로케이션": "3C-9-1-2",
                "업체명": "봄날",
                "수령자": "김합포",
            },
            {
                "송장번호": "689000000002",
                "바코드": "880003",
                "상품명": "티셔츠",
                "수량": "2",
                "로케이션": "3A-1-1-1",
                "업체명": "봄날",
                "수령자": "이동선",
            },
            {
                "송장번호": "689000000002",
                "바코드": "880004",
                "상품명": "가방",
                "수량": "1",
                "로케이션": "3A-1-1-2",
                "업체명": "봄날",
                "수령자": "이동선",
            },
            {
                "송장번호": "689000000003",
                "바코드": "880005",
                "상품명": "티셔츠",
                "수량": "2",
                "로케이션": "3B-2-1-1",
                "업체명": "여름",
                "수령자": "박업체",
            },
            {
                "송장번호": "689000000003",
                "바코드": "880006",
                "상품명": "모자",
                "수량": "1",
                "로케이션": "3B-2-1-2",
                "업체명": "여름",
                "수령자": "박업체",
            },
            {
                "송장번호": "689000000004",
                "바코드": "880007",
                "상품명": "양말",
                "수량": "1",
                "로케이션": "3A-1-1-3",
                "업체명": "봄날",
                "수령자": "최단건",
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


def test_combo_print_follows_mark_order_by_pdf_or_vendor(isolated_runtime, tmp_path):
    db_path = tmp_path / "billing.db"
    token = _seed_user(db_path)
    client = TestClient(app)

    excel = client.post(
        f"/picking/orders/excel?token={token}",
        files={"file": ("orders.xlsx", _excel_bytes(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    )
    assert excel.status_code == 200, excel.text

    first_pdf = client.post(
        f"/picking/orders/pdf?token={token}",
        files={"file": ("wave1.pdf", _pdf_bytes(["689000000001", "689000000002", "689000000004"]), "application/pdf")},
    )
    assert first_pdf.status_code == 200, first_pdf.text
    second_pdf = client.post(
        f"/picking/orders/pdf?token={token}",
        files={"file": ("wave2.pdf", _pdf_bytes(["689000000003"]), "application/pdf")},
    )
    assert second_pdf.status_code == 200, second_pdf.text

    printed = client.post(f"/picking/marks/print?token={token}", json={})
    assert printed.status_code == 200, printed.text
    body = printed.json()
    invoices = body["invoices"]
    assert [item["invoiceNo"] for item in invoices] == ["689000000002", "689000000003", "689000000001"]
    assert [item["markNo"] for item in invoices] == [1, 2, 3]
    assert "689000000004" not in [item["invoiceNo"] for item in invoices]
    assert body["invoiceCount"] == 3
    assert body["startNo"] == 1
    assert body["endNo"] == 3

    pdf_file = client.get(f"/picking/marks/pdf?token={token}")
    assert pdf_file.status_code == 200
    assert pdf_file.content[:4] == b"%PDF"

    vendor_print = client.post(f"/picking/marks/print?token={token}", json={"vendorName": "봄날"})
    assert vendor_print.status_code == 200, vendor_print.text
    vendor_invoices = [item["invoiceNo"] for item in vendor_print.json()["invoices"]]
    assert vendor_invoices == ["689000000002", "689000000001"]
    assert vendor_print.json()["invoices"][0]["markNo"] < vendor_print.json()["invoices"][1]["markNo"]

    wave2 = client.post(
        f"/picking/marks/print?token={token}",
        json={"pdfFileId": second_pdf.json()["fileId"]},
    )
    assert wave2.status_code == 200, wave2.text
    assert [item["invoiceNo"] for item in wave2.json()["invoices"]] == ["689000000003"]

    dashboard = client.get(f"/picking/dashboard?token={token}").json()
    assert len(dashboard["pdfBatches"]) == 2
    assert dashboard["pdfBatches"][0]["markMin"] <= dashboard["pdfBatches"][1]["markMin"]
    assert dashboard["markRanges"] == [{"startNo": 1, "endNo": 3, "count": 3}]
    assert {item["name"] for item in dashboard["vendors"]} == {"봄날", "여름"}
    assert dashboard["vendors"][0]["markMin"] <= dashboard["vendors"][1]["markMin"]

    ranged = client.post(f"/picking/marks/print?token={token}", json={"startNo": 1, "endNo": 2})
    assert ranged.status_code == 200, ranged.text
    assert [item["markNo"] for item in ranged.json()["invoices"]] == [1, 2]

    wrong_vendor = client.post(
        f"/picking/preview?token={token}",
        json={
            "cartId": "A01",
            "mode": "multi_only",
            "markStart": 2,
            "markEnd": 2,
            "singleToteCount": 0,
            "singleToteCapacity": 50,
            "vendorName": "봄날",
        },
    )
    assert wrong_vendor.status_code == 400
    assert "차수·업체" in wrong_vendor.json()["detail"]["message"]

    vendor_preview = client.post(
        f"/picking/preview?token={token}",
        json={
            "cartId": "A01",
            "mode": "multi_only",
            "markStart": 1,
            "markEnd": 1,
            "singleToteCount": 0,
            "singleToteCapacity": 50,
            "vendorName": "봄날",
        },
    )
    assert vendor_preview.status_code == 200, vendor_preview.text
    assert vendor_preview.json()["invoices"] == 1

    vendor_span = client.post(
        f"/picking/preview?token={token}",
        json={
            "cartId": "A01",
            "mode": "multi_only",
            "markStart": 1,
            "markEnd": 3,
            "singleToteCount": 0,
            "singleToteCapacity": 50,
            "vendorName": "봄날",
        },
    )
    assert vendor_span.status_code == 200, vendor_span.text
    assert vendor_span.json()["invoices"] == 2

    start = client.post(
        f"/picking/batches?token={token}",
        json={
            "cartId": "A01",
            "mode": "multi_only",
            "markStart": 1,
            "markEnd": 3,
            "singleToteCount": 0,
            "singleToteCapacity": 50,
            "vendorName": "봄날",
            "requestId": "scope-start-1",
        },
    )
    assert start.status_code == 200, start.text
    snap = start.json()
    assert snap["cart"]["binCount"] == 3
    assert snap["bins"][0]["markNo"] == 1
    assert snap["bins"][1]["markNo"] is None
    assert snap["bins"][2]["markNo"] == 3

    with sqlite3.connect(db_path) as con:
        marks = dict(con.execute("SELECT invoice_no, mark_no FROM wh_order WHERE mark_no IS NOT NULL"))
    assert marks["689000000002"] == 1
    assert marks["689000000001"] == 3
