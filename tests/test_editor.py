"""Tests for agents.editor module."""

from __future__ import annotations

import json
from unittest.mock import MagicMock, patch

import pytest

from agents.config import Config, HistoryConfig, NewspaperConfig, ScheduleConfig
from agents.editor import _validate_on_this_day, edit_content

VALID_RESPONSE = {
    "must_reads": [
        {
            "headline": "Titre 1",
            "deck": "Sous-titre 1",
            "summary": "Résumé de l'article numéro un.",
            "source_type": "substack",
            "source_handle": "test-blog",
            "score": 9,
        },
        {
            "headline": "Titre 2",
            "deck": "Sous-titre 2",
            "summary": "Résumé de l'article numéro deux.",
            "source_type": "bluesky",
            "source_handle": "@author.bsky.social",
            "score": 8,
        },
        {
            "headline": "Titre 3",
            "deck": "Sous-titre 3",
            "summary": "Résumé de l'article numéro trois.",
            "source_type": "email",
            "source_handle": "newsletter@example.com",
            "score": 8,
        },
    ],
    "sections": {
        "Tech & IA": [
            {
                "headline": "Tech article",
                "deck": "Deck",
                "summary": "Summary.",
                "source_type": "substack",
                "source_handle": "tech-blog",
                "score": 7,
            }
        ],
        "Finance & Macro": [],
        "Long Reads": [],
        "Brèves": [],
    },
    "on_this_day": [
        {
            "year": 1969,
            "headline": "Événement historique",
            "description": "Description de l'événement.",
            "scope": "country",
        },
        {
            "year": 1985,
            "headline": "Événement européen",
            "description": "Description de l'événement européen.",
            "scope": "continent",
        },
        {
            "year": 2001,
            "headline": "Événement mondial",
            "description": "Description de l'événement mondial.",
            "scope": "world",
        },
    ],
    "edition_note": "Une édition riche en actualités tech.",
}


def _make_config(
    pages: int = 2,
    language: str = "fr",
    country: str = "France",
    continent: str = "Europe",
) -> Config:
    return Config(
        newspaper=NewspaperConfig(
            pages=pages,
            language=language,
            schedule=ScheduleConfig(),
            history=HistoryConfig(country=country, continent=continent),
        ),
    )


def _mock_response(text: str) -> MagicMock:
    block = MagicMock()
    block.text = text
    resp = MagicMock()
    resp.content = [block]
    return resp


@pytest.mark.asyncio
@patch("agents.editor.anthropic.Anthropic")
async def test_valid_json_parsed(mock_anthropic_cls):
    mock_client = MagicMock()
    mock_anthropic_cls.return_value = mock_client
    mock_client.messages.create.return_value = _mock_response(
        json.dumps(VALID_RESPONSE)
    )

    result = await edit_content([], {}, _make_config())

    assert result == VALID_RESPONSE
    mock_client.messages.create.assert_called_once()


@pytest.mark.asyncio
@patch("agents.editor.anthropic.Anthropic")
async def test_must_reads_has_three_items(mock_anthropic_cls):
    mock_client = MagicMock()
    mock_anthropic_cls.return_value = mock_client
    mock_client.messages.create.return_value = _mock_response(
        json.dumps(VALID_RESPONSE)
    )

    result = await edit_content([], {}, _make_config())

    assert len(result["must_reads"]) == 3


@pytest.mark.asyncio
@patch("agents.editor.anthropic.Anthropic")
async def test_all_section_keys_present(mock_anthropic_cls):
    mock_client = MagicMock()
    mock_anthropic_cls.return_value = mock_client
    mock_client.messages.create.return_value = _mock_response(
        json.dumps(VALID_RESPONSE)
    )

    result = await edit_content([], {}, _make_config())

    for key in ("Tech & IA", "Finance & Macro", "Long Reads", "Brèves"):
        assert key in result["sections"]


@pytest.mark.asyncio
@patch("agents.editor.anthropic.Anthropic")
async def test_retry_on_invalid_json(mock_anthropic_cls):
    mock_client = MagicMock()
    mock_anthropic_cls.return_value = mock_client
    mock_client.messages.create.side_effect = [
        _mock_response("not valid json{{{"),
        _mock_response(json.dumps(VALID_RESPONSE)),
    ]

    result = await edit_content([], {}, _make_config())

    assert result == VALID_RESPONSE
    assert mock_client.messages.create.call_count == 2


@pytest.mark.asyncio
@patch("agents.editor.anthropic.Anthropic")
async def test_raises_after_max_retries(mock_anthropic_cls):
    mock_client = MagicMock()
    mock_anthropic_cls.return_value = mock_client
    mock_client.messages.create.return_value = _mock_response("not json")

    with pytest.raises(RuntimeError, match="failed after 3 retries"):
        await edit_content([], {}, _make_config())

    assert mock_client.messages.create.call_count == 3


