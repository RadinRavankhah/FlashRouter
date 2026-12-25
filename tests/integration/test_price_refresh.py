from __future__ import annotations

from pathlib import Path

import httpx
import pytest

from tests.conftest import build_client


class Upstream:
    """Mutable mock provider /models payload with pricing."""

    def __init__(self) -> None:
        self.prices: dict[str, dict[str, str]] = {
            "openai/gpt-a": {
                "prompt": "0.000001",
                "completion": "0.000002",
                "input_cache_read": "0.0000005",
            },
            "openai/gpt-b": {"prompt": "0.000003", "completion": "0.000004"},
        }
        self.fail = False

    def handler(self, request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/models"):
            if self.fail:
                return httpx.Response(500, json={"error": "upstream down"})
            return httpx.Response(
                200,
                json={
                    "data": [
                        {"id": model, "pricing": pricing}
                        for model, pricing in self.prices.items()
                    ]
                },
            )
        raise AssertionError(f"unexpected upstream call: {request.url}")


def _setup(client, name: str = "mock") -> dict:
    provider = client.post(
        "/admin/api/providers",
        json={"name": name, "base_url": f"https://{name}.test/v1"},
    ).json()
    client.post(
        f"/admin/api/providers/{provider['id']}/accounts",
        json={"name": "acct", "secret": "sk-test"},
    )
    return provider


def _models(client) -> dict[str, dict]:
    return {item["model"]: item for item in client.get("/admin/api/models").json()}


def test_discover_marks_prices_as_imported(settings: Path):
    upstream = Upstream()
    client, _ = build_client(settings, upstream.handler)
    with client:
        _setup(client)
        client.post("/admin/api/providers/1/discover")

        models = _models(client)
        gpt_a = models["openai/gpt-a"]
        assert gpt_a["source"] == "discover"
        assert gpt_a["price_source"] == "imported"
        assert gpt_a["price_updated_at"] is not None
        assert gpt_a["price_in"] == pytest.approx(1.0)
        assert gpt_a["price_out"] == pytest.approx(2.0)
        assert gpt_a["price_cache_in"] == pytest.approx(0.5)


def test_manual_model_starts_as_manual_price_source(settings: Path):
    upstream = Upstream()
    client, _ = build_client(settings, upstream.handler)
    with client:
        provider = _setup(client)
        client.post(
            "/admin/api/models",
            json={
                "provider_id": provider["id"],
                "model": "my/model",
                "price_in": 1.5,
                "price_out": 2.5,
            },
        )

        model = _models(client)["my/model"]
        assert model["source"] == "manual"
        assert model["price_source"] == "manual"
        assert model["price_updated_at"] is not None


def test_refresh_previews_then_applies_imported_changes(settings: Path):
    upstream = Upstream()
    client, _ = build_client(settings, upstream.handler)
    with client:
        provider = _setup(client)
        client.post(f"/admin/api/providers/{provider['id']}/discover")

        upstream.prices["openai/gpt-a"] = {
            "prompt": "0.000002",
            "completion": "0.000004",
            "input_cache_read": "0.000001",
        }
        upstream.prices["openai/gpt-b"] = {"prompt": "0.000003", "completion": "0.000004"}

        preview = client.post(
            "/admin/api/prices/refresh", json={"provider_ids": [provider["id"]]}
        ).json()
        assert preview["apply"] is False
        assert preview["applied"] == 0
        [summary] = preview["providers"]
        assert summary["provider"] == "mock"
        assert summary["fetched"] == 2
        assert summary["priced"] == 2
        assert summary["matched"] == 2
        assert summary["changed"] == 1
        assert summary["unchanged"] == 1
        assert summary["manual_skipped"] == 0
        assert summary["not_in_upstream"] == 0
        assert summary["error"] is None
        assert {(c["field"], c["old"], c["new"]) for c in preview["changes"]} == {
            ("price_in", 1.0, 2.0),
            ("price_out", 2.0, 4.0),
            ("price_cache_in", 0.5, 1.0),
        }

        # Dry run left the stored prices untouched.
        gpt_a = _models(client)["openai/gpt-a"]
        assert gpt_a["price_in"] == pytest.approx(1.0)
        assert gpt_a["price_out"] == pytest.approx(2.0)

        applied = client.post(
            "/admin/api/prices/refresh",
            json={"provider_ids": [provider["id"]], "apply": True},
        ).json()
        assert applied["apply"] is True
        assert applied["applied"] == 1

        gpt_a = _models(client)["openai/gpt-a"]
        assert gpt_a["price_in"] == pytest.approx(2.0)
        assert gpt_a["price_out"] == pytest.approx(4.0)
        assert gpt_a["price_cache_in"] == pytest.approx(1.0)
        assert gpt_a["price_source"] == "imported"
        assert gpt_a["price_updated_at"] is not None

        # A second refresh finds nothing to change.
        again = client.post("/admin/api/prices/refresh", json={}).json()
        assert again["changes"] == []
        assert all(item["changed"] == 0 for item in again["providers"])


def test_refresh_preserves_manual_prices_unless_asked(settings: Path):
    upstream = Upstream()
    client, _ = build_client(settings, upstream.handler)
    with client:
        provider = _setup(client)
        client.post(f"/admin/api/providers/{provider['id']}/discover")
        gpt_b = _models(client)["openai/gpt-b"]
        client.put(
            f"/admin/api/models/{gpt_b['id']}",
            json={"price_in": 9.0, "price_out": 10.0},
        )
        assert _models(client)["openai/gpt-b"]["price_source"] == "manual"

        upstream.prices["openai/gpt-b"] = {"prompt": "0.000007", "completion": "0.000008"}

        preview = client.post("/admin/api/prices/refresh", json={}).json()
        [summary] = preview["providers"]
        assert summary["changed"] == 0
        assert summary["manual_skipped"] == 1
        assert preview["changes"] == []

        applied = client.post(
            "/admin/api/prices/refresh", json={"apply": True}
        ).json()
        assert applied["applied"] == 0
        assert _models(client)["openai/gpt-b"]["price_in"] == pytest.approx(9.0)

        forced = client.post(
            "/admin/api/prices/refresh",
            json={"apply": True, "include_manual": True},
        ).json()
        assert forced["applied"] == 1
        assert len(forced["changes"]) == 2
        refreshed = _models(client)["openai/gpt-b"]
        assert refreshed["price_in"] == pytest.approx(7.0)
        assert refreshed["price_out"] == pytest.approx(8.0)
        assert refreshed["price_source"] == "imported"


def test_refresh_reports_provider_errors_without_touching_prices(settings: Path):
    upstream = Upstream()
    client, _ = build_client(settings, upstream.handler)
    with client:
        provider = _setup(client)
        client.post(f"/admin/api/providers/{provider['id']}/discover")
        upstream.prices["openai/gpt-a"] = {"prompt": "0.000005", "completion": "0.000006"}
        upstream.fail = True

        result = client.post(
            "/admin/api/prices/refresh", json={"apply": True}
        ).json()
        [summary] = result["providers"]
        assert summary["error"] is not None
        assert summary["changed"] == 0
        assert result["applied"] == 0
        assert result["changes"] == []
        assert _models(client)["openai/gpt-a"]["price_in"] == pytest.approx(1.0)


def test_refresh_rejects_unknown_provider_and_filters_by_ids(settings: Path):
    upstream = Upstream()
    client, _ = build_client(settings, upstream.handler)
    with client:
        first = _setup(client, "first")
        second = _setup(client, "second")
        client.post(f"/admin/api/providers/{first['id']}/discover")
        client.post(f"/admin/api/providers/{second['id']}/discover")

        response = client.post("/admin/api/prices/refresh", json={"provider_ids": [999]})
        assert response.status_code == 400
        assert response.json()["error"]["param"] == "provider_ids"

        filtered = client.post(
            "/admin/api/prices/refresh", json={"provider_ids": [second["id"]]}
        ).json()
        assert [item["provider_id"] for item in filtered["providers"]] == [second["id"]]


def test_refresh_updates_discovered_zero_prices(settings: Path):
    upstream = Upstream()
    upstream.prices["free/model"] = {"prompt": "0", "completion": "0"}
    client, _ = build_client(settings, upstream.handler)
    with client:
        provider = _setup(client)
        client.post(f"/admin/api/providers/{provider['id']}/discover")
        assert _models(client)["free/model"]["price_in"] == 0

        upstream.prices["free/model"] = {"prompt": "0.000003", "completion": "0.000004"}
        result = client.post(
            "/admin/api/prices/refresh",
            json={"provider_ids": [provider["id"]], "apply": True},
        ).json()
        assert result["applied"] == 1
        free = _models(client)["free/model"]
        assert free["price_in"] == pytest.approx(3.0)
        assert free["price_out"] == pytest.approx(4.0)
        assert free["price_source"] == "imported"
