"""Tests for agents.fetcher — Bluesky via MCP fetching."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock, patch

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


def _make_post(
    text: str = "Hello world",
    created_at: str = RECENT_ISO,
    like_count: int = 100,
    repost_count: int = 10,
    uri: str = "at://did:plc:abc123/app.bsky.feed.post/rkey123",
    is_repost: bool = False,
    is_reply: bool = False,
) -> dict:
    """Build a mock Bluesky post dict."""
    post = {
        "post": {
            "uri": uri,
            "record": {
                "text": text,
                "createdAt": created_at,
            },
            "likeCount": like_count,
            "repostCount": repost_count,
        },
    }
    if is_repost:
        post["reason"] = {"$type": "app.bsky.feed.defs#reasonRepost"}
    if is_reply:
        post["reply"] = {"parent": {}, "root": {}}
    return post


def _mock_mcp_client(feed: list[dict]):
    """Return a mock MCPClient context manager that returns the given feed."""
    client = AsyncMock()
    client.call_tool = AsyncMock(return_value={"feed": feed})
    ctx = AsyncMock()
    ctx.__aenter__ = AsyncMock(return_value=client)
    ctx.__aexit__ = AsyncMock(return_value=False)
    return ctx


class TestPostFiltering:
    def test_recent_post_included(self):
        post = _make_post(text="Recent post", created_at=RECENT_ISO)
        mock = _mock_mcp_client([post])

        with patch("agents.fetcher.MCPClient", return_value=mock):
            result = asyncio.run(fetch_bluesky(_make_config()))

        assert len(result) == 1
        assert result[0]["text"] == "Recent post"
        assert result[0]["source_type"] == "bluesky"
        assert result[0]["handle"] == "@test.bsky.social"

    def test_old_post_excluded(self):
        post = _make_post(text="Old post", created_at=OLD_ISO)
        mock = _mock_mcp_client([post])

        with patch("agents.fetcher.MCPClient", return_value=mock):
            result = asyncio.run(fetch_bluesky(_make_config()))

        assert len(result) == 0

    def test_repost_filtered_out(self):
        post = _make_post(text="Reposted", is_repost=True)
        mock = _mock_mcp_client([post])

        with patch("agents.fetcher.MCPClient", return_value=mock):
            result = asyncio.run(fetch_bluesky(_make_config()))

        assert len(result) == 0

    def test_reply_with_low_likes_filtered_out(self):
        post = _make_post(text="Low reply", is_reply=True, like_count=10)
        mock = _mock_mcp_client([post])

        with patch("agents.fetcher.MCPClient", return_value=mock):
            result = asyncio.run(fetch_bluesky(_make_config()))

        assert len(result) == 0

    def test_reply_with_high_likes_included(self):
        post = _make_post(text="Popular reply", is_reply=True, like_count=50)
        mock = _mock_mcp_client([post])

        with patch("agents.fetcher.MCPClient", return_value=mock):
            result = asyncio.run(fetch_bluesky(_make_config()))

        assert len(result) == 1
        assert result[0]["text"] == "Popular reply"


class TestErrorHandling:
    def test_failed_handle_skipped_without_crash(self):
        client = AsyncMock()
        client.call_tool = AsyncMock(side_effect=RuntimeError("fetch failed"))
        ctx = AsyncMock()
        ctx.__aenter__ = AsyncMock(return_value=client)
        ctx.__aexit__ = AsyncMock(return_value=False)

        with patch("agents.fetcher.MCPClient", return_value=ctx):
            result = asyncio.run(fetch_bluesky(_make_config()))

        assert result == []

    def test_mcp_unavailable_returns_empty(self):
        with patch("agents.fetcher.MCPClient", side_effect=RuntimeError("no npx")):
            result = asyncio.run(fetch_bluesky(_make_config()))

        assert result == []
