"""피킹 API 계약 초안이 프론트 어댑터 경로와 같은지 확인한다. 운영 DB는 쓰지 않는다."""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OPENAPI = ROOT / "docs" / "warehouse" / "picking-api.openapi.yaml"
CONTRACT_TS = ROOT / "frontend" / "src" / "lib" / "picking" / "contract.ts"

EXPECTED = [
    "POST /picking/preview",
    "POST /picking/batches",
    "GET /picking/batches/{batchId}",
    "POST /picking/batches/{batchId}/begin",
    "POST /picking/batches/{batchId}/scan",
    "POST /picking/batches/{batchId}/put",
    "POST /picking/batches/{batchId}/undo",
    "POST /picking/batches/{batchId}/hold",
    "POST /picking/batches/{batchId}/stop-single",
    "POST /picking/batches/{batchId}/handoff",
    "POST /picking/batches/{batchId}/close",
]


def _openapi_ops() -> list[str]:
    text = OPENAPI.read_text(encoding="utf-8")
    ops: list[str] = []
    current = None
    for line in text.splitlines():
        path = re.match(r"^  (/picking/\S+):$", line)
        if path:
            current = path.group(1)
            continue
        method = re.match(r"^    (get|post|put|patch|delete):$", line)
        if method and current:
            ops.append(f"{method.group(1).upper()} {current}")
    return ops


def _contract_ops() -> list[str]:
    text = CONTRACT_TS.read_text(encoding="utf-8")
    found = re.findall(r"method: '(GET|POST)', path: '([^']+)'", text)
    return [f"{method} {path}" for method, path in found]


def test_openapi_draft_lists_adapter_paths():
    assert OPENAPI.exists()
    assert _openapi_ops() == EXPECTED


def test_frontend_contract_matches_openapi_draft():
    assert _contract_ops() == EXPECTED
