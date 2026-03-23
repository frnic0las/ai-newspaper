"""Tests for agents.fetcher — Bluesky via atproto SDK."""

from __future__ import annotations

import asyncio
import os
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from agents.config import Config, EmailConfig, FinanceConfig, PrinterConfig, SourcesConfig
from agents.fetcher import fetch_bluesky


def _make_config(handles: list[str] | None = None) -> Config:
    """Build a minimal Config with Bluesky handles."""
    if handles is None:
        handles = ["@test.bsky.social"]
    return Config(
        sources=SourcesConfig(
            bluesky=[{"handle": h} for h in handles],
            email=EmailConfig(),
        ),
        finance=FinanceConfig(),
        printer=PrinterConfig(),
    )


NOW = datetime.now(tz=timezone.utc)
RECENT_ISO = (NOW - timedelta(hours=2)).isoformat()
OLD_ISO = (NOW - timedelta(hours=48)).isoformat()

ENV = {"BLUESKY_IDENTIFIER": "user.bsky.social", "BLUESKY_APP_PASSWORD": "secret"}


def _make_post(
    text: str = "Hello world",
    created_at: str = RECENT_ISO,
    like_count: int = 100,
    repost_count: int = 10,
    rkey: str = "abc123",
    has_reply: bool = False,
    has_reason: bool = False,
) -> SimpleNamespace:
    """Build a mock atproto feed item."""
    record = SimpleNamespace(
        text=text,
        created_at=created_at,
        reply=SimpleNamespace() if has_reply else None,
    )
    post = SimpleNamespace(
        uri=f"at://did:plc:xyz/app.bsky.feed.post/{rkey}",
        record=record,
        like_count=like_count,
        repost_count=repost_count,
    )
    item = SimpleNamespace(
        post=post,
        reason=SimpleNamespace() if has_reason else None,
    )
    return item


def _mock_bluesky_client(feed_items: list) -> MagicMock:
    """Return a mock BlueskyClient that returns the given feed items."""
    client = MagicMock()
    client.login.return_value = None
    feed_response = SimpleNamespace(feed=feed_items)
    client.get_author_feed.return_value = feed_response
    return client


class TestPostFiltering:
    @patch.dict(os.environ, ENV, clear=False)
    def test_recent_post_included(self):
        item = _make_post(text="Recent post", created_at=RECENT_ISO)
        client = _mock_bluesky_client([item])

        with patch("agents.fetcher.BlueskyClient", return_value=client):
            result = asyncio.run(fetch_bluesky(_make_config()))

        assert len(result) == 1
        assert result[0]["text"] == "Recent post"
        assert result[0]["source_type"] == "bluesky"
        assert result[0]["handle"] == "@test.bsky.social"

    @patch.dict(os.environ, ENV, clear=False)
    def test_old_post_excluded(self):
        item = _make_post(text="Old post", created_at=OLD_ISO)
        client = _mock_bluesky_client([item])

        with patch("agents.fetcher.BlueskyClient", return_value=client):
            result = asyncio.run(fetch_bluesky(_make_config()))

        assert len(result) == 0

    @patch.dict(os.environ, ENV, clear=False)
    def test_repost_filtered_out(self):
        item = _make_post(text="Reposted", has_reason=True)
        client = _mock_bluesky_client([item])

        with patch("agents.fetcher.BlueskyClient", return_value=client):
            result = asyncio.run(fetch_bluesky(_make_config()))

        assert len(result) == 0

    @patch.dict(os.environ, ENV, clear=False)
    def test_reply_with_low_likes_filtered_out(self):
        item = _make_post(text="Low reply", has_reply=True, like_count=10)
        client = _mock_bluesky_client([item])

        with patch("agents.fetcher.BlueskyClient", return_value=client):
            result = asyncio.run(fetch_bluesky(_make_config()))

        assert len(result) == 0

    @patch.dict(os.environ, ENV, clear=False)
    def test_reply_with_high_likes_included(self):
        item = _make_post(text="Popular reply", has_reply=True, like_count=50)
        client = _mock_bluesky_client([item])

        with patch("agents.fetcher.BlueskyClient", return_value=client):
            result = asyncio.run(fetch_bluesky(_make_config()))

        assert len(result) == 1
        assert result[0]["text"] == "Popular reply"


class TestErrorHandling:
    @patch.dict(os.environ, ENV, clear=False)
    def test_failed_handle_skipped_without_crash(self):
        client = MagicMock()
        client.login.return_value = None
        client.get_author_feed.side_effect = RuntimeError("fetch failed")

        with patch("agents.fetcher.BlueskyClient", return_value=client):
            result = asyncio.run(fetch_bluesky(_make_config()))

        assert result == []

    @patch.dict(os.environ, ENV, clear=False)
    def test_login_failure_returns_empty(self):
        client = MagicMock()
        client.login.side_effect = RuntimeError("bad credentials")

        with patch("agents.fetcher.BlueskyClient", return_value=client):
            result = asyncio.run(fetch_bluesky(_make_config()))

        assert result == []

    def test_missing_credentials_returns_empty(self):
        with patch.dict(os.environ, {"BLUESKY_IDENTIFIER": "", "BLUESKY_APP_PASSWORD": ""}, clear=False):
            result = asyncio.run(fetch_bluesky(_make_config()))

        assert result == []
