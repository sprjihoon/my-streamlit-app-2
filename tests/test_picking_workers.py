"""피킹 작업자 계정. 임시 DB만 사용한다."""
from __future__ import annotations

from fastapi.testclient import TestClient

from backend.app.api.auth import ensure_users_table
from backend.app.main import app


def test_picking_workers_login_without_contract_or_password_change(isolated_runtime):
    ensure_users_table()
    client = TestClient(app)

    for username, nickname in (("pick1", "피킹1"), ("pick2", "피킹2")):
        login = client.post("/auth/login", json={"username": username, "password": "1234"})
        assert login.status_code == 200, login.text
        body = login.json()
        assert body["must_change_password"] is False
        assert body["user"]["nickname"] == nickname
        assert body["user"]["is_admin"] is False
        assert body["user"]["is_picking_worker"] is True
        assert body["user"]["needs_contract"] is False

        me = client.get("/auth/me", params={"token": body["token"]})
        assert me.status_code == 200, me.text
        assert me.json()["is_picking_worker"] is True
        assert me.json()["needs_contract"] is False

        live = client.get("/picking/live", params={"token": body["token"]})
        assert live.status_code == 200, live.text

    again = client.post("/auth/login", json={"username": "pick1", "password": "1234"})
    assert again.status_code == 200
    wrong = client.post("/auth/login", json={"username": "pick1", "password": "123456"})
    assert wrong.status_code == 401
