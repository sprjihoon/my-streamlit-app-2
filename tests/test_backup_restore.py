"""관리자 확인 후 백업 복원. 실제 billing.db 와 네이버 클라우드는 쓰지 않는다."""
from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from fastapi.testclient import TestClient

from backend.app.config import settings
from backend.app.main import app
from backend.app.services import backup


class MemoryStore:
    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}

    def list_objects_v2(self, **kwargs):
        prefix = kwargs.get("Prefix") or ""
        contents = []
        for key, body in self.objects.items():
            if key.startswith(prefix):
                contents.append(
                    {
                        "Key": key,
                        "Size": len(body),
                        "LastModified": datetime(2026, 12, 30, 6, 58, tzinfo=timezone.utc),
                    }
                )
        return {"Contents": contents, "IsTruncated": False}

    def upload_file(self, filename, bucket, key):
        self.objects[key] = Path(filename).read_bytes()

    def download_file(self, bucket, key, filename):
        Path(filename).write_bytes(self.objects[key])

    def delete_object(self, **kwargs):
        self.objects.pop(kwargs.get("Key"), None)


def _login(client: TestClient, username: str, password: str) -> str:
    res = client.post("/auth/login", json={"username": username, "password": password})
    assert res.status_code == 200, res.text
    return res.json()["token"]


def _write_marker(db_path: Path, value: str) -> None:
    with sqlite3.connect(db_path) as con:
        con.execute("CREATE TABLE IF NOT EXISTS restore_marker (value TEXT)")
        con.execute("DELETE FROM restore_marker")
        con.execute("INSERT INTO restore_marker (value) VALUES (?)", (value,))
        con.commit()


def _read_marker(db_path: Path) -> str:
    with sqlite3.connect(db_path) as con:
        row = con.execute("SELECT value FROM restore_marker").fetchone()
    return row[0]


def test_list_and_restore_requires_admin_and_confirm(isolated_runtime, monkeypatch):
    store = MemoryStore()
    monkeypatch.setattr(settings, "NCLOUD_ACCESS_KEY", "test-access")
    monkeypatch.setattr(settings, "NCLOUD_SECRET_KEY", "test-secret")
    monkeypatch.setattr(settings, "NCLOUD_BACKUP_BUCKET", "tillion-backup")
    monkeypatch.setattr(backup, "_s3_client", lambda: store)
    monkeypatch.setattr(backup, "_RESTORE_SETTLE_SECONDS", 0)

    db_path = isolated_runtime["db"]
    upload_dir = isolated_runtime["uploads"]
    _write_marker(db_path, "before")
    (upload_dir / "label.pdf").write_bytes(b"%PDF-before")

    client = TestClient(app)
    admin = _login(client, "admin", "admin123")
    staff_login = client.post("/auth/login", json={"username": "pick1", "password": "1234"})
    assert staff_login.status_code == 200, staff_login.text
    staff = staff_login.json()["token"]

    denied = client.get(f"/backup/list?token={staff}")
    assert denied.status_code == 403

    first = backup.run_backup(force=True)
    assert first["ok"] is True
    key = first["key"]

    listed = client.get(f"/backup/list?token={admin}")
    assert listed.status_code == 200
    assert listed.json()["items"][0]["key"] == key

    _write_marker(db_path, "after")
    (upload_dir / "label.pdf").write_bytes(b"%PDF-after")

    no_confirm = client.post(
        f"/backup/restore?token={admin}",
        json={"key": key, "confirm": False, "confirm_text": ""},
    )
    assert no_confirm.status_code == 400
    assert _read_marker(db_path) == "after"

    restored = client.post(
        f"/backup/restore?token={admin}",
        json={"key": key, "confirm": True, "confirm_text": "복원"},
    )
    assert restored.status_code == 200, restored.text
    body = restored.json()
    assert body["ok"] is True
    assert body["relogin"] is True
    assert body["safety_key"]
    assert body["safety_key"] != key
    assert _read_marker(db_path) == "before"
    assert (upload_dir / "label.pdf").read_bytes() == b"%PDF-before"


def test_leftover_restore_lock_from_previous_host_is_cleared(isolated_runtime):
    lock_path = backup._restore_lock_path()
    lock_path.write_text("old-host:1", encoding="ascii")
    assert backup.restore_in_progress() is False
    assert not lock_path.exists()


def test_restore_rejects_invalid_key(isolated_runtime, monkeypatch):
    monkeypatch.setattr(settings, "NCLOUD_ACCESS_KEY", "test-access")
    monkeypatch.setattr(settings, "NCLOUD_SECRET_KEY", "test-secret")
    client = TestClient(app)
    admin = _login(client, "admin", "admin123")
    res = client.post(
        f"/backup/restore?token={admin}",
        json={"key": "../secret.zip", "confirm": True, "confirm_text": "복원"},
    )
    assert res.status_code == 400
