"""Risk engine. Core law: size = risk_amount / SL_distance.
A wider SL (beyond liquidity) MUST mean a smaller position, so $ risk is fixed.
If even minimum size risks more than the cap, the trade is SKIPPED."""
from __future__ import annotations
import math

def position_size(equity, risk_pct, sl_distance, min_size=0.01, size_step=0.01,
                  contract_value_per_unit=1.0, max_size=None):
    """Gold on Capital.com: size in lots/units where P&L ~= size * price_move
    (verify against /markets/GOLD dealing rules at startup). Returns 0.0 = skip."""
    if equity <= 0 or sl_distance <= 0: return 0.0
    risk_amount = equity * risk_pct / 100.0
    raw = risk_amount / (sl_distance * contract_value_per_unit)
    stepped = math.floor(raw / size_step) * size_step
    if stepped < min_size:
        # min size would risk more than cap -> skip, never round up into excess risk
        if min_size * sl_distance * contract_value_per_unit > risk_amount:
            return 0.0
        return min_size
    if max_size: stepped = min(stepped, max_size)
    return round(stepped, 8)

def risk_amount_of(size, sl_distance, contract_value_per_unit=1.0):
    return size * sl_distance * contract_value_per_unit

class KillSwitch:
    def __init__(self, daily_loss_pct, equity_start):
        self.limit = equity_start * daily_loss_pct / 100.0
        self.realized_today = 0.0; self.consecutive_losses = 0; self.cooldown_until = 0.0
        self._day = None
    def _roll_day(self, ts):
        from datetime import datetime, timezone
        day = datetime.fromtimestamp(ts, timezone.utc).date()
        if self._day != day:
            self._day = day; self.realized_today = 0.0  # daily limit resets each UTC day
    def record(self, pnl, ts, cooldown_after=3, cooldown_minutes=60):
        self._roll_day(ts)
        self.realized_today += pnl
        self.consecutive_losses = self.consecutive_losses + 1 if pnl < 0 else 0
        if self.consecutive_losses >= cooldown_after:
            self.cooldown_until = ts + cooldown_minutes * 60
            self.consecutive_losses = 0
    def blocked(self, ts):
        self._roll_day(ts)
        if self.realized_today <= -self.limit: return True, "daily loss kill-switch"
        if ts < self.cooldown_until: return True, "loss cooldown"
        return False, ""

def pyramid_allowed(existing_positions, price, new_risk_amount, total_risk_cap_amount,
                    min_profit_usd=2.0, min_r=0.5):
    """Pyramid ONLY if prior trade is risk-free: profit > $2 AND >=0.5R AND
    SL at/above breakeven (BUY) / at/below breakeven (SELL). $2 alone is NOT enough."""
    if not existing_positions: return True, "first position"
    open_risk = sum(risk_amount_of(p.size, p.sl_distance) for p in existing_positions
                    if (p.direction == "BUY" and (p.sl or 0) < p.entry)
                    or (p.direction == "SELL" and (p.sl or 1e18) > p.entry))
    if open_risk + new_risk_amount > total_risk_cap_amount:
        return False, "total open risk cap"
    for p in existing_positions:
        be_ok = (p.sl is not None and p.sl >= p.entry) if p.direction == "BUY" \
            else (p.sl is not None and p.sl <= p.entry)
        if not (p.profit > min_profit_usd and p.r_multiple(price) >= min_r and be_ok):
            return False, f"prior {p.deal_id} not risk-free (profit={p.profit:.2f}, R={p.r_multiple(price):.2f}, BE={be_ok})"
    return True, "risk-free pyramid"

def trailing_sl(direction, price, current_sl, atr_value, trail_mult=1.2,
                entry=None, r_now=0.0):
    """Chandelier/ATR trailing + profit-lock steps. SL only ever moves in favour."""
    if atr_value <= 0: return current_sl
    candidate = price - trail_mult * atr_value if direction == "BUY" else price + trail_mult * atr_value
    if entry is not None:  # profit-lock ladder
        if r_now >= 2.0:
            lock = entry + (price - entry) * 0.5 if direction == "BUY" else entry - (entry - price) * 0.5
            candidate = max(candidate, lock) if direction == "BUY" else min(candidate, lock)
        elif r_now >= 1.0:  # breakeven+ after TP1 zone
            candidate = max(candidate, entry) if direction == "BUY" else min(candidate, entry)
    if current_sl is None: return candidate
    return max(current_sl, candidate) if direction == "BUY" else min(current_sl, candidate)
