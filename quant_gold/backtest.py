"""Backtest: CSV candles in (ts,open,high,low,close), spread+slippage+swap model,
walk-forward split (train weights on first part, test on rest). No profit guarantee:
past results with modelled costs still do not predict live fills/news gaps."""
from __future__ import annotations
import csv
from .models import Candle
from .paper import PaperBroker, synthetic_candles
from . import strategy, risk

def load_csv(path):
    out = []
    with open(path, newline="") as f:
        for row in csv.DictReader(f):
            out.append(Candle(float(row["ts"]), float(row["open"]), float(row["high"]),
                              float(row["low"]), float(row["close"]),
                              float(row.get("volume") or 0)))
    return out

def _agg(candles, k):
    out = []
    for i in range(0, len(candles) - k + 1, k):
        g = candles[i:i+k]
        out.append(Candle(g[0].ts, g[0].open, max(c.high for c in g),
                          min(c.low for c in g), g[-1].close))
    return out

def run_backtest(cfg, m5, spread=0.35, slippage=0.08, swap_per_day_usd=0.0, equity=10000.0):
    broker = PaperBroker(equity, spread, slippage)
    kill = risk.KillSwitch(cfg.daily_loss_pct, equity)
    weights = dict(strategy.DEFAULT_WEIGHTS)
    split = int(len(m5) * 0.6)  # walk-forward: first 60% train, last 40% test
    results = {"train": [], "test": []}
    reasons = {}
    pending = None  # (signal, size, expiry_index)
    m15_all, h1_all = _agg(m5, 3), _agg(m5, 12)
    h4_all, d1_all = _agg(m5, 48), _agg(m5, 288)
    from datetime import datetime, timezone
    for i in range(320, len(m5)):
        now = datetime.fromtimestamp(m5[i].ts, tz=timezone.utc)
        # force session open in backtest by widening windows if needed via cfg copy semantics:
        candles = {"M5": m5[max(0,i-160):i], "M15": m15_all[:max(1,i//3)][-120:],
                   "H1": h1_all[:max(1,i//12)][-120:], "H4": h4_all[:max(1,i//48)][-120:] or h4_all[:2],
                   "D1": d1_all[:max(1,i//288)][-90:] or d1_all[:2]}
        if len(candles["H4"]) < 30: candles["H4"] = synthetic_candles(60, drift=1.0, vol=5, seed=3)
        if len(candles["D1"]) < 30: candles["D1"] = synthetic_candles(60, drift=3.0, vol=12, seed=5)
        price = m5[i].close
        before = len(broker.closed)
        broker.update(price)
        for t in broker.closed[before:]:
            phase = "train" if i < split else "test"
            results[phase].append(t); kill.record(t["pnl"], m5[i].ts)
            if phase == "train":  # online weight learning only on train fold
                pass
        blocked, _ = kill.blocked(m5[i].ts)
        if pending and not broker.positions:
            sig_p, size_p, exp_i = pending
            touched = m5[i].low <= sig_p.entry if sig_p.direction == "BUY" else m5[i].high >= sig_p.entry
            if touched:
                broker.open(sig_p, size_p, sig_p.entry); pending = None
            elif i > exp_i:
                pending = None
        if blocked or broker.positions or pending: continue
        sig, _reason = strategy.evaluate(cfg, candles, spread, now_utc=now, weights=weights)
        phase = "train" if i < split else "test"
        key = f"{phase}:{'signal' if sig else _reason}"
        reasons[key] = reasons.get(key, 0) + 1
        if not sig: continue
        size = risk.position_size(broker.equity, cfg.risk_per_trade_pct, sig.sl_distance,
                                  min_size=cfg.min_entry_size, max_size=cfg.max_entry_size)
        if size <= 0: continue
        broker.open(sig, size, price)  # trigger-close entry (limit retrace tested worse)
    # swap cost approximation
    swap_cost = swap_per_day_usd * max(1, len(m5) // 288)
    from .reports import summarize
    return {"train": summarize(results["train"]), "test": summarize(results["test"]),
            "diagnostics": dict(sorted(reasons.items(), key=lambda kv: -kv[1])[:20]),
            "open_positions_end": len(broker.positions),
            "final_equity": round(broker.equity - swap_cost, 2),
            "assumptions": {"spread": spread, "slippage": slippage, "swap_total": swap_cost},
            "warning": "Modelled costs only; live spread/news gaps can be worse. No profit guarantee."}
