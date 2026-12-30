"""운영 DB·업로드 백업. 실제 billing.db 와 네이버 클라우드는 쓰지 않는다."""
from __future__ import annotations

import sqlite3
import zipfile
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from backend.app.config import settings
from backend.app.services import backup


def _seed_db(path: Path) -> None:
    with sqlite3.connect(path) as con:
        con.execute("CREATE TABLE sample (id INTEGER PRIMARY KEY, name TEXT)")
        con.execute("INSERT INTO sample (name) VALUES ('kept')")
        con.commit()


def test_sqlite_backup_copies_rows(tmp_path):
    src = tmp_path / "billing.db"
    dst = tmp_path / "copy.db"
    _seed_db(src)
    backup.copy_sqlite(src, dst)
    with sqlite3.connect(dst) as con:
        name = con.execute("SELECT name FROM sample").fetchone()[0]
    assert name == "kept"


def test_backup_zip_includes_db_and_uploads(isolated_runtime, tmp_path):
    db_path = isolated_runtime["db"]
    upload_dir = isolated_runtime["uploads"]
    _seed_db(db_path)
    pdf = upload_dir / "warehouse" / "pdf"
    pdf.mkdir(parents=True)
    (pdf / "label.pdf").write_bytes(b"%PDF-sample")

    zip_path = tmp_path / "backup.zip"
    built = backup.build_backup_zip(zip_path)
    assert built["upload_files"] == 1
    with zipfile.ZipFile(zip_path) as zf:
        names = set(zf.namelist())
        assert "billing.db" in names
        assert "manifest.json" in names
        assert "uploads/warehouse/pdf/label.pdf" in names
        extracted = tmp_path / "billing.db"
        extracted.write_bytes(zf.read("billing.db"))
    with sqlite3.connect(extracted) as con:
        name = con.execute("SELECT name FROM sample").fetchone()[0]
    assert name == "kept"


def test_run_backup_skips_without_keys(monkeypatch):
    monkeypatch.setattr(settings, "NCLOUD_ACCESS_KEY", "")
    monkeypatch.setattr(settings, "NCLOUD_SECRET_KEY", "")
    result = backup.run_backup()
    assert result["skipped"] is True
    assert result["reason"] == "backup_not_configured"


def test_run_backup_uploads_zip(isolated_runtime, monkeypatch):
    db_path = isolated_runtime["db"]
    _seed_db(db_path)
    uploaded: dict[str, str] = {}

    class FakeClient:
        def list_objects_v2(self, **kwargs):
            return {"Contents": [], "IsTruncated": False}

        def upload_file(self, filename, bucket, key):
            uploaded["bucket"] = bucket
            uploaded["key"] = key
            uploaded["filename"] = filename
            assert Path(filename).exists()

        def delete_object(self, **kwargs):
            raise AssertionError("fresh backup should not delete")

    monkeypatch.setattr(settings, "NCLOUD_ACCESS_KEY", "test-access")
    monkeypatch.setattr(settings, "NCLOUD_SECRET_KEY", "test-secret")
    monkeypatch.setattr(settings, "NCLOUD_BACKUP_BUCKET", "tillion-backup")
    monkeypatch.setattr(backup, "_s3_client", lambda: FakeClient())

    result = backup.run_backup()
    assert result["ok"] is True
    assert result["skipped"] is False
    assert uploaded["bucket"] == "tillion-backup"
    assert uploaded["key"].startswith("daily/")
    assert uploaded["key"].endswith(".zip")


def test_scheduled_backup_waits_until_hour():
    before = datetime(2026, 12, 30, 2, 59, tzinfo=ZoneInfo("Asia/Seoul"))
    after = datetime(2026, 12, 30, 3, 0, tzinfo=ZoneInfo("Asia/Seoul"))
    assert backup.should_run_scheduled_backup(before) is False
    assert backup.should_run_scheduled_backup(after) is True


def test_s3_client_disables_ncp_rejected_checksums(monkeypatch):
    captured: dict[str, object] = {}

    def fake_client(service, **kwargs):
        captured["service"] = service
        captured["config"] = kwargs.get("config")
        return object()

    monkeypatch.setattr(settings, "NCLOUD_ACCESS_KEY", "test-access")
    monkeypatch.setattr(settings, "NCLOUD_SECRET_KEY", "test-secret")
    monkeypatch.setattr("boto3.client", fake_client)

    backup._s3_client()
    config = captured["config"]
    assert captured["service"] == "s3"
    assert config.signature_version == "s3v4"
    assert config.s3["addressing_style"] == "path"
    assert config.request_checksum_calculation == "when_required"
    assert config.response_checksum_validation == "when_required"


def test_run_backup_waits_after_failure(isolated_runtime, monkeypatch):
    monkeypatch.setattr(settings, "NCLOUD_ACCESS_KEY", "test-access")
    monkeypatch.setattr(settings, "NCLOUD_SECRET_KEY", "test-secret")
    backup._mark_failed()
    result = backup.run_backup()
    assert result["skipped"] is True
    assert result["reason"] == "backup_retry_wait"


def test_stale_lock_from_previous_host_is_replaced(isolated_runtime):
    lock_path = backup._lock_path()
    lock_path.write_text("old-host:1", encoding="ascii")
    fd = backup._acquire_lock()
    assert fd is not None
    backup._release_lock(fd)
    assert not lock_path.exists()
