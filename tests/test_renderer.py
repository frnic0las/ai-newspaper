"""Tests for agents.renderer module."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pytest

from agents.config import Config, HistoryConfig, NewspaperConfig, ScheduleConfig
from agents.renderer import render_newspaper

SAMPLE_EDITOR_OUTPUT = {
    "must_reads": [
        {
            "headline": "Titre principal du jour",
            "deck": "Un sous-titre accrocheur",
            "summary": "Résumé détaillé de l'article principal.",
            "source_type": "substack",
            "source_handle": "test-blog",
            "score": 9,
        },
        {
            "headline": "Deuxième article",
            "deck": "Deck deux",
            "summary": "Résumé du deuxième article.",
            "source_type": "bluesky",
            "source_handle": "@auteur.bsky.social",
            "score": 8,
        },
        {
            "headline": "Troisième article",
            "deck": "Deck trois",
            "summary": "Résumé du troisième article.",
            "source_type": "email",
            "source_handle": "news@example.com",
            "score": 7,
        },
    ],
    "sections": {
        "Tech & IA": [
            {
                "headline": "Article tech important",
                "deck": "Deck tech",
                "summary": "Résumé tech.",
                "source_type": "substack",
                "source_handle": "tech-blog",
                "score": 7,
            },
        ],
        "Finance & Macro": [],
        "Long Reads": [],
        "Brèves": [],
    },
    "on_this_day": [
        {
            "year": 1962,
            "headline": "Accords d'Évian",
            "description": "Signature des accords mettant fin à la guerre d'Algérie.",
            "scope": "country",
        },
        {
            "year": 1957,
            "headline": "Traité de Rome",
            "description": "Création de la Communauté économique européenne.",
            "scope": "continent",
        },
        {
            "year": 1969,
            "headline": "Premiers pas sur la Lune",
            "description": "Neil Armstrong pose le pied sur la Lune.",
            "scope": "world",
        },
    ],
    "edition_note": "Une édition riche en actualités.",
}

SAMPLE_FINANCE = {
    "Forex": [
        {
            "label": "EUR/USD",
            "current_price": 1.0842,
            "delta_pct": 0.35,
            "direction": "up",
        },
        {
            "label": "GBP/USD",
            "current_price": 1.2651,
            "delta_pct": -0.12,
            "direction": "down",
        },
    ],
    "Crypto": [
        {
            "label": "BITCOIN",
            "current_price": None,
            "delta_pct": None,
            "direction": "flat",
        },
    ],
}


def _make_config(pages: int = 2) -> Config:
    return Config(
        newspaper=NewspaperConfig(
            pages=pages,
            language="fr",
            schedule=ScheduleConfig(),
            history=HistoryConfig(),
        ),
    )


@pytest.fixture()
def output_dir(tmp_path):
    """Provide a temporary output directory."""
    out = tmp_path / "output"
    out.mkdir()
    return out


@patch("agents.renderer._set_french_locale")
def test_output_file_created(mock_locale, tmp_path):
    output = tmp_path / "output"
    output.mkdir()
    with (
        patch("agents.renderer.OUTPUT_DIR", output),
        patch("agents.renderer.TEMPLATE_DIR", Path(__file__).resolve().parent.parent / "templates"),
    ):
        result = render_newspaper(SAMPLE_EDITOR_OUTPUT, SAMPLE_FINANCE, _make_config())

    assert result.exists()
    assert result.name == "latest.html"


@patch("agents.renderer._set_french_locale")
def test_template_variables_injected(mock_locale, tmp_path):
    output = tmp_path / "output"
    output.mkdir()

    with (
        patch("agents.renderer.OUTPUT_DIR", output),
        patch("agents.renderer.TEMPLATE_DIR", Path(__file__).resolve().parent.parent / "templates"),
    ):
        render_newspaper(SAMPLE_EDITOR_OUTPUT, SAMPLE_FINANCE, _make_config())

    html = (output / "latest.html").read_text()
    # Must-read headlines
    assert "must-read-title" in html
    assert "Titre principal du jour" in html
    # Finance labels
    assert "fin-name" in html
    assert "EUR/USD" in html
    # Article section
    assert "Article tech important" in html
    # Edition note
    assert "Une édition riche" in html
    # Masthead
    assert "La Crème de l'Info" in html


@patch("agents.renderer._set_french_locale")
def test_finance_delta_arrows(mock_locale, tmp_path):
    output = tmp_path / "output"
    output.mkdir()

    with (
        patch("agents.renderer.OUTPUT_DIR", output),
        patch("agents.renderer.TEMPLATE_DIR", Path(__file__).resolve().parent.parent / "templates"),
    ):
        render_newspaper(SAMPLE_EDITOR_OUTPUT, SAMPLE_FINANCE, _make_config())

    html = (output / "latest.html").read_text()
    assert "▲" in html  # EUR/USD is up
    assert "▼" in html  # GBP/USD is down
    assert "—" in html  # BITCOIN has no data


@patch("agents.renderer._set_french_locale")
def test_on_this_day_section_rendered(mock_locale, tmp_path):
    output = tmp_path / "output"
    output.mkdir()

    with (
        patch("agents.renderer.OUTPUT_DIR", output),
        patch("agents.renderer.TEMPLATE_DIR", Path(__file__).resolve().parent.parent / "templates"),
    ):
        render_newspaper(SAMPLE_EDITOR_OUTPUT, SAMPLE_FINANCE, _make_config())

    html = (output / "latest.html").read_text()
    assert "Mémoires du passé" in html
    assert "Accords d'Évian" in html
    assert "Traité de Rome" in html
    assert "Premiers pas sur la Lune" in html
    assert "1962" in html
    assert "1957" in html
    assert "1969" in html
    assert "France" in html
    assert "Europe" in html
    assert "Monde" in html


# ── finance box (#55) ───────────────────────────────────────────────────────

from contextlib import ExitStack  # noqa: E402
from datetime import datetime  # noqa: E402
from zoneinfo import ZoneInfo  # noqa: E402

from agents.renderer import format_price, french_date  # noqa: E402

CLOSED_FINANCE = {
    "Forex": [
        {
            "label": "EUR/USD",
            "previous_close": 1.07451,
            "current_price": 1.08123,
            "delta_pct": 0.63,
            "direction": "up",
            "market_closed": True,
        },
    ],
    "Indices": [
        {
            "label": "S&P 500",
            "previous_close": 7490.25,
            "current_price": 7494.25,
            "delta_pct": 0.05,
            "direction": "flat",
            "market_closed": False,
        },
    ],
}


def test_format_price_precision_by_magnitude():
    assert format_price(1.074512) == "1.0745"
    assert format_price(42.753) == "42.75"
    assert format_price(3646.7) == "3,647"
    assert format_price(50857.0) == "50,857"
    assert format_price(None) == "—"
    assert format_price("n/a") == "—"


def test_french_date():
    assert french_date(datetime(2026, 1, 1)) == "jeudi 1er janvier 2026"
    assert french_date(datetime(2026, 12, 27)) == "dimanche 27 décembre 2026"


def _render(finance: dict, tmp_path, now: datetime | None = None) -> str:
    output = tmp_path / "output"
    output.mkdir(exist_ok=True)
    with ExitStack() as stack:
        stack.enter_context(patch("agents.renderer._set_french_locale"))
        stack.enter_context(patch("agents.renderer.OUTPUT_DIR", output))
        stack.enter_context(
            patch("agents.renderer.TEMPLATE_DIR", Path(__file__).resolve().parent.parent / "templates")
        )
        if now is not None:
            stack.enter_context(patch("agents.renderer._now_paris", return_value=now))
        render_newspaper(SAMPLE_EDITOR_OUTPUT, finance, _make_config())
    return (output / "latest.html").read_text()


def test_previous_close_and_current_price_rendered(tmp_path):
    html = _render(CLOSED_FINANCE, tmp_path)
    assert "1.0745" in html  # previous close, 4 decimals
    assert "1.0812" in html  # current price, 4 decimals
    assert "7,490" in html and "7,494" in html
    assert "Clôture" in html and "Actuel" in html


def test_markets_closed_note(tmp_path):
    html = _render(CLOSED_FINANCE, tmp_path)
    assert "marché fermé" in html
    assert "0.63%*" in html
    html = _render(SAMPLE_FINANCE, tmp_path)
    assert "marché fermé" not in html


def test_timestamp_and_date_use_paris_time(tmp_path):
    now = datetime(2026, 10, 14, 7, 2, tzinfo=ZoneInfo("Europe/Paris"))
    html = _render(SAMPLE_FINANCE, tmp_path, now)
    assert "Généré le 14/10/2026 à 07h02" in html
    assert "MERCREDI 14 OCTOBRE 2026" in html
