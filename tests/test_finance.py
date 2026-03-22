"""Tests for agents.finance module."""

from __future__ import annotations

import asyncio
from unittest.mock import MagicMock, patch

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


def _mock_ticker(current: float, previous: float) -> MagicMock:
    """Create a mock yf.Ticker with fast_info and info."""
    ticker = MagicMock()
    ticker.fast_info.last_price = current
    ticker.info = {"previousClose": previous}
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
        with patch("agents.finance.yf.Ticker", return_value=_mock_ticker(100.0, 100.0)):
            result = asyncio.run(fetch_finance_data(config))

        asset = result["Forex"][0]
        assert asset["delta_pct"] == 0.0
        assert asset["direction"] == "flat"

    def test_delta_pct_rounded_to_2_decimals(self):
        config = _make_config([AssetConfig("TEST", "Test", "Forex")])
        # 100.123 / 99.456 - 1 = 0.006706... → 0.67%
        with patch("agents.finance.yf.Ticker", return_value=_mock_ticker(100.123, 99.456)):
            result = asyncio.run(fetch_finance_data(config))

        asset = result["Forex"][0]
        assert asset["delta_pct"] == round((100.123 - 99.456) / 99.456 * 100, 2)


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
