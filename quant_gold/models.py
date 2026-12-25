from __future__ import annotations
from dataclasses import dataclass, field, asdict
from typing import Optional

@dataclass
class Candle:
    ts: float; open: float; high: float; low: float; close: float; volume: float = 0.0

@dataclass
class Signal:
    direction: str            # BUY / SELL
    entry: float; sl: float; tp: float
    score: float; features: dict = field(default_factory=dict)
    reasons: list = field(default_factory=list)
    timeframe_bias: dict = field(default_factory=dict)
    @property
    def sl_distance(self): return abs(self.entry - self.sl)
    @property
    def rr(self): return abs(self.tp - self.entry) / self.sl_distance if self.sl_distance else 0.0
    def to_dict(self): return asdict(self)

@dataclass
class Position:
    deal_id: str; direction: str; size: float; entry: float
    sl: Optional[float] = None; tp: Optional[float] = None
    profit: float = 0.0; opened_ts: float = 0.0; epic: str = "GOLD"
    initial_sl_distance: float = 0.0
    def __post_init__(self):
        if not self.initial_sl_distance and self.sl:
            self.initial_sl_distance = abs(self.entry - self.sl)
    @property
    def sl_distance(self): return abs(self.entry - self.sl) if self.sl else 0.0
    def r_multiple(self, price: float) -> float:
        dist = self.initial_sl_distance or self.sl_distance
        if not dist: return 0.0
        move = (price - self.entry) if self.direction == "BUY" else (self.entry - price)
        return move / dist
