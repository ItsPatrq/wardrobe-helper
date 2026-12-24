"""Approximate currency conversion, so offers from abroad can be compared at a glance.

Rates are deliberately round (value of one unit in PLN); converted prices are shown
with "≈". Override or extend them with WARDROBE_FX_RATES, e.g. {"EUR": 4.25}.
"""

from wardrobe.config import get_settings

ROUND_RATES_PLN = {
    "PLN": 1.0,
    "EUR": 4.3,
    "USD": 4.0,
    "GBP": 5.0,
    "CHF": 4.5,
    "SEK": 0.4,
    "NOK": 0.4,
    "DKK": 0.6,
    "CZK": 0.17,
    "HUF": 0.011,
    "RON": 0.85,
}


def rates() -> dict[str, float]:
    return {**ROUND_RATES_PLN, **get_settings().fx_rates}


def convert(amount: float | None, currency: str) -> float | None:
    """``amount`` in ``currency`` expressed in the configured currency (None if unknown)."""
    target = get_settings().currency
    if amount is None:
        return None
    if currency in ("", target):
        return amount
    table = rates()
    if currency not in table or target not in table:
        return None
    return round(amount * table[currency] / table[target], 2)
