"""키보드형 바코드 스캐너 입력을 받는다."""
from __future__ import annotations

import threading
import time
from typing import Callable

try:
    import keyboard

    HAS_KEYBOARD = True
except Exception:
    HAS_KEYBOARD = False
    keyboard = None


class ScannerListener:
    SCAN_SPEED_THRESHOLD = 120
    SCAN_HEAD_PROTECT_LEN = 10
    MIN_BARCODE_LENGTH = 4

    def __init__(self, on_barcode: Callable[[str], None]):
        self.on_barcode = on_barcode
        self._buffer = ""
        self._running = False
        self._paused = False
        self._lock = threading.Lock()
        self._last_key_time = 0.0
        self._hook = None

    def start(self) -> tuple[bool, str]:
        if not HAS_KEYBOARD:
            return False, "keyboard 모듈이 없어 전역 스캐너를 쓸 수 없습니다. 입력칸에 스캔하세요."
        if self._running:
            return True, "스캐너 대기 중"
        try:
            self._hook = keyboard.on_press(self._on_key)
            self._running = True
            return True, "스캐너 대기 중"
        except Exception as exc:
            return False, f"스캐너 시작 실패: {exc}"

    def stop(self) -> None:
        if HAS_KEYBOARD and self._hook is not None:
            try:
                keyboard.unhook(self._hook)
            except Exception:
                pass
        self._running = False

    def pause(self) -> None:
        self._paused = True
        with self._lock:
            self._buffer = ""

    def resume(self) -> None:
        with self._lock:
            self._buffer = ""
        self._paused = False

    def _on_key(self, event) -> None:
        if not self._running or self._paused:
            return
        now = time.time() * 1000
        with self._lock:
            diff = now - self._last_key_time
            self._last_key_time = now
            name = event.name or ""
            if name == "enter":
                barcode = self._buffer.strip()
                self._buffer = ""
                if len(barcode) >= self.MIN_BARCODE_LENGTH:
                    self.on_barcode(barcode)
                return
            if name == "backspace":
                self._buffer = ""
                return
            if len(name) == 1:
                if not self._buffer or len(self._buffer) < self.SCAN_HEAD_PROTECT_LEN or diff <= self.SCAN_SPEED_THRESHOLD:
                    self._buffer += name
                else:
                    self._buffer = name
