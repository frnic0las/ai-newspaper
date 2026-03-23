"""Tests for PDF export and CUPS printing in agents.renderer."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from types import ModuleType
from unittest.mock import MagicMock, patch

import pytest

from agents.config import Config, PrinterConfig

# Provide a fake weasyprint module so agents.renderer can be imported
# even when the real weasyprint (with its C deps) is unavailable.
_fake_weasyprint = ModuleType("weasyprint")
_fake_weasyprint.HTML = MagicMock()  # type: ignore[attr-defined]
sys.modules.setdefault("weasyprint", _fake_weasyprint)

from agents.renderer import html_to_pdf, print_pdf  # noqa: E402


def _make_config(duplex: bool = True) -> Config:
    return Config(printer=PrinterConfig(name="My_Printer", copies=1, duplex=duplex))


@patch("agents.renderer.shutil.copy2")
def test_html_to_pdf_creates_file(mock_copy2, tmp_path):
    mock_html_cls = MagicMock()
    html_file = tmp_path / "latest.html"
    html_file.write_text("<html></html>")
    output = tmp_path / "output"
    output.mkdir()

    with (
        patch("agents.renderer.OUTPUT_DIR", output),
        patch.dict(sys.modules, {"weasyprint": _fake_weasyprint}),
    ):
        _fake_weasyprint.HTML = mock_html_cls
        result = html_to_pdf(html_file)

    mock_html_cls.assert_called_once_with(filename=str(html_file))
    mock_html_cls.return_value.write_pdf.assert_called_once()
    call_args = mock_html_cls.return_value.write_pdf.call_args
    assert "latest.pdf" in call_args[0][0]
    assert call_args[1]["presentational_hints"] is True
    assert result == output / "latest.pdf"


@patch("agents.renderer.shutil.copy2")
def test_html_to_pdf_creates_archive(mock_copy2, tmp_path):
    mock_html_cls = MagicMock()
    html_file = tmp_path / "latest.html"
    html_file.write_text("<html></html>")
    output = tmp_path / "output"
    output.mkdir()

    with (
        patch("agents.renderer.OUTPUT_DIR", output),
        patch.dict(sys.modules, {"weasyprint": _fake_weasyprint}),
    ):
        _fake_weasyprint.HTML = mock_html_cls
        html_to_pdf(html_file)

    mock_copy2.assert_called_once()
    archive_path = mock_copy2.call_args[0][1]
    assert "archive" in str(archive_path)
    assert archive_path.suffix == ".pdf"
    # Archive filename is YYYY-MM-DD.pdf
    assert len(archive_path.stem) == 10  # e.g. "2026-03-22"


def test_html_to_pdf_reraises_on_error(tmp_path):
    mock_html_cls = MagicMock()
    mock_html_cls.return_value.write_pdf.side_effect = Exception("WeasyPrint boom")
    html_file = tmp_path / "latest.html"
    html_file.write_text("<html></html>")
    output = tmp_path / "output"
    output.mkdir()

    with (
        patch("agents.renderer.OUTPUT_DIR", output),
        patch.dict(sys.modules, {"weasyprint": _fake_weasyprint}),
    ):
        _fake_weasyprint.HTML = mock_html_cls
        with pytest.raises(Exception, match="WeasyPrint boom"):
            html_to_pdf(html_file)


@patch("agents.renderer.subprocess.run")
def test_print_pdf_calls_correct_command(mock_run):
    pdf = Path("output/latest.pdf")
    print_pdf(pdf, _make_config())

    mock_run.assert_called_once_with(
        ["lp", "-d", "My_Printer", "-n", "1", "-o", "scaling=97", "-o", "sides=two-sided-long-edge", "output/latest.pdf"],
        check=True,
        capture_output=True,
        text=True,
    )


@patch("agents.renderer.subprocess.run")
def test_print_pdf_no_duplex(mock_run):
    pdf = Path("output/latest.pdf")
    print_pdf(pdf, _make_config(duplex=False))

    mock_run.assert_called_once_with(
        ["lp", "-d", "My_Printer", "-n", "1", "-o", "scaling=97", "output/latest.pdf"],
        check=True,
        capture_output=True,
        text=True,
    )


@patch("agents.renderer.subprocess.run")
def test_print_pdf_raises_on_called_process_error(mock_run):
    mock_run.side_effect = subprocess.CalledProcessError(1, "lp", stderr="no printer")

    with pytest.raises(subprocess.CalledProcessError):
        print_pdf(Path("output/latest.pdf"), _make_config())


@patch("agents.renderer.subprocess.run")
def test_print_pdf_raises_on_file_not_found(mock_run):
    mock_run.side_effect = FileNotFoundError("lp not found")

    with pytest.raises(FileNotFoundError):
        print_pdf(Path("output/latest.pdf"), _make_config())
