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

def _calc_anchored_vwap(df: pd.DataFrame, src_col: str, bars_back) -> float:
    """Scalar anchored VWAP. bars_back = offset to anchor (Pine's highestbars*-1).
    Pine's getVwap uses 'length' bars from current bar back, NOT including anchor."""
    if pd.isna(bars_back) or bars_back < 1:
        return math.nan
    data_slice = df.iloc[-int(bars_back):]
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
            "top_high": top_high,
            "top_mid":  top_mid,            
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
    """Anchored VWAP full series. offsets[i] = bars-back to anchor at bar i.
    
    Pine's getVwap(src, length, vol) includes current bar + (length-1) bars back,
    where length = highestbars * -1 (the offset). So total window = offset bars,
    NOT including the anchor bar itself.
    """
    n = len(src)
    result = [math.nan] * n
    for i in range(n):
        offset = offsets[i]
        if math.isnan(offset):
            continue
        length = int(offset)
        if length < 1:
            continue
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

    print(f"[anchor_vwap] Last 2 candles:")
    print(f"  [-2]: high={high[-2]}, low={low[-2]}, close={close[-2]}, volume={volume[-2]}")
    print(f"  [-1]: high={high[-1]}, low={low[-1]}, close={close[-1]}, volume={volume[-1]}")
  
    hlc3   = [(h + l + c) / 3 for h, l, c in zip(high, low, close)]

    out = {}
    all_top_mid = []
    all_top_high = []
    all_bot_mid = []
    all_bot_low = []

    for n, length in enumerate(lengths, start=1):
        prefix = f"ma{n}"

        hbars = highestbars(high, length)
        lbars = lowestbars(low, length)

        out[f"{prefix}_highbars"] = hbars
        out[f"{prefix}_lowbars"]  = lbars

        top_mid, top_high = _get_midas_series(hbars, hlc3, high, low, volume, is_highest=True)
        bot_mid, bot_low  = _get_midas_series(lbars, hlc3, high, low, volume, is_highest=False)

        all_top_mid.append(top_mid)
        all_top_high.append(top_high)
        all_bot_mid.append(bot_mid)
        all_bot_low.append(bot_low)

    for n in range(len(lengths)):
        prefix = f"ma{n + 1}"
        out[f"{prefix}_top_mid"]  = all_top_mid[n]
        out[f"{prefix}_top_high"] = all_top_high[n]
        out[f"{prefix}_bot_mid"]  = all_bot_mid[n]
        out[f"{prefix}_bot_low"]  = all_bot_low[n]
        out[f"{prefix}_trend"]    = _get_midas_trend(all_top_high[n], all_bot_low[n], close)

    return out


def apply_visibility(data: dict, result: dict, lengths: list = None) -> dict:
    """
    Apply Pine Script visibility logic to raw compute_anchor_vwap output.

    Pine logic:
        ma1_top_visible = ma1_top_high > low
        ma1_bot_visible = ma1_bot_low < high
        ma2_top_visible = (na(ma1_top_high) or ma1_top_high < ma2_top_high) and ma2_top_high > low
        ma2_bot_visible = (na(ma1_bot_low) or ma1_bot_low > ma2_bot_low) and ma2_bot_low < high
        ma3_top_visible = (na(ma2_top_high) or ma2_top_high < ma3_top_high) and ma3_top_high > low
        ma3_bot_visible = (na(ma2_bot_low) or ma2_bot_low > ma3_bot_low) and ma3_bot_low < high
        ma4_top_visible = (na(ma3_top_high) or ma3_top_high < ma4_top_high) and ma4_top_high > low
        ma4_bot_visible = (na(ma3_bot_low) or ma3_bot_low > ma4_bot_low) and ma4_bot_low < high

    Parameters
    ----------
    data    : dict with lists  high, low, close, volume (original input)
    result  : dict returned by compute_anchor_vwap
    lengths : lookback bar counts (default [17, 72, 305, 1292])

    Returns
    -------
    dict with same keys as result, but top/bot values set to 0.0 when not visible
    """
    if lengths is None:
        lengths = [17, 72, 305, 1292]

    high = data["high"]
    low = data["low"]
    n_bars = len(high)
    out = {}

    for idx in range(len(lengths)):
        prefix = f"ma{idx + 1}"
        top_high_series = result[f"{prefix}_top_high"]
        top_mid_series = result[f"{prefix}_top_mid"]
        bot_low_series = result[f"{prefix}_bot_low"]
        bot_mid_series = result[f"{prefix}_bot_mid"]

        if idx == 0:
            prev_top = [math.nan] * n_bars
            prev_bot = [math.nan] * n_bars
        else:
            prev_prefix = f"ma{idx}"
            prev_top = result[f"{prev_prefix}_top_high"]
            prev_bot = result[f"{prev_prefix}_bot_low"]

        filtered_top_mid = [0.0] * n_bars
        filtered_top_high = [0.0] * n_bars
        filtered_bot_mid = [0.0] * n_bars
        filtered_bot_low = [0.0] * n_bars

        for i in range(n_bars):
            th = top_high_series[i]
            bl = bot_low_series[i]
            pt = prev_top[i]
            pb = prev_bot[i]

            th_nan = isinstance(th, float) and math.isnan(th)
            bl_nan = isinstance(bl, float) and math.isnan(bl)
            pt_nan = isinstance(pt, float) and math.isnan(pt)
            pb_nan = isinstance(pb, float) and math.isnan(pb)

            if idx == 0:
                top_visible = (not th_nan) and th > low[i]
                bot_visible = (not bl_nan) and bl < high[i]
            else:
                top_visible = ((not th_nan) and th > low[i]
                               and (pt_nan or pt < th))
                bot_visible = ((not bl_nan) and bl < high[i]
                               and (pb_nan or pb > bl))

            if top_visible:
                filtered_top_mid[i] = top_mid_series[i]
                filtered_top_high[i] = th
            if bot_visible:
                filtered_bot_mid[i] = bot_mid_series[i]
                filtered_bot_low[i] = bl

        out[f"{prefix}_highbars"] = result[f"{prefix}_highbars"]
        out[f"{prefix}_lowbars"] = result[f"{prefix}_lowbars"]
        out[f"{prefix}_top_high"] = filtered_top_high
        out[f"{prefix}_top_mid"] = filtered_top_mid
        out[f"{prefix}_bot_mid"] = filtered_bot_mid
        out[f"{prefix}_bot_low"] = filtered_bot_low
        out[f"{prefix}_trend"] = result[f"{prefix}_trend"]

    return out


