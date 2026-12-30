"""Paper mode: synthetic-but-structured gold feed, NO credentials needed.
Generates trending multi-TF candles with pullbacks/sweeps so the full pipeline
(strategy -> RAM pending -> fill -> trailing -> report) can be smoke-tested."""
from __future__ import annotations
import math, random, time
from .models import Candle, Position

def synthetic_candles(n=160, start_price=2650.0, drift=0.35, vol=1.6, seed=7, tf_seconds=300):
    rng = random.Random(seed); price = start_price; out = []
    t0 = time.time() - n * tf_seconds
    for i in range(n):
        wave = math.sin(i / 9.0) * vol * 0.8
        open_ = price
        close = price + drift + wave * 0.25 + rng.uniform(-vol, vol) * 0.55
        high = max(open_, close) + rng.uniform(0.1, vol * 0.7)
        low = min(open_, close) - rng.uniform(0.1, vol * 0.7)
        # occasional liquidity sweep wick
        if i % 37 == 36: low -= vol * 1.4
        out.append(Candle(t0 + i * tf_seconds, round(open_,2), round(high,2),
                          round(low,2), round(close,2), rng.uniform(10, 100)))
        price = close
    return out

def synthetic_multi_tf():
    base = synthetic_candles(400, drift=0.30, seed=11, tf_seconds=300)
    def agg(candles, k, tf):
        out = []
        for i in range(0, len(candles) - k + 1, k):
            g = candles[i:i+k]
            out.append(Candle(g[0].ts, g[0].open, max(c.high for c in g),
                              min(c.low for c in g), g[-1].close, sum(c.volume for c in g)))
        return out
    return {"M5": base[-160:], "M15": agg(base, 3, 900), "H1": agg(base, 12, 3600),
            "H4": synthetic_candles(120, drift=1.4, vol=5.0, seed=3, tf_seconds=14400),
            "D1": synthetic_candles(90, drift=4.0, vol=14.0, seed=5, tf_seconds=86400)}

class PaperBroker:
    """Simulated fills with spread+slippage. Server-side SL/TP simulated here."""
    def __init__(self, equity=10000.0, spread=0.35, slippage=0.08):
        self.equity = equity; self.spread = spread; self.slippage = slippage
        self.positions: list[Position] = []; self.closed = []; self._n = 0
    def open(self, sig, size, price):
        self._n += 1
        fill = price + self.spread/2 + self.slippage if sig.direction == "BUY" \
            else price - self.spread/2 - self.slippage
        p = Position(f"PAPER-{self._n}", sig.direction, size, round(fill,2),
                     sig.sl, sig.tp, 0.0, time.time())
        self.positions.append(p); return p
    def update(self, price):
        """Mark to market; trailing parity with live: BE+ at 1R, then trail SL
        behind price by 0.7R; close on SL/TP (gap through = fill at price)."""
        for p in self.positions:
            r_dist = abs(p.entry - p.sl) if p.sl else 0
            if r_dist:
                move = (price - p.entry) if p.direction == "BUY" else (p.entry - price)
                if move >= r_dist:  # >=1R: lock breakeven+ and trail
                    if p.direction == "BUY":
                        p.sl = max(p.sl, p.entry + 0.05 * r_dist, price - 0.7 * r_dist)
                    else:
                        p.sl = min(p.sl, p.entry - 0.05 * r_dist, price + 0.7 * r_dist)
        still = []
        for p in self.positions:
            move = (price - p.entry) if p.direction == "BUY" else (p.entry - price)
            p.profit = round(move * p.size, 2)
            hit_sl = p.sl and ((price <= p.sl) if p.direction == "BUY" else (price >= p.sl))
            hit_tp = p.tp and ((price >= p.tp) if p.direction == "BUY" else (price <= p.tp))
            if hit_sl or hit_tp:
                exit_p = price  # gap/slippage honest fill
                pnl = round(((exit_p - p.entry) if p.direction == "BUY" else (p.entry - exit_p)) * p.size, 2)
                self.equity += pnl
                self.closed.append({**p.__dict__, "exit_price": exit_p, "pnl": pnl,
                                    "r": round(p.r_multiple(exit_p), 3), "closed_ts": time.time()})
            else: still.append(p)
        self.positions = still
        return self.closed
