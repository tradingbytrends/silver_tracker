from typing import Optional

import pytz
from logzero import logger

from config.settings import settings
from src.processing.anchor_vwap import (
    apply_visibility,
    compute_anchor_vwap,
)
from src.processing.patterns import detect_patterns
from src.storage.database import Database, MinutePrice

IST = pytz.timezone("Asia/Kolkata")


class PriceProcessor:
    """Runs anchor VWAP pipeline on stored candle data."""

    def __init__(self, db: Database) -> None:
        self._db = db
        self._debug = settings.DEBUG_PROCESSOR

    def _log(self, msg: str, *args) -> None:
        if self._debug:
            logger.info(msg, *args)

    def _build_candle_data(self, candles: list[MinutePrice]) -> Optional[dict]:
        if not candles:
            return None
        candles = sorted(candles, key=lambda c: c.timestamp)
        data = {
            "high": [c.high for c in candles],
            "low": [c.low for c in candles],
            "close": [c.close for c in candles],
            "volume": [c.volume for c in candles],
            "timestamp": [c.timestamp for c in candles],
        }
        self._log("[Processor] Built candle data — bars=%d", len(data["close"]))
        for i in [-2, -1]:
            if len(data["close"]) >= abs(i):
                ts_ist = data["timestamp"][i].astimezone(IST) if data["timestamp"][i].tzinfo else pytz.utc.localize(data["timestamp"][i]).astimezone(IST)
                self._log(
                    "[Processor]   candle[%d]: ts=%s IST, high=%.2f, low=%.2f, close=%.2f, volume=%.0f",
                    i, ts_ist.strftime("%Y-%m-%d %H:%M"), data["high"][i], data["low"][i], data["close"][i], data["volume"][i],
                )
        start_ist = data["timestamp"][0].astimezone(IST) if data["timestamp"][0].tzinfo else pytz.utc.localize(data["timestamp"][0]).astimezone(IST)
        end_ist = data["timestamp"][-1].astimezone(IST) if data["timestamp"][-1].tzinfo else pytz.utc.localize(data["timestamp"][-1]).astimezone(IST)
        self._log("[Processor] Data range: %s to %s IST", start_ist.strftime("%Y-%m-%d %H:%M"), end_ist.strftime("%Y-%m-%d %H:%M"))
        return data

    def process(self, min_bars: int = 1292) -> Optional[dict]:
        """
        Fetch stored candles, run anchor VWAP pipeline, return detected patterns.
        Returns None if insufficient data.
        """
        self._log("[Processor] Starting process — requesting %d bars from DB", min_bars)

        candles = self._db.recent_prices(limit=min_bars)
        if not candles:
            logger.warning("No candle data available")
            return None

        self._log("[Processor] Fetched %d candles from DB", len(candles))

        data = self._build_candle_data(candles)
        if data is None or len(data["close"]) < 17:
            logger.warning("Insufficient candle data (%d bars)", len(data["close"]) if data else 0)
            return None

        self._log("[Processor] Running compute_anchor_vwap …")
        result = compute_anchor_vwap(data)
        # self._log("[Processor] compute_anchor_vwap complete — series length=%d", len(result["ma1_top_high"]))
        # self._log("[Processor]   input bars=%d, result last index=%d", len(data["close"]), len(result["ma1_top_high"]) - 1)
        # self._log("[Processor]   ma1_highbars[-1]=%s, ma1_top_high[-1]=%s", result["ma1_highbars"][-1], result["ma1_top_high"][-1])
        # self._log("[Processor]   ma1_highbars[-2]=%s, ma1_top_high[-2]=%s", result["ma1_highbars"][-2], result["ma1_top_high"][-2])

        self._log("[Processor] Running apply_visibility …")
        visible_result = apply_visibility(data, result)
        self._log("[Processor] apply_visibility complete")

        for key, val in visible_result.items():
            self._log("[Processor]   %s: last_value=%s", key, val[-1] if val else None)

        self._log("[Processor] Running detect_patterns …")
        patterns = detect_patterns(visible_result, data["close"])
        self._log(
            "[Processor] detect_patterns complete — sale_pattern=%s, buy_pattern=%s, sale_pairs=%d, buy_pairs=%d",
            patterns["sale_pattern"], patterns["buy_pattern"],
            len(patterns["sale_pairs"]), len(patterns["buy_pairs"]),
        )

        if patterns["sale_pairs"]:
            for ma_a, ma_b, val_a, val_b, diff in patterns["sale_pairs"]:
                self._log("[Processor]   SALE: %s & %s → %.2f / %.2f (diff %.3f%%)", ma_a, ma_b, val_a, val_b, diff)
        if patterns["buy_pairs"]:
            for ma_a, ma_b, val_a, val_b, diff in patterns["buy_pairs"]:
                self._log("[Processor]   BUY: %s & %s → %.2f / %.2f (diff %.3f%%)", ma_a, ma_b, val_a, val_b, diff)

        return patterns
