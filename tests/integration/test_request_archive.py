from __future__ import annotations

import sqlite3
from datetime import UTC, datetime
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
        "/admin/api/models",
        json={"provider_id": provider["id"], "model": "mock-model"},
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


def _send(client, key: dict) -> str:
    response = client.post(
        "/v1/chat/completions",
        headers={"Authorization": f"Bearer {key['token']}"},
        json={"model": "flash", "messages": [{"role": "user", "content": "hi"}]},
    )
    assert response.status_code == 200, response.text
    return response.headers["X-FlashRouter-Request-ID"]


def _backdate(path: Path, request_ids: list[str]) -> None:
    with sqlite3.connect(path) as conn:
        for request_id in request_ids:
            conn.execute(
                "UPDATE requests SET created_at='2025-01-01 00:00:00.000000' "
                "WHERE request_id=?",
                (request_id,),
            )
        conn.commit()


def test_export_endpoint_writes_a_file(settings: Path):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=chat_completion())

    client, _ = build_client(settings, handler)
    with client:
        ctx = _setup(client)
        _send(client, ctx["key"])

        response = client.get("/admin/api/requests/export", params={"format": "jsonl"})
        assert response.status_code == 200, response.text
        assert "application/x-ndjson" in response.headers["content-type"]
        lines = response.text.splitlines()
        assert len(lines) == 1
        assert '"request"' in lines[0]
        assert '"attempts"' in lines[0]
        assert list((settings.exports_dir).glob("*.jsonl"))


def test_purge_preview_export_and_delete(settings: Path):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=chat_completion())

    client, _ = build_client(settings, handler)
    with client:
        ctx = _setup(client)
        request_ids = [_send(client, ctx["key"]) for _ in range(3)]
        items = client.get("/admin/api/requests").json()["items"]
        newest = items[0]["request_id"]
        old_ids = [request_id for request_id in request_ids if request_id != newest]
        _backdate(settings.database_path, old_ids)

        preview = client.post(
            "/admin/api/requests/purge",
            json={"before": "2026-01-01", "dry_run": True},
        ).json()
        assert preview["matched"] == 2
        assert preview["in_scope"] == 3
        assert client.get("/admin/api/requests").json()["total"] == 3

        export = client.get(
            "/admin/api/requests/export", params={"format": "jsonl"}
        )
        assert export.status_code == 200, export.text
        for request_id in old_ids:
            assert request_id in export.text

        result = client.post(
            "/admin/api/requests/purge",
            json={
                "before": "2026-01-01",
                "format": "both",
                "include_payloads": True,
                "dry_run": False,
            },
        ).json()
        assert result["matched"] == 2
        assert result["exported"] == 2
        assert result["deleted"] == 2
        assert result["vacuumed"] is False
        assert [item["format"] for item in result["files"]] == ["jsonl", "csv"]

        remaining = client.get("/admin/api/requests").json()
        assert remaining["total"] == 1
        assert remaining["items"][0]["request_id"] == newest

        stats = client.get("/admin/api/stats").json()
        assert stats["totals"]["requests"] == 1

        for archive in result["files"]:
            download = client.get(f"/admin/api/requests/exports/{archive['file']}")
            assert download.status_code == 200, download.text
            for request_id in old_ids:
                assert request_id in download.text
            assert newest not in download.text


def test_purge_date_only_cutoff_includes_same_day(settings: Path):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=chat_completion())

    client, _ = build_client(settings, handler)
    with client:
        ctx = _setup(client)
        _send(client, ctx["key"])
        today = datetime.now(UTC).strftime("%Y-%m-%d")

        same_day = client.post(
            "/admin/api/requests/purge",
            json={"before": today, "dry_run": True},
        ).json()
        assert same_day["matched"] == 1
        assert same_day["in_scope"] == 1

        too_old = client.post(
            "/admin/api/requests/purge",
            json={"before": "2020-01-01", "dry_run": True},
        ).json()
        assert too_old["matched"] == 0
        assert too_old["in_scope"] == 1


def test_purge_rejects_missing_or_future_cutoff(settings: Path):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=chat_completion())

    client, _ = build_client(settings, handler)
    with client:
        ctx = _setup(client)
        _send(client, ctx["key"])

        missing = client.post("/admin/api/requests/purge", json={})
        assert missing.status_code == 422

        future = client.post(
            "/admin/api/requests/purge", json={"before": "2999-01-01"}
        )
        assert future.status_code == 400
        assert client.get("/admin/api/requests").json()["total"] == 1


