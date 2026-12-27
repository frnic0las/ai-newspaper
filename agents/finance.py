"""Finance data fetcher using yfinance for La Crème de l'Info."""

from __future__ import annotations

import logging
import math
from collections import OrderedDict
from datetime import datetime, timezone
from typing import Any

import yfinance as yf

from agents.config import Config

logger = logging.getLogger(__name__)

CATEGORY_ORDER = ["Forex", "Commodities", "Indices", "Crypto"]


def _fetch_asset(symbol: str, label: str, category: str) -> dict[str, Any]:
    """Fetch price data for a single asset. Never raises."""
    try:
        ticker = yf.Ticker(symbol)
        current_price = float(ticker.fast_info.last_price)
        if not math.isfinite(current_price):
            raise ValueError("Live price is not a finite number")

        # Fetch the last daily sessions (10 days covers weekends and holidays).
        # yfinance can return a NaN close for a session: drop those rows.
        hist = ticker.history(period="10d", interval="1d", auto_adjust=True)
        hist = hist.dropna(subset=["Close"])

        # Drop today's incomplete session if present
        today = datetime.now(timezone.utc).date()
        hist = hist[hist.index.date < today]

        if hist.empty:
            raise ValueError("No completed trading session found")

        # Last row = last completed trading session (Friday if today is Monday)
        last_close = float(hist["Close"].iloc[-1])
        prev_date = hist.index[-1].date()

        # Market closed (weekend, holiday): the live price is the last close, so
        # comparing them would always show 0%. Show the last session's move instead.
        market_closed = math.isclose(current_price, last_close, rel_tol=1e-6)
        if market_closed and len(hist) >= 2:
            previous_close = float(hist["Close"].iloc[-2])
            current_price = last_close
            prev_date = hist.index[-2].date()
        else:
            previous_close = last_close

        delta_pct = round((current_price - previous_close) / previous_close * 100, 2)

        if delta_pct > 0.05:
            direction = "up"
        elif delta_pct < -0.05:
            direction = "down"
        else:
            direction = "flat"

        logger.info(
            "[FINANCE] %-12s  prev_close(%s)=%10.4f  current=%10.4f  delta=%+.2f%%  direction=%s  closed=%s",
            label,
            prev_date,
            previous_close,
            current_price,
            delta_pct,
            direction,
            market_closed,
        )

        return {
            "symbol": symbol,
            "label": label,
            "category": category,
            "previous_close": previous_close,
            "current_price": current_price,
            "delta_pct": delta_pct,
            "direction": direction,
            "market_closed": market_closed,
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
            "market_closed": False,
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
