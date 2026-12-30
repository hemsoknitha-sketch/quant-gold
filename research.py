"""Alternative setup research on real M5 CSV. Same costs/sizing/trailing as
main backtest. Purpose: find whether ANY simple setup has edge on this data
before redesigning the live strategy. Overfit warning applies."""
from __future__ import annotations
from .indicators import ema, atr
from .models import Signal
from .paper import PaperBroker
from . import risk
from .reports import summarize

def _run(cfg, m5, name, signal_fn, spread=0.50, slippage=0.10, equity=795.04):
    broker = PaperBroker(equity, spread, slippage)
    kill = risk.KillSwitch(cfg.daily_loss_pct, equity)
    split = int(len(m5) * 0.6)
    results = {"train": [], "test": []}
    closes = [c.close for c in m5]
    ema20, ema50 = ema(closes, 20), ema(closes, 50)
    ema200 = ema(closes, 200) if len(closes) > 200 else ema(closes, 50)
    for i in range(320, len(m5)):
        price = m5[i].close
        before = len(broker.closed)
        broker.update(price)
        for t in broker.closed[before:]:
            phase = "train" if i < split else "test"
            results[phase].append(t); kill.record(t["pnl"], m5[i].ts)
        blocked, _ = kill.blocked(m5[i].ts)
        if blocked or broker.positions: continue
        sig = signal_fn(i, m5, ema20, ema50, ema200)
        if not sig: continue
        size = risk.position_size(broker.equity, cfg.risk_per_trade_pct, sig.sl_distance,
                                  min_size=cfg.min_entry_size, max_size=cfg.max_entry_size)
        if size <= 0: continue
        broker.open(sig, size, price)
    return {"setup": name, "train": summarize(results["train"]),
            "test": summarize(results["test"])}

def _sig(direction, price, sl_dist, rr=2.0):
    if direction == "BUY":
        return Signal("BUY", price, price - sl_dist, price + rr * sl_dist, 0.9, {}, ["research"])
    return Signal("SELL", price, price + sl_dist, price - rr * sl_dist, 0.9, {}, ["research"])

def trend_pullback(i, m5, e20, e50, e200):
    """H1-ish trend (EMA50 vs EMA200 on M5) + pullback to EMA20 + resume candle."""
    price, prev = m5[i].close, m5[i-1].close
    a = atr(m5[max(0, i-60):i]) or 1.0
    if e50[i] > e200[i] and prev < e20[i-1] and price > e20[i]:
        return _sig("BUY", price, max(1.2 * a, 2.0))
    if e50[i] < e200[i] and prev > e20[i-1] and price < e20[i]:
        return _sig("SELL", price, max(1.2 * a, 2.0))
    return None

def donchian_breakout(i, m5, e20, e50, e200, n=48):
    """Break of prior 48-candle (4h) high/low with trend filter."""
    price = m5[i].close
    window = m5[i-n:i]
    a = atr(m5[max(0, i-60):i]) or 1.0
    if price > max(c.high for c in window) and e50[i] > e200[i]:
        return _sig("BUY", price, max(1.5 * a, 2.5), rr=2.5)
    if price < min(c.low for c in window) and e50[i] < e200[i]:
        return _sig("SELL", price, max(1.5 * a, 2.5), rr=2.5)
    return None

def mean_reversion(i, m5, e20, e50, e200):
    """Fade 2.5 ATR stretch from EMA50 back toward mean, TP 1.2R."""
    price = m5[i].close
    a = atr(m5[max(0, i-60):i]) or 1.0
    stretch = price - e50[i]
    if stretch < -2.5 * a:
        return _sig("BUY", price, max(1.0 * a, 1.5), rr=1.2)
    if stretch > 2.5 * a:
        return _sig("SELL", price, max(1.0 * a, 1.5), rr=1.2)
    return None

def run_research(cfg, m5):
    return [_run(cfg, m5, name, fn) for name, fn in
            (("trend_pullback", trend_pullback),
             ("donchian_breakout", donchian_breakout),
             ("mean_reversion", mean_reversion))]
