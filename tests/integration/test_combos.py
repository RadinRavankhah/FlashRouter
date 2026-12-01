from __future__ import annotations

import json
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
    key = client.post("/admin/api/keys", json={"name": "test"}).json()
    return {"provider": provider, "key": key}


def _send(client, key: dict) -> httpx.Response:
    return client.post(
        "/v1/chat/completions",
        headers={"Authorization": f"Bearer {key['token']}"},
        json={"model": "flash", "messages": [{"role": "user", "content": "hi"}]},
    )


def _targets(provider_id: int, first: bool, second: bool) -> list[dict]:
    return [
        {"provider_id": provider_id, "model": "first-model", "enabled": first},
        {"provider_id": provider_id, "model": "second-model", "enabled": second},
    ]


def test_disabled_combo_targets_are_skipped_and_can_be_toggled(settings: Path):
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content)["model"])
        return httpx.Response(200, json=chat_completion())

    client, _ = build_client(settings, handler)
    with client:
        ctx = _setup(client)
        provider_id = ctx["provider"]["id"]
        combo = client.post(
            "/admin/api/combos",
            json={"name": "flash", "targets": _targets(provider_id, False, True)},
        ).json()

        response = _send(client, ctx["key"])
        assert response.status_code == 200, response.text
        assert seen == ["second-model"]

        updated = client.put(
            f"/admin/api/combos/{combo['id']}",
            json={"name": "flash", "targets": _targets(provider_id, True, False)},
        )
        assert updated.status_code == 200, updated.text
        assert [target["enabled"] for target in updated.json()["targets"]] == [True, False]

        response = _send(client, ctx["key"])
        assert response.status_code == 200, response.text
        assert seen == ["second-model", "first-model"]

        disabled = client.put(
            f"/admin/api/combos/{combo['id']}",
            json={"name": "flash", "targets": _targets(provider_id, False, False)},
        )
        assert disabled.status_code == 200, disabled.text

        response = _send(client, ctx["key"])
        assert response.status_code == 404
        assert seen == ["second-model", "first-model"]
