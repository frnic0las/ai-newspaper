"""Page-fit loop: make sure the edition never exceeds the configured page count.

The editor cannot know how much room its text takes once typeset, so the
rendered PDF is measured and, if it overflows, the text is condensed (every
article is kept) and, as a last resort, a tighter typography is applied.
"""

from __future__ import annotations

import logging
from pathlib import Path

from agents.config import Config
from agents.editor import condense_content
from agents.renderer import count_pdf_pages, render_newspaper

logger = logging.getLogger(__name__)

# Text reduction requested at each condense pass, in percent of the current text.
CONDENSE_REDUCTIONS = (20, 30)
COMPACT_LEVELS = (1, 2)


async def fit_to_pages(
    editor_output: dict,
    finance_data: dict,
    config: Config,
) -> tuple[Path, dict]:
    """Render the edition so that it fits on `config.newspaper.pages` pages.

    Strategy, stopping as soon as the edition fits:
      1. render as is;
      2. ask the editor to condense the text (same articles, shorter text),
         up to len(CONDENSE_REDUCTIONS) times;
      3. apply the compact typography levels.
    No article is ever removed. If the edition still overflows, it is
    rendered anyway and a warning is logged.

    Args:
        editor_output: Edition produced by the editor.
        finance_data: Finance data grouped by category.
        config: Application configuration.

    Returns:
        Path to the rendered HTML and the (possibly condensed) edition.
    """
    max_pages = config.newspaper.pages
    edition = editor_output

    html_path = render_newspaper(edition, finance_data, config)
    pages = count_pdf_pages(html_path)
    logger.info("Layout: %d page(s), max %d", pages, max_pages)
    if pages <= max_pages:
        return html_path, edition

    for reduction in CONDENSE_REDUCTIONS:
        try:
            condensed = await condense_content(edition, pages, config, reduction=reduction)
        except Exception:
            logger.warning("Layout: condense failed", exc_info=True)
            condensed = None
        if condensed is None:
            logger.warning("Layout: condense pass rejected — keeping previous text")
            break
        edition = condensed
        html_path = render_newspaper(edition, finance_data, config)
        pages = count_pdf_pages(html_path)
        logger.info("Layout: %d page(s) after condensing by %d%%", pages, reduction)
        if pages <= max_pages:
            return html_path, edition

    for level in COMPACT_LEVELS:
        html_path = render_newspaper(edition, finance_data, config, compact_level=level)
        pages = count_pdf_pages(html_path)
        logger.info("Layout: %d page(s) with compact level %d", pages, level)
        if pages <= max_pages:
            return html_path, edition

    logger.warning(
        "Layout: edition still renders on %d pages (max %d) — printing anyway",
        pages,
        max_pages,
    )
    return html_path, edition
