"""CLI: python -m quant_gold.main --mode paper|demo|live|backtest|report|check
Market hours: gold trades ~24/5 (Sun evening–Fri evening UTC, daily break);
executor checks marketStatus + session windows and idles outside them."""
from __future__ import annotations
import argparse, json, os, sys, time
try:
    import resource  # Unix/VPS only; absent on Windows
except ImportError:
    resource = None
from datetime import datetime, timezone
from .config import Config
from .storage import Storage
from . import strategy, risk, reports

def rss_mb():
    if resource is None: return None
    try: return round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1)
    except Exception: return None

def run_paper(cfg, steps=60):
    from .paper import synthetic_multi_tf, PaperBroker
    from .executor import Executor
    storage = Storage(":memory:")
    broker = PaperBroker()
    cfg.executor_role = "executor"
    ex = Executor(cfg, storage, paper=broker, notify=print)
    candles = synthetic_multi_tf()
    weights = storage.get_weights(strategy.DEFAULT_WEIGHTS)
    # paper smoke runs regardless of clock: widen session for the demo run only
    cfg.sessions_utc = [[0, 24]]
    sig, reason = strategy.evaluate(cfg, candles, spread=broker.spread,
                                    now_utc=datetime.now(timezone.utc), weights=weights)
    print(f"[paper] HTF/M15/M5 evaluation: signal={sig} reason={reason}")
    if sig:
        size = risk.position_size(broker.equity, cfg.risk_per_trade_pct, sig.sl_distance)
        print(f"[paper] risk sizing: equity={broker.equity} risk%={cfg.risk_per_trade_pct} "
              f"SLdist={sig.sl_distance:.2f} -> size={size} (wide SL = small size)")
        if size > 0:
            ex.arm(sig, size)
            ex.check_triggers(sig.entry - 0.2, sig.entry - 0.05)
    price = candles["M5"][-1].close
    for i in range(steps):
        price += 0.55 if (not broker.positions or broker.positions[0].direction == "BUY") else -0.55
        ex.manage_positions(broker.positions, price, candles["M5"])
        broker.update(price)
        if not broker.positions and broker.closed: break
    for t in broker.closed:
        storage.record_trade({**t, "session": "paper", "setup": "synthetic",
                              "features": sig.features if sig else {}})
        storage.update_weights(sig.features if sig else {}, won=t["pnl"] > 0)
    print(f"[paper] closed={broker.closed} equity={broker.equity:.2f} RSS~{rss_mb()}MB")
    print(reports.report_text(storage, days=1))
    return 0

