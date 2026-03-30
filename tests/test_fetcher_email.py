"""Tests for agents.fetcher — Email via IMAP fetching."""

from __future__ import annotations

import base64
import os
from datetime import datetime, timezone
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from types import SimpleNamespace
from unittest.mock import MagicMock, call, patch

import pytest

from agents.config import Config, EmailConfig, FinanceConfig, PrinterConfig, SourcesConfig
from agents.fetcher import _imap_date, fetch_email


def _make_mime_plain(text: str) -> bytes:
    """Build a simple text/plain MIME message as raw bytes."""
    msg = MIMEText(text, "plain", "utf-8")
    msg["Subject"] = "Test"
    msg["From"] = "test@example.com"
    return msg.as_bytes()


def _make_mime_html(html_content: str) -> bytes:
    """Build a simple text/html MIME message as raw bytes."""
    msg = MIMEText(html_content, "html", "utf-8")
    msg["Subject"] = "Test"
    msg["From"] = "test@example.com"
    return msg.as_bytes()


def _make_config() -> Config:
    return Config(
        sources=SourcesConfig(
            email=EmailConfig(imap_host="127.0.0.1", imap_port=1143, ssl=True, folder="Newspaper", verbatim=True),
        ),
        finance=FinanceConfig(),
        printer=PrinterConfig(),
    )


ENV = {"IMAP_LOGIN": "user@proton.me", "IMAP_PASSWORD": "secret"}


def _make_envelope(
    subject: bytes | str = b"Test Subject",
    sender_name: bytes = b"Alice",
    sender_mailbox: bytes = b"alice",
    sender_host: bytes = b"example.com",
    date: datetime | None = None,
) -> SimpleNamespace:
    """Build a mock IMAP envelope."""
    if date is None:
        date = datetime.now(tz=timezone.utc)
    sender = SimpleNamespace(
        name=sender_name,
        mailbox=sender_mailbox,
        host=sender_host,
    )
    return SimpleNamespace(
        subject=subject,
        from_=[sender],
        date=date,
    )


def _mock_imap_client(messages: dict | None = None) -> MagicMock:
    """Build a mock IMAPClient."""
    client = MagicMock()
    client.login.return_value = b"OK"
    client.select_folder.return_value = {}
    if messages is None:
        client.search.return_value = []
        client.fetch.return_value = {}
    else:
        client.search.return_value = list(messages.keys())
        client.fetch.return_value = messages
    return client


