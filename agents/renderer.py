"""HTML renderer, PDF export and CUPS printing for La Crème de l'Info."""

from __future__ import annotations

import locale
import logging
import shutil
import subprocess
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from jinja2 import Environment, FileSystemLoader

from agents.config import Config

logger = logging.getLogger(__name__)

TEMPLATE_DIR = Path(__file__).resolve().parent.parent / "templates"
OUTPUT_DIR = Path(__file__).resolve().parent.parent / "output"
PARIS = ZoneInfo("Europe/Paris")

_DAYS_FR = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]
_MONTHS_FR = [
    "janvier", "février", "mars", "avril", "mai", "juin",
    "juillet", "août", "septembre", "octobre", "novembre", "décembre",
]


def _now_paris() -> datetime:
    """Current time in Europe/Paris (the newspaper's local time)."""
    return datetime.now(PARIS)


def french_date(moment: datetime) -> str:
    """Format a date the French way, e.g. 'jeudi 1er janvier 2026'."""
    day = "1er" if moment.day == 1 else str(moment.day)
    return f"{_DAYS_FR[moment.weekday()]} {day} {_MONTHS_FR[moment.month - 1]} {moment.year}"


def format_price(value: object) -> str:
    """Format a price with a precision that suits its magnitude.

    4 decimals below 10 (forex), 2 decimals up to 1,000, none above.
    """
    if value is None:
        return "—"
    try:
        number = float(value)  # type: ignore[arg-type]
    except (ValueError, TypeError):
        return "—"
    magnitude = abs(number)
    if magnitude >= 1000:
        return "{:,.0f}".format(number)
    if magnitude >= 10:
        return "{:,.2f}".format(number)
    return "{:,.4f}".format(number)


def _set_french_locale() -> None:
    """Try to set French locale for date formatting, warn on failure."""
    for loc in ("fr_FR.UTF-8", "fr_FR"):
        try:
            locale.setlocale(locale.LC_TIME, loc)
            return
        except locale.Error:
            continue
    logger.warning("French locale unavailable — dates will use system default")


def render_newspaper(
    editor_output: dict,
    finance_data: dict,
    config: Config,
    compact_level: int = 0,
) -> Path:
    """Render the newspaper HTML from editor output and finance data.

    Args:
        editor_output: Dict with must_reads, sections, and edition_note.
        finance_data: Finance data dict grouped by category.
        config: Application configuration.
        compact_level: 0 for the normal layout, 1-2 for progressively
            tighter typography (used only when the edition overflows).

    Returns:
        Path to the rendered output/latest.html file.
    """
    _set_french_locale()

    now = _now_paris()

    history = config.newspaper.history
    scope_labels = {
        "country": history.country,
        "continent": history.continent,
        "world": "Monde",
    }

    template_vars = {
        "date": french_date(now),
        "generated_at": now.strftime("%d/%m/%Y à %Hh%M"),
        "finance": finance_data,
        "markets_closed": any(
            asset.get("market_closed")
            for assets in finance_data.values()
            for asset in assets
        ),
        "must_reads": editor_output["must_reads"],
        "sections": editor_output["sections"],
        "on_this_day": editor_output.get("on_this_day", []),
        "scope_labels": scope_labels,
        "edition_note": editor_output["edition_note"],
        "config_pages": config.newspaper.pages,
        "compact_level": compact_level,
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
    env.filters["price"] = format_price
    template = env.get_template("newspaper.html")
    html = template.render(**template_vars)

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    output_path = OUTPUT_DIR / "latest.html"
    output_path.write_text(html, encoding="utf-8")

    logger.info("Rendered → %s", output_path)
    return output_path


def count_pdf_pages(html_path: Path) -> int:
    """Return the number of A4 pages the HTML file renders on.

    Args:
        html_path: Path to the rendered HTML file.

    Returns:
        Page count of the PDF WeasyPrint would produce.
    """
    from weasyprint import HTML  # lazy import — requires system libs (pango, gobject)

    document = HTML(filename=str(html_path)).render(presentational_hints=True)
    return len(document.pages)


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
