"""
Anchor VWAP (MIDAS) indicator — calculation module.

Provides:
    process_trading_logic(df)   pandas DataFrame → latest-bar dict (tradingtrend.py style)
    compute_anchor_vwap(data)   dict of lists    → full-series dict (legacy / series style)
"""

import math

import numpy as np
import pandas as pd


# ── pandas-based helpers (tradingtrend.py style) ─────────────────────────────

def _calc_anchored_vwap(df: pd.DataFrame, src_col: str, length_from_anchor) -> float:
    """Scalar anchored VWAP from anchor bar to current bar."""
    if pd.isna(length_from_anchor) or length_from_anchor < 1:
        return math.nan
    data_slice = df.iloc[-int(length_from_anchor):]
    uvol = data_slice["volume"].sum()
    if uvol == 0:
        return math.nan
    return float((data_slice[src_col] * data_slice["volume"]).sum() / uvol)


def _get_midas_scalar(df: pd.DataFrame, length_val, is_highest: bool) -> tuple:
    """Scalar MIDAS computation (mid, value) for the latest bar."""
    if pd.isna(length_val):
        return math.nan, math.nan
    df = df.copy()
    df["hlc3"] = (df["high"] + df["low"] + df["close"]) / 3
    mid = _calc_anchored_vwap(df, "hlc3", length_val)
    value = _calc_anchored_vwap(df, "high" if is_highest else "low", length_val)
    return mid, value


def process_trading_logic(df: pd.DataFrame, lengths: list = None) -> dict:
    """
    MIDAS Anchor VWAP for the latest bar using a pandas DataFrame.

    Parameters
    ----------
    df      : DataFrame with columns  high, low, close, volume
    lengths : lookback bar counts (default [17, 72, 305, 1292])

    Returns
    -------
    dict  { 'ma1': {top_mid, top_high, bot_mid, bot_low, trend}, ... }
    """
    if lengths is None:
        lengths = [17, 72, 305, 1292]

    df = df.reset_index(drop=True)
    results = {}

    for i, length in enumerate(lengths, 1):
        window = df.iloc[-length:]

        ma_highbars = len(df) - 1 - int(window["high"].idxmax())
        ma_lowbars  = len(df) - 1 - int(window["low"].idxmin())

        top_mid, top_high = _get_midas_scalar(df, ma_highbars, True)
        bot_mid, bot_low  = _get_midas_scalar(df, ma_lowbars,  False)

        close  = float(df["close"].iloc[-1])
        top_na = math.isnan(top_high)
        bot_na = math.isnan(bot_low)
        bull = (top_na or close > top_high) and (not bot_na and close > bot_low)
        bear = (bot_na or close < bot_low)  and (not top_na and close < top_high)
        trend = 1 if bull else (-1 if bear else 0)

        results[f"ma{i}"] = {
            "top_mid":  top_mid,
            "top_high": top_high,
            "bot_mid":  bot_mid,
            "bot_low":  bot_low,
            "trend":    trend,
        }

    return results


# ── pure-Python series helpers (legacy interface) ────────────────────────────

def highestbars(high: list, length: int) -> list:
    """Pine: highestbars(length) → bars-back offset to highest high."""
    n = len(high)
    result = [math.nan] * n
    for i in range(length - 1, n):
        window = high[i - length + 1 : i + 1]
        max_val = max(window)
        max_idx = window.index(max_val)
        result[i] = (length - 1) - max_idx
    return result


def lowestbars(low: list, length: int) -> list:
    """Pine: lowestbars(length) → bars-back offset to lowest low."""
    n = len(low)
    result = [math.nan] * n
    for i in range(length - 1, n):
        window = low[i - length + 1 : i + 1]
        min_val = min(window)
        min_idx = window.index(min_val)
        result[i] = (length - 1) - min_idx
    return result


def _get_vwap_series(src: list, vol: list, offsets: list) -> list:
    """Anchored VWAP full series. offsets[i] = bars-back to anchor at bar i."""
    n = len(src)
    result = [math.nan] * n
    for i in range(n):
        offset = offsets[i]
        if math.isnan(offset):
            continue
        length = int(offset) + 1
        start = i - length + 1
        if start < 0:
            continue
        v = vol[start : i + 1]
        s = src[start : i + 1]
        uvol = sum(v)
        if uvol == 0:
            continue
        result[i] = sum(vi * si for vi, si in zip(v, s)) / uvol
    return result


def _get_midas_series(offsets: list, hlc3: list, high: list, low: list,
                      volume: list, is_highest: bool) -> tuple:
    """Full MIDAS series. Returns (mid_series, value_series)."""
    mid = _get_vwap_series(hlc3, volume, offsets)
    src = high if is_highest else low
    value = _get_vwap_series(src, volume, offsets)
    return mid, value


def _get_midas_trend(vtop: list, vbot: list, close: list) -> list:
    """1 = bullish, -1 = bearish, 0 = neutral."""
    result = [0] * len(close)
    for i in range(len(close)):
        top, bot, c = vtop[i], vbot[i], close[i]
        top_na = math.isnan(top)
        bot_na = math.isnan(bot)
        bull = (top_na or c > top) and (not bot_na and c > bot)
        bear = (bot_na or c < bot) and (not top_na and c < top)
        if bull:
            result[i] = 1
        elif bear:
            result[i] = -1
    return result


def compute_anchor_vwap(data: dict, lengths: list = None) -> dict:
    """
    Full-series Anchor VWAP (backward-compatible legacy interface).

    Parameters
    ----------
    data    : dict with lists  high, low, close, volume
    lengths : lookback bar counts (default [17, 72, 305, 1292])

    Returns
    -------
    dict of lists:
        ma{n}_highbars   bars-back to highest high
        ma{n}_lowbars    bars-back to lowest low
        ma{n}_top_mid    hlc3 VWAP anchored at highest-high bar
        ma{n}_top_high   high VWAP anchored at highest-high bar
        ma{n}_bot_mid    hlc3 VWAP anchored at lowest-low bar
        ma{n}_bot_low    low  VWAP anchored at lowest-low bar
        ma{n}_trend      1 bull / -1 bear / 0 neutral
    """
    if lengths is None:
        lengths = [17, 72, 305, 1292]

    high   = data["high"]
    low    = data["low"]
    close  = data["close"]
    volume = data["volume"]
    hlc3   = [(h + l + c) / 3 for h, l, c in zip(high, low, close)]

    out = {}
    for n, length in enumerate(lengths, start=1):
        prefix = f"ma{n}"

        hbars = highestbars(high, length)
        lbars = lowestbars(low, length)

        out[f"{prefix}_highbars"] = hbars
        out[f"{prefix}_lowbars"]  = lbars

        top_mid, top_high = _get_midas_series(hbars, hlc3, high, low, volume, is_highest=True)
        bot_mid, bot_low  = _get_midas_series(lbars, hlc3, high, low, volume, is_highest=False)

        out[f"{prefix}_top_mid"]  = top_mid
        out[f"{prefix}_top_high"] = top_high
        out[f"{prefix}_bot_mid"]  = bot_mid
        out[f"{prefix}_bot_low"]  = bot_low
        out[f"{prefix}_trend"]    = _get_midas_trend(top_high, bot_low, close)

    return out
