"""
Silver Tracker — main entry point.

Architecture:
  Ingestion  →  Storage (SQLite)  →  Processing  →  Notifications (WhatsApp)

Scheduler runs two jobs:
  1. price_job   — every PRICE_FETCH_INTERVAL seconds, fetches latest 1-min candle
  2. notify_job  — every 15–20 minutes (randomized), sends WhatsApp summary
"""

import logging
import os
import sys

from datetime import datetime, time

import pytz
from apscheduler.schedulers.blocking import BlockingScheduler
from apscheduler.triggers.interval import IntervalTrigger
from logzero import logger, loglevel

from config.settings import settings
from src.ingestion.angel_one_client import AngelOneClient
from src.ingestion.historical_fetcher import HistoricalFetcher
from src.notifications import create_notifier
from src.processing.price_processor import PriceProcessor
from src.storage.database import Database

IST = pytz.timezone("Asia/Kolkata")


def setup_logging() -> None:
    level = getattr(logging, settings.LOG_LEVEL.upper(), logging.INFO)
    loglevel(level)
    os.makedirs("logs", exist_ok=True)

    file_handler = logging.FileHandler("logs/silver_tracker.log", encoding="utf-8")
    file_handler.setLevel(level)
    file_handler.setFormatter(
        logging.Formatter("%(asctime)s [%(levelname)s] %(message)s")
    )
    logging.getLogger().addHandler(file_handler)


def price_job(
    client: AngelOneClient,
    fetcher: HistoricalFetcher,
    db: Database,
) -> None:
    """Fetch the latest 1-minute candle and persist it."""
    try:
        candle = fetcher.fetch_latest_candle()
        if candle:
            db.upsert_minute_price(candle)
            logger.debug("Stored candle: ts=%s close=%.2f", candle["timestamp"], candle["close"])
    except Exception as exc:
        logger.error("price_job error: %s", exc)


def _is_within_notify_window() -> bool:
    """Check if current IST time is within the configured notification window."""
    if not settings.NOTIFY_SCHEDULE_ENABLED:
        return True
    now = datetime.now(IST).time()
    start = time(*map(int, settings.NOTIFY_START_TIME.split(":")))
    end = time(*map(int, settings.NOTIFY_END_TIME.split(":")))
    return start <= now <= end


def _seconds_until_start() -> int:
    """Return seconds until NOTIFY_START_TIME today or tomorrow."""
    now = datetime.now(IST)
    start_h, start_m = map(int, settings.NOTIFY_START_TIME.split(":"))
    start_today = now.replace(hour=start_h, minute=start_m, second=0, microsecond=0)
    if now >= start_today:
        # Already past start time today, wait until tomorrow
        from datetime import timedelta
        start_today += timedelta(days=1)
    return int((start_today - now).total_seconds())


def notify_job(
    processor: PriceProcessor,
    notifier,
    fetcher: HistoricalFetcher,
    db: Database,
    scheduler: BlockingScheduler,
) -> None:
    """Fetch latest data, run anchor VWAP pipeline and send pattern alerts."""
    logger.info("Run anchor VWAP pipeline")
    try:
        # Fetch latest candles before processing to ensure fresh data
        candle = fetcher.fetch_latest_candle()
        if candle:
            db.upsert_minute_price(candle)
            logger.info("notify_job: refreshed latest candle ts=%s", candle["timestamp"])

        patterns = processor.process()
        if patterns is None:
            logger.warning("notify_job: no patterns available yet")
            return

        notifier.send_patterns(patterns)

        # Re-schedule notify_job with a fresh random interval (15–20 min)
        next_interval = settings.notification_interval_seconds()
        logger.info("Next notification in %d seconds", next_interval)
        job = scheduler.get_job("notify_job")
        if job:
            job.reschedule(trigger=IntervalTrigger(seconds=next_interval))

    except Exception as exc:
        logger.error("notify_job error: %s", exc)


def bootstrap_historical(fetcher: HistoricalFetcher, db: Database) -> None:
    logger.info("Bootstrapping: fetching last 100 days of silver history …")
    candles = fetcher.fetch_last_n_days(days=100)
    if candles:
        inserted = db.bulk_upsert(candles)
        logger.info("Historical bootstrap complete: %d new candles inserted", inserted)
    else:
        logger.warning("No historical candles returned during bootstrap")


def main() -> None:
    """Single schedule-window run. Returns when scheduler shuts down."""
    # Initialise layers
    db = Database(settings.DB_PATH)
    client = AngelOneClient()
    client.login()

    fetcher = HistoricalFetcher(client)
    processor = PriceProcessor(db)
    notifier = create_notifier(db)

    # One-time historical backfill
    bootstrap_historical(fetcher, db)

    # Send startup message
    #notifier.send_text("🟢 Silver Tracker service started. Good morning! 🌅")

    # Scheduler
    scheduler = BlockingScheduler(timezone=IST)

    scheduler.add_job(
        price_job,
        trigger=IntervalTrigger(seconds=settings.PRICE_FETCH_INTERVAL),
        id="price_job",
        kwargs={"client": client, "fetcher": fetcher, "db": db},
        max_instances=1,
        coalesce=True,
    )

    initial_notify_interval = settings.notification_interval_seconds()
    scheduler.add_job(
        notify_job,
        trigger=IntervalTrigger(seconds=initial_notify_interval),
        id="notify_job",
        kwargs={"processor": processor, "notifier": notifier, "fetcher": fetcher, "db": db, "scheduler": scheduler},
        max_instances=1,
        coalesce=True,
        next_run_time=datetime.now(IST),
    )

    # If schedule enabled, add a shutdown job at end time
    if settings.NOTIFY_SCHEDULE_ENABLED:
        end_h, end_m = map(int, settings.NOTIFY_END_TIME.split(":"))
        from apscheduler.triggers.cron import CronTrigger
        scheduler.add_job(
            lambda: _shutdown_scheduler(scheduler, notifier),
            trigger=CronTrigger(hour=end_h, minute=end_m, timezone=IST),
            id="shutdown_job",
        )
        logger.info("Scheduler will shut down at %s IST", settings.NOTIFY_END_TIME)

    logger.info(
        "Scheduler started — price every %ds, first notification in %ds",
        settings.PRICE_FETCH_INTERVAL,
        initial_notify_interval,
    )

    scheduler.start()


def _shutdown_scheduler(scheduler: BlockingScheduler, notifier) -> None:
    logger.info("End of schedule window (%s IST). Shutting down scheduler.", settings.NOTIFY_END_TIME)
    notifier.send_text("🔴 Silver Tracker service stopped. Goodbye! 👋 See you tomorrow at 9 AM.")
    scheduler.shutdown(wait=False)


def run_loop() -> None:
    """Run main() in a loop so the process survives across schedule windows."""
    setup_logging()
    logger.info("=== Silver Tracker starting ===")

    try:
        settings.validate()
    except EnvironmentError as exc:
        logger.error(str(exc))
        sys.exit(1)

    while True:
        if not _is_within_notify_window():
            wait_secs = _seconds_until_start()
            logger.info(
                "Outside schedule window (%s to %s IST). Sleeping %d seconds...",
                settings.NOTIFY_START_TIME, settings.NOTIFY_END_TIME, wait_secs,
            )
            import time as _time
            _time.sleep(wait_secs)
            logger.info("Schedule window reached. Starting up...")

        try:
            main()
        except (KeyboardInterrupt, SystemExit):
            logger.info("Silver Tracker stopped by user")
            break
        except Exception as exc:
            logger.error("main() exited with error: %s. Restarting loop...", exc)


if __name__ == "__main__":
    run_loop()
