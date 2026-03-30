"""Content fetchers for The Morning Proof — ai-newspaper."""

from __future__ import annotations

import email as email_lib
import email.header
from email import policy as email_policy
import html
import logging
import os
import re
from calendar import timegm
from datetime import datetime, timedelta, timezone
from typing import Any

import feedparser
import imapclient
from atproto import Client as BlueskyClient

from agents.config import Config

logger = logging.getLogger(__name__)

_HTML_TAG_RE = re.compile(r"<[^>]+>")

_IMAP_MONTHS = (
    "Jan", "Feb", "Mar", "Apr", "May", "Jun",
    "Jul", "Aug", "Sep", "Oct", "Nov", "Dec",
)


def _imap_date(dt: datetime) -> str:
    """Format a datetime as dd-Mon-yyyy for IMAP SINCE (always English)."""
    return f"{dt.day:02d}-{_IMAP_MONTHS[dt.month - 1]}-{dt.year}"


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
    """Fetch Substack articles published since noon yesterday."""
    now = datetime.now(tz=timezone.utc)
    cutoff = now.replace(hour=12, minute=0, second=0, microsecond=0) - timedelta(days=1)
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


async def fetch_bluesky(config: Config) -> list[dict[str, Any]]:
    """Fetch posts from Bluesky handles via the atproto SDK."""
    identifier = os.environ.get("BLUESKY_IDENTIFIER", "")
    password = os.environ.get("BLUESKY_APP_PASSWORD", "")

    if not identifier or not password:
        logger.warning("Bluesky credentials not configured — skipping")
        return []

    results: list[dict[str, Any]] = []
    now = datetime.now(tz=timezone.utc)
    cutoff = now.replace(hour=12, minute=0, second=0, microsecond=0) - timedelta(days=1)

    try:
        client = BlueskyClient()
        client.login(identifier, password)
    except Exception:
        logger.error("Bluesky login failed", exc_info=True)
        return []

    for source in config.sources.bluesky:
        handle = source.get("handle", "")
        if not handle:
            continue

        try:
            feed = client.get_author_feed(actor=handle, limit=50)
            for item in feed.feed:
                post = item.post

                # Skip reposts
                if hasattr(item, "reason") and item.reason is not None:
                    continue

                # Parse created_at
                try:
                    created_at = datetime.fromisoformat(
                        post.record.created_at.replace("Z", "+00:00")
                    )
                except (ValueError, AttributeError):
                    continue

                if created_at < cutoff:
                    continue

                # Skip replies with < 50 likes
                is_reply = (
                    hasattr(post.record, "reply") and post.record.reply is not None
                )
                like_count = post.like_count or 0
                if is_reply and like_count < 50:
                    continue

                # Build bsky.app URL from URI
                rkey = post.uri.rsplit("/", 1)[-1]
                url = f"https://bsky.app/profile/{handle}/post/{rkey}"

                results.append({
                    "source_type": "bluesky",
                    "handle": handle,
                    "text": post.record.text,
                    "url": url,
                    "created_at": created_at.isoformat(),
                    "like_count": like_count,
                    "repost_count": post.repost_count or 0,
                })
        except Exception:
            logger.warning(
                "Failed to fetch Bluesky feed for %s", handle, exc_info=True
            )
            continue

    return results


def _clean_quoted_text(text: str) -> str:
    """Remove email quote markers (>) and clean up whitespace."""
    lines = text.splitlines()
    cleaned = []
    for line in lines:
        # Strip leading > markers (with optional space)
        stripped = line.lstrip()
        while stripped.startswith(">"):
            stripped = stripped[1:].lstrip()
        cleaned.append(stripped)
    return "\n".join(cleaned).strip()


def _extract_body(raw_message_bytes: bytes) -> str:
    """Parse MIME email and extract plain text body."""
    msg = email_lib.message_from_bytes(
        raw_message_bytes,
        policy=email_policy.default,
    )

    body = ""

    if msg.is_multipart():
        # Walk all parts, prefer text/plain
        for part in msg.walk():
            content_type = part.get_content_type()
            disposition = str(part.get_content_disposition() or "")

            if content_type == "text/plain" and "attachment" not in disposition:
                try:
                    body = part.get_content()
                    break
                except Exception:
                    continue

        # Fallback to text/html if no plain text found
        if not body:
            for part in msg.walk():
                if part.get_content_type() == "text/html":
                    try:
                        body = _strip_html(part.get_content())
                        break
                    except Exception:
                        continue
    else:
        try:
            content = msg.get_content()
            if msg.get_content_type() == "text/html":
                body = _strip_html(content)
            else:
                body = content
        except Exception:
            body = ""

    return body.strip()


