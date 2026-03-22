"""Content fetchers for The Morning Proof — ai-newspaper."""

from __future__ import annotations

import html
import logging
import os
import re
from calendar import timegm
from datetime import datetime, timedelta, timezone
from typing import Any

import feedparser

from agents.config import Config
from agents.mcp_client import MCPClient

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


def _parse_bluesky_post(
    post: dict[str, Any],
    handle: str,
    cutoff: datetime,
) -> dict[str, Any] | None:
    """Parse a single Bluesky post, returning None if it should be filtered."""
    # Filter reposts
    reason = post.get("reason", {})
    if reason and "repost" in reason.get("$type", "").lower():
        return None

    record = post.get("post", {}).get("record", {})
    created_str = record.get("createdAt", "")

    # Parse created_at
    try:
        created_at = datetime.fromisoformat(created_str.replace("Z", "+00:00"))
    except (ValueError, AttributeError):
        return None

    if created_at < cutoff:
        return None

    post_data = post.get("post", {})

    # Filter replies with < 50 likes
    if post.get("reply") is not None:
        like_count = post_data.get("likeCount", 0)
        if like_count < 50:
            return None

    # Build URL from post URI: at://did/app.bsky.feed.post/rkey
    uri = post_data.get("uri", "")
    rkey = uri.rsplit("/", 1)[-1] if "/" in uri else ""
    url = f"https://bsky.app/profile/{handle}/post/{rkey}"

    return {
        "source_type": "bluesky",
        "handle": handle,
        "text": record.get("text", ""),
        "url": url,
        "created_at": created_at.isoformat(),
        "like_count": post_data.get("likeCount", 0),
        "repost_count": post_data.get("repostCount", 0),
    }


async def fetch_bluesky(config: Config) -> list[dict[str, Any]]:
    """Fetch posts from Bluesky handles via the bsky-mcp-server MCP server."""
    cutoff = datetime.now(tz=timezone.utc) - timedelta(hours=24)
    results: list[dict[str, Any]] = []

    mcp_env = {
        **os.environ,
        "BLUESKY_IDENTIFIER": os.environ.get("BLUESKY_IDENTIFIER", ""),
        "BLUESKY_APP_PASSWORD": os.environ.get("BLUESKY_APP_PASSWORD", ""),
    }

    try:
        async with MCPClient(
            command=["npx", "--prefer-offline", "@brianellin/bsky-mcp-server"],
            env=mcp_env,
        ) as client:
            for source in config.sources.bluesky:
                handle = source.get("handle", "")
                if not handle:
                    continue

                try:
                    response = await client.call_tool(
                        "get-author-feed",
                        {"actor": handle, "limit": 50},
                    )
                    feed = response.get("feed", [])
                    for post in feed:
                        parsed = _parse_bluesky_post(post, handle, cutoff)
                        if parsed is not None:
                            results.append(parsed)
                except Exception:
                    logger.warning(
                        "Failed to fetch Bluesky feed for %s", handle, exc_info=True
                    )
                    continue
    except Exception:
        logger.error("MCP server unavailable", exc_info=True)
        return []

    return results
