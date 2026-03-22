"""Content fetchers for The Morning Proof — ai-newspaper."""

from __future__ import annotations

import html
import logging
import re
from calendar import timegm
from datetime import datetime, timedelta, timezone
from typing import Any

import feedparser

from agents.config import Config

logger = logging.getLogger(__name__)

_HTML_TAG_RE = re.compile(r"<[^>]+>")


def _strip_html(text: str) -> str:
    """Remove HTML tags, decode entities, and normalize whitespace."""
    if not text:
        return ""
    cleaned = _HTML_TAG_RE.sub("", text)
    cleaned = html.unescape(cleaned)
    return " ".join(cleaned.split())


def _parse_published(entry: Any) -> datetime | None:
    """Parse published_parsed from a feedparser entry to a UTC datetime."""
    pp = getattr(entry, "published_parsed", None)
    if pp is None:
        return None
    try:
        return datetime.fromtimestamp(timegm(pp), tz=timezone.utc)
    except (TypeError, ValueError, OverflowError):
        return None


def fetch_substack(config: Config) -> list[dict[str, Any]]:
    """Fetch Substack articles published in the last 24h from RSS feeds."""
    cutoff = datetime.now(tz=timezone.utc) - timedelta(hours=24)
    seen_urls: set[str] = set()
    results: list[dict[str, Any]] = []

    for source in config.sources.substack:
        url = source.get("url", "")
        if not url:
            continue

        try:
            feed = feedparser.parse(url)
        except Exception:
            logger.warning("Failed to fetch feed: %s", url, exc_info=True)
            continue

        if getattr(feed, "bozo", False) and not feed.entries:
            logger.warning("Bozo feed with no entries: %s", url)
            continue

        feed_name = getattr(feed.feed, "title", url)

        for entry in feed.entries:
            published = _parse_published(entry)
            if published is None:
                logger.warning(
                    "Skipping entry with missing/unparseable date: %s",
                    getattr(entry, "title", "unknown"),
                )
                continue

            if published < cutoff:
                continue

            entry_url = getattr(entry, "link", "")
            if entry_url in seen_urls:
                continue
            seen_urls.add(entry_url)

            summary = _strip_html(getattr(entry, "summary", ""))

            # full_text: prefer content[0].value, fall back to summary
            content_list = getattr(entry, "content", None)
            if content_list and len(content_list) > 0:
                full_text = _strip_html(content_list[0].get("value", summary))
            else:
                full_text = summary
            full_text = full_text[:2000]

            results.append({
                "source_type": "substack",
                "feed_name": feed_name,
                "title": getattr(entry, "title", ""),
                "url": entry_url,
                "summary": summary,
                "published_at": published.isoformat(),
                "full_text": full_text,
            })

    return results
