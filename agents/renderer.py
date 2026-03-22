"""HTML renderer for The Morning Proof — ai-newspaper."""

from __future__ import annotations

import locale
import logging
from datetime import datetime, timezone
from pathlib import Path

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

    env = Environment(loader=FileSystemLoader(str(TEMPLATE_DIR)), autoescape=False)
    template = env.get_template("newspaper.html")
    html = template.render(**template_vars)

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    output_path = OUTPUT_DIR / "latest.html"
    output_path.write_text(html, encoding="utf-8")

    logger.info("Rendered edition #%d → %s", edition_number, output_path)
    return output_path
