"""Capital.com Daily Market Report levels — confluence ONLY, never standalone entry.
Lessons from 26 Oct 2026 GOLD report (see README): levels go stale fast;
report SL offsets are formulaic (half level-spacing), not ICT structure;
crowded client sentiment (83% long into bearish daily) marks liquidity target.
Hard staleness guard: non-current report is rejected for trading."""
from __future__ import annotations
import json, os
from datetime import datetime, timezone

EXAMPLE_STALE = {  # 26 Oct 2026 case study — EXPIRED, do not trade these levels
    "date": "2026-10-26", "overview_daily": "Bear Average",
    "overview_weekly": "Cautious Consolidation", "starting_point": 3995.27,
    "daily": {"r1": 4039.83, "r1_sl": 4062.11, "r2": 4084.39, "r2_sl": 4106.67,
              "s1": 3950.71, "s1_sl": 3928.43, "s2": 3906.15, "s2_sl": 3883.87},
    "weekly": {"r1": 4124.50, "r1_sl": 4189.12, "r2": 4253.74, "r2_sl": 4318.35,
               "s1": 3866.04, "s1_sl": 3801.42, "s2": 3736.80, "s2_sl": 3672.19},
    "sentiment": {"client_long_pct": 83, "institutional_long_pct": 86},
    "indicators": {"ma_short": "Bearish", "ma_long": "Bearish", "dmi": "Negative",
                   "adx": "Trending", "rsi": "Neutral", "bollinger": "Lower Extreme"}}

def load_report_levels(path, now=None, max_age_hours=24):
    """Returns (levels|None, reason). Stale/missing/invalid -> (None, reason)."""
    now = now or datetime.now(timezone.utc)
    if not path or not os.path.exists(path):
        return None, "no report levels file (optional confluence disabled)"
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        report_date = datetime.fromisoformat(str(data["date"])).replace(tzinfo=timezone.utc)
    except Exception as e:
        return None, f"invalid report levels file: {e}"
    age_h = (now - report_date).total_seconds() / 3600
    if age_h > max_age_hours or age_h < -24:
        return None, (f"STALE report {data.get('date')} age={age_h:.0f}h > {max_age_hours}h — "
                      "rejected for trading (case study only)")
    return data, "fresh"

def is_stale(report_date_str, now, max_age_hours=24):
    d = datetime.fromisoformat(str(report_date_str)).replace(tzinfo=timezone.utc)
    return (now - d).total_seconds() / 3600 > max_age_hours

def confluence(levels, price, direction, atr_value):
    """True if price is near a fresh report level that supports direction:
    BUY near support / SELL near resistance (POI confluence only)."""
    if not levels or atr_value <= 0: return False
    daily = levels.get("daily", {})
    keys = ("s1", "s2") if direction == "BUY" else ("r1", "r2")
    return any(k in daily and abs(price - daily[k]) <= 1.0 * atr_value for k in keys)

def sentiment_filter(direction, client_long_pct, crowded_pct=75,
                     has_significant_reversal=False):
    """Crowded positioning = liquidity pool on the crowded side.
    >=75% long blocks plain longs (needs sweep+displacement+BOS/CHoCH reversal);
    <=25% long (crowded short) blocks plain shorts symmetrically.
    Institutional/CoT sentiment is weekly-lagged — context, not intraday trigger."""
    if client_long_pct is None: return True, "no sentiment data"
    if direction == "BUY" and client_long_pct >= crowded_pct and not has_significant_reversal:
        return False, f"crowded long {client_long_pct}% — plain long blocked, need significant reversal"
    if direction == "SELL" and client_long_pct <= 100 - crowded_pct and not has_significant_reversal:
        return False, f"crowded short ({100-client_long_pct}%) — plain short blocked"
    return True, "sentiment ok"

def significant_reversal(sweep_ok, displacement_ok, bos_or_choch_ok, retest_ok):
    """ICT definition of report's 'significant reversal' (conformist/contrarian):
    sweep of level + displacement + M5 BOS/CHoCH + FVG/POI retest. All required.
    Bollinger Lower Extreme / oversold alone is NOT a buy in bear HTF."""
    return bool(sweep_ok and displacement_ok and bos_or_choch_ok and retest_ok)

def breakout_retest_hold(candles, level, direction):
    """Breakout entry only on CLOSE beyond level + retest that holds.
    Wick-break alone = likely sweep/trap, never chase it."""
    if len(candles) < 3: return False
    closes = [c.close for c in candles[-4:]]
    if direction == "BUY":  # breakout above resistance, retest holds above
        return closes[0] > level and min(closes[1:]) >= level - 0.01 and closes[-1] > level \
            and any(c.low <= level * 1.001 for c in candles[-3:])
    return closes[0] < level and max(closes[1:]) <= level + 0.01 and closes[-1] < level \
        and any(c.high >= level * 0.999 for c in candles[-3:])
