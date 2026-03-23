"""HTML renderer, PDF export and CUPS printing for The Morning Proof."""

from __future__ import annotations

import locale
import logging
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from jinja2 import Environment, FileSystemLoader

from agents.config import Config

logger = logging.getLogger(__name__)

TEMPLATE_DIR = Path(__file__).resolve().parent.parent / "templates"
OUTPUT_DIR = Path(__file__).resolve().parent.parent / "output"
EDITION_FILE = Path(__file__).resolve().parent.parent / "edition.txt"


def _set_french_locale() -> None:
    """Try to set French locale for date formatting, warn on failure."""
    for loc in ("fr_FR.UTF-8", "fr_FR"):
        try:
            locale.setlocale(locale.LC_TIME, loc)
            return
        except locale.Error:
            continue
    logger.warning("French locale unavailable — dates will use system default")


def _next_edition_number() -> int:
    """Read edition number from file, increment, write back. Start at 1 if missing."""
    try:
        current = int(EDITION_FILE.read_text().strip())
    except (FileNotFoundError, ValueError):
        current = 0
    next_num = current + 1
    EDITION_FILE.parent.mkdir(parents=True, exist_ok=True)
    EDITION_FILE.write_text(str(next_num))
    return next_num


def render_newspaper(
    editor_output: dict,
    finance_data: dict,
    config: Config,
) -> Path:
    """Render the newspaper HTML from editor output and finance data.

    Args:
        editor_output: Dict with must_reads, sections, and edition_note.
        finance_data: Finance data dict grouped by category.
        config: Application configuration.

    Returns:
        Path to the rendered output/latest.html file.
    """
    _set_french_locale()

    now = datetime.now(timezone.utc)
    edition_number = _next_edition_number()

    template_vars = {
        "date": now.strftime("%A %d %B %Y"),
        "edition_number": edition_number,
        "generated_at": now.strftime("%d/%m/%Y à %Hh%M"),
        "finance": finance_data,
        "must_reads": editor_output["must_reads"],
        "sections": editor_output["sections"],
        "edition_note": editor_output["edition_note"],
        "config_pages": config.newspaper.pages,
    }

    def format_us_number(value: object) -> str:
        """Format number with US thousands separator and 2 decimals."""
        if value is None:
            return "—"
        try:
            return "{:,.2f}".format(float(value))
        except (ValueError, TypeError):
            return "—"

    env = Environment(loader=FileSystemLoader(str(TEMPLATE_DIR)), autoescape=False)
    env.filters["usfmt"] = format_us_number
    template = env.get_template("newspaper.html")
    html = template.render(**template_vars)

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    output_path = OUTPUT_DIR / "latest.html"
    output_path.write_text(html, encoding="utf-8")

    logger.info("Rendered edition #%d → %s", edition_number, output_path)
    return output_path


def html_to_pdf(html_path: Path) -> Path:
    """Convert an HTML file to PDF using WeasyPrint and archive a dated copy.

    Args:
        html_path: Path to the source HTML file.

    Returns:
        Path to the generated output/latest.pdf.
    """
    from weasyprint import HTML  # lazy import — requires system libs (pango, gobject)

    pdf_path = OUTPUT_DIR / "latest.pdf"
    try:
        HTML(filename=str(html_path)).write_pdf(
            str(pdf_path), presentational_hints=True,
        )
    except Exception:
        logger.error("WeasyPrint failed to convert %s", html_path)
        raise

    archive_dir = OUTPUT_DIR / "archive"
    archive_dir.mkdir(parents=True, exist_ok=True)
    today = datetime.now(ZoneInfo("Europe/Paris")).strftime("%Y-%m-%d")
    archive_path = archive_dir / f"{today}.pdf"
    shutil.copy2(pdf_path, archive_path)

    logger.info("PDF created → %s", pdf_path)
    logger.info("PDF archived → %s", archive_path)
    return pdf_path


def print_pdf(pdf_path: Path, config: Config) -> None:
    """Send a PDF to a local CUPS printer.

    Args:
        pdf_path: Path to the PDF file to print.
        config: Application configuration (uses printer.name and printer.copies).
    """
    cmd = ["lp", "-d", config.printer.name, "-n", str(config.printer.copies)]
    cmd += ["-o", "scaling=97"]
    if config.printer.duplex:
        cmd += ["-o", "sides=two-sided-long-edge"]
    cmd.append(str(pdf_path))
    logger.debug("CUPS command: %s", cmd)
    try:
        subprocess.run(cmd, check=True, capture_output=True, text=True)
    except subprocess.CalledProcessError as exc:
        logger.error("CUPS print failed: %s", exc.stderr)
        raise
    except FileNotFoundError:
        logger.error(
            "CUPS not found — is CUPS installed? (brew install cups on macOS)"
        )
        raise
