"""운영 DB와 업로드 파일을 네이버 클라우드 Object Storage에 날짜별로 백업한다."""
from __future__ import annotations

import json
import logging
import os
import socket
import sqlite3
import tempfile
import zipfile
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from backend.app.config import settings

_log = logging.getLogger("backup")
KST = ZoneInfo("Asia/Seoul")
_LOCK_STALE_SECONDS = 2 * 60 * 60
_RETRY_AFTER_SECONDS = 15 * 60


def backup_configured() -> bool:
    return bool(
        settings.NCLOUD_ACCESS_KEY.strip()
        and settings.NCLOUD_SECRET_KEY.strip()
        and settings.NCLOUD_BACKUP_BUCKET.strip()
    )


def now_kst() -> datetime:
    return datetime.now(KST)


def backup_prefix(day: datetime | None = None) -> str:
    stamp = (day or now_kst()).strftime("%Y-%m-%d")
    return f"daily/{stamp}/"


def _db_path() -> Path:
    return Path(os.getenv("BILLING_DB") or os.getenv("DATABASE_PATH") or settings.DATABASE_PATH)


def _upload_dir() -> Path:
    return Path(settings.UPLOAD_DIR)


def _lock_path() -> Path:
    return _db_path().parent / ".backup.lock"


def _fail_path() -> Path:
    return _db_path().parent / ".backup.fail"


def recently_failed() -> bool:
    path = _fail_path()
    if not path.exists():
        return False
    age = now_kst().timestamp() - path.stat().st_mtime
    return age < _RETRY_AFTER_SECONDS


def _mark_failed() -> None:
    path = _fail_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(now_kst().isoformat(timespec="seconds"), encoding="utf-8")


def _clear_failed() -> None:
    try:
        _fail_path().unlink()
    except OSError:
        pass


def copy_sqlite(src_path: Path, dst_path: Path) -> None:
    dst_path.parent.mkdir(parents=True, exist_ok=True)
    src = sqlite3.connect(f"file:{src_path.as_posix()}?mode=ro", uri=True)
    dst = sqlite3.connect(dst_path)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()


def build_backup_zip(zip_path: Path) -> dict[str, Any]:
    db_path = _db_path()
    upload_dir = _upload_dir()
    if not db_path.exists():
        raise FileNotFoundError(f"DB가 없습니다: {db_path}")

    zip_path.parent.mkdir(parents=True, exist_ok=True)
    file_count = 0
    with tempfile.TemporaryDirectory(prefix="tillion-backup-") as tmp:
        copied_db = Path(tmp) / "billing.db"
        copy_sqlite(db_path, copied_db)
        manifest = {
            "created_at": now_kst().isoformat(timespec="seconds"),
            "db": "billing.db",
            "uploads": "uploads/",
        }
        with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.write(copied_db, "billing.db")
            zf.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
            if upload_dir.exists():
                for path in upload_dir.rglob("*"):
                    if not path.is_file():
                        continue
                    if path.name in {".write_probe", ".backup.lock"}:
                        continue
                    zf.write(path, Path("uploads") / path.relative_to(upload_dir))
                    file_count += 1
    return {
        "zip_path": str(zip_path),
        "db_bytes": db_path.stat().st_size,
        "upload_files": file_count,
        "zip_bytes": zip_path.stat().st_size,
    }


def _s3_client():
    import boto3
    from botocore.config import Config

    # boto3 1.36+ 기본 CRC 체크섬은 네이버 클라우드가 AccessDenied로 거절한다.
    return boto3.client(
        "s3",
        endpoint_url=settings.NCLOUD_BACKUP_ENDPOINT,
        region_name=settings.NCLOUD_BACKUP_REGION,
        aws_access_key_id=settings.NCLOUD_ACCESS_KEY,
        aws_secret_access_key=settings.NCLOUD_SECRET_KEY,
        config=Config(
            signature_version="s3v4",
            s3={"addressing_style": "path"},
            request_checksum_calculation="when_required",
            response_checksum_validation="when_required",
        ),
    )