@pytest.mark.asyncio
@patch("agents.editor.anthropic.Anthropic")
async def test_strips_markdown_fences(mock_anthropic_cls):
    mock_client = MagicMock()
    mock_anthropic_cls.return_value = mock_client
    fenced = "```json\n" + json.dumps(VALID_RESPONSE) + "\n```"
    mock_client.messages.create.return_value = _mock_response(fenced)

    result = await edit_content([], {}, _make_config())

    assert result == VALID_RESPONSE
    assert mock_client.messages.create.call_count == 1


@pytest.mark.asyncio
@patch("agents.editor.anthropic.Anthropic")
async def test_system_prompt_contains_pages(mock_anthropic_cls):
    mock_client = MagicMock()
    mock_anthropic_cls.return_value = mock_client
    mock_client.messages.create.return_value = _mock_response(
        json.dumps(VALID_RESPONSE)
    )

    await edit_content([], {}, _make_config(pages=4))

    call_kwargs = mock_client.messages.create.call_args
    system_prompt = call_kwargs.kwargs["system"]
    assert "4" in system_prompt


@pytest.mark.asyncio
@patch("agents.editor.anthropic.Anthropic")
async def test_system_prompt_contains_language(mock_anthropic_cls):
    mock_client = MagicMock()
    mock_anthropic_cls.return_value = mock_client
    mock_client.messages.create.return_value = _mock_response(
        json.dumps(VALID_RESPONSE)
    )

    await edit_content([], {}, _make_config(language="en"))

    call_kwargs = mock_client.messages.create.call_args
    system_prompt = call_kwargs.kwargs["system"]
    assert "en" in system_prompt


@pytest.mark.asyncio
@patch("agents.editor.anthropic.Anthropic")
async def test_system_prompt_contains_country_and_continent(mock_anthropic_cls):
    mock_client = MagicMock()
    mock_anthropic_cls.return_value = mock_client
    mock_client.messages.create.return_value = _mock_response(
        json.dumps(VALID_RESPONSE)
    )

    await edit_content([], {}, _make_config(country="Germany", continent="Europe"))

    call_kwargs = mock_client.messages.create.call_args
    system_prompt = call_kwargs.kwargs["system"]
    assert "Germany" in system_prompt
    assert "Europe" in system_prompt


@pytest.mark.asyncio
@patch("agents.editor.anthropic.Anthropic")
async def test_on_this_day_in_response_schema(mock_anthropic_cls):
    mock_client = MagicMock()
    mock_anthropic_cls.return_value = mock_client
    mock_client.messages.create.return_value = _mock_response(
        json.dumps(VALID_RESPONSE)
    )

    result = await edit_content([], {}, _make_config())

    assert "on_this_day" in result
    assert len(result["on_this_day"]) == 3
    for event in result["on_this_day"]:
        assert "year" in event
        assert "headline" in event
        assert "description" in event
        assert event["scope"] in ("country", "continent", "world")


@pytest.mark.asyncio
@patch("agents.editor.anthropic.Anthropic")
async def test_retry_on_invalid_scopes(mock_anthropic_cls):
    """Retry is triggered when on_this_day has duplicate or missing scopes."""
    mock_client = MagicMock()
    mock_anthropic_cls.return_value = mock_client

    bad_response = {
        **VALID_RESPONSE,
        "on_this_day": [
            {"year": 1977, "headline": "A", "description": "D", "scope": "world"},
            {"year": 1985, "headline": "B", "description": "D", "scope": "continent"},
            {"year": 2001, "headline": "C", "description": "D", "scope": "world"},
        ],
    }
    mock_client.messages.create.side_effect = [
        _mock_response(json.dumps(bad_response)),
        _mock_response(json.dumps(VALID_RESPONSE)),
    ]

    result = await edit_content([], {}, _make_config())

    assert result == VALID_RESPONSE
    assert mock_client.messages.create.call_count == 2


@pytest.mark.asyncio
@patch("agents.editor.anthropic.Anthropic")
async def test_raises_after_max_retries_invalid_scopes(mock_anthropic_cls):
    """RuntimeError after all retries if scopes never become valid."""
    mock_client = MagicMock()
    mock_anthropic_cls.return_value = mock_client

    bad_response = {
        **VALID_RESPONSE,
        "on_this_day": [
            {"year": 1977, "headline": "A", "description": "D", "scope": "country"},
            {"year": 1985, "headline": "B", "description": "D", "scope": "country"},
            {"year": 2001, "headline": "C", "description": "D", "scope": "country"},
        ],
    }
    mock_client.messages.create.return_value = _mock_response(json.dumps(bad_response))

    with pytest.raises(RuntimeError, match="failed after 3 retries"):
        await edit_content([], {}, _make_config())

    assert mock_client.messages.create.call_count == 3
