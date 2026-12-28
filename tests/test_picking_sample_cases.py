"""실제 샘플 엑셀·PDF를 가공해 창고 피킹 경우의 수를 검증한다. 임시 DB만 사용한다."""
from __future__ import annotations

from html import escape
from pathlib import Path

import fitz
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from backend.app.main import app
from backend.app.services.picking.intake import extract_pdf_pages, parse_order_rows, read_order_excel
from tests.test_picking import _seed_user

SAMPLE_EXCEL = Path(r"D:\확장주문검색_20260129152537_937960527.xls")
SAMPLE_PDF = Path(r"D:\노타겟노플랜0129.pdf")

EXCEL_ONLY = {"6091489916351", "6091489916354"}
COMBO = "6091489921283"
COMBO_EMPTY_BARCODE = "ON56S131143"
LOCATED_SINGLE = "6091489921248"
EMPTY_SINGLE = "6091489921234"
EMPTY_SINGLE_BARCODE = "ON56S130988"


def _require_samples() -> None:
    if not SAMPLE_EXCEL.exists() or not SAMPLE_PDF.exists():
        pytest.skip("샘플 엑셀·PDF가 없습니다.")


def _sample_frame() -> pd.DataFrame:
    _require_samples()
    return read_order_excel(SAMPLE_EXCEL.read_bytes(), SAMPLE_EXCEL.name)


def _html_excel(frame: pd.DataFrame) -> bytes:
    headers = [str(col) for col in frame.columns]
    rows = ["<tr>" + "".join(f"<th>{escape(col)}</th>" for col in headers) + "</tr>"]
    for _, row in frame.iterrows():
        cells = "".join(f"<td>{escape(str(row.get(col) or ''))}</td>" for col in headers)
        rows.append(f"<tr>{cells}</tr>")
    html = (
        "<meta http-equiv='Content-Type' content='text/html; charset=utf-8'>"
        "<html><body><table>" + "".join(rows) + "</table></body></html>"
    )
    return html.encode("utf-8")


def _fill_locations(frame: pd.DataFrame, location: str = "3J-2-4-1") -> pd.DataFrame:
    out = frame.copy()
    empty = out["로케이션"].fillna("").astype(str).str.strip() == ""
    out.loc[empty, "로케이션"] = location
    return out


def _drop_invoices(frame: pd.DataFrame, invoices: set[str]) -> pd.DataFrame:
    keep = ~frame["송장번호"].astype(str).str.replace("-", "", regex=False).isin(invoices)
    return frame.loc[keep].copy()


def _pdf_subset(invoices: list[str] | None = None, extra: list[str] | None = None) -> bytes:
    _require_samples()
    src = fitz.open(stream=SAMPLE_PDF.read_bytes(), filetype="pdf")
    pages = extract_pdf_pages(SAMPLE_PDF.read_bytes())
    out = fitz.open()
    wanted = set(invoices) if invoices is not None else None
    for page in pages:
        if wanted is None or page["invoice_no"] in wanted:
            out.insert_pdf(src, from_page=page["page"], to_page=page["page"])
    for invoice in extra or []:
        added = out.new_page()
        added.insert_text((72, 72), f"등기번호: {invoice[:5]}-{invoice[5:9]}-{invoice[9:]}")
    data = out.tobytes()
    out.close()
    src.close()
    return data


def _add_located_combo(frame: pd.DataFrame, invoice_no: str = "6091489921290") -> pd.DataFrame:
    combo = frame[frame["송장번호"].astype(str).str.replace("-", "", regex=False) == COMBO].copy()
    combo["송장번호"] = invoice_no
    combo["로케이션"] = combo["로케이션"].replace("", "3J-2-5-3")
    combo.loc[combo["로케이션"].astype(str).str.strip() == "", "로케이션"] = "3J-2-5-3"
    return pd.concat([frame, combo], ignore_index=True)


def _upload(client: TestClient, token: str, excel: bytes, pdf: bytes, excel_name: str = "orders.xls"):
    excel_res = client.post(
        f"/picking/orders/excel?token={token}",
        files={"file": (excel_name, excel, "application/vnd.ms-excel")},
    )
    assert excel_res.status_code == 200, excel_res.text
    pdf_res = client.post(
        f"/picking/orders/pdf?token={token}",
        files={"file": ("labels.pdf", pdf, "application/pdf")},
    )
    assert pdf_res.status_code == 200, pdf_res.text
    return excel_res.json(), pdf_res.json()


