"""빈 로케이션·엑셀/PDF 불일치 송장을 기록하고 바코드로 처리한다. 임시 DB만 사용한다."""
from __future__ import annotations

import io

import pandas as pd
from fastapi.testclient import TestClient

from backend.app.main import app
from tests.test_picking import _seed_user
from tests.test_picking_print_scope import _pdf_bytes


def _excel_bytes() -> bytes:
    frame = pd.DataFrame(
        [
            {
                "송장번호": "689000000101",
                "바코드": "880101",
                "상품명": "티셔츠",
                "수량": "2",
                "로케이션": "3A-1-1-1",
                "업체명": "봄날",
                "수령자": "김동선",
            },
            {
                "송장번호": "689000000101",
                "바코드": "880102",
                "상품명": "바지",
                "수량": "1",
                "로케이션": "3A-1-1-2",
                "업체명": "봄날",
                "수령자": "김동선",
            },
            {
                "송장번호": "689000000102",
                "바코드": "880201",
                "상품명": "티셔츠",
                "수량": "2",
                "로케이션": "3B-2-1-1",
                "업체명": "봄날",
                "수령자": "이로케",
            },
            {
                "송장번호": "689000000102",
                "바코드": "880202",
                "상품명": "패치",
                "수량": "1",
                "로케이션": "",
                "업체명": "봄날",
                "수령자": "이로케",
            },
            {
                "송장번호": "689000000103",
                "바코드": "880301",
                "상품명": "양말",
                "수량": "1",
                "로케이션": "3A-1-1-3",
                "업체명": "봄날",
                "수령자": "박엑셀",
            },
        ]
    )
    buffer = io.BytesIO()
    frame.to_excel(buffer, index=False)
    return buffer.getvalue()


def test_blank_location_prints_later_and_gaps_are_scanned(isolated_runtime, tmp_path):
    db_path = tmp_path / "billing.db"
    token = _seed_user(db_path)
    client = TestClient(app)

    excel = client.post(
        f"/picking/orders/excel?token={token}",
        files={"file": ("orders.xlsx", _excel_bytes(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    )
    assert excel.status_code == 200, excel.text
    assert excel.json()["invoices"] == 3
    assert any("로케이션이 비어 있습니다" in item for item in excel.json()["warnings"])

    pdf = client.post(
        f"/picking/orders/pdf?token={token}",
        files={"file": ("wave.pdf", _pdf_bytes(["689000000101", "689000000102", "689000000199"]), "application/pdf")},
    )
    assert pdf.status_code == 200, pdf.text
    assert pdf.json()["matched"] == 2
    assert pdf.json()["unmatched"] == 1

    dashboard = client.get(f"/picking/dashboard?token={token}").json()
    gaps = dashboard["gaps"]
    assert [item["invoiceNo"] for item in gaps["missingLocation"]] == ["689000000102"]
    assert [item["invoiceNo"] for item in gaps["excelOnly"]] == ["689000000103"]
    assert [item["invoiceNo"] for item in gaps["pdfOnly"]] == ["689000000199"]
    assert gaps["openCount"] == 3

    printed = client.post(f"/picking/marks/print?token={token}", json={})
    assert printed.status_code == 200, printed.text
    assert [item["invoiceNo"] for item in printed.json()["invoices"]] == ["689000000101", "689000000102"]
    assert printed.json()["invoices"][0]["markNo"] == 1
    assert printed.json()["invoices"][1]["markNo"] == 2

    wrong = client.post(
        f"/picking/gaps/scan?token={token}",
        json={"kind": "missing_location", "invoiceNo": "689000000102", "barcode": "880201"},
    )
    assert wrong.status_code == 400

    located = client.post(
        f"/picking/gaps/scan?token={token}",
        json={"kind": "missing_location", "invoiceNo": "689000000102", "barcode": "880202"},
    )
    assert located.status_code == 200, located.text
    assert located.json()["printed"] is True
    gap_pdf = client.get(
        f"/picking/gaps/pdf?token={token}&fileId={located.json()['fileId']}&pageIndex={located.json()['pageIndex']}"
    )
    assert gap_pdf.status_code == 200
    assert gap_pdf.content[:4] == b"%PDF"

    excel_scan = client.post(
        f"/picking/gaps/scan?token={token}",
        json={"kind": "excel_only", "invoiceNo": "689000000103", "barcode": "880301"},
    )
    assert excel_scan.status_code == 200, excel_scan.text
    assert excel_scan.json()["printed"] is False

    pdf_scan = client.post(
        f"/picking/gaps/scan?token={token}",
        json={"kind": "pdf_only", "invoiceNo": "689000000199", "barcode": "880999"},
    )
    assert pdf_scan.status_code == 200, pdf_scan.text
    assert pdf_scan.json()["printed"] is True

    dashboard = client.get(f"/picking/dashboard?token={token}").json()
    assert dashboard["gaps"]["openCount"] == 0
    assert dashboard["gaps"]["missingLocation"][0]["status"] == "scanned"
    assert dashboard["gaps"]["excelOnly"][0]["status"] == "scanned"
    assert dashboard["gaps"]["pdfOnly"][0]["status"] == "scanned"
