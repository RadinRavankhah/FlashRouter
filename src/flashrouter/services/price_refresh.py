"""Plan catalog price refreshes against upstream /models pricing.

Discover imports a provider's model list; a refresh only compares upstream
prices with models already in the catalog. This module is pure: it takes the
stored model rows and the probed upstream items and returns counts plus the
list of field-level changes. Manual prices are skipped unless asked for.
"""

from __future__ import annotations

from typing import Any

PRICE_FIELDS = ("price_in", "price_out", "price_cache_in", "price_cache_write")


def _as_float(value: Any) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _differs(old: float | None, new: float) -> bool:
    if old is None:
        return True
    return abs(old - new) > 1e-9


def plan_price_refresh(
    models: list[dict[str, Any]],
    upstream_items: list[dict[str, Any]],
    *,
    include_manual: bool = False,
) -> tuple[dict[str, int], list[dict[str, Any]]]:
    """Compare stored models with probed upstream pricing for one provider.

    ``models`` are repository rows for that provider; ``upstream_items`` are the
    normalized items produced from the provider's /models payload.
    Returns ``(counts, changes)`` where each change is a field-level update.
    """
    upstream = {str(item["id"]): item for item in upstream_items}
    counts = {
        "fetched": len(upstream_items),
        "priced": sum(
            1
            for item in upstream_items
            if item.get("price_in") is not None and item.get("price_out") is not None
        ),
        "matched": 0,
        "changed": 0,
        "manual_skipped": 0,
        "unchanged": 0,
        "not_in_upstream": 0,
    }
    changes: list[dict[str, Any]] = []
    for row in models:
        item = upstream.get(str(row["model"]))
        if item is None:
            counts["not_in_upstream"] += 1
            continue
        counts["matched"] += 1
        # Both input and output are required for a usable price; cache fields
        # are optional and leave the stored value alone when absent upstream.
        if item.get("price_in") is None or item.get("price_out") is None:
            counts["unchanged"] += 1
            continue
        diffs: list[tuple[str, float | None, float]] = []
        for field in PRICE_FIELDS:
            new = _as_float(item.get(field))
            if new is None:
                continue
            old = _as_float(row.get(field))
            if _differs(old, new):
                diffs.append((field, old, new))
        if not diffs:
            counts["unchanged"] += 1
            continue
        if row.get("price_source") != "imported" and not include_manual:
            counts["manual_skipped"] += 1
            continue
        counts["changed"] += 1
        for field, old, new in diffs:
            changes.append(
                {
                    "model_id": row["id"],
                    "model": row["model"],
                    "field": field,
                    "old": old,
                    "new": new,
                }
            )
    return counts, changes
