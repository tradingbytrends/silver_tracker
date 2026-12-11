"""
Pattern detection module for Anchor VWAP levels.

Case 1: Convergence — two visible AVWAP levels within variance of each other.
"""

import math


def detect_convergence(visible_result: dict, close: list, variance_pct: float = 2.0, lengths: list = None) -> dict:
    """
    Case 1: Detect sale/buy patterns when any two visible AVWAP levels converge.

    Sale pattern: any two of ma{n}_top_high are within variance_pct of each other
                  AND both are above last close.
    Buy pattern:  any two of ma{n}_bot_low are within variance_pct of each other
                  AND both are below last close.

    Parameters
    ----------
    visible_result : dict returned by apply_visibility
    close          : list of close prices
    variance_pct   : percentage threshold for convergence (default 3.0 = 3%)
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


def detect_new_level(visible_result: dict, close: list, lengths: list = None) -> dict:
    """
    Case 2: Detect sale/buy when a new MA level appears between the previous
    and current value of an existing level.

    Sale condition:
        - candle[-2] has exactly 1 visible top line (ma_x), candle[-1] has that + a new one (ma_y)
        - ma_y[-1] is between ma_x[-1] and ma_x[-2]
        - both ma_x[-1] and ma_y[-1] are above close[-1]

    Buy condition:
        - candle[-2] has exactly 1 visible bot line (ma_x), candle[-1] has that + a new one (ma_y)
        - ma_y[-1] is between ma_x[-1] and ma_x[-2]
        - both ma_x[-1] and ma_y[-1] are below close[-1]
    """
    if lengths is None:
        lengths = [17, 72, 305, 1292]

    n_levels = len(lengths)
    last_close = close[-1]

    def _visible(val):
        return val != 0 and not (isinstance(val, float) and math.isnan(val))

    def _between(new_val, cur_val, prev_val):
        lo, hi = min(cur_val, prev_val), max(cur_val, prev_val)
        return lo <= new_val <= hi

    # Gather top values at [-1] and [-2]
    top_cur = {}
    top_prev = {}
    for i in range(1, n_levels + 1):
        series = visible_result[f"ma{i}_top_high"]
        top_cur[f"ma{i}"] = series[-1]
        top_prev[f"ma{i}"] = series[-2] if len(series) >= 2 else 0

    # Gather bot values at [-1] and [-2]
    bot_cur = {}
    bot_prev = {}
    for i in range(1, n_levels + 1):
        series = visible_result[f"ma{i}_bot_low"]
        bot_cur[f"ma{i}"] = series[-1]
        bot_prev[f"ma{i}"] = series[-2] if len(series) >= 2 else 0

    # Find which lines were visible at [-2] vs [-1]
    top_visible_prev = [k for k, v in top_prev.items() if _visible(v)]
    top_visible_cur = [k for k, v in top_cur.items() if _visible(v)]
    top_new = [k for k in top_visible_cur if k not in top_visible_prev]

    bot_visible_prev = [k for k, v in bot_prev.items() if _visible(v)]
    bot_visible_cur = [k for k, v in bot_cur.items() if _visible(v)]
    bot_new = [k for k in bot_visible_cur if k not in bot_visible_prev]

    sale_pairs = []
    if len(top_visible_prev) >= 1 and top_new:
        for existing in top_visible_prev:
            cur_val = top_cur[existing]
            prev_val = top_prev[existing]
            if not _visible(cur_val):
                continue
            for new_ma in top_new:
                new_val = top_cur[new_ma]
                if not _visible(new_val):
                    continue
                if new_val > last_close and cur_val > last_close and _between(new_val, cur_val, prev_val):
                    sale_pairs.append((existing, new_ma, cur_val, new_val))

    buy_pairs = []
    if len(bot_visible_prev) >= 1 and bot_new:
        for existing in bot_visible_prev:
            cur_val = bot_cur[existing]
            prev_val = bot_prev[existing]
            if not _visible(cur_val):
                continue
            for new_ma in bot_new:
                new_val = bot_cur[new_ma]
                if not _visible(new_val):
                    continue
                if new_val < last_close and cur_val < last_close and _between(new_val, cur_val, prev_val):
                    buy_pairs.append((existing, new_ma, cur_val, new_val))

    return {
        "sale_pattern": len(sale_pairs) > 0,
        "sale_pairs": sale_pairs,
        "buy_pattern": len(buy_pairs) > 0,
        "buy_pairs": buy_pairs,
    }


def detect_patterns(visible_result: dict, close: list, variance_pct: float = 2.0, lengths: list = None) -> dict:
    """
    Run all pattern cases and return combined results.

    Implements:
        case 1: convergence (detect_convergence)
        case 2: new level appearance (detect_new_level)
    """
    c1 = detect_convergence(visible_result, close, variance_pct, lengths)
    c2 = detect_new_level(visible_result, close, lengths)

    return {
        "sale_pattern": c1["sale_pattern"] or c2["sale_pattern"],
        "sale_pairs": c1["sale_pairs"],
        "buy_pattern": c1["buy_pattern"] or c2["buy_pattern"],
        "buy_pairs": c1["buy_pairs"],
        "sale_new_level": c2["sale_pairs"],
        "buy_new_level": c2["buy_pairs"],
    }