def _list_keys(client, prefix: str) -> list[str]:
    keys: list[str] = []
    token = None
    while True:
        kwargs: dict[str, Any] = {"Bucket": settings.NCLOUD_BACKUP_BUCKET, "Prefix": prefix}
        if token:
            kwargs["ContinuationToken"] = token
        response = client.list_objects_v2(**kwargs)
        for item in response.get("Contents") or []:
            key = item.get("Key")
            if key:
                keys.append(key)
        if not response.get("IsTruncated"):
            break
        token = response.get("NextContinuationToken")
    return keys


def today_backup_exists(client=None) -> bool:
    client = client or _s3_client()
    return bool(_list_keys(client, backup_prefix()))


def prune_old_backups(client=None, keep_days: int | None = None) -> int:
    client = client or _s3_client()
    keep = settings.BACKUP_KEEP_DAYS if keep_days is None else keep_days
    cutoff = (now_kst() - timedelta(days=keep)).date()
    deleted = 0
    for key in _list_keys(client, "daily/"):
        parts = key.split("/")
        if len(parts) < 2:
            continue
        try:
            day = datetime.strptime(parts[1], "%Y-%m-%d").date()
        except ValueError:
            continue
        if day < cutoff:
            client.delete_object(Bucket=settings.NCLOUD_BACKUP_BUCKET, Key=key)
            deleted += 1
    return deleted


def _lock_token() -> str:
    return f"{socket.gethostname()}:{os.getpid()}"


def _lock_holder_alive(token: str) -> bool:
    try:
        host, pid_text = token.split(":", 1)
        pid = int(pid_text)
    except ValueError:
        return False
    if host != socket.gethostname():
        return False
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def _acquire_lock() -> int | None:
    lock_path = _lock_path()
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    if lock_path.exists():
        age = now_kst().timestamp() - lock_path.stat().st_mtime
        try:
            token = lock_path.read_text(encoding="ascii").strip()
        except OSError:
            token = ""
        stale = age > _LOCK_STALE_SECONDS or not _lock_holder_alive(token)
        if stale:
            try:
                lock_path.unlink()
            except OSError:
                return None
        else:
            return None
    try:
        fd = os.open(str(lock_path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        return None
    os.write(fd, _lock_token().encode("ascii"))
    return fd


def _release_lock(fd: int | None) -> None:
    if fd is None:
        return
    try:
        os.close(fd)
    except OSError:
        pass
    try:
        _lock_path().unlink()
    except OSError:
        pass


def run_backup(*, force: bool = False) -> dict[str, Any]:
    if not backup_configured():
        return {"ok": False, "skipped": True, "reason": "backup_not_configured"}
    if not force and recently_failed():
        return {"ok": False, "skipped": True, "reason": "backup_retry_wait"}

    fd = _acquire_lock()
    if fd is None:
        return {"ok": False, "skipped": True, "reason": "backup_locked"}

    try:
        client = _s3_client()
        if not force and today_backup_exists(client):
            _clear_failed()
            return {"ok": True, "skipped": True, "reason": "already_backed_up_today"}

        stamp = now_kst().strftime("%Y%m%d-%H%M%S")
        object_key = f"{backup_prefix()}tillion-backup-{stamp}.zip"
        with tempfile.TemporaryDirectory(prefix="tillion-backup-zip-") as tmp:
            zip_path = Path(tmp) / f"tillion-backup-{stamp}.zip"
            built = build_backup_zip(zip_path)
            client.upload_file(str(zip_path), settings.NCLOUD_BACKUP_BUCKET, object_key)
        deleted = prune_old_backups(client)
        result = {
            "ok": True,
            "skipped": False,
            "bucket": settings.NCLOUD_BACKUP_BUCKET,
            "key": object_key,
            "deleted": deleted,
            **built,
        }
        _clear_failed()
        _log.info("[backup] uploaded %s", object_key)
        return result
    except Exception as exc:
        _mark_failed()
        _log.exception("[backup] failed")
        return {"ok": False, "skipped": False, "reason": str(exc)}
    finally:
        _release_lock(fd)


def should_run_scheduled_backup(now: datetime | None = None) -> bool:
    current = now or now_kst()
    return current.hour >= int(settings.BACKUP_HOUR_KST)
