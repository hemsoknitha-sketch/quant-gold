from __future__ import annotations
import json, os
from dataclasses import dataclass, field

def _load_dotenv(path=".env"):
    if os.path.exists(path):
        for line in open(path, encoding="utf-8"):
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))

@dataclass
class Config:
    env: str = "demo"                     # demo | live
    executor_role: str = "monitor"        # executor | monitor  (only VPS = executor)
    epic: str = "GOLD"
    risk_per_trade_pct: float = 1.0       # % equity per trade
    daily_loss_pct: float = 2.0           # kill-switch
    max_total_risk_pct: float = 2.0
    max_positions: int = 5
    min_entry_size: float = 0.5          # oz per position floor (user rule 2026-12-25)
    max_entry_size: float = 1.0          # oz cap per position; growth via pyramid adds
    min_score: float = 0.62
    max_spread: float = 0.60              # USD on gold; tune from demo data
    min_rr: float = 1.5
    sl_buffer_atr: float = 0.35           # buffer beyond liquidity cluster
    tp_rr: float = 2.0
    partial_tp_r: float = 1.0
    partial_fraction: float = 0.5
    trail_atr_mult: float = 1.2
    time_stop_minutes: int = 90
    cooldown_after_losses: int = 3
    cooldown_minutes: int = 60
    pyramid_min_profit_usd: float = 2.0
    pyramid_min_r: float = 0.5
    # UTC session windows [start_hour, end_hour): London, NY, overlap emphasis
    sessions_utc: list = field(default_factory=lambda: [[7, 11], [12, 21]])
    news_blackout_utc: list = field(default_factory=list)  # [["2026-01-01T13:30","2026-01-01T14:00"]]
    db_path: str = "quant_gold.db"
    poll_seconds: float = 1.0
    engine: str = "m15"                  # m15 (validated) | ict (no edge on real data)
    hybrid_working_orders: bool = True   # place server-side LIMIT when price nears entry
    hybrid_arm_r: float = 0.5            # place WO when distance <= 0.5R from entry
    hybrid_cancel_r: float = 1.5         # cancel WO if price runs 1.5R away
    report_levels_path: str = "report_levels.json"  # manually entered, staleness-guarded
    report_max_age_hours: float = 24.0
    crowded_pct: float = 75.0
    fundamental_blackout_dates: list = field(default_factory=list)  # ["2026-01-28"] FOMC/CPI days

    @classmethod
    def load(cls, json_path="config.json"):
        _load_dotenv()
        cfg = cls()
        if os.path.exists(json_path):
            with open(json_path, encoding="utf-8") as fh:
                data = json.load(fh)
            for k, v in data.items():
                if hasattr(cfg, k): setattr(cfg, k, v)
        cfg.env = os.environ.get("CAPITAL_ENV", cfg.env).lower()
        cfg.executor_role = os.environ.get("EXECUTOR_ROLE", cfg.executor_role).lower()
        return cfg

    def assert_can_trade(self, mode: str):
        """Fail-safe gates. Returns (ok, reason)."""
        if mode == "paper": return True, "paper"
        if self.executor_role != "executor":
            return False, "EXECUTOR_ROLE != executor (Local is monitor/paper only; VPS is the single executor)"
        if mode == "live" or self.env == "live":
            if os.environ.get("LIVE_CONFIRM") != "I_UNDERSTAND_REAL_MONEY_RISK":
                return False, "Live refused: set LIVE_CONFIRM=I_UNDERSTAND_REAL_MONEY_RISK in .env on VPS only"
            if not (0 < self.risk_per_trade_pct <= 1.0 and 0 < self.daily_loss_pct <= 5.0):
                return False, "Live refused: risk caps out of safe range"
        for k in ("CAPITAL_API_KEY", "CAPITAL_IDENTIFIER", "CAPITAL_API_PASSWORD"):
            if not os.environ.get(k):
                return False, f"Missing {k} in .env (never put secrets in git/chat)"
        return True, "ok"
