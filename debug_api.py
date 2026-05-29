"""
Clean shareable report: Angel One API request + response summary + AVWAP indicators.

Run from project root:
    python debug_api.py
"""

import json
import math
import textwrap
from datetime import datetime, timedelta
from unittest.mock import patch

import pyotp
import pytz
import requests

from config.settings import settings
from src.processing.anchor_vwap import compute_anchor_vwap, apply_visibility, detect_patterns

IST = pytz.timezone("Asia/Kolkata")
DATE_FMT = "%Y-%m-%d %H:%M"
SEP  = "=" * 70
SEP2 = "-" * 70

# Only intercept the getCandleData call, skip login noise
_capture = {"candle_req": None, "candle_res": None, "call_count": 0}
_original_send = requests.Session.send


def _logging_send(self, prepared_request, **kwargs):
    response = _original_send(self, prepared_request, **kwargs)
    _capture["call_count"] += 1
    # getCandleData is always the last POST — capture it
    if "getCandleData" in prepared_request.url:
        _capture["candle_req"] = prepared_request
        _capture["candle_res"] = response
    return response


def _print_candle_request(req, params):
    print(f"\n{SEP}")
    print("  ANGEL ONE — getCandleData  REQUEST")
    print(SEP)
    print(f"  Method  : {req.method}")
    print(f"  URL     : {req.url}")
    print(f"  Headers :")
    for k, v in req.headers.items():
        if k.lower() in ("authorization",):
            v = "Bearer <JWT_TOKEN_REDACTED>"
        print(f"    {k}: {v}")
    print(f"  Body (JSON):")
    print(textwrap.indent(json.dumps(params, indent=4), "    "))


def _print_candle_response(res, candles):
    print(f"\n{SEP}")
    print("  ANGEL ONE — getCandleData  RESPONSE")
    print(SEP)
    print(f"  HTTP Status : {res.status_code} {res.reason}")
    print(f"  Content-Type: {res.headers.get('Content-Type', '')}")
    print(f"  x-request-id: {res.headers.get('x-request-id', '')}")
    print()
    print('  Body (JSON) — structure:')
    print('  {')
    print('    "status"   : true,')
    print('    "message"  : "SUCCESS",')
    print('    "errorcode": "",')
    print(f'    "data"     : [ ... {len(candles)} candles ... ]')
    print('  }')
    print()
    print(f"  Each candle: [timestamp, open, high, low, close, volume]")
    print(SEP2)
    print(f"  Total candles returned : {len(candles)}")
    if candles:
        print(f"  First candle           : {candles[0]}")
        print(f"  Last  candle           : {candles[-1]}")
       

