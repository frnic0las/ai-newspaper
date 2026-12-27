"""Tests for the page-fit loop (agents.layout) and editor condensing."""

from __future__ import annotations

import copy
import json
import sys
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from agents.config import Config, HistoryConfig, NewspaperConfig, ScheduleConfig
from agents.editor import _same_articles, condense_content
from agents.layout import fit_to_pages
from agents.renderer import count_pdf_pages, render_newspaper

try:  # load the real WeasyPrint before test_printing installs its fake module
    import weasyprint  # noqa: F401
except Exception:  # pragma: no cover — system libs (pango) missing
    pass

TEMPLATES = Path(__file__).resolve().parent.parent / "templates"


def _has_real_weasyprint() -> bool:
    return hasattr(sys.modules.get("weasyprint"), "__version__")


real_weasyprint = pytest.mark.skipif(
    not _has_real_weasyprint(), reason="real WeasyPrint not available"
)


def _article(i: int, words: int = 60) -> dict:
    return {
        "headline": f"Titre de l'article numéro {i}",
        "deck": "Un chapeau d'une phrase qui résume l'enjeu principal de l'article.",
        "summary": " ".join(["Phrase de résumé informative et précise."] * (words // 6)),
        "source_type": "bluesky",
        "source_handle": "source.example",
        "score": 10 - (i % 4),
    }


def _edition(n_articles: int = 6, words: int = 60) -> dict:
    articles = [_article(i, words) for i in range(n_articles)]
    return {
        "must_reads": [_article(100 + i) for i in range(3)],
        "sections": {
            "Tech & IA": articles[: n_articles // 2],
            "Finance & Macro": articles[n_articles // 2 :],
            "Long Reads": [],
            "Brèves": [],
        },
        "on_this_day": [],
        "edition_note": "Note d'édition.",
    }


def _config(pages: int = 2) -> Config:
    return Config(
        newspaper=NewspaperConfig(
            pages=pages,
            language="fr",
            schedule=ScheduleConfig(),
            history=HistoryConfig(),
        ),
    )


def _mock_response(text: str) -> MagicMock:
    block = MagicMock()
    block.text = text
    resp = MagicMock()
    resp.content = [block]
    return resp


# ── _same_articles ──────────────────────────────────────────────────────────


def test_same_articles_accepts_moves_between_sections():
    before = _edition(6)
    after = copy.deepcopy(before)
    moved = after["sections"]["Tech & IA"].pop()
    after["sections"]["Brèves"].append(moved)
    assert _same_articles(before, after)


def test_same_articles_rejects_dropped_article():
    before = _edition(6)
    after = copy.deepcopy(before)
    after["sections"]["Tech & IA"].pop()
    assert not _same_articles(before, after)


def test_same_articles_rejects_renamed_headline():
    before = _edition(6)
    after = copy.deepcopy(before)
    after["sections"]["Tech & IA"][0]["headline"] = "Autre titre"
    assert not _same_articles(before, after)


def test_same_articles_rejects_changed_must_reads():
    before = _edition(6)
    after = copy.deepcopy(before)
    after["must_reads"].reverse()
    assert not _same_articles(before, after)


def _with_figures() -> dict:
    """An edition whose first Tech article carries figures."""
    edition = _edition(6)
    article = edition["sections"]["Tech & IA"][0]
    article["deck"] = "Le chiffre d'affaires atteint 1\u00a0234,5 millions d'euros."
    article["summary"] = "La hausse est de 3,5 % sur un an, avec 12 000 clients en 2026."
    return edition


def test_same_articles_rejects_missing_summary():
    before = _edition(6)
    after = copy.deepcopy(before)
    del after["sections"]["Tech & IA"][0]["summary"]
    assert not _same_articles(before, after)


def test_same_articles_rejects_empty_deck():
    before = _edition(6)
    after = copy.deepcopy(before)
    after["sections"]["Finance & Macro"][0]["deck"] = "  "
    assert not _same_articles(before, after)


def test_same_articles_rejects_move_to_breves_without_deck():
    before = _edition(6)
    before["sections"]["Tech & IA"][0]["deck"] = ""
    after = copy.deepcopy(before)
    after["sections"]["Brèves"].append(after["sections"]["Tech & IA"].pop(0))
    assert not _same_articles(before, after)


def test_same_articles_rejects_changed_source():
    before = _edition(6)
    after = copy.deepcopy(before)
    after["sections"]["Tech & IA"][0]["source_handle"] = "other.example"
    assert not _same_articles(before, after)
    after = copy.deepcopy(before)
    after["must_reads"][0]["source_type"] = "email"
    assert not _same_articles(before, after)


def test_same_articles_rejects_altered_number():
    before = _with_figures()
    after = copy.deepcopy(before)
    after["sections"]["Tech & IA"][0]["summary"] = "La hausse est de 3,8 % sur un an."
    assert not _same_articles(before, after)


def test_same_articles_rejects_number_taken_from_another_article():
    before = _with_figures()
    after = copy.deepcopy(before)
    after["sections"]["Tech & IA"][1]["summary"] = "Une hausse de 3,5 %."
    assert not _same_articles(before, after)


def test_same_articles_accepts_reformatted_numbers():
    before = _with_figures()
    after = copy.deepcopy(before)
    article = after["sections"]["Tech & IA"][0]
    article["deck"] = "Chiffre d'affaires : 1234.5 M€."
    article["summary"] = "Hausse de 3.5 %, 12\u202f000 clients (2026)."
    assert _same_articles(before, after)


def test_same_articles_rejects_new_number_in_edition_note():
    before = _with_figures()
    after = copy.deepcopy(before)
    after["edition_note"] = "Édition de 14 articles."
    assert not _same_articles(before, after)
    after["edition_note"] = "Une édition marquée par 12 000 clients."
    assert _same_articles(before, after)


def test_same_articles_handles_duplicate_headlines():
    before = _edition(6)
    first, second = before["sections"]["Tech & IA"][:2]
    second["headline"] = first["headline"]
    first["summary"] = "Bilan : 40 % de hausse."
    second["summary"] = "Bilan : 7 nouveaux sites."
    swapped = copy.deepcopy(before)
    tech = swapped["sections"]["Tech & IA"]
    tech[0], tech[1] = tech[1], tech[0]
    assert _same_articles(before, swapped)
    altered = copy.deepcopy(before)
    altered["sections"]["Tech & IA"][1]["summary"] = "Bilan : 70 nouveaux sites."
    assert not _same_articles(before, altered)


def test_same_articles_handles_non_dict_items():
    before = _edition(6)
    after = copy.deepcopy(before)
    after["sections"]["Brèves"].append("not an article")
    assert not _same_articles(before, after)
    after = copy.deepcopy(before)
    after["sections"]["Brèves"] = "not a list"
    assert not _same_articles(before, after)
    assert not _same_articles(before, ["not", "a", "dict"])
    broken = copy.deepcopy(before)
    broken["sections"]["Brèves"].append(42)
    assert _same_articles(broken, copy.deepcopy(before))


# ── condense_content ────────────────────────────────────────────────────────


@pytest.mark.asyncio
@patch("agents.editor.anthropic.Anthropic")
async def test_condense_keeps_other_keys(mock_anthropic_cls):
    edition = _edition(6)
    edition["on_this_day"] = [{"year": 1900, "headline": "X", "description": "Y", "scope": "world"}]
    condensed = copy.deepcopy(edition)
    for item in condensed["sections"]["Tech & IA"]:
        item["summary"] = "Plus court."
    payload = {k: condensed[k] for k in ("must_reads", "sections", "edition_note")}
    mock_client = MagicMock()
    mock_anthropic_cls.return_value = mock_client
    mock_client.messages.create.return_value = _mock_response(json.dumps(payload))

    result = await condense_content(edition, 3, _config())

    assert result is not None
    assert result["on_this_day"] == edition["on_this_day"]
    assert result["sections"]["Tech & IA"][0]["summary"] == "Plus court."
    # on_this_day is never sent to the condenser
    sent = mock_client.messages.create.call_args.kwargs["messages"][0]["content"]
    assert "on_this_day" not in sent


@pytest.mark.asyncio
@patch("agents.editor.anthropic.Anthropic")
async def test_condense_rejects_dropped_articles(mock_anthropic_cls):
    edition = _edition(6)
    bad = copy.deepcopy(edition)
    bad["sections"]["Tech & IA"] = []
    payload = {k: bad[k] for k in ("must_reads", "sections", "edition_note")}
    mock_client = MagicMock()
    mock_anthropic_cls.return_value = mock_client
    mock_client.messages.create.return_value = _mock_response(json.dumps(payload))

    result = await condense_content(edition, 3, _config())

    assert result is None
    assert mock_client.messages.create.call_count == 2  # retried once


@pytest.mark.asyncio
@patch("agents.editor.anthropic.Anthropic")
async def test_condense_rejects_altered_figures(mock_anthropic_cls):
    edition = _with_figures()
    bad = copy.deepcopy(edition)
    bad["sections"]["Tech & IA"][0]["summary"] = "La hausse est de 5 % sur un an."
    payload = {k: bad[k] for k in ("must_reads", "sections", "edition_note")}
    mock_client = MagicMock()
    mock_anthropic_cls.return_value = mock_client
    mock_client.messages.create.return_value = _mock_response(json.dumps(payload))

    result = await condense_content(edition, 3, _config())

    assert result is None
    assert mock_client.messages.create.call_count == 2  # retried once


@pytest.mark.asyncio
@patch("agents.editor.anthropic.Anthropic")
async def test_condense_prompt_mentions_pages(mock_anthropic_cls):
    edition = _edition(2)
    payload = {k: edition[k] for k in ("must_reads", "sections", "edition_note")}
    mock_client = MagicMock()
    mock_anthropic_cls.return_value = mock_client
    mock_client.messages.create.return_value = _mock_response(json.dumps(payload))

    await condense_content(edition, 3, _config(pages=2), reduction=30)

    system = mock_client.messages.create.call_args.kwargs["system"]
    assert "3 A4 pages" in system
    assert "fit on 2 pages" in system
    assert "30%" in system


# ── fit_to_pages ────────────────────────────────────────────────────────────


def _patch_layout(pages: list[int], condensed: list[dict | None] | None = None):
    render = MagicMock(return_value=Path("output/latest.html"))
    count = MagicMock(side_effect=pages)
    condense = AsyncMock(side_effect=condensed or [])
    return (
        patch("agents.layout.render_newspaper", render),
        patch("agents.layout.count_pdf_pages", count),
        patch("agents.layout.condense_content", condense),
        render,
        count,
        condense,
    )


@pytest.mark.asyncio
async def test_fit_returns_immediately_when_it_fits():
    p1, p2, p3, render, count, condense = _patch_layout([2])
    with p1, p2, p3:
        _, edition = await fit_to_pages(_edition(), {}, _config())
    assert render.call_count == 1
    condense.assert_not_called()
    assert edition == _edition()


@pytest.mark.asyncio
async def test_fit_condenses_until_it_fits():
    shorter = _edition(words=30)
    p1, p2, p3, render, count, condense = _patch_layout([3, 2], [shorter])
    with p1, p2, p3:
        _, edition = await fit_to_pages(_edition(), {}, _config())
    assert condense.call_count == 1
    assert edition == shorter
    assert render.call_args.kwargs.get("compact_level", 0) == 0


@pytest.mark.asyncio
async def test_fit_falls_back_to_compact_layout():
    shorter = _edition(words=30)
    shortest = _edition(words=20)
    p1, p2, p3, render, count, condense = _patch_layout([3, 3, 3, 2], [shorter, shortest])
    with p1, p2, p3:
        _, edition = await fit_to_pages(_edition(), {}, _config())
    assert condense.call_count == 2
    assert edition == shortest
    assert render.call_args.kwargs["compact_level"] == 1


@pytest.mark.asyncio
async def test_fit_uses_compact_layout_when_condense_is_rejected():
    p1, p2, p3, render, count, condense = _patch_layout([3, 3, 2], [None])
    with p1, p2, p3:
        _, edition = await fit_to_pages(_edition(), {}, _config())
    assert condense.call_count == 1
    assert edition == _edition()  # nothing dropped
    assert render.call_args.kwargs["compact_level"] == 2


@pytest.mark.asyncio
async def test_fit_survives_condense_exception():
    p1, p2, p3, render, count, condense = _patch_layout([3, 2], [RuntimeError("API down")])
    with p1, p2, p3:
        _, edition = await fit_to_pages(_edition(), {}, _config())
    assert edition == _edition()
    assert render.call_args.kwargs["compact_level"] == 1


@pytest.mark.asyncio
async def test_fit_prints_anyway_when_nothing_fits(caplog):
    p1, p2, p3, render, count, condense = _patch_layout([3, 3, 3, 3, 3], [_edition(), _edition()])
    with p1, p2, p3:
        await fit_to_pages(_edition(), {}, _config())
    assert "still renders on 3 pages" in caplog.text


# ── real rendering ──────────────────────────────────────────────────────────


@real_weasyprint
@patch("agents.renderer._set_french_locale")
def test_compact_layout_never_uses_more_pages(mock_locale, tmp_path):
    long_edition = _edition(n_articles=20, words=110)
    with (
        patch("agents.renderer.OUTPUT_DIR", tmp_path),
        patch("agents.renderer.TEMPLATE_DIR", TEMPLATES),
    ):
        normal = count_pdf_pages(render_newspaper(long_edition, {}, _config()))
        compact = count_pdf_pages(
            render_newspaper(long_edition, {}, _config(), compact_level=2)
        )
    assert normal >= 2
    assert compact <= normal


@patch("agents.renderer._set_french_locale")
def test_compact_class_rendered(mock_locale, tmp_path):
    with (
        patch("agents.renderer.OUTPUT_DIR", tmp_path),
        patch("agents.renderer.TEMPLATE_DIR", TEMPLATES),
    ):
        html = render_newspaper(_edition(), {}, _config(), compact_level=1).read_text()
        assert 'class="compact-1"' in html
        html = render_newspaper(_edition(), {}, _config()).read_text()
        assert "compact-1\"" not in html
