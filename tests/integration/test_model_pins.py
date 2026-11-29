from __future__ import annotations

from pathlib import Path

import httpx

from tests.conftest import build_client


def _handler(request: httpx.Request) -> httpx.Response:  # pragma: no cover - never called
    raise AssertionError(f"admin-only test hit upstream: {request.url}")


def _add_provider(client, name: str = "mock") -> dict:
    return client.post(
        "/admin/api/providers",
        json={"name": name, "base_url": f"https://{name}.test/v1", "preset": "custom"},
    ).json()


def _add_model(client, provider_id: int, model: str) -> dict:
    return client.post(
        "/admin/api/models",
        json={"provider_id": provider_id, "model": model},
    ).json()


def _find(client, model_id: int) -> dict:
    models = client.get("/admin/api/models").json()
    return next(model for model in models if model["id"] == model_id)


def test_models_expose_pin_state(settings: Path):
    client, _ = build_client(settings, _handler)
    with client:
        provider = _add_provider(client)
        model = _add_model(client, provider["id"], "gpt-test")

        listed = _find(client, model["id"])
        assert listed["pinned"] is False
        assert listed["pin_position"] == 0
        assert listed["enabled"] is True


def test_pin_and_unpin_model(settings: Path):
    client, _ = build_client(settings, _handler)
    with client:
        provider = _add_provider(client)
        first = _add_model(client, provider["id"], "gpt-a")
        second = _add_model(client, provider["id"], "gpt-b")

        pinned = client.post(
            f"/admin/api/models/{first['id']}/pin", json={"pinned": True}
        ).json()
        assert pinned["pinned"] is True
        assert pinned["pin_position"] == 1
        assert pinned["provider_name"] == "mock"

        second_pinned = client.post(
            f"/admin/api/models/{second['id']}/pin", json={"pinned": True}
        ).json()
        assert second_pinned["pin_position"] == 2

        # Pinning twice is idempotent and keeps the original position.
        again = client.post(
            f"/admin/api/models/{first['id']}/pin", json={"pinned": True}
        ).json()
        assert again["pin_position"] == 1

        unpinned = client.post(
            f"/admin/api/models/{first['id']}/pin", json={"pinned": False}
        ).json()
        assert unpinned["pinned"] is False
        assert unpinned["pin_position"] == 0

        # The remaining pin keeps its order, and a fresh pin appends after it.
        third = _add_model(client, provider["id"], "gpt-c")
        repinned = client.post(
            f"/admin/api/models/{first['id']}/pin", json={"pinned": True}
        ).json()
        assert repinned["pin_position"] == 3
        assert _find(client, third["id"])["pinned"] is False


def test_pin_unknown_model_is_rejected(settings: Path):
    client, _ = build_client(settings, _handler)
    with client:
        response = client.post("/admin/api/models/999/pin", json={"pinned": True})
        assert response.status_code == 400
        assert response.json()["error"]["param"] == "model_id"


def test_pin_survives_pricing_update_and_discovery(settings: Path):
    client, _ = build_client(settings, _handler)
    with client:
        provider = _add_provider(client)
        model = _add_model(client, provider["id"], "gpt-test")
        client.post(f"/admin/api/models/{model['id']}/pin", json={"pinned": True})

        client.put(
            f"/admin/api/models/{model['id']}",
            json={"price_in": 1.5, "price_out": 2.5},
        )
        updated = _find(client, model["id"])
        assert updated["price_in"] == 1.5
        assert updated["pinned"] is True
        assert updated["pin_position"] == 1