def run_live_like(cfg, mode):
    ok, reason = cfg.assert_can_trade(mode)
    if not ok:
        print(f"REFUSED: {reason}"); return 2
    from .capital_client import CapitalClient, RateLimitStop
    from .executor import Executor
    from .telegram_bot import TelegramBot, handle_command
    client = CapitalClient(cfg.env if mode != "live" else "live")
    client.login(); print("[capital] session ok")
    info = client.validate_gold(cfg.epic)
    print(f"[capital] {cfg.epic} status={info['status']} min_size={info['min_size']} spread={info['spread']}")
    storage = Storage(cfg.db_path)
    bot = TelegramBot(); bot.reset_menu()
    ex = Executor(cfg, storage, client=client, notify=lambda m: (print(m), bot.send(m)))
    ex.reconcile()
    equity, _ = client.equity()
    ex.kill = risk.KillSwitch(cfg.daily_loss_pct, equity)
    weights = storage.get_weights(strategy.DEFAULT_WEIGHTS)
    from .report_levels import load_report_levels
    report_levels, rl_reason = load_report_levels(cfg.report_levels_path, max_age_hours=cfg.report_max_age_hours)
    print(f"[report-levels] {rl_reason}")
    if report_levels is None and "STALE" in rl_reason:
        bot.send(f"⚠️ {rl_reason}")
    bot.send(f"🚀 quant-gold {mode} started, equity={equity:.2f}, RSS~{rss_mb()}MB")
    last_ping = 0.0
    def poll_and_handle():
        for cmd in bot.poll_commands():
            print(f"[telegram] command: {cmd}")
            reply = handle_command(cmd, ex,
                lambda **kw: reports.report_text(storage) if kw.get("report")
                else f"mode={mode} paused={ex.paused} pending={len(ex.ram_pending)}",
                lambda: _close_all(client))
            print(f"[telegram] reply: {reply[:120]}")
            bot.send(reply)
    try:
        while True:
            if time.time() - last_ping > 240:  # session ~10min inactivity expiry
                client.ping(); last_ping = time.time()
            poll_and_handle()
            info = client.validate_gold(cfg.epic)
            if not info["tradeable"]:  # weekend/holiday: idle, but Telegram stays responsive (2s)
                print(f"[capital] {cfg.epic} {info['status']} - idle, telegram polling 2s")
                for _ in range(30):
                    time.sleep(2); poll_and_handle()
                continue
            candles = {tf: client.candles(cfg.epic, tf) for tf in ("D1", "H4", "H1", "M15", "M5")}
            bid, offer = info["bid"], info["offer"]
            if bid and offer:
                ex.check_triggers(bid, offer)
            blocked, why = ex.kill.blocked(time.time())
            positions_raw = client.positions()
            if not blocked and not ex.paused and len(positions_raw) < cfg.max_positions:
                sig, reason = strategy.evaluate(cfg, candles, info["spread"] or 99,
                                                weights=weights, report_levels=report_levels,
                                                client_long_pct=client.client_sentiment(cfg.epic))
                if sig:
                    equity, _ = client.equity()
                    size = risk.position_size(equity, cfg.risk_per_trade_pct,
                                              sig.sl_distance, min_size=max(info["min_size"], cfg.min_entry_size),
                                              max_size=cfg.max_entry_size)
                    if size > 0:
                        ex.arm(sig, size)
                    else:
                        print(f"[risk] skipped: {cfg.min_entry_size}oz floor would exceed risk cap (SL {sig.sl_distance:.2f} too wide)")
            time.sleep(cfg.poll_seconds)
    except RateLimitStop as e:
        bot.send(f"⛔ Rate limit stop (no evasion): {e}"); print(e); return 3
    except KeyboardInterrupt:
        print("stopped"); return 0

def _close_all(client):
    n = 0
    for raw in client.positions():
        deal_id = raw.get("position", raw).get("dealId")
        if deal_id: client.close_position(deal_id); n += 1
    return f"Closed {n} positions"

def main(argv=None):
    ap = argparse.ArgumentParser(prog="quant-gold")
    ap.add_argument("--mode", choices=["paper", "demo", "live", "backtest", "report", "check"],
                    default="paper")
    ap.add_argument("--csv", help="M5 CSV for backtest (ts,open,high,low,close)")
    ap.add_argument("--days", type=int, default=1)
    args = ap.parse_args(argv)
    cfg = Config.load()
    if args.mode == "paper": return run_paper(cfg)
    if args.mode == "check":
        print(json.dumps({"env": cfg.env, "role": cfg.executor_role,
                          "can_trade_demo": cfg.assert_can_trade("demo"),
                          "can_trade_live": cfg.assert_can_trade("live"),
                          "rss_mb": rss_mb()}, indent=2)); return 0
    if args.mode == "report":
        print(reports.report_text(Storage(cfg.db_path), days=args.days)); return 0
    if args.mode == "backtest":
        from .backtest import run_backtest, load_csv
        from .paper import synthetic_candles
        cfg.sessions_utc = [[0, 24]]
        m5 = load_csv(args.csv) if args.csv else synthetic_candles(3000, drift=0.05, seed=21)
        print(json.dumps(run_backtest(cfg, m5), indent=2, default=str)); return 0
    return run_live_like(cfg, args.mode)

if __name__ == "__main__":
    sys.exit(main())