def _finish_batch(client: TestClient, token: str, batch_id: str, snap: dict) -> dict:
    guard = 0
    while snap.get("stage") in {"await_scan", "active"} and guard < 40:
        scanned = client.post(
            f"/picking/batches/{batch_id}/scan?token={token}",
            json={"barcode": snap["product"]["barcode"], "requestId": f"scan-{guard}", "expectedVersion": snap["version"]},
        )
        assert scanned.status_code == 200, scanned.text
        snap = scanned.json()["snapshot"]
        dests = [("bin", item) for item in snap["bins"] if item["status"] == "lit"] + [
            ("tote", item) for item in snap["totes"] if item["status"] == "lit"]
        for kind, item in dests:
            dest = {"type": "bin", "id": item["no"]} if kind == "bin" else {"type": "tote", "id": item["id"]}
            put = client.post(
                f"/picking/batches/{batch_id}/put?token={token}",
                json={
                    "destination": dest,
                    "qty": item["target"],
                    "requestId": f"put-{guard}-{kind}-{item.get('no') or item.get('id')}",
                    "expectedVersion": snap["version"],
                },
            )
            assert put.status_code == 200, put.text
            snap = put.json()["snapshot"]
        guard += 1
    return snap


def test_sample_original_html_excel_and_globox_pdf_parse():
    frame = _sample_frame()
    rows, errors = parse_order_rows(frame)
    invoices = {row["invoice_no"] for row in rows}
    pages = extract_pdf_pages(SAMPLE_PDF.read_bytes())
    assert len(frame) == 24
    assert len(rows) == 23
    assert len(invoices) == 20
    assert COMBO in invoices
    assert EXCEL_ONLY <= invoices
    assert any(not row["location"] for row in rows)
    assert [page["invoice_no"] for page in pages] == [
        "6091489921234",
        "6091489921236",
        "6091489921239",
        "6091489921241",
        "6091489921245",
        "6091489921248",
        "6091489921250",
        "6091489921253",
        "6091489921256",
        "6091489921260",
        "6091489921262",
        "6091489921264",
        "6091489921269",
        "6091489921271",
        "6091489921274",
        "6091489921277",
        "6091489921280",
        "6091489921283",
    ]
    assert all(not item.startswith("010") for item in (page["invoice_no"] for page in pages))
    assert len(errors) == 9


def test_sample_original_upload_lists_gaps_and_prints_combo(isolated_runtime, tmp_path):
    token = _seed_user(tmp_path / "billing.db")
    client = TestClient(app)
    excel, pdf = _upload(client, token, SAMPLE_EXCEL.read_bytes(), SAMPLE_PDF.read_bytes(), SAMPLE_EXCEL.name)
    assert excel["invoices"] == 20
    assert excel["lines"] == 23
    assert pdf["pages"] == 18
    assert pdf["matched"] == 18
    assert pdf["unmatched"] == 0

    dashboard = client.get(f"/picking/dashboard?token={token}").json()
    gaps = dashboard["gaps"]
    assert set(item["invoiceNo"] for item in gaps["excelOnly"]) == EXCEL_ONLY
    assert gaps["pdfOnly"] == []
    assert len(gaps["missingLocation"]) == 9
    assert COMBO in {item["invoiceNo"] for item in gaps["missingLocation"]}

    printed = client.post(f"/picking/marks/print?token={token}", json={})
    assert printed.status_code == 200, printed.text
    assert printed.json()["invoiceCount"] == 1
    assert printed.json()["invoices"][0]["invoiceNo"] == COMBO
    assert printed.json()["startNo"] == 1
    assert printed.json()["endNo"] == 1
    dashboard = client.get(f"/picking/dashboard?token={token}").json()
    assert dashboard["markRanges"] == [{"startNo": 1, "endNo": 1, "count": 1}]
    missing = dashboard["gaps"]["missingLocation"]
    assert missing[0]["invoiceNo"] == COMBO
    stamped = client.get(f"/picking/marks/pdf?token={token}")
    assert stamped.status_code == 200
    assert stamped.content[:4] == b"%PDF"


