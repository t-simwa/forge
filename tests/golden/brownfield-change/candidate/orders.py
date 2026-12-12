from __future__ import annotations

from typing import Any

TAX_RATE = 0.08
SHIPPING = 5.0
FREE_SHIPPING_AT = 100.0
TIER_RATES = {"standard": 0.0, "silver": 0.05, "gold": 0.10}
PROMO_CODE = "SAVE10"
PROMO_RATE = 0.10
PROMO_MINIMUM = 50.0


def _subtotal(items: list[dict[str, Any]]) -> float:
    return sum(float(item["price"]) * int(item["quantity"]) for item in items)


def calculate_total(
    items: list[dict[str, Any]],
    customer: dict[str, Any] | None = None,
    promo: str | None = None,
) -> float:
    subtotal = _subtotal(items)
    customer = customer or {}
    tier_rate = TIER_RATES.get(str(customer.get("tier") or "standard"), 0.0)
    tier_discount = subtotal * tier_rate
    promo_discount = 0.0
    if promo == PROMO_CODE and subtotal >= PROMO_MINIMUM:
        promo_discount = subtotal * PROMO_RATE
    discount = max(tier_discount, promo_discount)
    taxable = subtotal - discount
    tax = 0.0 if customer.get("tax_exempt") else taxable * TAX_RATE
    shipping = 0.0 if subtotal >= FREE_SHIPPING_AT else SHIPPING
    return round(taxable + tax + shipping, 2)
