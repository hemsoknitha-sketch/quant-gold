from __future__ import annotations
from .models import Candle

def ema(values, period):
    if not values: return []
    k = 2 / (period + 1); out = [values[0]]
    for v in values[1:]: out.append(v * k + out[-1] * (1 - k))
    return out

def atr(candles, period=14):
    if len(candles) < 2: return 0.0
    trs = []
    for i in range(1, len(candles)):
        c, p = candles[i], candles[i-1]
        trs.append(max(c.high-c.low, abs(c.high-p.close), abs(c.low-p.close)))
    trs = trs[-period:]
    return sum(trs) / len(trs) if trs else 0.0

def swings(candles, left=2, right=2):
    """Return (swing_highs, swing_lows) as [(index, price)]."""
    highs, lows = [], []
    for i in range(left, len(candles) - right):
        window = candles[i-left:i+right+1]
        if candles[i].high == max(c.high for c in window): highs.append((i, candles[i].high))
        if candles[i].low == min(c.low for c in window): lows.append((i, candles[i].low))
    return highs, lows

def displacement(candle: Candle, atr_value: float, mult=1.5) -> bool:
    """Large-body impulsive candle (institutional displacement)."""
    if atr_value <= 0: return False
    body = abs(candle.close - candle.open)
    return body >= mult * atr_value and body >= 0.6 * (candle.high - candle.low or 1e-9)
