"""Daily/weekly reports from SQLite (+ Capital history reconciliation note).
Honest: spread/slippage/swap/news gaps cannot be 'beaten' — only filtered/managed."""
from __future__ import annotations
import json, time
from collections import defaultdict

def summarize(trades):
    closed = [t for t in trades if t.get("pnl") is not None]
    if not closed: return {"trades": 0}
    wins = [t for t in closed if t["pnl"] > 0]; losses = [t for t in closed if t["pnl"] <= 0]
    gross_w = sum(t["pnl"] for t in wins); gross_l = abs(sum(t["pnl"] for t in losses))
    equity, peak, max_dd = 0.0, 0.0, 0.0
    for t in sorted(closed, key=lambda x: x.get("closed_ts") or 0):
        equity += t["pnl"]; peak = max(peak, equity); max_dd = max(max_dd, peak - equity)
    by_session, by_feature = defaultdict(float), defaultdict(lambda: [0, 0])
    for t in closed:
        by_session[t.get("session") or "?"] += t["pnl"]
        feats = t.get("features")
        if isinstance(feats, str):
            try: feats = json.loads(feats)
            except Exception: feats = {}
        for f, v in (feats or {}).items():
            if v:
                by_feature[f][0] += 1 if t["pnl"] > 0 else 0
                by_feature[f][1] += 1
    n = len(closed)
    return {"trades": n, "winrate_pct": round(100*len(wins)/n, 1),
            "net_pnl": round(sum(t["pnl"] for t in closed), 2),
            "avg_r": round(sum(t.get("r") or 0 for t in closed)/n, 3),
            "expectancy_usd": round(sum(t["pnl"] for t in closed)/n, 2),
            "profit_factor": round(gross_w/gross_l, 2) if gross_l else None,
            "max_drawdown_usd": round(max_dd, 2),
            "by_session": {k: round(v, 2) for k, v in by_session.items()},
            "feature_winrate": {k: f"{w}/{tot}" for k, (w, tot) in by_feature.items()}}

def report_text(storage, days=1):
    since = time.time() - days * 86400
    s = summarize(storage.trades(since))
    lines = [f"📊 quant-gold report ({days}d)"]
    for k, v in s.items(): lines.append(f"- {k}: {v}")
    lines.append("Note: reconcile vs Capital /history/transactions weekly; "
                 "spread/slippage/swap are costs to manage, not tricks that can be beaten.")
    return "\n".join(lines)