class TestValidEmail:
    @patch.dict(os.environ, ENV, clear=False)
    def test_valid_unseen_email_returned(self):
        envelope = _make_envelope()
        messages = {
            1: {
                b"ENVELOPE": envelope,
                b"BODY[]": _make_mime_plain("Hello, this is the body."),
            }
        }
        client = _mock_imap_client(messages)

        with patch("agents.fetcher.imapclient.IMAPClient", return_value=client):
            result = fetch_email(_make_config())

        assert len(result) == 1
        assert result[0]["source_type"] == "email"
        assert result[0]["subject"] == "Test Subject"
        assert result[0]["body_text"] == "Hello, this is the body."

    @patch.dict(os.environ, ENV, clear=False)
    def test_sender_formatted_as_name_email(self):
        envelope = _make_envelope(
            sender_name=b"Bob Smith",
            sender_mailbox=b"bob",
            sender_host=b"mail.com",
        )
        messages = {1: {b"ENVELOPE": envelope, b"BODY[]": _make_mime_plain("hi")}}
        client = _mock_imap_client(messages)

        with patch("agents.fetcher.imapclient.IMAPClient", return_value=client):
            result = fetch_email(_make_config())

        assert result[0]["sender"] == "Bob Smith <bob@mail.com>"

    @patch.dict(os.environ, ENV, clear=False)
    def test_subject_decoded_from_bytes(self):
        envelope = _make_envelope(subject=b"=?utf-8?B?Qm9uam91cg==?=")
        messages = {1: {b"ENVELOPE": envelope, b"BODY[]": _make_mime_plain("body")}}
        client = _mock_imap_client(messages)

        with patch("agents.fetcher.imapclient.IMAPClient", return_value=client):
            result = fetch_email(_make_config())

        assert result[0]["subject"] == "Bonjour"

    @patch.dict(os.environ, ENV, clear=False)
    def test_body_html_stripped_and_truncated(self):
        html_content = "<p>Hello <b>world</b></p>" + "A" * 20000
        messages = {1: {b"ENVELOPE": _make_envelope(), b"BODY[]": _make_mime_html(html_content)}}
        client = _mock_imap_client(messages)

        with patch("agents.fetcher.imapclient.IMAPClient", return_value=client):
            result = fetch_email(_make_config())

        assert "<p>" not in result[0]["body_text"]
        assert "<b>" not in result[0]["body_text"]
        assert len(result[0]["body_text"]) <= 15000

    @patch.dict(os.environ, ENV, clear=False)
    def test_body_truncated_at_15000_chars(self):
        messages = {1: {b"ENVELOPE": _make_envelope(), b"BODY[]": _make_mime_plain("A" * 30000)}}
        client = _mock_imap_client(messages)

        with patch("agents.fetcher.imapclient.IMAPClient", return_value=client):
            result = fetch_email(_make_config())

        assert len(result[0]["body_text"]) == 15000

    @patch.dict(os.environ, ENV, clear=False)
    def test_messages_marked_as_seen(self):
        messages = {
            42: {b"ENVELOPE": _make_envelope(), b"BODY[]": _make_mime_plain("body")}
        }
        client = _mock_imap_client(messages)

        with patch("agents.fetcher.imapclient.IMAPClient", return_value=client):
            with patch("agents.fetcher.imapclient.SEEN", "\\Seen"):
                fetch_email(_make_config())

        client.add_flags.assert_called_once_with(42, ["\\Seen"])


    @patch.dict(os.environ, ENV, clear=False)
    def test_reads_configured_folder(self):
        client = _mock_imap_client()

        with patch("agents.fetcher.imapclient.IMAPClient", return_value=client):
            fetch_email(_make_config())

        client.select_folder.assert_called_once_with("Newspaper")

    @patch.dict(os.environ, ENV, clear=False)
    def test_verbatim_flag_in_output(self):
        messages = {
            1: {b"ENVELOPE": _make_envelope(), b"BODY[]": _make_mime_plain("body")}
        }
        client = _mock_imap_client(messages)

        with patch("agents.fetcher.imapclient.IMAPClient", return_value=client):
            result = fetch_email(_make_config())

        assert result[0]["verbatim"] is True


    @patch.dict(os.environ, ENV, clear=False)
    def test_decodes_base64_body(self):
        # Build a multipart message with base64-encoded text/plain
        msg = MIMEMultipart()
        msg["Subject"] = "Test"
        msg["From"] = "test@example.com"
        text_part = MIMEText("Bonjour, ceci est un test en français.", "plain", "utf-8")
        msg.attach(text_part)
        raw = msg.as_bytes()

        messages = {1: {b"ENVELOPE": _make_envelope(), b"BODY[]": raw}}
        client = _mock_imap_client(messages)

        with patch("agents.fetcher.imapclient.IMAPClient", return_value=client):
            result = fetch_email(_make_config())

        assert "Bonjour" in result[0]["body_text"]
        assert "français" in result[0]["body_text"]


    @patch.dict(os.environ, ENV, clear=False)
    def test_strips_quote_markers(self):
        quoted_text = "> line one\n> line two\n>> nested"
        messages = {1: {b"ENVELOPE": _make_envelope(), b"BODY[]": _make_mime_plain(quoted_text)}}
        client = _mock_imap_client(messages)

        with patch("agents.fetcher.imapclient.IMAPClient", return_value=client):
            result = fetch_email(_make_config())

        assert ">" not in result[0]["body_text"]
        assert "line one" in result[0]["body_text"]
        assert "line two" in result[0]["body_text"]
        assert "nested" in result[0]["body_text"]


class TestImapDateFormat:
    def test_imap_date_uses_english_months(self):
        """IMAP SINCE requires English month abbreviations (RFC 3501)."""
        for month in range(1, 13):
            dt = datetime(2026, month, 15, tzinfo=timezone.utc)
            formatted = _imap_date(dt)
            expected_months = [
                "Jan", "Feb", "Mar", "Apr", "May", "Jun",
                "Jul", "Aug", "Sep", "Oct", "Nov", "Dec",
            ]
            assert formatted == f"15-{expected_months[month - 1]}-2026"

    def test_imap_date_pads_day(self):
        dt = datetime(2026, 3, 5, tzinfo=timezone.utc)
        assert _imap_date(dt) == "05-Mar-2026"

    @patch.dict(os.environ, ENV, clear=False)
    def test_search_criteria_uses_english_month(self):
        """The SINCE criterion sent to the IMAP server must use English."""
        client = _mock_imap_client()

        with patch("agents.fetcher.imapclient.IMAPClient", return_value=client):
            fetch_email(_make_config())

        criteria = client.search.call_args[0][0]
        since_value = criteria[criteria.index("SINCE") + 1]
        month_abbr = since_value.split("-")[1]
        assert month_abbr in {
            "Jan", "Feb", "Mar", "Apr", "May", "Jun",
            "Jul", "Aug", "Sep", "Oct", "Nov", "Dec",
        }, f"Month abbreviation '{month_abbr}' is not valid English"


class TestErrorHandling:
    @patch.dict(os.environ, ENV, clear=False)
    def test_connection_failure_returns_empty(self):
        with patch(
            "agents.fetcher.imapclient.IMAPClient",
            side_effect=ConnectionError("refused"),
        ):
            result = fetch_email(_make_config())

        assert result == []

    @patch.dict(os.environ, ENV, clear=False)
    def test_malformed_message_skipped(self):
        good_envelope = _make_envelope(subject=b"Good")
        messages = {
            1: {b"ENVELOPE": None, b"BODY[]": _make_mime_plain("bad")},  # no envelope
            2: {b"ENVELOPE": good_envelope, b"BODY[]": _make_mime_plain("ok")},
        }
        client = _mock_imap_client(messages)

        with patch("agents.fetcher.imapclient.IMAPClient", return_value=client):
            result = fetch_email(_make_config())

        assert len(result) == 1
        assert result[0]["subject"] == "Good"