def test_sample_filled_locations_clear_location_gaps(isolated_runtime, tmp_path):
    token = _seed_user(tmp_path / "billing.db")
    client = TestClient(app)
    frame = _fill_locations(_sample_frame())
    excel, pdf = _upload(client, token, _html_excel(frame), SAMPLE_PDF.read_bytes())
    assert excel["invoices"] == 20
    assert pdf["matched"] == 18
    gaps = client.get(f"/picking/dashboard?token={token}").json()["gaps"]
    assert gaps["missingLocation"] == []
    assert set(item["invoiceNo"] for item in gaps["excelOnly"]) == EXCEL_ONLY
    printed = client.post(f"/picking/marks/print?token={token}", json={})
    assert printed.status_code == 200, printed.text
    assert printed.json()["invoices"][0]["invoiceNo"] == COMBO


def test_sample_pdf_only_pages_are_listed_and_scanned(isolated_runtime, tmp_path):
    token = _seed_user(tmp_path / "billing.db")
    client = TestClient(app)
    frame = _drop_invoices(_sample_frame(), {EMPTY_SINGLE, COMBO})
    excel, pdf = _upload(client, token, _html_excel(frame), SAMPLE_PDF.read_bytes())
    assert EMPTY_SINGLE not in {row["invoice_no"] for row in parse_order_rows(frame)[0]}
    assert pdf["unmatched"] == 2
    gaps = client.get(f"/picking/dashboard?token={token}").json()["gaps"]
    assert {item["invoiceNo"] for item in gaps["pdfOnly"]} == {EMPTY_SINGLE, COMBO}

    scanned = client.post(
        f"/picking/gaps/scan?token={token}",
        json={"kind": "pdf_only", "invoiceNo": EMPTY_SINGLE, "barcode": EMPTY_SINGLE_BARCODE},
    )
    assert scanned.status_code == 200, scanned.text
    assert scanned.json()["printed"] is True
    blob = client.get(
        f"/picking/gaps/pdf?token={token}&fileId={scanned.json()['fileId']}&pageIndex={scanned.json()['pageIndex']}"
    )
    assert blob.status_code == 200
    assert blob.content[:4] == b"%PDF"


def test_sample_excel_only_after_pdf_subset(isolated_runtime, tmp_path):
    token = _seed_user(tmp_path / "billing.db")
    client = TestClient(app)
    pdf_invoices = [page["invoice_no"] for page in extract_pdf_pages(SAMPLE_PDF.read_bytes()) if page["invoice_no"] != LOCATED_SINGLE]
    excel, pdf = _upload(client, token, SAMPLE_EXCEL.read_bytes(), _pdf_subset(pdf_invoices), SAMPLE_EXCEL.name)
    assert pdf["matched"] == 17
    gaps = client.get(f"/picking/dashboard?token={token}").json()["gaps"]
    excel_only = {item["invoiceNo"] for item in gaps["excelOnly"]}
    assert EXCEL_ONLY <= excel_only
    assert LOCATED_SINGLE in excel_only

    wrong = client.post(
        f"/picking/gaps/scan?token={token}",
        json={"kind": "excel_only", "invoiceNo": LOCATED_SINGLE, "barcode": "WRONG"},
    )
    assert wrong.status_code == 400
    scanned = client.post(
        f"/picking/gaps/scan?token={token}",
        json={"kind": "excel_only", "invoiceNo": LOCATED_SINGLE, "barcode": "ON56S135173"},
    )
    assert scanned.status_code == 200, scanned.text
    assert scanned.json()["printed"] is False


def test_sample_missing_location_combo_prints_after_located_combo(isolated_runtime, tmp_path):
    token = _seed_user(tmp_path / "billing.db")
    client = TestClient(app)
    frame = _add_located_combo(_sample_frame())
    pdf = _pdf_subset(extra=["6091489921290"])
    excel, uploaded = _upload(client, token, _html_excel(frame), pdf)
    assert excel["invoices"] == 21
    assert uploaded["matched"] == 19

    printed = client.post(f"/picking/marks/print?token={token}", json={})
    assert printed.status_code == 200, printed.text
    order = [item["invoiceNo"] for item in printed.json()["invoices"]]
    assert order == ["6091489921290", COMBO]
    assert printed.json()["invoices"][0]["markNo"] == 1
    assert printed.json()["invoices"][1]["markNo"] == 2


