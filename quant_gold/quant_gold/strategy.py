"""Top-down AI-scored scalping:
D1/H4/H1 = direction (HTF bias) -> M15 = path/pullback -> M5 = precise trigger.
Lightweight 'AI': feature scoring with online-learned weights (RAM, <250MB total).
No LLM / heavy ML on a 1GB VPS."""
from __future__ import annotations
import math
from datetime import datetime, timezone
from .indicators import ema, atr, displacement
from . import smc
from .models import Signal

DEFAULT_WEIGHTS = {"htf_bias": 1.2, "sweep": 1.0, "bos": 0.8, "choch": 0.7,
                   "fvg": 0.7, "poi": 0.7, "displacement": 0.6, "session": 0.4,
                   "spread_ok": 0.4, "atr_regime": 0.3, "m15_aligned": 0.6, "report_confluence": 0.4}

_bias_cache = {}
def tf_bias(candles):
    if len(candles) < 30: return "neutral"
    key = (len(candles), candles[-1].ts, candles[-1].close)
    if key in _bias_cache: return _bias_cache[key]
    result = _tf_bias_uncached(candles)
    if len(_bias_cache) > 50000: _bias_cache.clear()
    _bias_cache[key] = result
    return result

def _tf_bias_uncached(candles):
    closes = [c.close for c in candles]
    fast, slow = ema(closes, 20)[-1], ema(closes, 50)[-1] if len(closes) >= 50 else ema(closes, 20)[0]
    st = smc.structure(candles)["trend"]
    if fast > slow and st != "bearish": return "bullish"
    if fast < slow and st != "bullish": return "bearish"
    return "neutral"

def htf_direction(d1, h4, h1):
    biases = {"D1": tf_bias(d1), "H4": tf_bias(h4), "H1": tf_bias(h1)}
    bull = sum(1 for v in biases.values() if v == "bullish")
    bear = sum(1 for v in biases.values() if v == "bearish")
    # ICT top-down: D1+H4 set direction; H1 against = pullback (entry zone),
    # not a veto. 2-of-3 with third neutral also counts. D1 vs H4 conflict = no trade.
    if biases["D1"] == biases["H4"] == "bullish": direction = "BUY"
    elif biases["D1"] == biases["H4"] == "bearish": direction = "SELL"
    elif bull >= 2 and bear == 0: direction = "BUY"
    elif bear >= 2 and bull == 0: direction = "SELL"
    else: direction = None
    return direction, biases

def in_session(now_utc: datetime, windows) -> bool:
    return any(s <= now_utc.hour < e for s, e in windows)

def in_news_blackout(now_utc: datetime, blackouts) -> bool:
    for start, end in blackouts:
        s = datetime.fromisoformat(start).replace(tzinfo=timezone.utc)
        e = datetime.fromisoformat(end).replace(tzinfo=timezone.utc)
        if s <= now_utc <= e: return True
    return False

def score_features(features: dict, weights: dict) -> float:
    """Logistic squash of weighted features -> 0..1."""
    z = -1.2 + sum(weights.get(k, 0.0) * (1.0 if v is True else 0.0) for k, v in features.items())
    return 1.0 / (1.0 + math.exp(-z))