def test_bulk_delete_selected_requests_and_children(settings: Path):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=chat_completion())

    client, _ = build_client(settings, handler)
    with client:
        ctx = _setup(client)
        request_ids = [_send(client, ctx["key"]) for _ in range(3)]
        keep = client.get("/admin/api/requests").json()["items"][0]["request_id"]
        remove = [request_id for request_id in request_ids if request_id != keep]

        response = client.post(
            "/admin/api/requests/delete",
            json={"request_ids": [*remove, remove[0]]},
        )
        assert response.status_code == 200, response.text
        result = response.json()
        assert result["requested"] == 2
        assert result["deleted"] == 2
        assert result["skipped"] == []

        remaining = client.get("/admin/api/requests").json()
        assert remaining["total"] == 1
        assert remaining["items"][0]["request_id"] == keep
        assert client.get("/admin/api/stats").json()["totals"]["requests"] == 1

        with sqlite3.connect(settings.database_path) as conn:
            for table in ("request_attempts", "payloads", "usage_records"):
                rows = {
                    row[0]
                    for row in conn.execute(f"SELECT request_id FROM {table}")
                }
                assert keep in rows, table
                assert not set(remove) & rows, table

            assert (
                client.get(f"/admin/api/requests/{remove[0]}").status_code == 400
            )


def test_bulk_delete_skips_pending_and_unknown_ids(settings: Path):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=chat_completion())

    client, _ = build_client(settings, handler)
    with client:
        ctx = _setup(client)
        request_id = _send(client, ctx["key"])

        with sqlite3.connect(settings.database_path) as conn:
            conn.execute(
                "INSERT INTO requests(request_id, created_at, requested_model, stream, "
                "endpoint, status) VALUES (?,?,?,?,?,?)",
                (
                    "req-pending",
                    "2026-01-01 00:00:00.000000",
                    "mock-model",
                    0,
                    "chat/completions",
                    "pending",
                ),
            )
            conn.commit()

        response = client.post(
            "/admin/api/requests/delete",
            json={"request_ids": ["req-pending", "req-missing", request_id]},
        )
        assert response.status_code == 200, response.text
        result = response.json()
        assert result["requested"] == 3
        assert result["deleted"] == 1
        reasons = {item["request_id"]: item["reason"] for item in result["skipped"]}
        assert reasons == {
            "req-pending": "pending",
            "req-missing": "not_found",
        }

        remaining = {
            item["request_id"]
            for item in client.get("/admin/api/requests").json()["items"]
        }
        assert remaining == {"req-pending"}


def test_bulk_delete_validates_ids(settings: Path):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=chat_completion())

    client, _ = build_client(settings, handler)
    with client:
        empty = client.post("/admin/api/requests/delete", json={"request_ids": []})
        assert empty.status_code == 422

        blank = client.post(
            "/admin/api/requests/delete", json={"request_ids": ["  "]}
        )
        assert blank.status_code == 400


def test_bulk_delete_keeps_pagination_offsets_consistent(settings: Path):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=chat_completion())

    client, _ = build_client(settings, handler)
    with client:
        ctx = _setup(client)
        for _ in range(3):
            _send(client, ctx["key"])

        first_page = client.get(
            "/admin/api/requests", params={"limit": 1, "offset": 0}
        ).json()
        second_page = client.get(
            "/admin/api/requests", params={"limit": 1, "offset": 1}
        ).json()
        assert first_page["total"] == 3
        assert second_page["total"] == 3
        target = second_page["items"][0]["request_id"]

        client.post(
            "/admin/api/requests/delete", json={"request_ids": [target]}
        )

        refetched = client.get(
            "/admin/api/requests", params={"limit": 1, "offset": 1}
        ).json()
        assert refetched["total"] == 2
        assert len(refetched["items"]) == 1
        assert refetched["items"][0]["request_id"] != target

        beyond = client.get(
            "/admin/api/requests", params={"limit": 1, "offset": 5}
        ).json()
        assert beyond["total"] == 2
        assert beyond["items"] == []


def test_purge_defaults_to_dry_run(settings: Path):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=chat_completion())

    client, _ = build_client(settings, handler)
    with client:
        ctx = _setup(client)
        request_id = _send(client, ctx["key"])
        _backdate(settings.database_path, [request_id])

        response = client.post(
            "/admin/api/requests/purge", json={"before": "2026-01-01"}
        )
        assert response.status_code == 200, response.text
        assert response.json()["dry_run"] is True
        assert client.get("/admin/api/requests").json()["total"] == 1


def test_bulk_delete_accepts_one_thousand_ids_and_rejects_oversize(settings: Path):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=chat_completion())

    client, _ = build_client(settings, handler)
    with client:
        _setup(client)
        request_ids = [f"bulk-{index}" for index in range(1_000)]
        with sqlite3.connect(settings.database_path) as conn:
            conn.executemany(
                "INSERT INTO requests(request_id, created_at, requested_model, stream, "
                "endpoint, status) VALUES (?,?,?,?,?,?)",
                [
                    (
                        request_id,
                        "2026-01-01 00:00:00.000000",
                        "mock-model",
                        0,
                        "chat/completions",
                        "success",
                    )
                    for request_id in request_ids
                ],
            )
            conn.commit()

        response = client.post(
            "/admin/api/requests/delete", json={"request_ids": request_ids}
        )
        assert response.status_code == 200, response.text
        result = response.json()
        assert result["requested"] == 1_000
        assert result["deleted"] == 1_000
        assert result["skipped"] == []
        assert client.get("/admin/api/requests").json()["total"] == 0

        oversize = client.post(
            "/admin/api/requests/delete",
            json={"request_ids": [*request_ids, "one-too-many"]},
        )
        assert oversize.status_code == 422