def test_sample_missing_location_scan_and_wrong_barcode(isolated_runtime, tmp_path):
    token = _seed_user(tmp_path / "billing.db")
    client = TestClient(app)
    _upload(client, token, SAMPLE_EXCEL.read_bytes(), SAMPLE_PDF.read_bytes(), SAMPLE_EXCEL.name)

    wrong = client.post(
        f"/picking/gaps/scan?token={token}",
        json={"kind": "missing_location", "invoiceNo": COMBO, "barcode": "ON56131069"},
    )
    assert wrong.status_code == 400

    scanned = client.post(
        f"/picking/gaps/scan?token={token}",
        json={"kind": "missing_location", "invoiceNo": COMBO, "barcode": COMBO_EMPTY_BARCODE},
    )
    assert scanned.status_code == 200, scanned.text
    assert scanned.json()["printed"] is True

    single = client.post(
        f"/picking/gaps/scan?token={token}",
        json={"kind": "missing_location", "invoiceNo": EMPTY_SINGLE, "barcode": EMPTY_SINGLE_BARCODE},
    )
    assert single.status_code == 200, single.text
    assert single.json()["printed"] is True


def test_sample_vendor_and_pdf_print_scope(isolated_runtime, tmp_path):
    token = _seed_user(tmp_path / "billing.db")
    client = TestClient(app)
    _, pdf = _upload(client, token, SAMPLE_EXCEL.read_bytes(), SAMPLE_PDF.read_bytes(), SAMPLE_EXCEL.name)
    vendor = client.post(f"/picking/marks/print?token={token}", json={"vendorName": "노타겟노플랜"})
    assert vendor.status_code == 200, vendor.text
    assert vendor.json()["invoices"][0]["invoiceNo"] == COMBO
    handwritten = client.post(f"/picking/marks/print?token={token}", json={"vendorName": "노타겟노플랜(수기)"})
    assert handwritten.status_code == 400
    batch = client.post(f"/picking/marks/print?token={token}", json={"pdfFileId": pdf["fileId"]})
    assert batch.status_code == 200, batch.text
    assert batch.json()["invoiceCount"] == 1


def test_sample_single_pick_and_reverse_issue(isolated_runtime, tmp_path):
    token = _seed_user(tmp_path / "billing.db")
    client = TestClient(app)
    _upload(client, token, SAMPLE_EXCEL.read_bytes(), SAMPLE_PDF.read_bytes(), SAMPLE_EXCEL.name)
    start = client.post(
        f"/picking/batches?token={token}",
        json={
            "requestId": "sample-single",
            "cartId": "A01",
            "mode": "single_only",
            "markStart": 1,
            "markEnd": 30,
            "singleToteCount": 2,
            "singleToteCapacity": 50,
        },
    )
    assert start.status_code == 200, start.text
    snap = start.json()
    begin = client.post(
        f"/picking/batches/{snap['batchId']}/begin?token={token}",
        json={"requestId": "sample-begin", "expectedVersion": snap["version"]},
    )
    assert begin.status_code == 200, begin.text
    done = _finish_batch(client, token, snap["batchId"], begin.json())
    assert done["stage"] == "batch_done"

    queue = client.get(f"/picking/reverse/queue?token={token}").json()
    pending = [item["invoiceNo"] for item in queue["pending"]]
    assert LOCATED_SINGLE in pending
    assert EMPTY_SINGLE in pending
    assert pending.index(LOCATED_SINGLE) < pending.index(EMPTY_SINGLE)

    claimed = client.post(
        f"/picking/reverse/scan?token={token}",
        json={"requestId": "sample-reverse", "barcode": "ON56S135173"},
    )
    assert claimed.status_code == 200, claimed.text
    invoice = claimed.json()["invoiceNo"]
    pdf = client.get(f"/picking/reverse/{invoice}/pdf?token={token}")
    assert pdf.status_code == 200
    done_issue = client.post(
        f"/picking/reverse/{invoice}/complete?token={token}",
        json={"requestId": "sample-issued"},
    )
    assert done_issue.status_code == 200, done_issue.text
    assert done_issue.json()["status"] == "issued"


