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
