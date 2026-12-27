"""Tests for agents.finance module."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

import pandas as pd
import pytest

from agents.config import AssetConfig, Config, FinanceConfig, SourcesConfig, PrinterConfig
from agents.finance import fetch_finance_data, CATEGORY_ORDER


def _make_config(assets: list[AssetConfig] | None = None) -> Config:
    """Build a minimal Config with the given assets."""
    if assets is None:
        assets = ALL_ASSETS
    return Config(
        finance=FinanceConfig(assets=assets),
        sources=SourcesConfig(),
        printer=PrinterConfig(),
    )


ALL_ASSETS = [
    AssetConfig("EURUSD=X", "EUR/USD", "Forex"),
    AssetConfig("GBPUSD=X", "GBP/USD", "Forex"),
    AssetConfig("GC=F", "GOLD", "Commodities"),
    AssetConfig("SI=F", "SILVER", "Commodities"),
    AssetConfig("CL=F", "OIL", "Commodities"),
    AssetConfig("^GSPC", "S&P 500", "Indices"),
    AssetConfig("^IXIC", "NASDAQ", "Indices"),
    AssetConfig("^DJI", "DOW JONES", "Indices"),
    AssetConfig("BTC-USD", "BITCOIN", "Crypto"),
    AssetConfig("ETH-USD", "ETHEREUM", "Crypto"),
]


def _make_history(close: float, days_ago: int = 1) -> pd.DataFrame:
    """Create a mock history DataFrame with rows before today."""
    today = datetime.now(timezone.utc).date()
    dates = [
        pd.Timestamp(today - timedelta(days=days_ago + 1), tz="UTC"),
        pd.Timestamp(today - timedelta(days=days_ago), tz="UTC"),
    ]
    return pd.DataFrame(
        {"Close": [close - 1.0, close], "Open": [close, close], "High": [close, close], "Low": [close, close]},
        index=pd.DatetimeIndex(dates, name="Date"),
    )


def _mock_ticker(current: float, previous: float) -> MagicMock:
    """Create a mock yf.Ticker with fast_info and history."""
    ticker = MagicMock()
    ticker.fast_info.last_price = current
    ticker.history.return_value = _make_history(previous)
    return ticker


class TestGroupingByCategory:
    def test_results_grouped_by_category(self):
        def side_effect(symbol: str) -> MagicMock:
            return _mock_ticker(100.0, 99.0)

        with patch("agents.finance.yf.Ticker", side_effect=side_effect):
            result = asyncio.run(fetch_finance_data(_make_config()))

        assert list(result.keys()) == CATEGORY_ORDER
        assert len(result["Forex"]) == 2
        assert len(result["Commodities"]) == 3
        assert len(result["Indices"]) == 3
        assert len(result["Crypto"]) == 2

    def test_all_10_assets_processed(self):
        def side_effect(symbol: str) -> MagicMock:
            return _mock_ticker(100.0, 99.0)

        with patch("agents.finance.yf.Ticker", side_effect=side_effect):
            result = asyncio.run(fetch_finance_data(_make_config()))

        total = sum(len(v) for v in result.values())
        assert total == 10


class TestDeltaAndDirection:
    def test_direction_up(self):
        config = _make_config([AssetConfig("TEST", "Test", "Forex")])
        with patch("agents.finance.yf.Ticker", return_value=_mock_ticker(105.0, 100.0)):
            result = asyncio.run(fetch_finance_data(config))

        asset = result["Forex"][0]
        assert asset["delta_pct"] == 5.0
        assert asset["direction"] == "up"

    def test_direction_down(self):
        config = _make_config([AssetConfig("TEST", "Test", "Forex")])
        with patch("agents.finance.yf.Ticker", return_value=_mock_ticker(95.0, 100.0)):
            result = asyncio.run(fetch_finance_data(config))

        asset = result["Forex"][0]
        assert asset["delta_pct"] == -5.0
        assert asset["direction"] == "down"

    def test_direction_flat(self):
        config = _make_config([AssetConfig("TEST", "Test", "Forex")])
        with patch("agents.finance.yf.Ticker", return_value=_mock_ticker(100.03, 100.0)):
            result = asyncio.run(fetch_finance_data(config))

        asset = result["Forex"][0]
        assert asset["delta_pct"] == 0.03
        assert asset["direction"] == "flat"
        assert asset["market_closed"] is False

    def test_delta_pct_rounded_to_2_decimals(self):
        config = _make_config([AssetConfig("TEST", "Test", "Forex")])
        # 100.123 / 99.456 - 1 = 0.006706... → 0.67%
        with patch("agents.finance.yf.Ticker", return_value=_mock_ticker(100.123, 99.456)):
            result = asyncio.run(fetch_finance_data(config))

        asset = result["Forex"][0]
        assert asset["delta_pct"] == round((100.123 - 99.456) / 99.456 * 100, 2)


class TestPreviousClose:
    def test_previous_close_uses_last_completed_session(self):
        config = _make_config([AssetConfig("TEST", "Test", "Forex")])
        ticker = _mock_ticker(105.0, 100.0)

        with patch("agents.finance.yf.Ticker", return_value=ticker):
            result = asyncio.run(fetch_finance_data(config))

        asset = result["Forex"][0]
        assert asset["previous_close"] == 100.0

    def test_today_excluded_from_history(self):
        config = _make_config([AssetConfig("TEST", "Test", "Forex")])
        today = datetime.now(timezone.utc).date()
        # History includes today's row — it should be excluded
        dates = [
            pd.Timestamp(today - timedelta(days=1), tz="UTC"),
            pd.Timestamp(today, tz="UTC"),
        ]
        hist = pd.DataFrame(
            {"Close": [99.0, 9999.0], "Open": [99.0, 99.0], "High": [99.0, 99.0], "Low": [99.0, 99.0]},
            index=pd.DatetimeIndex(dates, name="Date"),
        )
        ticker = MagicMock()
        ticker.fast_info.last_price = 105.0
        ticker.history.return_value = hist

        with patch("agents.finance.yf.Ticker", return_value=ticker):
            result = asyncio.run(fetch_finance_data(config))

        asset = result["Forex"][0]
        # Should use yesterday's close (99.0), not today's (9999.0)
        assert asset["previous_close"] == 99.0


class TestMarketClosed:
    def test_closed_market_shows_last_session_move(self):
        """Weekend/holiday: live price == last close → compare the last two sessions."""
        config = _make_config([AssetConfig("TEST", "Test", "Indices")])
        # history closes: 99.0 then 100.0; live price is the last close
        with patch("agents.finance.yf.Ticker", return_value=_mock_ticker(100.0, 100.0)):
            result = asyncio.run(fetch_finance_data(config))

        asset = result["Indices"][0]
        assert asset["market_closed"] is True
        assert asset["previous_close"] == 99.0
        assert asset["current_price"] == 100.0
        assert asset["delta_pct"] == round(1 / 99 * 100, 2)
        assert asset["direction"] == "up"

    def test_closed_market_with_single_session_is_flat(self):
        config = _make_config([AssetConfig("TEST", "Test", "Indices")])
        today = datetime.now(timezone.utc).date()
        hist = pd.DataFrame(
            {"Close": [100.0]},
            index=pd.DatetimeIndex([pd.Timestamp(today - timedelta(days=1), tz="UTC")], name="Date"),
        )
        ticker = MagicMock()
        ticker.fast_info.last_price = 100.0
        ticker.history.return_value = hist
        with patch("agents.finance.yf.Ticker", return_value=ticker):
            result = asyncio.run(fetch_finance_data(config))

        asset = result["Indices"][0]
        assert asset["market_closed"] is True
        assert asset["delta_pct"] == 0.0


class TestNaNValues:
    @staticmethod
    def _history(closes: list[float]) -> pd.DataFrame:
        today = datetime.now(timezone.utc).date()
        dates = [
            pd.Timestamp(today - timedelta(days=len(closes) - i), tz="UTC")
            for i in range(len(closes))
        ]
        return pd.DataFrame({"Close": closes}, index=pd.DatetimeIndex(dates, name="Date"))

    def test_nan_last_close_is_ignored(self):
        config = _make_config([AssetConfig("TEST", "Test", "Indices")])
        ticker = MagicMock()
        ticker.fast_info.last_price = 101.0
        ticker.history.return_value = self._history([98.0, 100.0, float("nan")])
        with patch("agents.finance.yf.Ticker", return_value=ticker):
            result = asyncio.run(fetch_finance_data(config))

        asset = result["Indices"][0]
        assert asset["previous_close"] == 100.0
        assert asset["current_price"] == 101.0
        assert asset["delta_pct"] == 1.0
        assert asset["direction"] == "up"

    def test_only_nan_closes_is_unavailable(self):
        config = _make_config([AssetConfig("TEST", "Test", "Indices")])
        ticker = MagicMock()
        ticker.fast_info.last_price = 101.0
        ticker.history.return_value = self._history([float("nan"), float("nan")])
        with patch("agents.finance.yf.Ticker", return_value=ticker):
            result = asyncio.run(fetch_finance_data(config))

        assert result["Indices"][0]["direction"] == "unavailable"
        assert result["Indices"][0]["delta_pct"] is None

    def test_nan_live_price_is_unavailable(self):
        config = _make_config([AssetConfig("TEST", "Test", "Indices")])
        ticker = MagicMock()
        ticker.fast_info.last_price = float("nan")
        ticker.history.return_value = self._history([99.0, 100.0])
        with patch("agents.finance.yf.Ticker", return_value=ticker):
            result = asyncio.run(fetch_finance_data(config))

        asset = result["Indices"][0]
        assert asset["direction"] == "unavailable"
        assert asset["current_price"] is None
        assert asset["delta_pct"] is None


class TestErrorHandling:
    def test_failed_fetch_returns_unavailable(self):
        config = _make_config([AssetConfig("BAD", "Bad Asset", "Crypto")])
        mock_ticker = MagicMock()
        mock_ticker.fast_info.last_price = None  # force AttributeError on float()
        type(mock_ticker.fast_info).last_price = property(lambda self: (_ for _ in ()).throw(Exception("API error")))
        mock_ticker.info = {}

        with patch("agents.finance.yf.Ticker", return_value=mock_ticker):
            result = asyncio.run(fetch_finance_data(config))

        asset = result["Crypto"][0]
        assert asset["previous_close"] is None
        assert asset["current_price"] is None
        assert asset["delta_pct"] is None
        assert asset["direction"] == "unavailable"

    def test_exception_does_not_crash(self):
        config = _make_config([AssetConfig("CRASH", "Crash", "Indices")])
        with patch("agents.finance.yf.Ticker", side_effect=RuntimeError("network down")):
            result = asyncio.run(fetch_finance_data(config))

        asset = result["Indices"][0]
        assert asset["direction"] == "unavailable"
        assert asset["symbol"] == "CRASH"
