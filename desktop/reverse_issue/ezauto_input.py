"""이지오토 창에 송장번호와 바코드를 기존과 같은 순서로 입력한다."""
from __future__ import annotations

import time
from typing import Optional

try:
    import pyautogui

    pyautogui.FAILSAFE = True
    pyautogui.PAUSE = 0.02
    HAS_PYAUTOGUI = True
except Exception:
    HAS_PYAUTOGUI = False
    pyautogui = None

try:
    import pygetwindow as gw

    HAS_PYGETWINDOW = True
except Exception:
    HAS_PYGETWINDOW = False
    gw = None

try:
    import win32gui

    HAS_WIN32 = True
except Exception:
    HAS_WIN32 = False
    win32gui = None


class EzAutoInput:
    def __init__(self, settings: dict):
        self.enabled = bool(settings.get("ezauto_enabled", True))
        self.window_title = settings.get("ezauto_window_title") or "이지오토"
        self.delay_after_tracking = float(settings.get("delay_after_tracking") or 0.8)
        self.delay_after_barcode = float(settings.get("delay_after_barcode") or 0.3)
        self.use_clipboard = bool(settings.get("use_clipboard"))
        self.dry_run = bool(settings.get("dry_run"))
        self._original_hwnd = None

    def send_input(self, tracking_no: str, barcode: str) -> tuple[bool, str]:
        if self.dry_run:
            return True, f"[연습] 이지오토 입력: {tracking_no} / {barcode}"
        if not self.enabled:
            return False, "이지오토 입력이 꺼져 있습니다."
        if not HAS_PYAUTOGUI:
            return False, "pyautogui가 없어 이지오토에 입력할 수 없습니다."
        try:
            self._save_focus()
            if not self._activate():
                return False, f"'{self.window_title}' 창을 찾을 수 없습니다."
            time.sleep(0.2)
            if not self._type(tracking_no):
                return False, "송장번호 입력에 실패했습니다."
            pyautogui.press("enter")
            time.sleep(self.delay_after_tracking)
            if not self._type(barcode):
                return False, "바코드 입력에 실패했습니다."
            pyautogui.press("enter")
            time.sleep(self.delay_after_barcode)
            self._restore_focus()
            time.sleep(0.2)
            return True, f"이지오토 입력 완료: {tracking_no} / {barcode}"
        except Exception as exc:
            self._restore_focus()
            return False, f"이지오토 입력 오류: {exc}"

    def _activate(self) -> bool:
        if not HAS_PYGETWINDOW:
            return False
        windows = gw.getWindowsWithTitle(self.window_title)
        if not windows:
            for win in gw.getAllWindows():
                if self.window_title.lower() in (win.title or "").lower():
                    windows = [win]
                    break
        if not windows:
            return False
        win = windows[0]
        if win.isMinimized:
            win.restore()
        win.activate()
        time.sleep(0.1)
        return True

    def _type(self, text: str) -> bool:
        if self.use_clipboard:
            try:
                import win32clipboard

                win32clipboard.OpenClipboard()
                win32clipboard.EmptyClipboard()
                win32clipboard.SetClipboardText(text, win32clipboard.CF_UNICODETEXT)
                win32clipboard.CloseClipboard()
            except Exception:
                return False
            time.sleep(0.1)
            pyautogui.hotkey("ctrl", "v")
            time.sleep(0.1)
            return True
        pyautogui.typewrite(text, interval=0.02)
        return True

    def _save_focus(self) -> None:
        if HAS_WIN32:
            try:
                self._original_hwnd = win32gui.GetForegroundWindow()
            except Exception:
                self._original_hwnd = None

    def _restore_focus(self) -> None:
        if HAS_WIN32 and self._original_hwnd:
            try:
                win32gui.SetForegroundWindow(self._original_hwnd)
            except Exception:
                pass
