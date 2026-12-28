"""합포장 피킹 완료·배치 종료·PDF 없는 합포장 목록. 임시 DB만 사용한다."""
from __future__ import annotations

import sqlite3

from fastapi.testclient import TestClient

from backend.app.main import app
from tests.test_picking import _seed_orders, _seed_pdfs, _seed_user
from tests.test_picking_print_scope import _excel_bytes, _pdf_bytes


def _finish_batch(client: TestClient, token: str, batch_id: str, snap: dict) -> dict:
    guard = 0
    while snap.get("stage") in {"await_scan", "active"} and guard < 30:
        barcode = snap["product"]["barcode"]
        scanned = client.post(
            f"/picking/batches/{batch_id}/scan?token={token}",
            json={"barcode": barcode, "requestId": f"scan-{guard}", "expectedVersion": snap["version"]},
        )
        assert scanned.status_code == 200, scanned.text
        snap = scanned.json()["snapshot"]
        dests = [("bin", item) for item in snap["bins"] if item["status"] == "lit"] + [
            ("tote", item) for item in snap["totes"] if item["status"] == "lit"]
        for kind, item in dests:
            dest = {"type": "bin", "id": item["no"]} if kind == "bin" else {"type": "tote", "id": item["id"]}
            put = client.post(
                f"/picking/batches/{batch_id}/put?token={token}",
                json={
                    "destination": dest,
                    "qty": item["target"],
                    "requestId": f"put-{guard}-{kind}-{item.get('no') or item.get('id')}",
                    "expectedVersion": snap["version"],
                },
            )
            assert put.status_code == 200, put.text
            snap = put.json()["snapshot"]
        guard += 1
    return snap


def test_missing_pdf_combo_is_listed_until_pdf_arrives(isolated_runtime, tmp_path):
    db_path = tmp_path / "billing.db"
    token = _seed_user(db_path)
    client = TestClient(app)

    excel = client.post(
        f"/picking/orders/excel?token={token}",
        files={"file": ("orders.xlsx", _excel_bytes(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    )
    assert excel.status_code == 200, excel.text
    pdf = client.post(
        f"/picking/orders/pdf?token={token}",
        files={"file": ("wave1.pdf", _pdf_bytes(["689000000001", "689000000002"]), "application/pdf")},
    )
    assert pdf.status_code == 200, pdf.text

    dashboard = client.get(f"/picking/dashboard?token={token}").json()
    missing = [item["invoiceNo"] for item in dashboard["missingPdfInvoices"]]
    assert missing == ["689000000003"]

    printed = client.post(f"/picking/marks/print?token={token}", json={})
    assert printed.status_code == 200, printed.text
    assert "689000000003" not in [item["invoiceNo"] for item in printed.json()["invoices"]]

    later = client.post(
        f"/picking/orders/pdf?token={token}",
        files={"file": ("wave2.pdf", _pdf_bytes(["689000000003"]), "application/pdf")},
    )
    assert later.status_code == 200, later.text
    dashboard = client.get(f"/picking/dashboard?token={token}").json()
    assert dashboard["missingPdfInvoices"] == []

    printed = client.post(f"/picking/marks/print?token={token}", json={})
    assert printed.status_code == 200, printed.text
    assert "689000000003" in [item["invoiceNo"] for item in printed.json()["invoices"]]


def test_combo_becomes_picked_when_batch_finishes(isolated_runtime, tmp_path):
    db_path = tmp_path / "billing.db"
    token = _seed_user(db_path)
    _seed_orders(db_path)
    _seed_pdfs(db_path, ["INV-1001", "INV-1002"])
    client = TestClient(app)

    marked = client.post(f"/picking/marks/assign?token={token}")
    assert marked.status_code == 200, marked.text
    start = client.post(
        f"/picking/batches?token={token}",
        json={
            "cartId": "A01",
            "mode": "multi_only",
            "markStart": 1,
            "markEnd": 2,
            "singleToteCount": 0,
            "singleToteCapacity": 50,
            "requestId": "status-start",
        },
    )
    assert start.status_code == 200, start.text
    batch_id = start.json()["batchId"]
    begin = client.post(
        f"/picking/batches/{batch_id}/begin?token={token}",
        json={"requestId": "status-begin", "expectedVersion": start.json()["version"]},
    )
    snap = _finish_batch(client, token, batch_id, begin.json())
    assert snap["stage"] == "batch_done"

    with sqlite3.connect(db_path) as con:
        statuses = dict(con.execute("SELECT invoice_no, status FROM wh_order WHERE invoice_no IN ('INV-1001','INV-1002')"))
    assert statuses == {"INV-1001": "picked", "INV-1002": "picked"}

    live = client.get(f"/picking/live?token={token}").json()
    assert live["outbound"]["comboAssigned"] == 0
    assert live["outbound"]["comboPicked"] == 2


def test_closing_unfinished_batch_reopens_invoices(isolated_runtime, tmp_path):
    db_path = tmp_path / "billing.db"
    token = _seed_user(db_path)
    _seed_orders(db_path)
    _seed_pdfs(db_path, ["INV-1001", "INV-1002"])
    client = TestClient(app)

    client.post(f"/picking/marks/assign?token={token}")
    start = client.post(
        f"/picking/batches?token={token}",
        json={
            "cartId": "A01",
            "mode": "multi_only",
            "markStart": 1,
            "markEnd": 2,
            "singleToteCount": 0,
            "singleToteCapacity": 50,
            "requestId": "close-start",
        },
    )
    assert start.status_code == 200, start.text
    closed = client.post(f"/picking/batches/{start.json()['batchId']}/close?token={token}")
    assert closed.status_code == 200, closed.text

    with sqlite3.connect(db_path) as con:
        statuses = dict(con.execute("SELECT invoice_no, status FROM wh_order WHERE invoice_no IN ('INV-1001','INV-1002')"))
    assert statuses == {"INV-1001": "open", "INV-1002": "open"}

    preview = client.post(
        f"/picking/preview?token={token}",
        json={
            "cartId": "A01",
            "mode": "multi_only",
            "markStart": 1,
            "markEnd": 2,
            "singleToteCount": 0,
            "singleToteCapacity": 50,
        },
    )
    assert preview.status_code == 200, preview.text
    assert preview.json()["invoices"] == 2
