# -*- mode: python ; coding: utf-8 -*-
from PyInstaller.utils.hooks import collect_all

datas = [("settings.json.example", ".")]
binaries = []
hiddenimports = [
    "PySide6.QtCore",
    "PySide6.QtGui",
    "PySide6.QtWidgets",
    "win32api",
    "win32print",
    "win32ui",
    "win32con",
    "win32gui",
    "win32clipboard",
    "fitz",
    "PIL",
    "keyboard",
    "pyautogui",
    "pygetwindow",
    "desktop.reverse_issue.ui_main",
    "desktop.reverse_issue.processor",
]
# Qt Widgets만 포함한다. WebEngine까지 넣으면 설치 파일이 불필요하게 커진다.

a = Analysis(
    ["main.py"],
    pathex=[".", "..\\.."],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="TillionReverse",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
)
