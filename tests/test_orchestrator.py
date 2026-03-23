"""Tests for agents.orchestrator module."""

from __future__ import annotations

from contextlib import ExitStack
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from agents.config import Config, NewspaperConfig, PrinterConfig, ScheduleConfig
from agents.orchestrator import run_pipeline

MINIMAL_EDITOR_OUTPUT = {
    "must_reads": [
        {
            "headline": "H1",
            "deck": "D1",
            "summary": "S1",
            "source_type": "substack",
            "source_handle": "h1",
            "score": 9,
        },
    ],
    "sections": {
        "Tech & IA": [],
        "Finance & Macro": [],
        "Long Reads": [],
        "Brèves": [],
    },
    "edition_note": "Test edition.",
}

MINIMAL_FINANCE = {"Forex": [{"label": "EUR/USD"}]}


def _make_config() -> Config:
    return Config(
        newspaper=NewspaperConfig(
            pages=2,
            language="fr",
            schedule=ScheduleConfig(),
        ),
        printer=PrinterConfig(name="My_Printer", copies=1),
    )


_PATCH_TARGETS = {
    "fetch_substack": "agents.orchestrator.fetch_substack",
    "fetch_bluesky": "agents.orchestrator.fetch_bluesky",
    "fetch_email": "agents.orchestrator.fetch_email",
    "fetch_finance_data": "agents.orchestrator.fetch_finance_data",
    "edit_content": "agents.orchestrator.edit_content",
    "render_newspaper": "agents.orchestrator.render_newspaper",
    "html_to_pdf": "agents.orchestrator.html_to_pdf",
    "print_pdf": "agents.orchestrator.print_pdf",
}

_DEFAULTS = {
    "fetch_substack": lambda: MagicMock(return_value=[{"title": "Sub article"}]),
    "fetch_bluesky": lambda: AsyncMock(return_value=[{"title": "Bsky article"}]),
    "fetch_email": lambda: MagicMock(return_value=[{"title": "Email article"}]),
    "fetch_finance_data": lambda: AsyncMock(return_value=MINIMAL_FINANCE),
    "edit_content": lambda: AsyncMock(return_value=MINIMAL_EDITOR_OUTPUT),
    "render_newspaper": lambda: MagicMock(return_value=Path("output/latest.html")),
    "html_to_pdf": lambda: MagicMock(return_value=Path("output/latest.pdf")),
    "print_pdf": lambda: MagicMock(),
}


def _patch_all(overrides: dict | None = None):
    """Return an ExitStack context manager with all pipeline functions patched."""
    stack = ExitStack()
    mocks = {}
    for name, target in _PATCH_TARGETS.items():
        if overrides and name in overrides:
            mock_obj = overrides[name]
        else:
            mock_obj = _DEFAULTS[name]()
        p = patch(target, mock_obj)
        stack.enter_context(p)
        mocks[name] = mock_obj
    return stack, mocks


@pytest.mark.asyncio
async def test_successful_pipeline_returns_true():
    stack, mocks = _patch_all()
    with stack:
        result = await run_pipeline(_make_config(), dry_run=False)

    assert result is True
    for mock in mocks.values():
        mock.assert_called()


@pytest.mark.asyncio
async def test_partial_fetch_failure_still_completes():
    stack, mocks = _patch_all(overrides={
        "fetch_bluesky": AsyncMock(side_effect=Exception("Bluesky down")),
    })
    with stack:
        result = await run_pipeline(_make_config(), dry_run=False)

    assert result is True
    mocks["edit_content"].assert_called_once()


@pytest.mark.asyncio
async def test_finance_failure_returns_false():
    stack, mocks = _patch_all(overrides={
        "fetch_finance_data": AsyncMock(side_effect=Exception("Finance API down")),
    })
    with stack:
        result = await run_pipeline(_make_config(), dry_run=False)

    assert result is False


@pytest.mark.asyncio
async def test_editor_failure_returns_false():
    stack, mocks = _patch_all(overrides={
        "edit_content": AsyncMock(side_effect=RuntimeError("Editor failed")),
    })
    with stack:
        result = await run_pipeline(_make_config(), dry_run=False)

    assert result is False


@pytest.mark.asyncio
async def test_dry_run_skips_pdf_and_print():
    stack, mocks = _patch_all()
    with stack, patch("agents.orchestrator.webbrowser") as mock_browser:
        result = await run_pipeline(_make_config(), dry_run=True)

    assert result is True
    mocks["html_to_pdf"].assert_not_called()
    mocks["print_pdf"].assert_not_called()
    mock_browser.open.assert_called_once()


@pytest.mark.asyncio
async def test_verbatim_items_bypass_editor():
    verbatim_item = {
        "source_type": "email",
        "verbatim": True,
        "sender": "news@test.com",
        "subject": "Newsletter Title",
        "date": "2026-03-23",
        "body_text": "Full newsletter body content.",
    }
    non_verbatim_item = {"title": "Regular article", "source_type": "substack"}

    mock_edit = AsyncMock(return_value=MINIMAL_EDITOR_OUTPUT)
    stack, mocks = _patch_all(overrides={
        "fetch_substack": MagicMock(return_value=[non_verbatim_item]),
        "fetch_bluesky": AsyncMock(return_value=[]),
        "fetch_email": MagicMock(return_value=[verbatim_item]),
        "edit_content": mock_edit,
    })
    with stack:
        result = await run_pipeline(_make_config(), dry_run=True)

    assert result is True
    # edit_content should receive only the non-verbatim item
    call_args = mock_edit.call_args[0]
    assert len(call_args[0]) == 1
    assert call_args[0][0] == non_verbatim_item
    # render_newspaper should receive sections with Newsletter key
    render_call_args = mocks["render_newspaper"].call_args[0]
    editor_output = render_call_args[0]
    assert "Newsletter" in editor_output["sections"]
    assert editor_output["sections"]["Newsletter"][0]["headline"] == "Newsletter Title"


@pytest.mark.asyncio
async def test_non_dry_run_calls_pdf_and_print():
    stack, mocks = _patch_all()
    with stack:
        result = await run_pipeline(_make_config(), dry_run=False)

    assert result is True
    mocks["html_to_pdf"].assert_called_once()
    mocks["print_pdf"].assert_called_once()
