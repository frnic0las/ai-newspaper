"""Tests for agents.fetcher — Email via IMAP fetching."""

from __future__ import annotations

import os
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock, call, patch

import pytest

from agents.config import Config, EmailConfig, FinanceConfig, PrinterConfig, SourcesConfig
from agents.fetcher import fetch_email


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
                b"BODY[TEXT]": b"Hello, this is the body.",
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
        messages = {1: {b"ENVELOPE": envelope, b"BODY[TEXT]": b"hi"}}
        client = _mock_imap_client(messages)

        with patch("agents.fetcher.imapclient.IMAPClient", return_value=client):
            result = fetch_email(_make_config())

        assert result[0]["sender"] == "Bob Smith <bob@mail.com>"

    @patch.dict(os.environ, ENV, clear=False)
    def test_subject_decoded_from_bytes(self):
        envelope = _make_envelope(subject=b"=?utf-8?B?Qm9uam91cg==?=")
        messages = {1: {b"ENVELOPE": envelope, b"BODY[TEXT]": b"body"}}
        client = _mock_imap_client(messages)

        with patch("agents.fetcher.imapclient.IMAPClient", return_value=client):
            result = fetch_email(_make_config())

        assert result[0]["subject"] == "Bonjour"

    @patch.dict(os.environ, ENV, clear=False)
    def test_body_html_stripped_and_truncated(self):
        html_body = b"<p>Hello <b>world</b></p>" + b"A" * 20000
        messages = {1: {b"ENVELOPE": _make_envelope(), b"BODY[TEXT]": html_body}}
        client = _mock_imap_client(messages)

        with patch("agents.fetcher.imapclient.IMAPClient", return_value=client):
            result = fetch_email(_make_config())

        assert "<p>" not in result[0]["body_text"]
        assert "<b>" not in result[0]["body_text"]
        assert len(result[0]["body_text"]) <= 15000

    @patch.dict(os.environ, ENV, clear=False)
    def test_body_truncated_at_15000_chars(self):
        long_body = b"A" * 30000
        messages = {1: {b"ENVELOPE": _make_envelope(), b"BODY[TEXT]": long_body}}
        client = _mock_imap_client(messages)

        with patch("agents.fetcher.imapclient.IMAPClient", return_value=client):
            result = fetch_email(_make_config())

        assert len(result[0]["body_text"]) == 15000

    @patch.dict(os.environ, ENV, clear=False)
    def test_messages_marked_as_seen(self):
        messages = {
            42: {b"ENVELOPE": _make_envelope(), b"BODY[TEXT]": b"body"}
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
            1: {b"ENVELOPE": _make_envelope(), b"BODY[TEXT]": b"body"}
        }
        client = _mock_imap_client(messages)

        with patch("agents.fetcher.imapclient.IMAPClient", return_value=client):
            result = fetch_email(_make_config())

        assert result[0]["verbatim"] is True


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
            1: {b"ENVELOPE": None, b"BODY[TEXT]": b"bad"},  # no envelope
            2: {b"ENVELOPE": good_envelope, b"BODY[TEXT]": b"ok"},
        }
        client = _mock_imap_client(messages)

        with patch("agents.fetcher.imapclient.IMAPClient", return_value=client):
            result = fetch_email(_make_config())

        assert len(result) == 1
        assert result[0]["subject"] == "Good"
