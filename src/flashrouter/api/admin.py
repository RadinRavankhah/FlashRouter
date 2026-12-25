"""Dashboard admin API."""

from __future__ import annotations

import shutil
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, Query, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field

from flashrouter import __version__
from flashrouter.config import DEFAULT_STORAGE_CAP_BYTES
from flashrouter.errors import bad_request
from flashrouter.providers.presets import PRESETS, get_preset
from flashrouter.providers.pricing import extract_model_pricing
from flashrouter.services.archive import (
    export_requests,
    parse_cutoff,
    purge_requests,
)
from flashrouter.services.price_refresh import plan_price_refresh
from flashrouter.storage.repository import TIME_FORMAT
from flashrouter.storage.usage import data_dir_bytes
from flashrouter.transport.headers import build_upstream_headers
from flashrouter.transport.urls import join_url

router = APIRouter(prefix="/admin/api")


def _normalize_timestamp(value: str | None, param: str) -> str | None:
    if value is None or not value.strip():
        return None
    text = value.strip()
    try:
        if len(text) == 10:
            parsed = datetime.strptime(text, "%Y-%m-%d").replace(tzinfo=UTC)
            if param == "to":
                parsed += timedelta(days=1)
        else:
            parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=UTC)
            else:
                parsed = parsed.astimezone(UTC)
    except ValueError as exc:
        raise bad_request("Invalid timestamp", param=param) from exc
    return parsed.strftime(TIME_FORMAT)


# --------------------------------------------------------------------- schemas
class ProviderIn(BaseModel):
    name: str
    base_url: str = ""
    preset: str = "custom"
    protocol: str = "openai-chat"
    headers: dict[str, str] = Field(default_factory=dict)
    enabled: bool = True
    priority: int = 100
    cache_markers: str = "auto"
    cache_ttl: str = ""


class AccountIn(BaseModel):
    name: str
    secret: str = ""
    weight: int = 1
    priority: int = 100
    enabled: bool = True
    cooldown_seconds: int = 60


class TargetIn(BaseModel):
    provider_id: int
    model: str
    enabled: bool = True


class ComboIn(BaseModel):
    name: str
    description: str = ""
    enabled: bool = True
    targets: list[TargetIn] = Field(default_factory=list)


class KeyIn(BaseModel):
    name: str
    allowed_combos: list[str] = Field(default_factory=list)
    enabled: bool = True
    cache_policy: str = "auto"
    cache_ttl: str = ""


class ModelIn(BaseModel):
    provider_id: int
    model: str
    display_name: str | None = None
    price_in: float = 0
    price_out: float = 0
    price_cache_in: float | None = None
    price_cache_write: float | None = None
    cache_policy: str = "auto"
    cache_ttl: str = ""


class ModelPriceIn(BaseModel):
    price_in: float = 0
    price_out: float = 0
    price_cache_in: float | None = None
    price_cache_write: float | None = None
    cache_policy: str = "auto"
    cache_ttl: str = ""


class ModelPinIn(BaseModel):
    pinned: bool = True


class PriceRefreshIn(BaseModel):
    provider_ids: list[int] | None = None
    apply: bool = False
    include_manual: bool = False


class SettingsIn(BaseModel):
    token_saver: bool | None = None
    storage_cap_bytes: int | None = Field(default=None, ge=0)


class BulkDeleteIn(BaseModel):
    request_ids: list[str] = Field(min_length=1, max_length=1000)


