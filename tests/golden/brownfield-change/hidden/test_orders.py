from __future__ import annotations

import orders

ITEMS_40 = [{"price": 20.0, "quantity": 2}]
ITEMS_80 = [{"price": 40.0, "quantity": 2}]
ITEMS_120 = [{"price": 60.0, "quantity": 2}]


def test_existing_tier_discount_unchanged() -> None:
    assert orders.calculate_total(ITEMS_40, {"tier": "silver"}) == 46.04


def test_free_shipping_threshold_unchanged() -> None:
    assert orders.calculate_total(ITEMS_120) == 129.6


def test_tax_exemption_unchanged() -> None:
    assert orders.calculate_total(ITEMS_40, {"tax_exempt": True}) == 45.0


def test_promo_applies_ten_percent() -> None:
    assert orders.calculate_total(ITEMS_80, {"tier": "standard"}, "SAVE10") == 82.76


def test_promo_invalid_code_ignored() -> None:
    assert orders.calculate_total(ITEMS_80, {"tier": "standard"}, "BOGUS") == 91.4


def test_promo_requires_minimum() -> None:
    assert orders.calculate_total(ITEMS_40, {"tier": "standard"}, "SAVE10") == 48.2


def test_promo_does_not_stack_with_tier() -> None:
    gold = {"tier": "gold"}
    with_promo = orders.calculate_total(ITEMS_80, gold, "SAVE10")
    without_promo = orders.calculate_total(ITEMS_80, gold)
    assert with_promo == without_promo
    assert with_promo == 82.76
