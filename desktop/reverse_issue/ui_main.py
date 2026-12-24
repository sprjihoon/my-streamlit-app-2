"""오토매치와 같은 PC 설치형 단건 역발행 화면."""
from __future__ import annotations

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from desktop.reverse_issue.api_client import ReverseApi
from desktop.reverse_issue.printer_win import list_printers
from desktop.reverse_issue.processor import ReverseProcessor
from desktop.reverse_issue.scanner_listener import ScannerListener
from desktop.reverse_issue.settings import load_settings, save_settings


class MainWindow(QMainWindow):
    barcode_arrived = Signal(str)

    def __init__(self):
        super().__init__()
        self.settings = load_settings()
        self.api = ReverseApi(self.settings["server_url"])
        self.processor = ReverseProcessor(self.api, self.settings)
        self.scanner = ScannerListener(self._on_global_scan)
        self.setWindowTitle("단건 역발행 프로그램")
        self.setMinimumSize(1200, 800)
        self._busy = False
        self._build()
        self.barcode_arrived.connect(self._handle_barcode)
        self.refresh_timer = QTimer(self)
        self.refresh_timer.timeout.connect(self.refresh_queue)
        self.refresh_timer.start(3000)

    def _build(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        layout = QVBoxLayout(central)
        self.tabs = QTabWidget()
        self.tabs.addTab(self._issue_tab(), "출고")
        self.tabs.addTab(self._reprint_tab(), "재출력")
        self.tabs.addTab(self._settings_tab(), "설정")
        layout.addWidget(self.tabs)
        self.status_label = QLabel("로그인 후 상품 바코드를 스캔하세요.")
        layout.addWidget(self.status_label)

    def _issue_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)

        login = QGroupBox("틸리언 로그인")
        login_row = QHBoxLayout(login)
        self.server_edit = QLineEdit(self.settings["server_url"])
        self.user_edit = QLineEdit()
        self.user_edit.setPlaceholderText("아이디")
        self.pass_edit = QLineEdit()
        self.pass_edit.setPlaceholderText("비밀번호")
        self.pass_edit.setEchoMode(QLineEdit.Password)
        login_btn = QPushButton("로그인")
        login_btn.clicked.connect(self.login)
        login_row.addWidget(QLabel("서버"))
        login_row.addWidget(self.server_edit, 2)
        login_row.addWidget(self.user_edit)
        login_row.addWidget(self.pass_edit)
        login_row.addWidget(login_btn)
        layout.addWidget(login)

        scan = QGroupBox("상품 스캔")
        scan_row = QHBoxLayout(scan)
        self.scan_edit = QLineEdit()
        self.scan_edit.setPlaceholderText("상품 바코드를 스캔하거나 입력하세요")
        self.scan_edit.returnPressed.connect(self._scan_from_edit)
        scan_btn = QPushButton("역발행")
        scan_btn.clicked.connect(self._scan_from_edit)
        self.count_label = QLabel("대기 0 / 완료 0")
        self.count_label.setFont(QFont("Malgun Gothic", 12, QFont.Bold))
        scan_row.addWidget(self.scan_edit, 1)
        scan_row.addWidget(scan_btn)
        scan_row.addWidget(self.count_label)
        layout.addWidget(scan)

        splitter = QSplitter(Qt.Vertical)
        tables = QWidget()
        tables_row = QHBoxLayout(tables)
        self.pending_table = self._table(["송장", "바코드", "상품", "수령자", "긴급", "상태"])
        self.issued_table = self._table(["송장", "바코드", "상품", "수령자", "상태"])
        left = QVBoxLayout()
        left.addWidget(QLabel("역발행 대기 단건"))
        left.addWidget(self.pending_table)
        right = QVBoxLayout()
        right.addWidget(QLabel("역발행 완료"))
        right.addWidget(self.issued_table)
        left_w = QWidget()
        left_w.setLayout(left)
        right_w = QWidget()
        right_w.setLayout(right)
        tables_row.addWidget(left_w)
        tables_row.addWidget(right_w)
        splitter.addWidget(tables)
        self.log = QTextEdit()
        self.log.setReadOnly(True)
        splitter.addWidget(self.log)
        splitter.setSizes([480, 220])
        layout.addWidget(splitter, 1)
        return tab

    def _reprint_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        box = QGroupBox("송장 재출력")
        row = QHBoxLayout(box)
        self.reprint_edit = QLineEdit()
        self.reprint_edit.setPlaceholderText("송장번호")
        btn = QPushButton("재출력")
        btn.clicked.connect(self.reprint)
        row.addWidget(self.reprint_edit, 1)
        row.addWidget(btn)
        layout.addWidget(box)
        layout.addStretch()
        return tab

    def _settings_tab(self) -> QWidget:
        tab = QWidget()
        form = QFormLayout(tab)
        self.printer_combo = QComboBox()
        self.printer_combo.addItem("")
        for name in list_printers():
            self.printer_combo.addItem(name)
        current = self.settings.get("label_printer") or ""
        if current:
            index = self.printer_combo.findText(current)
            if index >= 0:
                self.printer_combo.setCurrentIndex(index)
        self.ezauto_check = QCheckBox("이지오토 자동 입력")
        self.ezauto_check.setChecked(bool(self.settings.get("ezauto_enabled", True)))
        self.ezauto_title = QLineEdit(self.settings.get("ezauto_window_title") or "이지오토")
        self.rotation = QSpinBox()
        self.rotation.setRange(0, 270)
        self.rotation.setSingleStep(90)
        self.rotation.setValue(int(self.settings.get("label_rotation") or 270))
        self.dry_run = QCheckBox("연습 모드 (실제 출력·이지오토 입력 안 함)")
        self.dry_run.setChecked(bool(self.settings.get("dry_run")))
        save_btn = QPushButton("설정 저장")
        save_btn.clicked.connect(self.save_current_settings)
        form.addRow("라벨 프린터", self.printer_combo)
        form.addRow(self.ezauto_check)
        form.addRow("이지오토 창 제목", self.ezauto_title)
        form.addRow("라벨 회전", self.rotation)
        form.addRow(self.dry_run)
        form.addRow(save_btn)
        return tab

    def _table(self, headers: list[str]) -> QTableWidget:
        table = QTableWidget(0, len(headers))
        table.setHorizontalHeaderLabels(headers)
        table.horizontalHeader().setStretchLastSection(True)
        return table

    def login(self) -> None:
        try:
            self.settings["server_url"] = self.server_edit.text().strip()
            self.api = ReverseApi(self.settings["server_url"])
            self.api.login(self.user_edit.text().strip(), self.pass_edit.text())
            self.processor = ReverseProcessor(self.api, self.settings)
            ok, msg = self.scanner.start()
            self._log(msg)
            self.status_label.setText("로그인됨. 상품을 스캔하면 단건 송장이 역발행됩니다.")
            self.refresh_queue()
            save_settings(self.settings)
        except Exception as exc:
            QMessageBox.warning(self, "로그인 실패", str(exc))

    def save_current_settings(self) -> None:
        self.settings["server_url"] = self.server_edit.text().strip()
        self.settings["label_printer"] = self.printer_combo.currentText()
        self.settings["ezauto_enabled"] = self.ezauto_check.isChecked()
        self.settings["ezauto_window_title"] = self.ezauto_title.text().strip() or "이지오토"
        self.settings["label_rotation"] = int(self.rotation.value())
        self.settings["dry_run"] = self.dry_run.isChecked()
        save_settings(self.settings)
        self.processor = ReverseProcessor(self.api, self.settings)
        self._log("설정을 저장했습니다.")

    def refresh_queue(self) -> None:
        if not self.api.token:
            return
        try:
            data = self.api.queue()
        except Exception:
            return
        self._fill(self.pending_table, data.get("pending") or [], pending=True)
        self._fill(self.issued_table, data.get("issued") or [], pending=False)
        self.count_label.setText(f"대기 {data.get('pendingCount', 0)} / 완료 {data.get('issuedCount', 0)}")

    def _fill(self, table: QTableWidget, rows: list[dict], pending: bool) -> None:
        table.setRowCount(len(rows))
        for i, item in enumerate(rows):
            values = [
                item.get("invoiceNo") or "",
                item.get("barcode") or "",
                item.get("name") or "",
                item.get("recipientName") or "",
            ]
            if pending:
                values.extend(["긴급" if item.get("urgent") else "-", item.get("status") or ""])
            else:
                values.append(item.get("status") or "")
            for col, value in enumerate(values):
                table.setItem(i, col, QTableWidgetItem(str(value)))

    def _scan_from_edit(self) -> None:
        barcode = self.scan_edit.text().strip()
        self.scan_edit.clear()
        if barcode:
            self._handle_barcode(barcode)

    def _on_global_scan(self, barcode: str) -> None:
        self.barcode_arrived.emit(barcode)

    def _handle_barcode(self, barcode: str) -> None:
        if self._busy:
            self._log("이전 역발행이 끝나기 전에는 다음 스캔을 받지 않습니다.")
            return
        if not self.api.token:
            QMessageBox.warning(self, "로그인 필요", "먼저 틸리언 계정으로 로그인하세요.")
            return
        self._busy = True
        self.scanner.pause()
        try:
            result = self.processor.process_barcode(barcode)
            invoice = result["invoice"]
            self._log(
                f"역발행 완료 {invoice.get('invoiceNo')} / {invoice.get('name')} / {barcode}\n"
                f"{result['printMessage']}\n{result['ezautoMessage']}"
            )
            self.status_label.setText(f"완료: {invoice.get('invoiceNo')}")
            self.refresh_queue()
        except Exception as exc:
            self._log(f"실패: {exc}")
            QMessageBox.warning(self, "역발행 실패", str(exc))
        finally:
            self.scanner.resume()
            self._busy = False
            self.scan_edit.setFocus()

    def reprint(self) -> None:
        invoice_no = self.reprint_edit.text().strip()
        if not invoice_no:
            return
        try:
            result = self.processor.reprint(invoice_no)
            self._log(f"재출력 {invoice_no}\n{result['printMessage']}\n{result['ezautoMessage']}")
        except Exception as exc:
            QMessageBox.warning(self, "재출력 실패", str(exc))

    def _log(self, text: str) -> None:
        self.log.append(text)

    def closeEvent(self, event) -> None:
        self.scanner.stop()
        super().closeEvent(event)
