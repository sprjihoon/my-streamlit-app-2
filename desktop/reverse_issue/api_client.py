"""틸리언 서버와 통신한다. 매칭 판단은 서버가 한다."""
from __future__ import annotations

from typing import Any

import requests


class ReverseApi:
    def __init__(self, server_url: str):
        self.server_url = server_url.rstrip("/")
        self.token = ""

    def _params(self) -> dict[str, str]:
        return {"token": self.token} if self.token else {}

    def login(self, username: str, password: str) -> dict[str, Any]:
        res = requests.post(
            f"{self.server_url}/auth/login",
            json={"username": username, "password": password},
            timeout=15,
        )
        if res.status_code != 200:
            raise RuntimeError(_detail(res) or "로그인에 실패했습니다.")
        data = res.json()
        self.token = data.get("token") or data.get("access_token") or ""
        if not self.token:
            raise RuntimeError("로그인 토큰을 받지 못했습니다.")
        return data

    def queue(self) -> dict[str, Any]:
        res = requests.get(f"{self.server_url}/picking/reverse/queue", params=self._params(), timeout=15)
        _raise(res)
        return res.json()

    def scan(self, barcode: str, request_id: str) -> dict[str, Any]:
        res = requests.post(
            f"{self.server_url}/picking/reverse/scan",
            params=self._params(),
            json={"requestId": request_id, "barcode": barcode},
            timeout=15,
        )
        _raise(res)
        return res.json()

    def download_pdf(self, invoice_no: str, dest: str) -> str:
        res = requests.get(
            f"{self.server_url}/picking/reverse/{invoice_no}/pdf",
            params=self._params(),
            timeout=30,
        )
        _raise(res)
        with open(dest, "wb") as handle:
            handle.write(res.content)
        return dest

    def complete(self, invoice_no: str, request_id: str) -> dict[str, Any]:
        res = requests.post(
            f"{self.server_url}/picking/reverse/{invoice_no}/complete",
            params=self._params(),
            json={"requestId": request_id},
            timeout=15,
        )
        _raise(res)
        return res.json()

    def release(self, invoice_no: str, request_id: str) -> dict[str, Any]:
        res = requests.post(
            f"{self.server_url}/picking/reverse/{invoice_no}/release",
            params=self._params(),
            json={"requestId": request_id},
            timeout=15,
        )
        _raise(res)
        return res.json()

    def reprint(self, invoice_no: str, request_id: str) -> dict[str, Any]:
        res = requests.post(
            f"{self.server_url}/picking/reverse/{invoice_no}/reprint",
            params=self._params(),
            json={"requestId": request_id},
            timeout=15,
        )
        _raise(res)
        return res.json()


def _detail(res: requests.Response) -> str:
    try:
        data = res.json()
    except Exception:
        return res.text
    detail = data.get("detail")
    if isinstance(detail, dict):
        return str(detail.get("message") or detail)
    return str(detail or data)


def _raise(res: requests.Response) -> None:
    if res.status_code >= 400:
        raise RuntimeError(_detail(res) or f"서버 오류 {res.status_code}")
