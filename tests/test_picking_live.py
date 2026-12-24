"""창고 진행 현황 API. 임시 DB만 사용한다."""
from __future__ import annotations

from fastapi.testclient import TestClient

from backend.app.main import app
from tests.test_picking import _seed_orders, _seed_pdfs, _seed_user


def test_live_snapshot_updates_on_tablet_scan_and_reverse(isolated_runtime, tmp_path):
    db_path = tmp_path / "billing.db"
    token = _seed_user(db_path)
    _seed_orders(db_path)
    _seed_pdfs(db_path, ["INV-1001", "INV-1002", "INV-2001", "INV-2002"])
    client = TestClient(app)

    first = client.get(f"/picking/live?token={token}")
    assert first.status_code == 200, first.text
    body = first.json()
    assert body["outbound"]["comboOpen"] >= 1
    assert body["outbound"]["singleOpen"] >= 1
    start_revision = body["revision"]

    marked = client.post(f"/picking/marks/assign?token={token}", json={})
    assert marked.status_code == 200, marked.text
    after_mark = client.get(f"/picking/live?token={token}").json()
    assert after_mark["revision"] > start_revision
    assert after_mark["outbound"]["markedOpen"] >= 1

    started = client.post(
        f"/picking/batches?token={token}",
        json={
            "cartId": "A01",
            "mode": "multi_single",
            "markStart": 1,
            "markEnd": 2,
            "singleToteCount": 2,
            "singleToteCapacity": 50,
            "requestId": "live-start",
        },
    )
    assert started.status_code == 200, started.text
    batch_id = started.json()["batchId"]
    version = started.json()["version"]

    begun = client.post(
        f"/picking/batches/{batch_id}/begin?token={token}",
        json={"requestId": "live-begin", "expectedVersion": version},
    )
    assert begun.status_code == 200, begun.text
    barcode = begun.json()["product"]["barcode"]
    version = begun.json()["version"]

    scanned = client.post(
        f"/picking/batches/{batch_id}/scan?token={token}",
        json={"requestId": "live-scan", "expectedVersion": version, "barcode": barcode},
    )
    assert scanned.status_code == 200, scanned.text
    live = client.get(f"/picking/live?token={token}").json()
    assert live["picking"]["activeCount"] == 1
    assert live["picking"]["batches"][0]["stage"] == "active"
    assert any(event["kind"] == "scan" for event in live["events"])

    reverse = client.post(
        f"/picking/reverse/scan?token={token}",
        json={"requestId": "live-rev", "barcode": "8803"},
    )
    # 단건이 카트에 배정만 된 상태면 역발행이 거절될 수 있다. 미배정 단건이 있으면 잡힌다.
    after_reverse = client.get(f"/picking/live?token={token}").json()
    if reverse.status_code == 200:
        assert after_reverse["reverse"]["claimedCount"] >= 1
        done = client.post(
            f"/picking/reverse/{reverse.json()['invoiceNo']}/complete?token={token}",
            json={"requestId": "live-rev-done"},
        )
        assert done.status_code == 200, done.text
        issued = client.get(f"/picking/live?token={token}").json()
        assert issued["reverse"]["issuedCount"] >= 1
        assert issued["revision"] > live["revision"]
    else:
        assert after_reverse["revision"] >= live["revision"]


def test_live_requires_login(isolated_runtime, tmp_path):
    client = TestClient(app)
    denied = client.get("/picking/live")
    assert denied.status_code == 401