def _print_indicators(api) -> None:
    now_ist = datetime.now(IST)
    hist_from = now_ist - timedelta(days=100)
    today = datetime.now(IST).date()
    to_dt   = IST.localize(datetime(today.year, today.month, today.day  , 18, 45))
    hist_params = {
        "exchange":    settings.SILVER_EXCHANGE,
        "symboltoken": settings.SILVER_TOKEN,
        "interval":    "FIFTEEN_MINUTE",
        "fromdate":    hist_from.strftime(DATE_FMT),
        "todate":       to_dt.strftime(DATE_FMT)
        # "todate":      now_ist.strftime(DATE_FMT),
    }
    hist_resp = api.getCandleData(hist_params)

    candles = hist_resp.get("data") or []

    if not candles:
        print("\n  No historical data — check SILVER_TOKEN in .env.")
        return

    data = {
        "high":   [c[2] for c in candles],
        "low":    [c[3] for c in candles],
        "close":  [c[4] for c in candles],
        "volume": [c[5] for c in candles],
    }

    print(f"\n{SEP}")
    print("  DATA passed to compute_anchor_vwap (last 5 bars)")
    print(SEP)
    print(f"  {'idx':<6} {'high':>12} {'low':>12} {'close':>12} {'volume':>10}")
    print(f"  {SEP2}")
    for i in range(max(0, len(candles) - 5), len(candles)):
        print(f"  {i:<6} {data['high'][i]:>12.2f} {data['low'][i]:>12.2f} {data['close'][i]:>12.2f} {data['volume'][i]:>10.0f}")
    print(f"  Total bars: {len(candles)}")

    result = compute_anchor_vwap(data)


    print(f"  (computed from {len(candles)} candles — last 200 days, FIFTEEN_MINUTE)")

    print(f"\n{SEP}")
    print("  ANCHOR VWAP INDICATORS  (last bar)")
    print(SEP)
    print(f"  {'Indicator':<22}  {'Value':>16}")
    print(f"  {SEP2}")
    for key, series in result.items():
        val = series[-1]
        if math.isnan(float(val)):
            display = "N/A"
        elif key.endswith("_trend"):
            display = {1: "1  (bullish)", -1: "-1 (bearish)", 0: "0  (neutral)"}.get(int(val), str(val))
        elif key.endswith(("_highbars", "_lowbars")):
            display = str(int(val))
        else:
            display = f"{val:,.2f}"
        print(f"  {key:<22}  {display:>16}")
    print(SEP)

    visible_result = apply_visibility(data, result)

    print(f"\n{SEP}")
    print("  ANCHOR VWAP VISIBLE  (last bar)")
    print(SEP)
    print(f"  {'Indicator':<22}  {'Value':>16}")
    print(f"  {SEP2}")
    for key, series in visible_result.items():
        val = series[-1]
        if isinstance(val, float) and math.isnan(val):
            display = "N/A"
        elif key.endswith("_trend"):
            display = {1: "1  (bullish)", -1: "-1 (bearish)", 0: "0  (neutral)"}.get(int(val), str(val))
        elif key.endswith(("_highbars", "_lowbars")):
            display = str(int(val))
        else:
            display = f"{val:,.2f}"
        print(f"  {key:<22}  {display:>16}")
    print(SEP)
    
    patterns = detect_patterns(visible_result)
    print(f"\n{SEP}")
    print("  ANCHOR VWAP PATTERNS  (last bar)")
    print(SEP)
    print(f"  {'Pattern':<22}  {'Detected':>16}")
    print(f"  {SEP2}")
    for key, val in patterns.items():
        print(f"  {key:<22}  {val}")
    for pattern, detected in patterns.items():
        if pattern.endswith("_pairs"):
            continue
        display = "Yes" if detected else "No"
        print(f"  {pattern:<22}  {display:>16}")
    print(SEP)


def main() -> None:
    settings.validate()

    from SmartApi import SmartConnect

    today = datetime.now(IST).date()
    from_dt = IST.localize(datetime(today.year, today.month, today.day -10 , 9, 0))
    to_dt   = IST.localize(datetime(today.year, today.month, today.day  , 18, 45))

    params = {
        "exchange":    settings.SILVER_EXCHANGE,
        "symboltoken": settings.SILVER_TOKEN,
        "interval":    "FIFTEEN_MINUTE",
        "fromdate":    from_dt.strftime(DATE_FMT),
        "todate":      to_dt.strftime(DATE_FMT),
    }

    print(f"\nConnecting to Angel One …  (client: {settings.ANGEL_CLIENT_CODE})")

    with patch.object(requests.Session, "send", _logging_send):
        api = SmartConnect(api_key=settings.ANGEL_API_KEY)
        totp = pyotp.TOTP(settings.ANGEL_TOTP_SECRET).now()
        session_data = api.generateSession(
            settings.ANGEL_CLIENT_CODE, settings.ANGEL_PASSWORD, totp
        )
        if session_data.get("status") is False:
            print(f"Login failed: {session_data.get('message')}")
            return
        print("Login successful. Fetching candles …")
        # response = api.getCandleData(params)

    # candles = response.get("data") or []
    # if not candles:
    #     print("\nNo candles returned — check SILVER_TOKEN in .env or market hours.")
    #     return

    # req = _capture["candle_req"]
    # res = _capture["candle_res"]

    # _print_candle_request(req, params)
    # _print_candle_response(res, candles)
    _print_indicators(api)


if __name__ == "__main__":
    main()