def _decode_subject(subject: Any) -> str:
    """Decode an email subject that may be bytes or encoded RFC 2047."""
    if subject is None:
        return ""
    if isinstance(subject, bytes):
        subject = subject.decode("utf-8", errors="replace")
    parts = email.header.decode_header(subject)
    decoded = []
    for part, charset in parts:
        if isinstance(part, bytes):
            decoded.append(part.decode(charset or "utf-8", errors="replace"))
        else:
            decoded.append(part)
    return " ".join(decoded)


def _format_sender(addr: Any) -> str:
    """Format an IMAP envelope address as 'Name <email>'."""
    name = getattr(addr, "name", None) or b""
    mailbox = getattr(addr, "mailbox", None) or b""
    host = getattr(addr, "host", None) or b""
    if isinstance(name, bytes):
        name = name.decode("utf-8", errors="replace")
    if isinstance(mailbox, bytes):
        mailbox = mailbox.decode("utf-8", errors="replace")
    if isinstance(host, bytes):
        host = host.decode("utf-8", errors="replace")
    email_addr = f"{mailbox}@{host}"
    if name:
        return f"{name} <{email_addr}>"
    return email_addr


def fetch_email(config: Config) -> list[dict[str, Any]]:
    """Fetch unseen emails from the last 24h via IMAP."""
    imap_host = config.sources.email.imap_host
    imap_port = config.sources.email.imap_port
    imap_login = os.environ.get("IMAP_LOGIN", "")
    imap_password = os.environ.get("IMAP_PASSWORD", "")

    if not imap_login or not imap_password:
        logger.error("IMAP_LOGIN or IMAP_PASSWORD not set in environment")
        return []

    now = datetime.now(timezone.utc)
    cutoff = now.replace(hour=12, minute=0, second=0, microsecond=0) - timedelta(days=1)
    since_date = _imap_date(cutoff)
    results: list[dict[str, Any]] = []
    client: imapclient.IMAPClient | None = None

    try:
        client = imapclient.IMAPClient(imap_host, port=imap_port, ssl=config.sources.email.ssl)
        client.login(imap_login, imap_password)
        client.select_folder(config.sources.email.folder)

        uids = client.search(["UNSEEN", "SINCE", since_date])

        if not uids:
            return []

        messages = client.fetch(uids, ["ENVELOPE", "BODY[]"])

        for uid, data in messages.items():
            try:
                envelope = data.get(b"ENVELOPE")
                raw_bytes = data.get(b"BODY[]", b"")

                if envelope is None:
                    logger.warning("Skipping message %s: no envelope", uid)
                    continue

                # Sender
                from_addrs = getattr(envelope, "from_", None) or []
                sender = _format_sender(from_addrs[0]) if from_addrs else "unknown"

                # Subject
                subject = _decode_subject(getattr(envelope, "subject", None))

                # Date
                env_date = getattr(envelope, "date", None)
                if env_date is not None:
                    date_str = env_date.isoformat()
                else:
                    date_str = ""

                # Body — proper MIME parsing with base64 decoding
                body_text = _extract_body(raw_bytes)
                body_text = _clean_quoted_text(body_text)
                body_text = body_text[:15000]

                results.append({
                    "source_type": "email",
                    "verbatim": config.sources.email.verbatim,
                    "sender": sender,
                    "subject": subject,
                    "date": date_str,
                    "body_text": body_text,
                })

                logger.debug(
                    "[EMAIL BODY PREVIEW] subject=%s | body_start=%s",
                    subject,
                    body_text[:2000].replace("\n", " | "),
                )

                client.add_flags(uid, [imapclient.SEEN])

            except Exception:
                logger.warning("Failed to parse message %s", uid, exc_info=True)
                continue

    except Exception:
        logger.error("IMAP connection failed", exc_info=True)
        return results

    finally:
        if client is not None:
            try:
                client.logout()
            except Exception:
                pass

    return results
