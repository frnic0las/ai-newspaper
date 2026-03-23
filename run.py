#!/usr/bin/env python3
"""The Morning Proof — ai-newspaper entrypoint."""

import argparse
import asyncio
import logging
import sys

from agents.config import get_config
from agents.orchestrator import run_pipeline


def setup_logging(verbose: bool = False) -> None:
    """Configure console + daily file logging."""
    level = logging.DEBUG if verbose else logging.INFO
    logging.basicConfig(
        level=level,
        format="%(asctime)s [%(levelname)s] %(name)s — %(message)s",
        datefmt="%H:%M:%S",
        handlers=[
            logging.StreamHandler(sys.stdout),
        ],
    )
    # Add file handler for today's log
    from datetime import datetime, timezone
    from pathlib import Path

    log_dir = Path("logs")
    log_dir.mkdir(exist_ok=True)
    ts = datetime.now(timezone.utc).strftime("%Y-%m-%d_%H-%M-%S")
    file_handler = logging.FileHandler(log_dir / f"{ts}.log", encoding="utf-8")
    file_handler.setFormatter(
        logging.Formatter("%(asctime)s [%(levelname)s] %(name)s — %(message)s")
    )
    logging.getLogger().addHandler(file_handler)


def main() -> None:
    """Parse arguments and run the pipeline."""
    parser = argparse.ArgumentParser(
        description="The Morning Proof — AI-curated daily newspaper"
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Run pipeline without printing — opens HTML in browser instead",
    )
    parser.add_argument(
        "--schedule",
        action="store_true",
        help="Run daily at the time configured in config.yaml (weekdays only)",
    )
    parser.add_argument(
        "--pdf-only",
        action="store_true",
        help="Generate PDF but do not send to printer",
    )
    parser.add_argument(
        "--verbose",
        "-v",
        action="store_true",
        help="Enable debug logging",
    )
    args = parser.parse_args()

    setup_logging(verbose=args.verbose)
    log = logging.getLogger("run")
    config = get_config()

    if args.schedule:
        import time

        import schedule

        days_map = {
            "mon": schedule.every().monday,
            "tue": schedule.every().tuesday,
            "wed": schedule.every().wednesday,
            "thu": schedule.every().thursday,
            "fri": schedule.every().friday,
            "sat": schedule.every().saturday,
            "sun": schedule.every().sunday,
        }

        run_time = config.newspaper.schedule.time
        configured_days = config.newspaper.schedule.days

        def job() -> None:
            log.info("Scheduler triggered — starting pipeline")
            success = asyncio.run(run_pipeline(config, dry_run=args.dry_run, pdf_only=args.pdf_only))
            if not success:
                log.error("Pipeline failed — check logs for details")

        for day_key in configured_days:
            if day_key in days_map:
                days_map[day_key].at(run_time).do(job)
                log.info("Scheduled: %s at %s", day_key, run_time)
            else:
                log.warning("Unknown day in config: %s", day_key)

        log.info("Scheduler running — next run on configured days at %s", run_time)
        log.info("Press Ctrl+C to stop")
        try:
            while True:
                schedule.run_pending()
                time.sleep(30)
        except KeyboardInterrupt:
            log.info("Scheduler stopped")
    else:
        log.info("Starting pipeline (one-shot)")
        success = asyncio.run(run_pipeline(config, dry_run=args.dry_run, pdf_only=args.pdf_only))
        sys.exit(0 if success else 1)


if __name__ == "__main__":
    main()
