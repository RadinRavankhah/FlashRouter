from __future__ import annotations

import sqlite3
from pathlib import Path

import httpx

from tests.conftest import build_client, chat_completion


def _setup(client) -> dict:
    provider = client.post(
        "/admin/api/providers",
        json={"name": "mock", "base_url": "https://mock.test/v1", "preset": "custom"},
    ).json()
    client.post(
        f"/admin/api/providers/{provider['id']}/accounts",
        json={"name": "acct", "secret": "sk-test"},
    )
    client.post(
        "/admin/api/combos",
        json={
            "name": "flash",
            "targets": [{"provider_id": provider["id"], "model": "mock-model"}],
        },
    )
    key = client.post("/admin/api/keys", json={"name": "test"}).json()
    return {"provider": provider, "key": key}


def _send(client, key: dict) -> httpx.Response:
    return client.post(
        "/v1/chat/completions",
        headers={"Authorization": f"Bearer {key['token']}"},
        json={"model": "flash", "messages": [{"role": "user", "content": "hi"}]},
    )


def test_non_stream_succeeds_when_finalization_write_fails(settings: Path):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=chat_completion())

    client, _ = build_client(settings, handler)
    with client:
        ctx = _setup(client)
        repo = client.app.state.repository

        async def fail_finish(request_id, fields):
            raise RuntimeError("database is locked")

        repo.finish_request = fail_finish  # type: ignore[method-assign]
        response = _send(client, ctx["key"])

        assert response.status_code == 200, response.text
        health = client.get("/admin/api/health").json()
        assert health["storage"]["status"] == "degraded"
        assert health["storage"]["last_operation"] == "finish_request"
        assert health["storage"]["last_error"] == "database is locked"


def test_request_creation_failure_does_not_break_inference(settings: Path):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=chat_completion())

    client, _ = build_client(settings, handler)
    with client:
        ctx = _setup(client)
        repo = client.app.state.repository

        async def fail_create(**kwargs):
            raise RuntimeError("disk is full")

        repo.create_request = fail_create  # type: ignore[method-assign]
        response = _send(client, ctx["key"])

        assert response.status_code == 200, response.text
        health = client.get("/admin/api/health").json()
        assert health["storage"]["status"] == "degraded"
        assert health["storage"]["last_operation"] == "create_request"

        with sqlite3.connect(settings.database_path) as conn:
            for table in ("requests", "request_attempts", "payloads", "usage_records"):
                count = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
                assert count == 0, table


def test_health_survives_count_failure(settings: Path):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=chat_completion())

    client, _ = build_client(settings, handler)
    with client:
        _setup(client)
        repo = client.app.state.repository

        async def fail_counts():
            raise RuntimeError("database is locked")

        repo.list_providers = fail_counts  # type: ignore[method-assign]
        response = client.get("/admin/api/health")

        assert response.status_code == 200, response.text
        body = response.json()
        assert body["counts"] == {"providers": 0, "accounts": 0, "combos": 0, "keys": 0}
        assert body["counts_error"] == "database is locked"
        assert body["storage"]["status"] == "degraded"
        assert body["storage"]["last_operation"] == "health_counts"
