"""창고 피킹 API. 임시 DB만 사용하고 실제 출력·운영 DB는 건드리지 않는다."""
from __future__ import annotations

import sqlite3

from fastapi.testclient import TestClient

from backend.app.api.picking import ensure_picking_tables
from backend.app.main import app
from backend.app.services.picking.batch_planner import OrderLine, is_single_invoice, plan_batch
from backend.app.services.picking.location_route import parse_location, stop_key


def _seed_user(db_path, token="tok-pick"):
    with sqlite3.connect(db_path) as con:
        con.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                user_id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT UNIQUE NOT NULL,
                password_hash TEXT NOT NULL,
                nickname TEXT NOT NULL,
                is_admin INTEGER DEFAULT 0
            )
            """
        )
        con.execute(
            """
            CREATE TABLE IF NOT EXISTS sessions (
                token TEXT PRIMARY KEY,
                user_id INTEGER,
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        con.execute(
            "INSERT INTO users (username, password_hash, nickname, is_admin) VALUES (?,?,?,?)",
            ("staff", "x", "물류담당", 0),
        )
        con.execute("INSERT INTO sessions (token, user_id) VALUES (?, 1)", (token,))
        con.commit()
    return token


def _seed_orders(db_path):
    ensure_picking_tables()
    rows = [
        ("INV-1001", "2026-12-01T09:00:00", 1, "SKU-A", "8801", "긴급티", "3A-1-5-1", 2),
        ("INV-1002", "2026-12-01T10:00:00", 0, "SKU-A", "8801", "긴급티", "3A-1-5-1", 1),
        ("INV-1002", "2026-12-01T10:00:00", 0, "SKU-B", "8802", "후드", "3A-1-6-1", 1),
        ("INV-2001", "2026-12-02T09:00:00", 0, "SKU-C", "8803", "단건양말", "3A-1-5-2", 1),
        ("INV-2002", "2026-12-03T09:00:00", 0, "SKU-D", "8804", "먼단건", "3C-9-1-1", 1),
    ]
    with sqlite3.connect(db_path) as con:
        seen = set()
        for invoice, ordered, urgent, sku, barcode, name, location, qty in rows:
            if invoice not in seen:
                con.execute(
                    "INSERT INTO wh_order (invoice_no, ordered_at, status, urgent) VALUES (?,?, 'open', ?)",
                    (invoice, ordered, urgent),
                )
                seen.add(invoice)
            con.execute(
                "INSERT INTO wh_order_line (invoice_no, sku, barcode, name, location, qty) VALUES (?,?,?,?,?,?)",
                (invoice, sku, barcode, name, location, qty),
            )
        con.commit()


def _seed_pdfs(db_path, invoices):
    import fitz
    from pathlib import Path

    from backend.app.config import settings

    folder = Path(settings.UPLOAD_DIR) / "warehouse" / "pdf"
    folder.mkdir(parents=True, exist_ok=True)
    stored = folder / "seed.pdf"
    doc = fitz.open()
    for invoice in invoices:
        page = doc.new_page()
        page.insert_text((72, 72), invoice)
    doc.save(stored)
    doc.close()
    ensure_picking_tables()
    with sqlite3.connect(db_path) as con:
        cur = con.execute(
            "INSERT INTO wh_pdf_file (filename, stored_path, page_count, uploaded_by, created_at) VALUES (?,?,?,?,?)",
            ("seed.pdf", str(stored), len(invoices), "test", "2026-12-24T00:00:00"),
        )
        file_id = cur.lastrowid
        for index, invoice in enumerate(invoices):
            con.execute(
                "INSERT INTO wh_pdf_page (file_id, page_index, invoice_no, matched) VALUES (?,?,?,1)",
                (file_id, index, invoice),
            )
        con.commit()


def test_location_stop_and_single_rule():
    parsed = parse_location("3A-1-5-1")
    assert parsed is not None
    assert parsed.floor == 3 and parsed.level == 5
    assert stop_key("3A-1-5-1") == "3A-1"
    assert stop_key("3A-1-6-2") == "3A-1"
    lines = [OrderLine("A", "S", "1", "n", "A-02-01", 1, "2026-01-01")]
    assert is_single_invoice(lines) is True
    lines.append(OrderLine("A", "S", "1", "n", "A-02-01", 1, "2026-01-01"))
    assert is_single_invoice(lines) is False


def test_urgent_gets_front_bin_and_route_includes_nearby_single():
    lines = [
        OrderLine("M1", "A", "1", "티", "3B-2-1-1", 1, "2026-12-01", False),
        OrderLine("M1", "B", "2", "후드", "3B-2-1-2", 1, "2026-12-01", False),
        OrderLine("M2", "A", "1", "티", "3A-1-1-1", 1, "2026-12-02", True),
        OrderLine("M2", "C", "3", "가방", "3A-1-1-2", 1, "2026-12-02", True),
        OrderLine("S1", "D", "4", "단건", "3A-1-1-3", 1, "2026-12-01", False),
        OrderLine("S2", "E", "5", "먼단건", "3C-9-1-1", 1, "2026-12-01", False),
    ]
    planned = plan_batch(lines, mode="multi_single", invoice_count=2, single_tote_count=2, single_tote_capacity=50)
    assert planned["invoices"][0]["invoiceNo"] == "M2"
    assert planned["invoices"][0]["bin"] == 1
    assert "S1" in planned["singles"]
    assert "S2" not in planned["singles"]


def test_picking_api_scan_put_and_idempotent_retry(isolated_runtime, tmp_path):
    db_path = tmp_path / "billing.db"
    token = _seed_user(db_path)
    _seed_orders(db_path)
    _seed_pdfs(db_path, ["INV-1001", "INV-1002"])
    client = TestClient(app)

    preview = client.post(
        f"/picking/preview?token={token}",
        json={
            "cartId": "A01",
            "mode": "multi_single",
            "invoiceCount": 10,
            "singleToteCount": 2,
            "singleToteCapacity": 50,
            "binCapacity": None,
        },
    )
    assert preview.status_code == 200
    assert preview.json()["invoices"] == 2
    assert preview.json()["singles"] == 1

    start = client.post(
        f"/picking/batches?token={token}",
        json={
            "cartId": "A01",
            "mode": "multi_single",
            "invoiceCount": 10,
            "singleToteCount": 2,
            "singleToteCapacity": 50,
            "binCapacity": None,
            "requestId": "start-1",
        },
    )
    assert start.status_code == 200
    snap = start.json()
    batch_id = snap["batchId"]
    assert snap["stage"] == "printing"
    assert snap["bins"][0]["urgent"] is True

    printed = client.post(f"/picking/print-jobs/{batch_id}/complete?token={token}")
    assert printed.status_code == 200
    snap = printed.json()
    assert snap["stage"] == "print_ready"

    again = client.post(
        f"/picking/batches?token={token}",
        json={
            "cartId": "A01",
            "mode": "multi_single",
            "invoiceCount": 10,
            "singleToteCount": 2,
            "singleToteCapacity": 50,
            "binCapacity": None,
            "requestId": "start-1",
        },
    )
    assert again.json()["batchId"] == batch_id
    assert again.json()["stage"] == "print_ready"
    assert again.json()["version"] == snap["version"]

    begin = client.post(
        f"/picking/batches/{batch_id}/begin?token={token}",
        json={"requestId": "begin-1", "expectedVersion": snap["version"]},
    )
    assert begin.status_code == 200
    snap = begin.json()
    assert snap["stage"] == "await_scan"
    barcode = snap["product"]["barcode"]

    scan = client.post(
        f"/picking/batches/{batch_id}/scan?token={token}",
        json={"barcode": barcode, "requestId": "scan-1", "expectedVersion": snap["version"]},
    )
    assert scan.json()["result"] == "ok"
    snap = scan.json()["snapshot"]
    lit = [b for b in snap["bins"] if b["status"] == "lit"] + [t for t in snap["totes"] if t["status"] == "lit"]
    assert lit

    first = lit[0]
    dest = {"type": "bin", "id": first["no"]} if "no" in first else {"type": "tote", "id": first["id"]}
    put = client.post(
        f"/picking/batches/{batch_id}/put?token={token}",
        json={"destination": dest, "qty": first["target"], "requestId": "put-1", "expectedVersion": snap["version"]},
    )
    assert put.status_code == 200
    retry = client.post(
        f"/picking/batches/{batch_id}/put?token={token}",
        json={"destination": dest, "qty": first["target"], "requestId": "put-1", "expectedVersion": snap["version"]},
    )
    assert retry.status_code == 200
    assert retry.json()["snapshot"]["version"] == put.json()["snapshot"]["version"]

    conflict = client.post(
        f"/picking/batches/{batch_id}/undo?token={token}",
        json={"destination": dest, "requestId": "undo-1", "expectedVersion": 1},
    )
    assert conflict.status_code == 409


def test_picking_requires_login(isolated_runtime):
    client = TestClient(app)
    res = client.post(
        "/picking/preview",
        json={
            "cartId": "A01",
            "mode": "multi_only",
            "invoiceCount": 10,
            "singleToteCount": 0,
            "singleToteCapacity": 50,
        },
    )
    assert res.status_code == 401
