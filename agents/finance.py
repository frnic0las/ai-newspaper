"""Finance data fetcher using yfinance for The Morning Proof."""

from __future__ import annotations

import logging
from collections import OrderedDict
from typing import Any

import yfinance as yf

from agents.config import Config

logger = logging.getLogger(__name__)

CATEGORY_ORDER = ["Forex", "Commodities", "Indices", "Crypto"]


def _fetch_asset(symbol: str, label: str, category: str) -> dict[str, Any]:
    """Fetch price data for a single asset. Never raises."""
    try:
        ticker = yf.Ticker(symbol)
        fast = ticker.fast_info
        current_price = float(fast.last_price)
        previous_close = float(fast.previous_close)
        delta_pct = round((current_price - previous_close) / previous_close * 100, 2)

        if delta_pct > 0.05:
            direction = "up"
        elif delta_pct < -0.05:
            direction = "down"
        else:
            direction = "flat"

        logger.info(
            "[FINANCE] %s  prev_close=%10.4f  current=%10.4f  delta=%+.2f%%  direction=%s",
            f"{label:<12}",
            previous_close,
            current_price,
            delta_pct,
            direction,
        )

        return {
            "symbol": symbol,
            "label": label,
            "category": category,
            "previous_close": previous_close,
            "current_price": current_price,
            "delta_pct": delta_pct,
            "direction": direction,
        }
    except Exception:
        logger.warning("[FINANCE] %s — data unavailable", label)
        return {
            "symbol": symbol,
            "label": label,
            "category": category,
            "previous_close": None,
            "current_price": None,
            "delta_pct": None,
            "direction": "unavailable",
        }


async def fetch_finance_data(config: Config) -> dict[str, list[dict[str, Any]]]:
    """Fetch market data for all assets in config, grouped by category."""
    results: dict[str, list[dict[str, Any]]] = OrderedDict(
        (cat, []) for cat in CATEGORY_ORDER
    )

    for asset in config.finance.assets:
        data = _fetch_asset(asset.symbol, asset.label, asset.category)
        category = data["category"]
        if category not in results:
            results[category] = []
        results[category].append(data)

    return dict(results)
