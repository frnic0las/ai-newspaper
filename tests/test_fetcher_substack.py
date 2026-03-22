"""Tests for agents.fetcher — Substack RSS fetching."""

from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from agents.config import Config, FinanceConfig, PrinterConfig, SourcesConfig, EmailConfig
from agents.fetcher import fetch_substack


def _make_config(urls: list[str] | None = None) -> Config:
    """Build a minimal Config with Substack URLs."""
    if urls is None:
        urls = ["https://feed1.substack.com/feed", "https://feed2.substack.com/feed"]
    return Config(
        sources=SourcesConfig(
            substack=[{"url": u} for u in urls],
            email=EmailConfig(),
        ),
        finance=FinanceConfig(),
        printer=PrinterConfig(),
    )


def _time_struct(dt: datetime) -> time.struct_time:
    """Convert a datetime to a time.struct_time (like feedparser's published_parsed)."""
    return dt.timetuple()


def _make_entry(
    title: str,
    link: str,
    summary: str,
    published_dt: datetime,
    content_value: str | None = None,
) -> SimpleNamespace:
    """Build a mock feedparser entry."""
    entry = SimpleNamespace(
        title=title,
        link=link,
        summary=summary,
        published_parsed=_time_struct(published_dt),
    )
    if content_value is not None:
        entry.content = [{"value": content_value}]
    else:
        entry.content = None
    return entry


def _make_feed(title: str, entries: list, bozo: bool = False) -> SimpleNamespace:
    """Build a mock feedparser.parse() result."""
    return SimpleNamespace(
        feed=SimpleNamespace(title=title),
        entries=entries,
        bozo=bozo,
    )


NOW = datetime.now(tz=timezone.utc)
RECENT = NOW - timedelta(hours=2)
OLD = NOW - timedelta(hours=48)


class TestEntryFiltering:
    def test_recent_entry_included(self):
        entry = _make_entry("Recent Post", "https://a.com/1", "summary", RECENT)
        feed = _make_feed("Feed A", [entry])

        with patch("agents.fetcher.feedparser.parse", return_value=feed):
            result = fetch_substack(_make_config(["https://a.substack.com/feed"]))

        assert len(result) == 1
        assert result[0]["title"] == "Recent Post"

    def test_old_entry_excluded(self):
        entry = _make_entry("Old Post", "https://a.com/old", "summary", OLD)
        feed = _make_feed("Feed A", [entry])

        with patch("agents.fetcher.feedparser.parse", return_value=feed):
            result = fetch_substack(_make_config(["https://a.substack.com/feed"]))

        assert len(result) == 0


class TestHtmlStripping:
    def test_html_stripped_from_summary_and_full_text(self):
        entry = _make_entry(
            "Post",
            "https://a.com/2",
            "<p>Hello <b>world</b></p>",
            RECENT,
            content_value="<div><p>Full <em>content</em> here</p></div>",
        )
        feed = _make_feed("Feed A", [entry])

        with patch("agents.fetcher.feedparser.parse", return_value=feed):
            result = fetch_substack(_make_config(["https://a.substack.com/feed"]))

        assert result[0]["summary"] == "Hello world"
        assert result[0]["full_text"] == "Full content here"

    def test_html_entities_decoded(self):
        entry = _make_entry(
            "Post",
            "https://a.com/3",
            "<p>Tom &amp; Jerry&nbsp;rock</p>",
            RECENT,
        )
        feed = _make_feed("Feed A", [entry])

        with patch("agents.fetcher.feedparser.parse", return_value=feed):
            result = fetch_substack(_make_config(["https://a.substack.com/feed"]))

        assert result[0]["summary"] == "Tom & Jerry rock"


class TestDeduplication:
    def test_duplicate_urls_deduplicated(self):
        entry1 = _make_entry("Post A", "https://a.com/same", "sum1", RECENT)
        entry2 = _make_entry("Post B", "https://a.com/same", "sum2", RECENT)
        feed1 = _make_feed("Feed 1", [entry1])
        feed2 = _make_feed("Feed 2", [entry2])

        def parse_side_effect(url: str) -> SimpleNamespace:
            if "feed1" in url:
                return feed1
            return feed2

        with patch("agents.fetcher.feedparser.parse", side_effect=parse_side_effect):
            result = fetch_substack(_make_config([
                "https://feed1.substack.com/feed",
                "https://feed2.substack.com/feed",
            ]))

        assert len(result) == 1
        assert result[0]["feed_name"] == "Feed 1"


class TestErrorHandling:
    def test_failed_feed_skipped_without_crash(self):
        with patch("agents.fetcher.feedparser.parse", side_effect=RuntimeError("network")):
            result = fetch_substack(_make_config(["https://bad.substack.com/feed"]))

        assert result == []

    def test_bozo_feed_with_no_entries_skipped(self):
        feed = _make_feed("Bad Feed", [], bozo=True)

        with patch("agents.fetcher.feedparser.parse", return_value=feed):
            result = fetch_substack(_make_config(["https://bad.substack.com/feed"]))

        assert result == []

    def test_missing_published_parsed_skips_entry(self):
        entry = _make_entry("No Date", "https://a.com/nodate", "summary", RECENT)
        entry.published_parsed = None
        feed = _make_feed("Feed A", [entry])

        with patch("agents.fetcher.feedparser.parse", return_value=feed):
            result = fetch_substack(_make_config(["https://a.substack.com/feed"]))

        assert len(result) == 0
