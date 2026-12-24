"""스캔 → 서버 매칭 → 송장 출력 → 이지오토 입력 → 완료."""
from __future__ import annotations

import tempfile
import uuid
from pathlib import Path

from desktop.reverse_issue.api_client import ReverseApi
from desktop.reverse_issue.ezauto_input import EzAutoInput
from desktop.reverse_issue.pdf_label import prepare_label_pdf
from desktop.reverse_issue.printer_win import print_pdf


class ReverseProcessor:
    def __init__(self, api: ReverseApi, settings: dict):
        self.api = api
        self.settings = settings
        self.ezauto = EzAutoInput(settings)
        self.temp_dir = Path(tempfile.gettempdir()) / "tillion_reverse"
        self.temp_dir.mkdir(exist_ok=True)

    def process_barcode(self, barcode: str) -> dict:
        scan_id = f"scan-{uuid.uuid4().hex}"
        claimed = self.api.scan(barcode, scan_id)
        invoice_no = claimed["invoiceNo"]
        raw_pdf = str(self.temp_dir / f"{invoice_no}-raw.pdf")
        label_pdf = str(self.temp_dir / f"{invoice_no}.pdf")
        try:
            self.api.download_pdf(invoice_no, raw_pdf)
            prepare_label_pdf(raw_pdf, label_pdf, self.settings)
            printed, print_msg = print_pdf(
                label_pdf,
                self.settings.get("label_printer") or "",
                dry_run=bool(self.settings.get("dry_run")),
            )
            if not printed:
                raise RuntimeError(print_msg)
            sent, ez_msg = self.ezauto.send_input(invoice_no, claimed.get("barcode") or barcode)
            if not sent:
                raise RuntimeError(ez_msg)
            done = self.api.complete(invoice_no, f"done-{uuid.uuid4().hex}")
            return {
                "ok": True,
                "invoice": done,
                "printMessage": print_msg,
                "ezautoMessage": ez_msg,
                "labelPdf": label_pdf,
            }
        except Exception:
            try:
                self.api.release(invoice_no, f"release-{uuid.uuid4().hex}")
            except Exception:
                pass
            raise

    def reprint(self, invoice_no: str) -> dict:
        info = self.api.reprint(invoice_no, f"reprint-{uuid.uuid4().hex}")
        raw_pdf = str(self.temp_dir / f"{invoice_no}-raw.pdf")
        label_pdf = str(self.temp_dir / f"{invoice_no}.pdf")
        self.api.download_pdf(invoice_no, raw_pdf)
        prepare_label_pdf(raw_pdf, label_pdf, self.settings)
        printed, print_msg = print_pdf(
            label_pdf,
            self.settings.get("label_printer") or "",
            dry_run=bool(self.settings.get("dry_run")),
        )
        if not printed:
            raise RuntimeError(print_msg)
        sent, ez_msg = self.ezauto.send_input(invoice_no, info.get("barcode") or "")
        if not sent:
            raise RuntimeError(ez_msg)
        return {"ok": True, "invoice": info, "printMessage": print_msg, "ezautoMessage": ez_msg}