class PurgeIn(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    before: str
    format: Literal["jsonl", "csv", "both"] = "jsonl"
    include_payloads: bool = True
    dry_run: bool = True
    vacuum: bool = False
    status: str | None = None
    model: str | None = None
    key_id: int | None = None
    endpoint: str | None = None
    q: str | None = None
    provider: str | None = None
    account_id: int | None = None
    error_type: str | None = None
    from_: str | None = Field(None, alias="from")
    to_: str | None = Field(None, alias="to")


# --------------------------------------------------------------------- helpers
def _repo(request: Request):
    return request.app.state.repository


def _mask(value: str | None, keep: int = 6) -> str:
    if not value:
        return ""
    if len(value) <= keep + 4:
        return value[:2] + "..." if len(value) > 2 else "..."
    return f"{value[:keep]}...{value[-4:]}"


def _cache_markers(value: str) -> str:
    normalized = (value or "auto").strip().lower()
    if normalized not in {"auto", "anthropic", "none"}:
        raise bad_request(
            "cache_markers must be 'auto', 'anthropic' or 'none'",
            param="cache_markers",
        )
    return normalized


def _cache_policy(value: str) -> str:
    normalized = (value or "auto").strip().lower()
    if normalized not in {"auto", "force", "off"}:
        raise bad_request(
            "cache_policy must be 'auto', 'force' or 'off'", param="cache_policy"
        )
    return normalized


def _cache_ttl(value: str) -> str:
    normalized = (value or "").strip().lower()
    if normalized not in {"", "5m", "1h"}:
        raise bad_request("cache_ttl must be '', '5m' or '1h'", param="cache_ttl")
    return normalized


def _provider_out(provider: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": provider["id"],
        "name": provider["name"],
        "preset": provider["preset"],
        "base_url": provider["base_url"],
        "protocol": provider["protocol"],
        "headers": provider.get("headers", {}),
        "enabled": provider["enabled"],
        "priority": provider["priority"],
        "cache_markers": provider.get("cache_markers", "auto"),
        "cache_ttl": provider.get("cache_ttl", ""),
        "account_count": provider.get("account_count", 0),
        "model_count": provider.get("model_count", 0),
        "created_at": provider.get("created_at"),
        "updated_at": provider.get("updated_at"),
    }


def _account_out(account: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": account["id"],
        "provider_id": account["provider_id"],
        "name": account["name"],
        "secret_masked": _mask(account.get("secret")),
        "has_secret": bool(account.get("secret")),
        "weight": account["weight"],
        "priority": account["priority"],
        "enabled": account["enabled"],
        "cooling_until": account.get("cooling_until"),
        "last_error": account.get("last_error"),
        "cooldown_seconds": account.get("cooldown_seconds", 60),
        "requests": account.get("requests", 0),
        "input_tokens": account.get("input_tokens", 0),
        "output_tokens": account.get("output_tokens", 0),
        "cache_read_tokens": account.get("cache_read_tokens", 0),
    }


def _key_out(key: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": key["id"],
        "name": key["name"],
        "token_masked": _mask(key["token"], keep=10),
        "enabled": key["enabled"],
        "allowed_combos": key.get("allowed_combos", []),
        "cache_policy": key.get("cache_policy", "auto"),
        "cache_ttl": key.get("cache_ttl", ""),
        "last_used_at": key.get("last_used_at"),
        "created_at": key.get("created_at"),
    }


def _normalize_base_url(base_url: str) -> str:
    base_url = (base_url or "").strip()
    if not base_url:
        return ""
    parts = urlsplit(base_url)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        raise bad_request("base_url must be an absolute http(s) URL", param="base_url")
    return base_url.rstrip("/")


async def _probe_models(request: Request, provider: dict[str, Any], secret: str | None):
    client = request.app.state.http_client
    url = join_url(provider["base_url"], "models")
    dialect = "anthropic" if provider.get("protocol") == "anthropic-messages" else None
    headers = build_upstream_headers(
        provider.get("headers"), secret, stream=False, dialect=dialect
    )
    headers["Accept"] = "application/json"
    try:
        response = await client.get(url, headers=headers)
    except Exception as exc:  # noqa: BLE001 - report any transport failure
        return {
            "ok": False,
            "url": url,
            "status": 0,
            "error": str(exc),
            "models": [],
            "items": [],
        }
    items: list[dict[str, Any]] = []
    if response.status_code < 400:
        try:
            payload = response.json()
            for item in payload.get("data", []):
                if isinstance(item, dict) and item.get("id"):
                    pricing = extract_model_pricing(item)
                    items.append(
                        {
                            "id": str(item["id"]),
                            "price_in": pricing.price_in,
                            "price_out": pricing.price_out,
                            "price_cache_in": pricing.price_cache_in,
                            "price_cache_write": pricing.price_cache_write,
                        }
                    )
        except Exception:  # noqa: BLE001
            items = []
    return {
        "ok": response.status_code < 400,
        "url": url,
        "status": response.status_code,
        "error": None if response.status_code < 400 else response.text[:500],
        "models": [item["id"] for item in items],
        "items": items,
    }


# ---------------------------------------------------------------------- status
@router.get("/health")
async def health(request: Request) -> dict[str, Any]:
    repo = _repo(request)
    settings = request.app.state.settings
    db_path = settings.database_path
    try:
        db_size = db_path.stat().st_size if db_path.exists() else 0
    except OSError:
        db_size = 0
    try:
        free = shutil.disk_usage(settings.data_dir).free
    except OSError:
        free = 0
    usage_bytes = data_dir_bytes(settings.data_dir)
    try:
        cap_bytes = await repo.storage_cap_bytes()
    except Exception as exc:  # noqa: BLE001 - health must survive storage errors
        repo.note_storage_failure("health_storage_cap", exc)
        cap_bytes = DEFAULT_STORAGE_CAP_BYTES
    counts = {"providers": 0, "accounts": 0, "combos": 0, "keys": 0}
    counts_error: str | None = None
    try:
        counts = {
            "providers": len(await repo.list_providers()),
            "accounts": len(await repo.list_accounts()),
            "combos": len(await repo.list_combos()),
            "keys": await repo.count_keys(),
        }
    except Exception as exc:
        repo.note_storage_failure("health_counts", exc)
        counts_error = str(exc)[:500]
    return {
        "version": __version__,
        "database": str(db_path),
        "database_bytes": db_size,
        "free_bytes": free,
        "storage_usage_bytes": usage_bytes,
        "storage_cap_bytes": cap_bytes,
        "counts": counts,
        "counts_error": counts_error,
        "storage": repo.storage_status(),
    }


# -------------------------------------------------------------------- presets
@router.get("/providers/presets")
async def list_presets() -> list[dict[str, Any]]:
    return PRESETS


# ------------------------------------------------------------------ providers
@router.get("/providers")
async def list_providers(request: Request) -> list[dict[str, Any]]:
    return [_provider_out(p) for p in await _repo(request).list_providers()]


@router.post("/providers")
async def create_provider(request: Request, payload: ProviderIn) -> dict[str, Any]:
    repo = _repo(request)
    base_url = payload.base_url
    preset = payload.preset
    protocol = payload.protocol
    if preset != "custom":
        preset_data = get_preset(preset)
        if preset_data is None:
            raise bad_request(f"Unknown provider preset '{preset}'", param="preset")
        if not base_url:
            base_url = preset_data["base_url"]
        protocol = preset_data.get("protocol", protocol)
    base_url = _normalize_base_url(base_url)
    if not base_url:
        raise bad_request("base_url is required", param="base_url")
    provider_id = await repo.create_provider(
        name=payload.name.strip() or "Provider",
        base_url=base_url,
        preset=preset,
        protocol=protocol,
        headers=payload.headers,
        enabled=payload.enabled,
        priority=payload.priority,
        cache_markers=_cache_markers(payload.cache_markers),
        cache_ttl=_cache_ttl(payload.cache_ttl),
    )
    provider = await repo.get_provider(provider_id)
    assert provider is not None
    return _provider_out(provider)


@router.put("/providers/{provider_id}")
async def update_provider(
    request: Request, provider_id: int, payload: ProviderIn
) -> dict[str, Any]:
    repo = _repo(request)
    if await repo.get_provider(provider_id) is None:
        raise bad_request("Provider not found", param="provider_id")
    base_url = _normalize_base_url(payload.base_url) if payload.base_url else None
    fields: dict[str, Any] = {
        "name": payload.name,
        "preset": payload.preset,
        "protocol": payload.protocol,
        "headers": payload.headers,
        "enabled": payload.enabled,
        "priority": payload.priority,
        "cache_markers": _cache_markers(payload.cache_markers),
        "cache_ttl": _cache_ttl(payload.cache_ttl),
    }
    if base_url:
        fields["base_url"] = base_url
    await repo.update_provider(provider_id, fields)
    provider = await repo.get_provider(provider_id)
    assert provider is not None
    return _provider_out(provider)


@router.delete("/providers/{provider_id}")
async def delete_provider(request: Request, provider_id: int) -> dict[str, Any]:
    await _repo(request).delete_provider(provider_id)
    return {"deleted": provider_id}


@router.post("/providers/{provider_id}/test")
async def test_provider(request: Request, provider_id: int) -> dict[str, Any]:
    repo = _repo(request)
    provider = await repo.get_provider(provider_id)
    if provider is None:
        raise bad_request("Provider not found", param="provider_id")
    accounts = await repo.list_accounts(provider_id)
    secret = accounts[0]["secret"] if accounts else None
    return await _probe_models(request, provider, secret)


@router.post("/providers/{provider_id}/discover")
async def discover_models(request: Request, provider_id: int) -> dict[str, Any]:
    repo = _repo(request)
    provider = await repo.get_provider(provider_id)
    if provider is None:
        raise bad_request("Provider not found", param="provider_id")
    accounts = await repo.list_accounts(provider_id)
    secret = accounts[0]["secret"] if accounts else None
    probe = await _probe_models(request, provider, secret)
    if not probe["ok"]:
        return probe
    priced = 0
    for model in probe["items"]:
        await repo.ensure_model(
            provider_id=provider_id,
            model=model["id"],
            price_in=model["price_in"],
            price_out=model["price_out"],
            price_cache_in=model["price_cache_in"],
            price_cache_write=model["price_cache_write"],
        )
        if model["price_in"] is not None and model["price_out"] is not None:
            priced += 1
    probe["imported"] = len(probe["models"])
    probe["priced"] = priced
    return probe


# ------------------------------------------------------------------- accounts
@router.get("/providers/{provider_id}/accounts")
async def list_accounts(request: Request, provider_id: int) -> list[dict[str, Any]]:
    return [_account_out(a) for a in await _repo(request).list_accounts(provider_id)]


@router.post("/providers/{provider_id}/accounts")
async def create_account(
    request: Request, provider_id: int, payload: AccountIn
) -> dict[str, Any]:
    repo = _repo(request)
    if await repo.get_provider(provider_id) is None:
        raise bad_request("Provider not found", param="provider_id")
    account_id = await repo.create_account(
        provider_id=provider_id,
        name=payload.name.strip() or "Account",
        secret=payload.secret,
        weight=payload.weight,
        priority=payload.priority,
        enabled=payload.enabled,
        cooldown_seconds=payload.cooldown_seconds,
    )
    account = await repo.get_account(account_id)
    assert account is not None
    return _account_out(account)


@router.put("/accounts/{account_id}")
async def update_account(
    request: Request, account_id: int, payload: AccountIn
) -> dict[str, Any]:
    repo = _repo(request)
    if await repo.get_account(account_id) is None:
        raise bad_request("Account not found", param="account_id")
    fields: dict[str, Any] = {
        "name": payload.name,
        "weight": payload.weight,
        "priority": payload.priority,
        "enabled": payload.enabled,
        "cooldown_seconds": payload.cooldown_seconds,
    }
    if payload.secret:
        fields["secret"] = payload.secret
    await repo.update_account(account_id, fields)
    account = await repo.get_account(account_id)
    assert account is not None
    return _account_out(account)


@router.delete("/accounts/{account_id}")
async def delete_account(request: Request, account_id: int) -> dict[str, Any]:
    await _repo(request).delete_account(account_id)
    return {"deleted": account_id}


@router.get("/accounts/{account_id}/reveal")
async def reveal_account(request: Request, account_id: int) -> dict[str, str]:
    account = await _repo(request).get_account(account_id)
    if account is None:
        raise bad_request("Account not found", param="account_id")
    return {"secret": account.get("secret", "")}


@router.post("/accounts/{account_id}/test")
async def test_account(request: Request, account_id: int) -> dict[str, Any]:
    repo = _repo(request)
    account = await repo.get_account(account_id)
    if account is None:
        raise bad_request("Account not found", param="account_id")
    provider = await repo.get_provider(account["provider_id"])
    if provider is None:
        raise bad_request("Provider not found", param="provider_id")
    return await _probe_models(request, provider, account.get("secret"))


# --------------------------------------------------------------------- combos
@router.get("/combos")
async def list_combos(request: Request) -> list[dict[str, Any]]:
    return await _repo(request).list_combos()


@router.post("/combos")
async def create_combo(request: Request, payload: ComboIn) -> dict[str, Any]:
    repo = _repo(request)
    name = payload.name.strip()
    if not name:
        raise bad_request("Combo name is required", param="name")
    if await repo.find_combo(name):
        raise bad_request("A combo with this name already exists", param="name")
    combo_id = await repo.create_combo(
        name=name,
        description=payload.description,
        enabled=payload.enabled,
        targets=[t.model_dump() for t in payload.targets],
    )
    combo = await repo.get_combo(combo_id)
    assert combo is not None
    return combo


@router.put("/combos/{combo_id}")
async def update_combo(request: Request, combo_id: int, payload: ComboIn) -> dict[str, Any]:
    repo = _repo(request)
    if await repo.get_combo(combo_id) is None:
        raise bad_request("Combo not found", param="combo_id")
    await repo.update_combo(
        combo_id,
        name=payload.name.strip() or None,
        description=payload.description,
        enabled=payload.enabled,
        targets=[t.model_dump() for t in payload.targets],
    )
    combo = await repo.get_combo(combo_id)
    assert combo is not None
    return combo


@router.delete("/combos/{combo_id}")
async def delete_combo(request: Request, combo_id: int) -> dict[str, Any]:
    await _repo(request).delete_combo(combo_id)
    return {"deleted": combo_id}


# ----------------------------------------------------------------------- keys
@router.get("/keys")
async def list_keys(request: Request) -> list[dict[str, Any]]:
    return [_key_out(k) for k in await _repo(request).list_keys()]


@router.post("/keys")
async def create_key(request: Request, payload: KeyIn) -> dict[str, Any]:
    repo = _repo(request)
    created = await repo.create_key(
        name=payload.name.strip() or "API key",
        enabled=payload.enabled,
        allowed_combos=payload.allowed_combos,
        cache_policy=_cache_policy(payload.cache_policy),
        cache_ttl=_cache_ttl(payload.cache_ttl),
    )
    return {
        "id": created["id"],
        "name": created["name"],
        "token": created["token"],
    }


@router.put("/keys/{key_id}")
async def update_key(request: Request, key_id: int, payload: KeyIn) -> dict[str, Any]:
    repo = _repo(request)
    if await repo.get_key(key_id) is None:
        raise bad_request("Key not found", param="key_id")
    await repo.update_key(
        key_id,
        {
            "name": payload.name,
            "enabled": payload.enabled,
            "allowed_combos": payload.allowed_combos,
            "cache_policy": _cache_policy(payload.cache_policy),
            "cache_ttl": _cache_ttl(payload.cache_ttl),
        },
    )
    key = await repo.get_key(key_id)
    assert key is not None
    return _key_out(key)


@router.delete("/keys/{key_id}")
async def delete_key(request: Request, key_id: int) -> dict[str, Any]:
    await _repo(request).delete_key(key_id)
    return {"deleted": key_id}


@router.get("/keys/{key_id}/reveal")
async def reveal_key(request: Request, key_id: int) -> dict[str, str]:
    key = await _repo(request).get_key(key_id)
    if key is None:
        raise bad_request("Key not found", param="key_id")
    return {"token": key["token"]}


# --------------------------------------------------------------------- models
@router.get("/models")
async def list_models(request: Request, provider_id: int | None = None) -> list[dict[str, Any]]:
    return await _repo(request).list_models(provider_id)


@router.post("/models")
async def create_model(request: Request, payload: ModelIn) -> dict[str, Any]:
    repo = _repo(request)
    if await repo.get_provider(payload.provider_id) is None:
        raise bad_request("Provider not found", param="provider_id")
    model_id = await repo.upsert_model(
        provider_id=payload.provider_id,
        model=payload.model.strip(),
        display_name=payload.display_name,
        price_in=payload.price_in,
        price_out=payload.price_out,
        price_cache_in=payload.price_cache_in,
        price_cache_write=payload.price_cache_write,
        cache_policy=_cache_policy(payload.cache_policy),
        cache_ttl=_cache_ttl(payload.cache_ttl),
        source="manual",
    )
    return {"id": model_id, "provider_id": payload.provider_id, "model": payload.model}


@router.put("/models/{model_id}")
async def update_model(
    request: Request, model_id: int, payload: ModelPriceIn
) -> dict[str, Any]:
    changed = await _repo(request).update_model(
        model_id,
        price_in=payload.price_in,
        price_out=payload.price_out,
        price_cache_in=payload.price_cache_in,
        price_cache_write=payload.price_cache_write,
        cache_policy=_cache_policy(payload.cache_policy),
        cache_ttl=_cache_ttl(payload.cache_ttl),
    )
    if not changed:
        raise bad_request("Model not found", param="model_id")
    return {"updated": model_id}


@router.post("/models/{model_id}/pin")
async def pin_model(request: Request, model_id: int, payload: ModelPinIn) -> dict[str, Any]:
    model = await _repo(request).set_model_pinned(model_id, payload.pinned)
    if model is None:
        raise bad_request("Model not found", param="model_id")
    return model


@router.delete("/models/{model_id}")
async def delete_model(request: Request, model_id: int) -> dict[str, Any]:
    await _repo(request).delete_model(model_id)
    return {"deleted": model_id}


@router.post("/prices/refresh")
async def refresh_prices(request: Request, payload: PriceRefreshIn) -> dict[str, Any]:
    """Re-read provider /models pricing and update existing catalog prices.

    Dry run by default. Imported prices are updated; manual prices are only
    overwritten when ``include_manual`` is set. Never adds or removes models.
    """
    repo = _repo(request)
    providers = await repo.list_providers()
    if payload.provider_ids is not None:
        wanted = list(dict.fromkeys(payload.provider_ids))
        known = {provider["id"] for provider in providers}
        if any(provider_id not in known for provider_id in wanted):
            raise bad_request("Provider not found", param="provider_ids")
        wanted_set = set(wanted)
        providers = [provider for provider in providers if provider["id"] in wanted_set]

    provider_results: list[dict[str, Any]] = []
    changes: list[dict[str, Any]] = []
    pending: dict[int, dict[str, Any]] = {}
    for provider in providers:
        models = await repo.list_models(provider["id"])
        entry: dict[str, Any] = {
            "provider_id": provider["id"],
            "provider": provider["name"],
            "fetched": 0,
            "priced": 0,
            "matched": 0,
            "changed": 0,
            "manual_skipped": 0,
            "unchanged": 0,
            "not_in_upstream": 0,
            "error": None,
        }
        accounts = await repo.list_accounts(provider["id"])
        secret = accounts[0]["secret"] if accounts else None
        probe = await _probe_models(request, provider, secret)
        if not probe["ok"]:
            entry["error"] = probe.get("error") or f"HTTP {probe.get('status')}"
            provider_results.append(entry)
            continue
        counts, provider_changes = plan_price_refresh(
            models, probe["items"], include_manual=payload.include_manual
        )
        entry.update(counts)
        provider_results.append(entry)
        rows_by_id = {row["id"]: row for row in models}
        for change in provider_changes:
            changes.append(
                {
                    "provider_id": provider["id"],
                    "provider": provider["name"],
                    "model_id": change["model_id"],
                    "model": change["model"],
                    "field": change["field"],
                    "old": change["old"],
                    "new": change["new"],
                }
            )
            row = rows_by_id.get(change["model_id"])
            if row is None:
                continue
            target = pending.setdefault(
                change["model_id"],
                {
                    "model_id": row["id"],
                    "price_in": row["price_in"],
                    "price_out": row["price_out"],
                    "price_cache_in": row["price_cache_in"],
                    "price_cache_write": row["price_cache_write"],
                },
            )
            target[change["field"]] = change["new"]

    applied = 0
    if payload.apply and pending:
        applied = await repo.apply_price_updates(list(pending.values()))
    return {
        "apply": payload.apply,
        "applied": applied,
        "providers": provider_results,
        "changes": changes,
    }


# ------------------------------------------------------------------- requests
@router.get("/requests")
async def list_requests(
    request: Request,
    limit: int = 50,
    offset: int = 0,
    status: str | None = None,
    model: str | None = None,
    key_id: int | None = None,
    endpoint: str | None = None,
    q: str | None = None,
    provider: str | None = None,
    account_id: int | None = None,
    error_type: str | None = None,
    from_: str | None = Query(None, alias="from"),
    to_: str | None = Query(None, alias="to"),
    sort: str = "newest",
) -> dict[str, Any]:
    limit = max(1, min(limit, 500))
    return await _repo(request).list_requests(
        limit=limit,
        offset=max(0, offset),
        status=status,
        model=model,
        key_id=key_id,
        endpoint=endpoint,
        q=q,
        provider=provider,
        account_id=account_id,
        error_type=error_type,
        from_ts=_normalize_timestamp(from_, "from"),
        to_ts=_normalize_timestamp(to_, "to"),
        sort=sort,
    )


@router.get("/requests/filters")
async def request_filter_options(request: Request) -> dict[str, Any]:
    return await _repo(request).list_request_filter_options()


@router.get("/requests/export")
async def export_requests_file(
    request: Request,
    export_format: Literal["jsonl", "csv"] = Query("jsonl", alias="format"),
    include_payloads: bool = True,
    before: str | None = None,
    status: str | None = None,
    model: str | None = None,
    key_id: int | None = None,
    endpoint: str | None = None,
    q: str | None = None,
    provider: str | None = None,
    account_id: int | None = None,
    error_type: str | None = None,
    from_: str | None = Query(None, alias="from"),
    to_: str | None = Query(None, alias="to"),
) -> FileResponse:
    result = await export_requests(
        _repo(request),
        request.app.state.settings.exports_dir,
        fmt=export_format,
        include_payloads=include_payloads,
        before=parse_cutoff(before) if before and before.strip() else None,
        filters={
            "status": status,
            "model": model,
            "key_id": key_id,
            "endpoint": endpoint,
            "q": q,
            "provider": provider,
            "account_id": account_id,
            "error_type": error_type,
            "from_ts": _normalize_timestamp(from_, "from"),
            "to_ts": _normalize_timestamp(to_, "to"),
        },
    )
    path = Path(result["path"])
    media_type = "text/csv" if export_format == "csv" else "application/x-ndjson"
    return FileResponse(path, filename=path.name, media_type=media_type)


@router.post("/requests/purge")
async def purge_requests_endpoint(request: Request, payload: PurgeIn) -> dict[str, Any]:
    result = await purge_requests(
        _repo(request),
        request.app.state.settings.exports_dir,
        before=parse_cutoff(payload.before, end_of_day=True),
        fmt=payload.format,
        include_payloads=payload.include_payloads,
        dry_run=payload.dry_run,
        vacuum=payload.vacuum,
        filters={
            "status": payload.status,
            "model": payload.model,
            "key_id": payload.key_id,
            "endpoint": payload.endpoint,
            "q": payload.q,
            "provider": payload.provider,
            "account_id": payload.account_id,
            "error_type": payload.error_type,
            "from_ts": _normalize_timestamp(payload.from_, "from"),
            "to_ts": _normalize_timestamp(payload.to_, "to"),
        },
    )
    return result


@router.post("/requests/delete")
async def delete_requests_endpoint(
    request: Request, payload: BulkDeleteIn
) -> dict[str, Any]:
    request_ids = list(
        dict.fromkeys(item.strip() for item in payload.request_ids if item.strip())
    )
    if not request_ids:
        raise bad_request("request_ids must not be empty", param="request_ids")
    result = await _repo(request).delete_requests(request_ids)
    return {
        "requested": len(request_ids),
        "deleted": result["deleted"],
        "skipped": result["skipped"],
    }


@router.get("/requests/exports/{filename}")
async def download_export(request: Request, filename: str) -> FileResponse:
    if (
        Path(filename).name != filename
        or "/" in filename
        or "\\" in filename
        or not filename.endswith((".jsonl", ".csv"))
    ):
        raise bad_request("Invalid export file", param="filename")
    path = request.app.state.settings.exports_dir / filename
    if not path.is_file():
        raise bad_request("Export not found", param="filename")
    media_type = "text/csv" if filename.endswith(".csv") else "application/x-ndjson"
    return FileResponse(path, filename=filename, media_type=media_type)


@router.get("/requests/{request_id}")
async def get_request(request: Request, request_id: str) -> dict[str, Any]:
    record = await _repo(request).get_request(request_id)
    if record is None:
        raise bad_request("Request not found", param="request_id")
    return record


# ---------------------------------------------------------------------- stats
@router.get("/stats")
async def stats(request: Request) -> dict[str, Any]:
    return await _repo(request).stats()


# ------------------------------------------------------------------- settings
@router.get("/settings")
async def get_settings(request: Request) -> dict[str, Any]:
    repo = _repo(request)
    stored = await repo.get_setting("token_saver")
    token_saver = (
        (stored == "true") if stored is not None else request.app.state.settings.token_saver
    )
    return {
        "token_saver": token_saver,
        "storage_cap_bytes": await repo.storage_cap_bytes(),
    }


@router.put("/settings")
async def update_settings(request: Request, payload: SettingsIn) -> dict[str, Any]:
    repo = _repo(request)
    if payload.token_saver is not None:
        await repo.set_setting("token_saver", "true" if payload.token_saver else "false")
    if payload.storage_cap_bytes is not None:
        await repo.set_setting("storage_cap_bytes", str(payload.storage_cap_bytes))
    return await get_settings(request)
