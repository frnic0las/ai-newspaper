"""Config loader for The Morning Proof — ai-newspaper."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

import yaml
from dotenv import load_dotenv


@dataclass
class AssetConfig:
    symbol: str
    label: str
    category: str


@dataclass
class FinanceConfig:
    assets: list[AssetConfig] = field(default_factory=list)


@dataclass
class EmailConfig:
    imap_host: str = "127.0.0.1"
    imap_port: int = 1143
    ssl: bool = True
    folder: str = "Newspaper"
    verbatim: bool = False


@dataclass
class SourcesConfig:
    bluesky: list[dict] = field(default_factory=list)
    twitter: list[dict] = field(default_factory=list)
    substack: list[dict] = field(default_factory=list)
    email: EmailConfig = field(default_factory=EmailConfig)


@dataclass
class PrinterConfig:
    name: str = "My_Printer"
    copies: int = 1
    duplex: bool = False


@dataclass
class ScheduleConfig:
    time: str = "07:00"
    days: list[str] = field(default_factory=lambda: ["mon", "tue", "wed", "thu", "fri"])


@dataclass
class HistoryConfig:
    country: str = "France"
    continent: str = "Europe"


@dataclass
class NewspaperConfig:
    pages: int = 2
    language: str = "fr"
    schedule: ScheduleConfig = field(default_factory=ScheduleConfig)
    history: HistoryConfig = field(default_factory=HistoryConfig)


@dataclass
class Config:
    newspaper: NewspaperConfig = field(default_factory=NewspaperConfig)
    sources: SourcesConfig = field(default_factory=SourcesConfig)
    finance: FinanceConfig = field(default_factory=FinanceConfig)
    printer: PrinterConfig = field(default_factory=PrinterConfig)


def get_config(path: str = "config.yaml") -> Config:
    """Load config from YAML and .env, validate, create directories, return Config."""
    load_dotenv(override=False)

    if not os.environ.get("ANTHROPIC_API_KEY"):
        raise ValueError(
            "ANTHROPIC_API_KEY is not set. "
            "Add it to your .env file or export it as an environment variable."
        )

    config_path = Path(path)
    with open(config_path) as f:
        raw = yaml.safe_load(f)

    # Parse sources
    sources_raw = raw.get("sources", {})
    email_raw = sources_raw.get("email", {})
    sources = SourcesConfig(
        bluesky=sources_raw.get("bluesky", []),
        twitter=sources_raw.get("twitter", []),
        substack=sources_raw.get("substack", []),
        email=EmailConfig(
            imap_host=email_raw.get("imap_host", "127.0.0.1"),
            imap_port=email_raw.get("imap_port", 1143),
            ssl=email_raw.get("ssl", True),
            folder=email_raw.get("folder", "Newspaper"),
            verbatim=email_raw.get("verbatim", False),
        ),
    )

    # Parse finance
    finance_raw = raw.get("finance", {})
    assets = [
        AssetConfig(
            symbol=a["symbol"],
            label=a["label"],
            category=a["category"],
        )
        for a in finance_raw.get("assets", [])
    ]
    finance = FinanceConfig(assets=assets)

    # Parse printer
    printer_raw = raw.get("printer", {})
    printer = PrinterConfig(
        name=printer_raw.get("name", "My_Printer"),
        copies=printer_raw.get("copies", 1),
        duplex=printer_raw.get("duplex", False),
    )

    # Create directories
    base = config_path.parent
    (base / "output" / "archive").mkdir(parents=True, exist_ok=True)
    (base / "logs").mkdir(parents=True, exist_ok=True)

    # Parse newspaper
    newspaper_raw = raw.get("newspaper", {})
    schedule_raw = newspaper_raw.get("schedule", {})
    schedule = ScheduleConfig(
        time=schedule_raw.get("time", "07:00"),
        days=schedule_raw.get("days", ["mon", "tue", "wed", "thu", "fri"]),
    )
    history_raw = newspaper_raw.get("history", {})
    history = HistoryConfig(
        country=history_raw.get("country", "France"),
        continent=history_raw.get("continent", "Europe"),
    )
    newspaper = NewspaperConfig(
        pages=newspaper_raw.get("pages", 2),
        language=newspaper_raw.get("language", "fr"),
        schedule=schedule,
        history=history,
    )

    return Config(
        newspaper=newspaper,
        sources=sources,
        finance=finance,
        printer=printer,
    )


def get_api_key() -> str:
    """Return the Anthropic API key from environment."""
    key = os.environ.get("ANTHROPIC_API_KEY", "")
    if not key:
        raise ValueError(
            "ANTHROPIC_API_KEY is not set. "
            "Add it to your .env file or export it as an environment variable."
        )
    return key
