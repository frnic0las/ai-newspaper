"""Tests for agents.renderer module."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pytest

from agents.config import Config, NewspaperConfig, ScheduleConfig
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
        patch("agents.renderer.EDITION_FILE", output / "edition.txt"),
        patch("agents.renderer.TEMPLATE_DIR", Path(__file__).resolve().parent.parent / "templates"),
    ):
        result = render_newspaper(SAMPLE_EDITOR_OUTPUT, SAMPLE_FINANCE, _make_config())

    assert result.exists()
    assert result.name == "latest.html"


@patch("agents.renderer._set_french_locale")
def test_edition_number_increments(mock_locale, tmp_path):
    output = tmp_path / "output"
    output.mkdir()
    edition_file = output / "edition.txt"
    edition_file.write_text("5")

    with (
        patch("agents.renderer.OUTPUT_DIR", output),
        patch("agents.renderer.EDITION_FILE", edition_file),
        patch("agents.renderer.TEMPLATE_DIR", Path(__file__).resolve().parent.parent / "templates"),
    ):
        render_newspaper(SAMPLE_EDITOR_OUTPUT, SAMPLE_FINANCE, _make_config())

    assert edition_file.read_text() == "6"
    html = (output / "latest.html").read_text()
    assert "No. 6" in html


@patch("agents.renderer._set_french_locale")
def test_edition_number_starts_at_1(mock_locale, tmp_path):
    output = tmp_path / "output"
    output.mkdir()
    edition_file = output / "edition.txt"
    # File does not exist

    with (
        patch("agents.renderer.OUTPUT_DIR", output),
        patch("agents.renderer.EDITION_FILE", edition_file),
        patch("agents.renderer.TEMPLATE_DIR", Path(__file__).resolve().parent.parent / "templates"),
    ):
        render_newspaper(SAMPLE_EDITOR_OUTPUT, SAMPLE_FINANCE, _make_config())

    assert edition_file.read_text() == "1"
    html = (output / "latest.html").read_text()
    assert "No. 1" in html


@patch("agents.renderer._set_french_locale")
def test_template_variables_injected(mock_locale, tmp_path):
    output = tmp_path / "output"
    output.mkdir()

    with (
        patch("agents.renderer.OUTPUT_DIR", output),
        patch("agents.renderer.EDITION_FILE", output / "edition.txt"),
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
    # Footer page count
    assert "Page 1 sur 2" in html


@patch("agents.renderer._set_french_locale")
def test_finance_delta_arrows(mock_locale, tmp_path):
    output = tmp_path / "output"
    output.mkdir()

    with (
        patch("agents.renderer.OUTPUT_DIR", output),
        patch("agents.renderer.EDITION_FILE", output / "edition.txt"),
        patch("agents.renderer.TEMPLATE_DIR", Path(__file__).resolve().parent.parent / "templates"),
    ):
        render_newspaper(SAMPLE_EDITOR_OUTPUT, SAMPLE_FINANCE, _make_config())

    html = (output / "latest.html").read_text()
    assert "▲" in html  # EUR/USD is up
    assert "▼" in html  # GBP/USD is down
    assert "—" in html  # BITCOIN has no data
