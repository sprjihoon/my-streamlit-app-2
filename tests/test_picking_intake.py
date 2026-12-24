"""PC 주문 엑셀·PDF·긴급 등록이 태블릿 피킹과 같은 테이블을 쓰는지 확인한다."""
from __future__ import annotations

import io
import sqlite3

import fitz
import pandas as pd
from fastapi.testclient import TestClient

from backend.app.main import app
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

    urgent = client.post(
        f"/picking/urgent?token={token}",
        json={"name": "김긴급", "phone": "01011112222", "barcode": "880111", "invoiceNo": "689012345678"},
    )
    assert urgent.status_code == 200

    dashboard = client.get(f"/picking/dashboard?token={token}")
    assert dashboard.json()["openOrders"] == 2
    assert dashboard.json()["urgentOrders"] == 1
    assert dashboard.json()["missingPdf"] == 0

    preview = client.post(
        f"/picking/preview?token={token}",
        json={
            "cartId": "A01",
            "mode": "multi_single",
            "invoiceCount": 10,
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
            "invoiceCount": 10,
            "singleToteCount": 2,
            "singleToteCapacity": 50,
            "requestId": "pc-start-1",
        },
    )
    assert start.status_code == 200, start.text
    snap = start.json()
    assert snap["stage"] == "printing"
    assert snap["bins"][0]["urgent"] is True

    jobs = client.get(f"/picking/print-jobs?token={token}")
    assert jobs.json()["jobs"][0]["status"] == "pending"

    pdf_file = client.get(f"/picking/print-jobs/{snap['batchId']}/pdf?token={token}")
    assert pdf_file.status_code == 200
    assert pdf_file.content[:4] == b"%PDF"

    done = client.post(f"/picking/print-jobs/{snap['batchId']}/complete?token={token}")
    assert done.status_code == 200
    assert done.json()["stage"] == "print_ready"

    restored = client.get(f"/picking/batches/{snap['batchId']}?token={token}")
    assert restored.json()["stage"] == "print_ready"

    with sqlite3.connect(db_path) as con:
        assigned = con.execute("SELECT COUNT(*) FROM wh_order WHERE status = 'assigned'").fetchone()[0]
    assert assigned == 2
