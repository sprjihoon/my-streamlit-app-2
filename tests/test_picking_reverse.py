"""단건 역발행 API. 임시 DB만 사용하고 실제 프린터·이지오토는 호출하지 않는다."""
from __future__ import annotations

import sqlite3

from fastapi.testclient import TestClient

from backend.app.main import app
from tests.test_picking import _seed_orders, _seed_pdfs, _seed_user


def test_reverse_scan_issues_single_and_rejects_combo(isolated_runtime, tmp_path):
    db_path = tmp_path / "billing.db"
    token = _seed_user(db_path)
    _seed_orders(db_path)
    _seed_pdfs(db_path, ["INV-1001", "INV-1002", "INV-2001", "INV-2002"])
    client = TestClient(app)

    queue = client.get(f"/picking/reverse/queue?token={token}")
    assert queue.status_code == 200, queue.text
    pending = [item["invoiceNo"] for item in queue.json()["pending"]]
    assert pending == ["INV-2001", "INV-2002"]
    assert "INV-1002" not in pending

    combo = client.post(
        f"/picking/reverse/scan?token={token}",
        json={"requestId": "rev-combo", "barcode": "8801"},
    )
    assert combo.status_code == 400
    assert "합포장" in combo.json()["detail"]["message"]

    scanned = client.post(
        f"/picking/reverse/scan?token={token}",
        json={"requestId": "rev-single", "barcode": "8803"},
    )
    assert scanned.status_code == 200, scanned.text
    assert scanned.json()["invoiceNo"] == "INV-2001"
    assert scanned.json()["isSingle"] is True

    pdf = client.get(f"/picking/reverse/INV-2001/pdf?token={token}")
    assert pdf.status_code == 200
    assert pdf.content[:4] == b"%PDF"

    done = client.post(
        f"/picking/reverse/INV-2001/complete?token={token}",
        json={"requestId": "rev-done"},
    )
    assert done.status_code == 200, done.text
    assert done.json()["status"] == "issued"

    again = client.post(
        f"/picking/reverse/scan?token={token}",
        json={"requestId": "rev-again", "barcode": "8803"},
    )
    assert again.status_code == 400

    with sqlite3.connect(db_path) as con:
        status = con.execute("SELECT status FROM wh_order WHERE invoice_no = 'INV-2001'").fetchone()[0]
        combo_status = con.execute("SELECT status FROM wh_order WHERE invoice_no = 'INV-1002'").fetchone()[0]
    assert status == "issued"
    assert combo_status == "open"


def test_reverse_waits_until_tote_single_is_picked(isolated_runtime, tmp_path):
    db_path = tmp_path / "billing.db"
    token = _seed_user(db_path)
    _seed_orders(db_path)
    _seed_pdfs(db_path, ["INV-2001", "INV-2002"])
    client = TestClient(app)

    start = client.post(
        f"/picking/batches?token={token}",
        json={
            "cartId": "A01",
            "mode": "single_only",
            "markStart": 1,
            "markEnd": 1,
            "singleToteCount": 2,
            "singleToteCapacity": 50,
            "requestId": "rev-batch",
        },
    )
    assert start.status_code == 200, start.text
    snap = start.json()
    blocked = client.post(
        f"/picking/reverse/scan?token={token}",
        json={"requestId": "rev-blocked", "barcode": "8803"},
    )
    assert blocked.status_code == 400

    begun = client.post(
        f"/picking/batches/{snap['batchId']}/begin?token={token}",
        json={"requestId": "rev-begin", "expectedVersion": snap["version"]},
    )
    assert begun.status_code == 200, begun.text
    current = begun.json()
    scanned = client.post(
        f"/picking/batches/{snap['batchId']}/scan?token={token}",
        json={"requestId": "rev-pick-scan", "expectedVersion": current["version"], "barcode": current["product"]["barcode"]},
    )
    assert scanned.status_code == 200, scanned.text
    active = scanned.json()["snapshot"]
    tote = next(item for item in active["totes"] if item["status"] == "lit")
    put = client.post(
        f"/picking/batches/{snap['batchId']}/put?token={token}",
        json={
            "requestId": "rev-put",
            "expectedVersion": active["version"],
            "destination": {"type": "tote", "id": tote["id"]},
            "qty": tote["target"],
        },
    )
    assert put.status_code == 200, put.text

    issued = client.post(
        f"/picking/reverse/scan?token={token}",
        json={"requestId": "rev-picked", "barcode": current["product"]["barcode"]},
    )
    assert issued.status_code == 200, issued.text
    assert issued.json()["invoiceNo"] in {"INV-2001", "INV-2002"}
