"""ICT / SMC detection: BOS, CHoCH, liquidity sweep, FVG, POI/order block,
liquidity clusters (equal highs/lows = stop pools)."""
from __future__ import annotations
from .indicators import swings, displacement, atr

def structure(candles):
    """BOS/CHoCH from swing breaks. Returns dict with trend + last event."""
    highs, lows = swings(candles)
    if len(highs) < 2 or len(lows) < 2 or not candles:
        return {"trend": "neutral", "event": None}
    hh = highs[-1][1] > highs[-2][1]; hl = lows[-1][1] > lows[-2][1]
    lh = highs[-1][1] < highs[-2][1]; ll = lows[-1][1] < lows[-2][1]
    trend = "bullish" if (hh and hl) else "bearish" if (lh and ll) else "neutral"
    last = candles[-1]; event = None
    if last.close > highs[-1][1]:
        event = "BOS_bullish" if trend == "bullish" else "CHoCH_bullish"
    elif last.close < lows[-1][1]:
        event = "BOS_bearish" if trend == "bearish" else "CHoCH_bearish"
    return {"trend": trend, "event": event,
            "last_high": highs[-1][1], "last_low": lows[-1][1]}

def liquidity_sweep(candles, lookback=30):
    """Wick beyond a prior swing extreme, close back inside = stop hunt / sweep.
    Returns 'sweep_low' (bullish), 'sweep_high' (bearish) or None, with level."""
    if len(candles) < 6: return None
    prior, last = candles[-lookback-1:-1], candles[-1]
    if not prior: return None
    prior_low, prior_high = min(c.low for c in prior), max(c.high for c in prior)
    if last.low < prior_low and last.close > prior_low:
        return {"type": "sweep_low", "level": prior_low, "wick": last.low}
    if last.high > prior_high and last.close < prior_high:
        return {"type": "sweep_high", "level": prior_high, "wick": last.high}
    return None

def fair_value_gaps(candles):
    """3-candle FVGs not yet filled. Bullish: low[i] > high[i-2]."""
    gaps = []
    for i in range(2, len(candles)):
        a, c = candles[i-2], candles[i]
        if c.low > a.high:
            gaps.append({"type": "bullish", "top": c.low, "bottom": a.high, "index": i})
        elif c.high < a.low:
            gaps.append({"type": "bearish", "top": a.low, "bottom": c.high, "index": i})
    # drop filled gaps (price traded through after formation)
    open_gaps = []
    for g in gaps:
        after = candles[g["index"]+1:]
        filled = any((x.low <= g["bottom"]) if g["type"] == "bullish" else (x.high >= g["top"]) for x in after)
        if not filled: open_gaps.append(g)
    return open_gaps

def order_block(candles):
    """Last opposing candle before a displacement move = POI / order block."""
    a = atr(candles)
    for i in range(len(candles) - 1, 0, -1):
        if displacement(candles[i], a):
            prev = candles[i-1]
            bullish_move = candles[i].close > candles[i].open
            if bullish_move and prev.close < prev.open:
                return {"type": "bullish", "top": prev.high, "bottom": prev.low, "index": i-1}
            if not bullish_move and prev.close > prev.open:
                return {"type": "bearish", "top": prev.high, "bottom": prev.low, "index": i-1}
    return None

def liquidity_clusters(candles, tolerance_atr=0.15):
    """Equal highs/lows within tolerance = clustered stops (buy/sell liquidity).
    Returns {'buy_side': [levels], 'sell_side': [levels]} sorted."""
    highs, lows = swings(candles)
    tol = max(atr(candles) * tolerance_atr, 1e-9)
    def cluster(points):
        levels = sorted(p for _, p in points); out = []
        for p in levels:
            if out and abs(p - out[-1][-1]) <= tol: out[-1].append(p)
            else: out.append([p])
        return [sum(g)/len(g) for g in out if len(g) >= 2]
    return {"buy_side": cluster(highs), "sell_side": cluster(lows)}

def sl_beyond_cluster(direction, entry, candles, buffer_atr=0.35):
    """SL beyond the nearest opposing liquidity cluster + ATR buffer.
    NOTE: this reduces stop-hunt probability; it does NOT make SL unreachable.
    Wide SL => position size must shrink (see risk.position_size)."""
    a = atr(candles); buf = buffer_atr * a
    clusters = liquidity_clusters(candles)
    highs, lows = swings(candles)
    if direction == "BUY":
        candidates = [x for x in clusters["sell_side"] if x < entry]
        base = max(candidates) if candidates else (min(p for _, p in lows) if lows else entry - 2*a)
        return base - buf
    candidates = [x for x in clusters["buy_side"] if x > entry]
    base = min(candidates) if candidates else (max(p for _, p in highs) if highs else entry + 2*a)
    return base + buf
