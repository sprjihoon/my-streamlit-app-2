"""Windows 라벨 프린터로 PDF를 보낸다."""
from __future__ import annotations

import os

try:
    import win32print

    HAS_WIN32 = True
except Exception:
    HAS_WIN32 = False
    win32print = None

try:
    import fitz
    from PIL import Image, ImageWin
    import win32con
    import win32ui

    HAS_PRINT = True
except Exception:
    HAS_PRINT = False


def list_printers() -> list[str]:
    if not HAS_WIN32:
        return []
    flags = win32print.PRINTER_ENUM_LOCAL | win32print.PRINTER_ENUM_CONNECTIONS
    return [item[2] for item in win32print.EnumPrinters(flags)]


def print_pdf(pdf_path: str, printer_name: str, dry_run: bool = False) -> tuple[bool, str]:
    if dry_run:
        return True, f"[연습] 송장 출력: {pdf_path}"
    if not os.path.exists(pdf_path):
        return False, f"PDF가 없습니다: {pdf_path}"
    if not HAS_PRINT:
        try:
            os.startfile(pdf_path, "print")
            return True, "기본 프로그램으로 출력을 요청했습니다."
        except Exception as exc:
            return False, f"출력 실패: {exc}"
    name = printer_name or (win32print.GetDefaultPrinter() if HAS_WIN32 else "")
    if not name:
        return False, "라벨 프린터를 선택하세요."
    try:
        doc = fitz.open(pdf_path)
        hdc = win32ui.CreateDC()
        hdc.CreatePrinterDC(name)
        hdc.StartDoc(pdf_path)
        for page in doc:
            hdc.StartPage()
            pix = page.get_pixmap(matrix=fitz.Matrix(2, 2), alpha=False)
            img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
            dib = ImageWin.Dib(img)
            width = hdc.GetDeviceCaps(win32con.HORZRES)
            height = hdc.GetDeviceCaps(win32con.VERTRES)
            dib.draw(hdc.GetHandleOutput(), (0, 0, width, height))
            hdc.EndPage()
        hdc.EndDoc()
        hdc.DeleteDC()
        doc.close()
        return True, f"출력 완료: {name}"
    except Exception as exc:
        return False, f"출력 실패: {exc}"