def evaluate(cfg, candles: dict, spread: float, now_utc=None, weights=None,
             report_levels=None, client_long_pct=None):
    """candles: {'D1':[], 'H4':[], 'H1':[], 'M15':[], 'M5':[]}. Returns Signal|None + reason."""
    now_utc = now_utc or datetime.now(timezone.utc)
    weights = weights or DEFAULT_WEIGHTS
    if in_news_blackout(now_utc, cfg.news_blackout_utc): return None, "news blackout"
    if now_utc.date().isoformat() in getattr(cfg, "fundamental_blackout_dates", []):
        return None, "fundamental/central-bank day blackout (technicals less relevant, report guide p30)"
    if spread > cfg.max_spread: return None, f"spread {spread:.2f} > cap {cfg.max_spread}"
    direction, biases = htf_direction(candles["D1"], candles["H4"], candles["H1"])
    if not direction: return None, f"no HTF consensus {biases}"
    m15, m5 = candles["M15"], candles["M5"]
    if len(m5) < 30 or len(m15) < 30: return None, "not enough candles"
    want = "bullish" if direction == "BUY" else "bearish"
    m15_aligned = tf_bias(m15) in (want, "neutral")
    if not m15_aligned: return None, "M15 path against HTF"
    price = m5[-1].close; a5 = atr(m5)
    if a5 <= 0: return None, "ATR zero"
    sweep = smc.liquidity_sweep(m5)
    sweep_ok = bool(sweep and ((direction == "BUY" and sweep["type"] == "sweep_low")
                               or (direction == "SELL" and sweep["type"] == "sweep_high")))
    st5 = smc.structure(m5); event = st5.get("event") or ""
    bos_ok = event == f"BOS_{want}"; choch_ok = event == f"CHoCH_{want}"
    gaps = [g for g in smc.fair_value_gaps(m5) if g["type"] == want]
    # entry must retrace into/near POI or FVG — never chase displacement
    near_fvg = any(g["bottom"] - a5 <= price <= g["top"] + a5 for g in gaps)
    ob = smc.order_block(m5)
    near_poi = bool(ob and ob["type"] == want and ob["bottom"] - a5 <= price <= ob["top"] + a5)
    if displacement(m5[-1], a5) and not (near_fvg or near_poi):
        return None, "displacement without retrace to POI/FVG (no chasing)"
    if not (sweep_ok or bos_ok or choch_ok):
        return None, "no M5 trigger (sweep/BOS/CHoCH)"
    if not (near_fvg or near_poi or sweep_ok):
        return None, "price not at POI/FVG"
    from .report_levels import confluence, sentiment_filter, significant_reversal
    retest_ok = near_fvg or near_poi
    sig_rev = significant_reversal(sweep_ok, any(displacement(c, a5) for c in m5[-3:]),
                                   bos_ok or choch_ok, retest_ok)
    ok_sent, why_sent = sentiment_filter(direction, client_long_pct,
                                         getattr(cfg, "crowded_pct", 75), sig_rev)
    if not ok_sent: return None, why_sent
    features = {"htf_bias": True, "sweep": sweep_ok, "bos": bos_ok, "choch": choch_ok,
                "fvg": near_fvg, "poi": near_poi,
                "displacement": displacement(m5[-1], a5) or any(displacement(c, a5) for c in m5[-3:]),
                "session": in_session(now_utc, cfg.sessions_utc),
                "spread_ok": spread <= cfg.max_spread,
                "atr_regime": 0.5 <= a5 <= 8.0, "m15_aligned": m15_aligned,
                "report_confluence": confluence(report_levels, price, direction, a5),
                "client_long_pct": client_long_pct}
    if not features["session"]: return None, "outside session window"
    score = score_features(features, weights)
    if score < cfg.min_score: return None, f"score {score:.2f} < {cfg.min_score}"
    entry = price
    sl = smc.sl_beyond_cluster(direction, entry, m5, cfg.sl_buffer_atr)
    sl_dist = abs(entry - sl)
    if sl_dist < 0.5 * a5:  # too tight = inside noise; widen to 0.5 ATR min
        sl = entry - 0.5 * a5 if direction == "BUY" else entry + 0.5 * a5
        sl_dist = abs(entry - sl)
    tp = price + cfg.tp_rr * sl_dist if direction == "BUY" else price - cfg.tp_rr * sl_dist
    sig = Signal(direction, round(entry, 2), round(sl, 2), round(tp, 2), round(score, 4),
                 features, [k for k, v in features.items() if v], biases)
    if sig.rr < cfg.min_rr: return None, f"RR {sig.rr:.2f} < {cfg.min_rr}"
    return sig, "ok"


def evaluate_m15(cfg, m15, spread, now_utc=None, client_long_pct=None):
    """M15 engine validated on 12k real M15 candles (~125d) 2026-12-25:
    Donchian breakout PF 1.45/1.21, trend pullback PF 1.08/1.22 (train/test).
    ICT M5 engine had no edge; this replaces it as primary signal source."""
    now_utc = now_utc or datetime.now(timezone.utc)
    if spread > cfg.max_spread: return None, f"spread {spread:.2f} > cap {cfg.max_spread}"
    if len(m15) < 220: return None, "not enough M15 candles"
    if not in_session(now_utc, cfg.sessions_utc): return None, "outside session window"
    if in_news_blackout(now_utc, cfg.news_blackout_utc): return None, "news blackout"
    closes = [c.close for c in m15]
    e20, e50, e200 = ema(closes, 20), ema(closes, 50), ema(closes, 200)
    price, prev = closes[-1], closes[-2]
    a = atr(m15[-60:]) or 1.0
    from .report_levels import sentiment_filter
    def make(direction, sl_dist, rr, setup):
        ok, why = sentiment_filter(direction, client_long_pct,
                                   getattr(cfg, "crowded_pct", 75), False)
        if not ok: return None, why
        sl = price - sl_dist if direction == "BUY" else price + sl_dist
        tp = price + rr * sl_dist if direction == "BUY" else price - rr * sl_dist
        return Signal(direction, round(price, 2), round(sl, 2), round(tp, 2), 0.85,
                      {setup: True}, [setup, "m15_engine"], {}), "ok"
    window = m15[-49:-1]
    if price > max(c.high for c in window) and e50[-1] > e200[-1]:
        return make("BUY", max(1.5 * a, 2.5), 2.5, "donchian_breakout")
    if price < min(c.low for c in window) and e50[-1] < e200[-1]:
        return make("SELL", max(1.5 * a, 2.5), 2.5, "donchian_breakout")
    if e50[-1] > e200[-1] and prev < e20[-2] and price > e20[-1]:
        return make("BUY", max(1.2 * a, 2.0), 2.0, "trend_pullback")
    if e50[-1] < e200[-1] and prev > e20[-2] and price < e20[-1]:
        return make("SELL", max(1.2 * a, 2.0), 2.0, "trend_pullback")
    return None, "no M15 setup"