def test_sample_combo_pick_after_print(isolated_runtime, tmp_path):
    token = _seed_user(tmp_path / "billing.db")
    client = TestClient(app)
    _upload(client, token, SAMPLE_EXCEL.read_bytes(), SAMPLE_PDF.read_bytes(), SAMPLE_EXCEL.name)
    printed = client.post(f"/picking/marks/print?token={token}", json={})
    assert printed.status_code == 200, printed.text
    start = client.post(
        f"/picking/batches?token={token}",
        json={
            "requestId": "sample-combo",
            "cartId": "A01",
            "mode": "multi_only",
            "markStart": 1,
            "markEnd": 1,
            "singleToteCount": 0,
            "singleToteCapacity": 50,
        },
    )
    assert start.status_code == 200, start.text
    snap = start.json()
    begin = client.post(
        f"/picking/batches/{snap['batchId']}/begin?token={token}",
        json={"requestId": "sample-combo-begin", "expectedVersion": snap["version"]},
    )
    done = _finish_batch(client, token, snap["batchId"], begin.json())
    assert done["stage"] == "batch_done"
    orders = client.get(f"/picking/orders?token={token}").json()["orders"]
    combo = next(item for item in orders if item["invoiceNo"] == COMBO)
    assert combo["status"] == "picked"
    assert combo["missingLocation"] is True
    assert combo["qty"] == 4


def _clone_located_combos(frame: pd.DataFrame, count: int) -> tuple[pd.DataFrame, list[str]]:
    base = frame[frame["송장번호"].astype(str).str.replace("-", "", regex=False) == COMBO].copy()
    pieces = [frame]
    invoices = []
    for index in range(1, count + 1):
        invoice_no = f"60914900{index:05d}"
        clone = base.copy()
        clone["송장번호"] = invoice_no
        clone["로케이션"] = f"3A-1-1-{index}"
        pieces.append(clone)
        invoices.append(invoice_no)
    return pd.concat(pieces, ignore_index=True), invoices


def test_sample_mark_ranges_split_every_thirty_and_start_without_cart(isolated_runtime, tmp_path):
    token = _seed_user(tmp_path / "billing.db")
    client = TestClient(app)
    frame, extras = _clone_located_combos(_sample_frame(), 34)
    pdf = _pdf_subset(extra=extras)
    excel, uploaded = _upload(client, token, _html_excel(frame), pdf)
    assert excel["invoices"] == 54
    assert uploaded["matched"] == 52

    printed = client.post(f"/picking/marks/print?token={token}", json={})
    assert printed.status_code == 200, printed.text
    invoices = printed.json()["invoices"]
    assert len(invoices) == 35
    assert [item["markNo"] for item in invoices] == list(range(1, 36))
    assert invoices[0]["invoiceNo"] == extras[0]
    assert invoices[-1]["invoiceNo"] == COMBO

    dashboard = client.get(f"/picking/dashboard?token={token}").json()
    assert dashboard["markRanges"] == [
        {"startNo": 1, "endNo": 30, "count": 30},
        {"startNo": 31, "endNo": 35, "count": 5},
    ]
    assert dashboard["pdfBatches"][0]["markMin"] == 1

    first = client.post(f"/picking/marks/print?token={token}", json={"startNo": 1, "endNo": 30})
    assert first.status_code == 200, first.text
    assert [item["markNo"] for item in first.json()["invoices"]] == list(range(1, 31))
    assert COMBO not in {item["invoiceNo"] for item in first.json()["invoices"]}

    second = client.post(f"/picking/marks/print?token={token}", json={"startNo": 31, "endNo": 35})
    assert second.status_code == 200, second.text
    assert [item["markNo"] for item in second.json()["invoices"]] == [31, 32, 33, 34, 35]
    assert second.json()["invoices"][-1]["invoiceNo"] == COMBO

    start = client.post(
        f"/picking/batches?token={token}",
        json={
            "requestId": "sample-range-31",
            "mode": "multi_only",
            "markStart": 31,
            "markEnd": 35,
            "singleToteCount": 0,
            "singleToteCapacity": 50,
        },
    )
    assert start.status_code == 200, start.text
    snap = start.json()
    assert "cartId" not in snap["cart"] or snap["cart"]["cartId"]
    assert snap["cart"]["markStart"] == 31
    assert snap["cart"]["markEnd"] == 35
    assert snap["bins"][0]["markNo"] == 31
    assert snap["bins"][-1]["markNo"] == 35
    assert snap["bins"][-1]["invoiceTail"] == COMBO[-4:]