def detect_patterns(visible_result: dict, close: list, variance_pct: float = 0.03, lengths: list = None) -> dict:
    """
    Detect sale/buy patterns when any two visible AVWAP levels converge.

    Sale pattern: any two of ma1_top_high, ma2_top_high, ma3_top_high, ma4_top_high
                  are within variance_pct of each other (last bar, non-zero)
                  AND both matching points are above last trading price.
    Buy pattern:  any two of ma1_bot_low, ma2_bot_low, ma3_bot_low, ma4_bot_low
                  are within variance_pct of each other (last bar, non-zero)
                  AND both matching points are below last trading price.

    Parameters
    ----------
    visible_result : dict returned by apply_visibility
    variance_pct   : percentage threshold for convergence (default 1.0 = 1%)
    lengths        : lookback bar counts (default [17, 72, 305, 1292])

    Returns
    -------
    dict with keys:
        sale_pattern : bool
        sale_pairs   : list of tuples (ma_x, ma_y, value_x, value_y, diff_pct)
        buy_pattern  : bool
        buy_pairs    : list of tuples (ma_x, ma_y, value_x, value_y, diff_pct)
    """
    if lengths is None:
        lengths = [17, 72, 305, 1292]

    n_levels = len(lengths)
    last_close = close[-1]

    # Get last bar values, skip zeros (not visible)
    top_values = []
    for i in range(1, n_levels + 1):
        val = visible_result[f"ma{i}_top_high"][-1]
        top_values.append((f"ma{i}", val))

    bot_values = []
    for i in range(1, n_levels + 1):
        val = visible_result[f"ma{i}_bot_low"][-1]
        bot_values.append((f"ma{i}", val))

    sale_pairs = []
    for i in range(len(top_values)):
        for j in range(i + 1, len(top_values)):
            name_a, val_a = top_values[i]
            name_b, val_b = top_values[j]
            if val_a == 0 or val_b == 0:
                continue
            if val_a <= last_close or val_b <= last_close:
                continue
            avg = (val_a + val_b) / 2
            diff_pct = abs(val_a - val_b) / avg * 100
            if diff_pct <= variance_pct:
                sale_pairs.append((name_a, name_b, val_a, val_b, round(diff_pct, 3)))

    buy_pairs = []
    for i in range(len(bot_values)):
        for j in range(i + 1, len(bot_values)):
            name_a, val_a = bot_values[i]
            name_b, val_b = bot_values[j]
            if val_a == 0 or val_b == 0:
                continue
            if val_a >= last_close or val_b >= last_close:
                continue
            avg = (val_a + val_b) / 2
            diff_pct = abs(val_a - val_b) / avg * 100
            if diff_pct <= variance_pct:
                buy_pairs.append((name_a, name_b, val_a, val_b, round(diff_pct, 3)))

    return {
        "sale_pattern": len(sale_pairs) > 0,
        "sale_pairs": sale_pairs,
        "buy_pattern": len(buy_pairs) > 0,
        "buy_pairs": buy_pairs,
    }
