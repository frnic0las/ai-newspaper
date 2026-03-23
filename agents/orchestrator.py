"""Pipeline orchestrator for The Morning Proof — ai-newspaper."""

from __future__ import annotations

import asyncio
import logging
import time
import traceback
import webbrowser

from agents.config import Config
from agents.editor import edit_content
from agents.fetcher import fetch_bluesky, fetch_email, fetch_substack
from agents.finance import fetch_finance_data
from agents.renderer import html_to_pdf, print_pdf, render_newspaper

logger = logging.getLogger(__name__)


async def _wrap_sync(func, *args):  # type: ignore[no-untyped-def]
    """Run a synchronous function in the default executor."""
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(None, func, *args)


async def run_pipeline(config: Config, dry_run: bool = False) -> bool:
    """Run the full newspaper pipeline.

    Args:
        config: Application configuration.
        dry_run: If True, skip PDF generation and printing; open HTML instead.

    Returns:
        True on success, False on any failure.
    """
    try:
        # STEP 1 — FETCH (parallel)
        t0 = time.monotonic()
        results = await asyncio.gather(
            _wrap_sync(fetch_substack, config),
            fetch_bluesky(config),
            _wrap_sync(fetch_email, config),
            return_exceptions=True,
        )
        raw_content: list[dict] = []
        source_names = ["substack", "bluesky", "email"]
        for name, result in zip(source_names, results):
            if isinstance(result, Exception):
                logger.error("Fetch %s failed: %s", name, result)
            else:
                raw_content.extend(result)
        logger.info("Fetched %d items total", len(raw_content))
        logger.info("Step 1 done in %.1fs", time.monotonic() - t0)

        # STEP 2 — FINANCE
        t0 = time.monotonic()
        finance_data = await fetch_finance_data(config)
        asset_count = sum(len(v) for v in finance_data.values())
        logger.info("Fetched finance data for %d assets", asset_count)
        logger.info("Step 2 done in %.1fs", time.monotonic() - t0)

        # STEP 3 — EDIT
        t0 = time.monotonic()

        # Split verbatim email items from editable content
        verbatim_items = [i for i in raw_content if i.get("verbatim")]
        editable_items = [i for i in raw_content if not i.get("verbatim")]

        if verbatim_items:
            logger.info(
                "Bypassing editor for %d verbatim email items", len(verbatim_items)
            )

        editor_output = await edit_content(editable_items, finance_data, config)

        # Add verbatim email items as a dedicated section
        if verbatim_items:
            verbatim_articles = []
            for item in verbatim_items:
                verbatim_articles.append({
                    "headline": item["subject"],
                    "deck": "",
                    "summary": item["body_text"][:800],
                    "source_type": "email",
                    "source_handle": item.get("sender", "Email"),
                    "score": 10,
                })
            sections = {"Newsletter": verbatim_articles}
            sections.update(editor_output["sections"])
            editor_output["sections"] = sections

        total = len(editor_output["must_reads"]) + sum(
            len(v) for v in editor_output["sections"].values()
        )
        logger.info("Editor selected %d articles", total)
        logger.info("Step 3 done in %.1fs", time.monotonic() - t0)

        # STEP 4 — RENDER HTML
        t0 = time.monotonic()
        html_path = render_newspaper(editor_output, finance_data, config)
        logger.info("Rendered HTML to %s", html_path)
        logger.info("Step 4 done in %.1fs", time.monotonic() - t0)

        # STEP 5 — PDF (skip if dry_run)
        t0 = time.monotonic()
        if not dry_run:
            pdf_path = html_to_pdf(html_path)
            logger.info("Generated PDF at %s", pdf_path)
        else:
            logger.info("Dry run — skipping PDF generation")
        logger.info("Step 5 done in %.1fs", time.monotonic() - t0)

        # STEP 6 — PRINT (skip if dry_run)
        t0 = time.monotonic()
        if not dry_run:
            print_pdf(pdf_path, config)
            logger.info("Sent to printer successfully")
        else:
            webbrowser.open(str(html_path.resolve()))
            logger.info("Dry run — opened HTML in browser")
        logger.info("Step 6 done in %.1fs", time.monotonic() - t0)

    except Exception:
        logger.error("Pipeline failed:\n%s", traceback.format_exc())
        return False

    return True
