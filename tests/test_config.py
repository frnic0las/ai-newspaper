"""Tests for agents.config module."""

import os
from unittest.mock import patch

import pytest
import yaml

from agents.config import AssetConfig, Config, HistoryConfig, get_api_key, get_config

SAMPLE_CONFIG = {
    "newspaper": {
        "pages": 2,
        "language": "en",
        "schedule": {
            "time": "07:30",
            "days": ["mon", "tue", "wed", "thu", "fri"],
        },
    },
    "sources": {
        "bluesky": [{"handle": "@test.bsky.social"}],
        "twitter": [{"handle": "@testuser"}],
        "substack": [{"url": "https://test.substack.com/feed"}],
        "email": {"imap_host": "localhost", "imap_port": 993, "ssl": True, "folder": "Newspaper", "verbatim": True},
    },
    "finance": {
        "assets": [
            {"symbol": "EURUSD=X", "label": "EUR/USD", "category": "Forex"},
            {"symbol": "BTC-USD", "label": "BITCOIN", "category": "Crypto"},
        ]
    },
    "printer": {"name": "TestPrinter", "copies": 2},
}


@pytest.fixture()
def config_file(tmp_path):
    """Write a sample config.yaml and return its path."""
    path = tmp_path / "config.yaml"
    path.write_text(yaml.dump(SAMPLE_CONFIG))
    return str(path)


@patch.dict(os.environ, {"ANTHROPIC_API_KEY": "sk-ant-test-key"}, clear=False)
def test_get_config_loads_correctly(config_file):
    cfg = get_config(config_file)
    assert isinstance(cfg, Config)
    assert cfg.newspaper.language == "en"
    assert cfg.newspaper.pages == 2
    assert cfg.newspaper.schedule.time == "07:30"
    assert cfg.newspaper.schedule.days == ["mon", "tue", "wed", "thu", "fri"]
    assert cfg.printer.name == "TestPrinter"
    assert cfg.printer.copies == 2
    assert len(cfg.sources.bluesky) == 1
    assert cfg.sources.bluesky[0]["handle"] == "@test.bsky.social"
    assert cfg.sources.email.imap_host == "localhost"
    assert cfg.sources.email.imap_port == 993
    assert cfg.sources.email.ssl is True
    assert cfg.sources.email.folder == "Newspaper"
    assert cfg.sources.email.verbatim is True


@patch.dict(os.environ, {"ANTHROPIC_API_KEY": "sk-ant-test-key"}, clear=False)
def test_asset_config_fields(config_file):
    cfg = get_config(config_file)
    assert len(cfg.finance.assets) == 2
    forex = cfg.finance.assets[0]
    assert isinstance(forex, AssetConfig)
    assert forex.symbol == "EURUSD=X"
    assert forex.label == "EUR/USD"
    assert forex.category == "Forex"
    crypto = cfg.finance.assets[1]
    assert crypto.symbol == "BTC-USD"
    assert crypto.label == "BITCOIN"
    assert crypto.category == "Crypto"


def test_missing_api_key_raises(config_file):
    with patch.dict(os.environ, {}, clear=True):
        with patch("agents.config.load_dotenv"):
            with pytest.raises(ValueError, match="ANTHROPIC_API_KEY is not set"):
                get_config(config_file)


@patch.dict(os.environ, {"ANTHROPIC_API_KEY": "sk-ant-test-key"}, clear=False)
def test_directories_created(config_file, tmp_path):
    # Remove output and logs if they exist
    (tmp_path / "output").rmdir() if (tmp_path / "output").exists() else None
    (tmp_path / "logs").rmdir() if (tmp_path / "logs").exists() else None

    get_config(config_file)

    assert (tmp_path / "output").is_dir()
    assert (tmp_path / "output" / "archive").is_dir()
    assert (tmp_path / "logs").is_dir()


@patch.dict(os.environ, {"ANTHROPIC_API_KEY": "sk-ant-test-key"}, clear=False)
def test_get_api_key():
    assert get_api_key() == "sk-ant-test-key"


def test_get_api_key_missing():
    with patch.dict(os.environ, {}, clear=True):
        with pytest.raises(ValueError, match="ANTHROPIC_API_KEY is not set"):
            get_api_key()


def test_history_config_defaults():
    hc = HistoryConfig()
    assert hc.country == "France"
    assert hc.continent == "Europe"


@patch.dict(os.environ, {"ANTHROPIC_API_KEY": "sk-ant-test-key"}, clear=False)
def test_history_config_parsed_from_yaml(tmp_path):
    config_data = {
        **SAMPLE_CONFIG,
        "newspaper": {
            **SAMPLE_CONFIG["newspaper"],
            "history": {"country": "Germany", "continent": "Europe"},
        },
    }
    path = tmp_path / "config.yaml"
    path.write_text(yaml.dump(config_data))
    cfg = get_config(str(path))
    assert cfg.newspaper.history.country == "Germany"
    assert cfg.newspaper.history.continent == "Europe"


@patch.dict(os.environ, {"ANTHROPIC_API_KEY": "sk-ant-test-key"}, clear=False)
def test_history_config_defaults_when_missing(config_file):
    cfg = get_config(config_file)
    assert cfg.newspaper.history.country == "France"
    assert cfg.newspaper.history.continent == "Europe"
