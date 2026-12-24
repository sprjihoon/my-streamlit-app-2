"""PC 역발행 프로그램 설정."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path


def app_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def settings_path() -> Path:
    return app_dir() / "settings.json"


DEFAULTS = {
    "server_url": "http://127.0.0.1:8000",
    "label_printer": "",
    "ezauto_enabled": True,
    "ezauto_window_title": "이지오토",
    "delay_after_tracking": 0.8,
    "delay_after_barcode": 0.3,
    "use_clipboard": False,
    "label_rotation": 270,
    "paper_width_mm": 110,
    "paper_height_mm": 168,
    "dry_run": False,
}


def load_settings() -> dict:
    data = dict(DEFAULTS)
    path = settings_path()
    if path.exists():
        try:
            data.update(json.loads(path.read_text(encoding="utf-8")))
        except Exception:
            pass
    if os.environ.get("TILLION_REVERSE_DRY_RUN") == "1":
        data["dry_run"] = True
    if os.environ.get("TILLION_REVERSE_SERVER"):
        data["server_url"] = os.environ["TILLION_REVERSE_SERVER"]
    return data


def save_settings(data: dict) -> None:
    merged = dict(DEFAULTS)
    merged.update(data)
    settings_path().write_text(json.dumps(merged, ensure_ascii=False, indent=2), encoding="utf-8")
