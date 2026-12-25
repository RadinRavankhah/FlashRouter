from __future__ import annotations

from flashrouter.services.price_refresh import plan_price_refresh


def _row(model_id: int, model: str, **overrides) -> dict:
    row = {
        "id": model_id,
        "model": model,
        "price_in": 0.0,
        "price_out": 0.0,
        "price_cache_in": None,
        "price_cache_write": None,
        "price_source": "imported",
    }
    row.update(overrides)
    return row


def _item(model: str, price_in: float | None, price_out: float | None, **extra) -> dict:
    item = {
        "id": model,
        "price_in": price_in,
        "price_out": price_out,
        "price_cache_in": None,
        "price_cache_write": None,
    }
    item.update(extra)
    return item


def test_imported_prices_change_when_upstream_moves():
    counts, changes = plan_price_refresh(
        [_row(1, "a", price_in=1.0, price_out=2.0)],
        [_item("a", 1.5, 2.0), _item("b", 3.0, 4.0)],
    )

    assert counts["fetched"] == 2
    assert counts["priced"] == 2
    assert counts["matched"] == 1
    assert counts["changed"] == 1
    assert counts["unchanged"] == 0
    assert changes == [
        {"model_id": 1, "model": "a", "field": "price_in", "old": 1.0, "new": 1.5}
    ]


def test_unchanged_upstream_is_not_a_change():
    counts, changes = plan_price_refresh(
        [_row(1, "a", price_in=1.0, price_out=2.0)],
        [_item("a", 1.0, 2.0)],
    )

    assert counts["changed"] == 0
    assert counts["unchanged"] == 1
    assert changes == []


def test_manual_prices_are_skipped_until_asked_for():
    models = [_row(1, "a", price_in=1.0, price_out=2.0, price_source="manual")]
    items = [_item("a", 1.5, 2.5)]

    counts, changes = plan_price_refresh(models, items)

    assert counts["changed"] == 0
    assert counts["manual_skipped"] == 1
    assert changes == []

    counts, changes = plan_price_refresh(models, items, include_manual=True)

    assert counts["manual_skipped"] == 0
    assert counts["changed"] == 1
    assert {change["field"] for change in changes} == {"price_in", "price_out"}


def test_manual_row_matching_upstream_is_unchanged_not_skipped():
    counts, changes = plan_price_refresh(
        [_row(1, "a", price_in=1.0, price_out=2.0, price_source="manual")],
        [_item("a", 1.0, 2.0)],
    )

    assert counts["manual_skipped"] == 0
    assert counts["unchanged"] == 1
    assert changes == []


def test_cache_prices_only_change_when_upstream_supplies_them():
    models = [_row(1, "a", price_in=1.0, price_out=2.0)]
    items = [_item("a", 1.0, 2.0, price_cache_in=0.25, price_cache_write=5.0)]

    counts, changes = plan_price_refresh(models, items)

    assert counts["changed"] == 1
    assert {(c["field"], c["old"], c["new"]) for c in changes} == {
        ("price_cache_in", None, 0.25),
        ("price_cache_write", None, 5.0),
    }

    # A later refresh that omits cache fields leaves stored values alone.
    counts, changes = plan_price_refresh(
        [_row(1, "a", price_in=1.0, price_out=2.0, price_cache_in=0.25, price_cache_write=5.0)],
        [_item("a", 1.0, 2.0)],
    )
    assert counts["unchanged"] == 1
    assert changes == []


def test_models_missing_upstream_or_pricing_are_counted():
    counts, changes = plan_price_refresh(
        [
            _row(1, "gone"),
            _row(2, "unpriced"),
        ],
        [_item("unpriced", None, None), _item("new", 1.0, 2.0)],
    )

    assert counts["matched"] == 1
    assert counts["not_in_upstream"] == 1
    assert counts["unchanged"] == 1
    assert counts["changed"] == 0
    assert counts["priced"] == 1
    assert changes == []
