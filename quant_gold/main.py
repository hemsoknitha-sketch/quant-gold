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
from .models import Position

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
    from .users import Users, PLANS, SUPPORT, fmt_expiry
    users = Users(storage, bot.allowed)
    def notify_all(m):
        print(m)
        for cid in users.vip_chat_ids():
            bot.send_to(cid, m)
    ex = Executor(cfg, storage, client=client, notify=notify_all)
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
    candle_cache = {}
    sentiment_cache = [0.0, None]
    last_manage = [0.0]
    # WebSocket tick thread: RAM pending triggers fire on the tick itself,
    # not on the 1-2s REST loop. Falls back to REST polling inside stream_quotes.
    import threading as _th
    _stop = _th.Event()
    def _on_quote(bid, offer):
        try: ex.check_triggers(bid, offer)
        except Exception as e: print(f"[ws] trigger error: {e}")
    _th.Thread(target=client.stream_quotes, args=(cfg.epic, _on_quote, _stop),
               daemon=True, name="ws-quotes").start()
    print("[ws] quote stream thread started")
    def dispatch(chat_id, username, cmd):
        from .health import health_text
        user = users.touch(chat_id, username)
        if user["blocked"]:
            return None  # banned: silent
        if users.rate_limited(chat_id):
            return "⛔ Too many commands. Slow down; repeated spam = ban."
        parts = cmd.split(); name = parts[0].lower().split("@")[0]
        admin, vip = users.is_admin(chat_id), users.is_vip(chat_id)
        users.audit(chat_id, "cmd", name)
        # ---- public / new users ----
        if name in ("/start", "/help"):
            role = "👑 Super Admin" if admin else ("💎 VIP " + str(user["plan"]) if vip else "🆓 Free")
            return (f"🥇 Angkor Quant Gold\nRole: {role}\n"
                    "/price - gold price\n/vip - become VIP\n/redeem CODE - activate license\n"
                    "/signal - pending gold signal (VIP)\n/support - contact support\n/myid - your ID")
        if name == "/myid":
            return f"Your chat ID: {chat_id}\nRole: {user['role']} Plan: {user['plan']} Expires: {fmt_expiry(user['expires_ts'])}"
        if name == "/vip":
            return ("💎 VIP License\n• Monthly 30 days\n• Yearly 365 days\n• Lifetime ♾️\n"
                    f"VIP gets Pending Gold Signal in Memory alerts + /signal /positions /report.\n"
                    f"Contact Support to become VIP: {SUPPORT}\nThen activate: /redeem YOUR-CODE")
        if name == "/support":
            return f"🆘 Support: {SUPPORT}\nSend your chat ID ({chat_id}) + plan (Monthly/Yearly/Lifetime)."
        if name == "/redeem":
            if len(parts) < 2: return "Usage: /redeem QG-XX-XXXXXXXXXXXX"
            plan, result = users.redeem(chat_id, parts[1])
            return f"💎 VIP activated: {plan} until {fmt_expiry(result)}" if plan else result
        if name == "/price":
            info = client.validate_gold(cfg.epic)
            return f"🥇 GOLD {info['status']} bid {info['bid']} offer {info['offer']} spread ${info['spread']:.2f}"
        # ---- VIP ----
        if name in ("/signal", "/positions", "/report", "/status", "/mode"):
            if not vip:
                return f"🔒 VIP only. Become VIP: /vip or contact {SUPPORT}"
            if name == "/signal":
                if not ex.ram_pending: return "🎯 No pending signal in memory right now. VIP alert fires instantly when one arms."
                lines = ["🎯 Pending Gold Signal (RAM memory):"]
                for e in ex.ram_pending.values():
                    sg = e["signal"]
                    lines.append(f"{sg.direction} entry {sg.entry} SL {sg.sl} TP {sg.tp} score {sg.score:.2f}")
                return "\n".join(lines)
            if name == "/report": return reports.report_text(storage)
            if name == "/positions":
                pos = client.positions()
                return f"📌 Open positions: {len(pos)} | Pending signals: {len(ex.ram_pending)}"
            return f"mode={mode} paused={ex.paused} pending={len(ex.ram_pending)}"
        # ---- Super Admin ----
        if name in ("/health", "/users", "/stats", "/gencode", "/grant", "/revoke",
                    "/block", "/unblock", "/broadcast", "/backup", "/pause", "/resume", "/closeall"):
            if not admin:
                users.audit(chat_id, "admin_denied", name)
                return "⛔ Super Admin only."
            if name == "/health": return health_text(cfg, mode, ex, client, storage)
            if name == "/stats":
                st = users.stats()
                return "📊 " + " | ".join(f"{k}={v}" for k, v in st.items())
            if name == "/users":
                lines = ["👥 Users:"]
                for u in users.list_users():
                    lines.append(f"{u['chat_id']} @{u['username'] or '-'} {u['role']} {u['plan'] or ''} "
                                 f"exp {fmt_expiry(u['expires_ts'])}{' 🚫' if u['blocked'] else ''}")
                return "\n".join(lines)
            if name == "/gencode":
                plan = parts[1].lower() if len(parts) > 1 else ""
                if plan not in PLANS: return "Usage: /gencode monthly|yearly|lifetime"
                return f"🎟️ {plan} code (one-time, send to buyer only):\n{users.create_code(plan)}"
            if name == "/grant":
                if len(parts) < 3 or parts[2].lower() not in PLANS:
                    return "Usage: /grant CHAT_ID monthly|yearly|lifetime"
                users.touch(parts[1]); exp = users.grant(parts[1], parts[2].lower())
                bot.send_to(parts[1], f"💎 VIP activated: {parts[2].lower()} until {fmt_expiry(exp)}")
                return f"✅ Granted {parts[2]} to {parts[1]} until {fmt_expiry(exp)}"
            if name == "/revoke" and len(parts) > 1:
                users.revoke(parts[1]); return f"✅ Revoked VIP: {parts[1]}"
            if name == "/block" and len(parts) > 1:
                users.set_blocked(parts[1], True); return f"🚫 Blocked: {parts[1]}"
            if name == "/unblock" and len(parts) > 1:
                users.set_blocked(parts[1], False); return f"✅ Unblocked: {parts[1]}"
            if name == "/broadcast":
                text = cmd.split(" ", 1)[1] if " " in cmd else ""
                if not text: return "Usage: /broadcast message"
                for cid in users.vip_chat_ids(): bot.send_to(cid, "📣 " + text)
                return f"📣 Broadcast sent to {len(users.vip_chat_ids())} VIP/admin"
            if name == "/backup":
                from .backup import backup_now
                try: return backup_now(cfg.db_path)
                except Exception as e: return f"❌ Backup failed: {e}"
            if name == "/pause": ex.paused = True; return "⏸️ Paused: no new entries"
            if name == "/resume": ex.paused = False; return "▶️ Resumed"
            if name == "/closeall":
                if len(parts) > 1 and parts[1] == "CONFIRM": return f"Closed {_close_all(client)} positions"
                return "⚠️ Send /closeall CONFIRM"
        return "Unknown command. /help"
    def poll_and_handle():
        for chat_id, username, cmd in bot.poll_commands():
            print(f"[telegram] {chat_id} @{username}: {cmd}")
            try:
                reply = dispatch(chat_id, username, cmd)
            except Exception as e:
                print(f"[telegram] dispatch error: {e}")
                reply = "⚠️ Error handling command (logged)."
            if reply:
                bot.send_to(chat_id, reply)
    def _sentiment():
        if time.time() - sentiment_cache[0] > 300:
            sentiment_cache[0] = time.time()
            sentiment_cache[1] = client.client_sentiment(cfg.epic)
        return sentiment_cache[1]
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
            # HTF candle cache: D1/H4/H1/M15 change slowly; refetching all 5 TFs
            # every loop wastes API latency. Only M5 is fetched every cycle.
            now_ts = time.time()
            for tf, ttl in (("D1", 3600), ("H4", 900), ("H1", 300), ("M15", 120), ("M5", 0)):
                if tf not in candle_cache or now_ts - candle_cache[tf][0] > ttl:
                    candle_cache[tf] = (now_ts, client.candles(cfg.epic, tf))
            candles = {tf: candle_cache[tf][1] for tf in ("D1", "H4", "H1", "M15", "M5")}
            bid, offer = info["bid"], info["offer"]
            if bid and offer:
                ex.check_triggers(bid, offer)
            blocked, why = ex.kill.blocked(time.time())
            positions_raw = client.positions()
            # v1.5.3: live TP-ladder management (BE at 1R, lock 50% at 2R,
            # ATR trailing) — previously manage_positions ran in paper only,
            # so live trades had only the fixed server SL/TP.
            if positions_raw and bid and offer and time.time() - last_manage[0] > 30:
                last_manage[0] = time.time()
                live_pos = []
                for raw in positions_raw:
                    pos = raw.get("position", raw)
                    live_pos.append(Position(
                        deal_id=pos.get("dealId"), direction=pos.get("direction"),
                        size=float(pos.get("size", 0)), entry=float(pos.get("level", 0)),
                        sl=pos.get("stopLevel"), tp=pos.get("profitLevel"),
                        profit=float(pos.get("upl", 0) or 0)))
                try:
                    ex.manage_positions(live_pos, (bid + offer) / 2, candles["M5"])
                except Exception as e:
                    print(f"[manage] live position management error: {e}")
            if not blocked and not ex.paused and len(positions_raw) < cfg.max_positions:
                if getattr(cfg, "engine", "m15") == "m15":
                    if "M15FULL" not in candle_cache or time.time() - candle_cache["M15FULL"][0] > 60:
                        candle_cache["M15FULL"] = (time.time(), client.candles(cfg.epic, "M15", max_n=300))
                    m15_full = candle_cache["M15FULL"][1]
                    sig, reason = strategy.evaluate_m15(cfg, m15_full, info["spread"] or 99,
                                                        client_long_pct=_sentiment())
                else:
                    sig, reason = strategy.evaluate(cfg, candles, info["spread"] or 99,
                                                    weights=weights, report_levels=report_levels,
                                                    client_long_pct=_sentiment())
                if sig:
                    equity, _ = client.equity()
                    size = risk.position_size(equity, cfg.risk_per_trade_pct,
                                              sig.sl_distance, min_size=max(info["min_size"], cfg.min_entry_size),
                                              max_size=cfg.max_entry_size)
                    # total open-risk cap (v1.5.2): sum |level-stop|*size of open
                    # positions + new risk must stay within max_total_risk_pct.
                    open_risk = 0.0
                    for raw in positions_raw:
                        pos = raw.get("position", raw)
                        lvl, stop = pos.get("level"), pos.get("stopLevel")
                        if lvl and stop:
                            open_risk += abs(float(lvl) - float(stop)) * float(pos.get("size", 0))
                    new_risk = size * sig.sl_distance
                    if size > 0 and open_risk + new_risk > equity * cfg.max_total_risk_pct / 100:
                        print(f"[risk] skipped: total open risk ${open_risk:.2f}+${new_risk:.2f} "
                              f"> cap {cfg.max_total_risk_pct}% of ${equity:.2f}")
                    elif size > 0:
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
    ap.add_argument("--mode", choices=["paper", "demo", "live", "backtest", "fetch-backtest", "sweep", "research", "backup", "report", "check"],
                    default="paper")
    ap.add_argument("--csv", help="M5 CSV for backtest (ts,open,high,low,close)")
    ap.add_argument("--days", type=int, default=1)
    ap.add_argument("--tf", default="M5", choices=["M5", "M15", "H1"])
    args = ap.parse_args(argv)
    cfg = Config.load()
    if args.mode == "paper": return run_paper(cfg)
    if args.mode == "check":
        print(json.dumps({"env": cfg.env, "role": cfg.executor_role,
                          "can_trade_demo": cfg.assert_can_trade("demo"),
                          "can_trade_live": cfg.assert_can_trade("live"),
                          "rss_mb": rss_mb()}, indent=2)); return 0
    if args.mode == "backup":
        from .backup import backup_now
        from .telegram_bot import TelegramBot
        try:
            msg = backup_now(cfg.db_path)
        except Exception as e:
            msg = f"❌ Auto backup failed: {e}"
        print(msg)
        try:
            bot = TelegramBot()
            if bot.enabled: bot.send(msg)
        except Exception as e:
            print(f"telegram notify failed: {e}")
        return 0 if msg.startswith("✅") else 1
    if args.mode == "report":
        print(reports.report_text(Storage(cfg.db_path), days=args.days)); return 0
    if args.mode == "fetch-backtest":
        # Real-data backtest: fetch GOLD M5 candles from Capital (demo), save CSV,
        # run walk-forward backtest with real spread + slippage at demo equity.
        from .backtest import run_backtest
        from .capital_client import CapitalClient
        client = CapitalClient(cfg.env); client.login()
        m5 = client.candles_history(cfg.epic, args.tf, total=12000)
        print(f"fetched {len(m5)} real {args.tf} candles, last close {m5[-1].close if m5 else '-'}")
        with open(f"gold_{args.tf.lower()}_real.csv", "w") as fh:
            fh.write("ts,open,high,low,close\n")
            for c in m5: fh.write(f"{c.ts},{c.open},{c.high},{c.low},{c.close}\n")
        cfg.sessions_utc = [[0, 24]]
        equity, _ = client.equity()
        result = run_backtest(cfg, m5, spread=0.50, slippage=0.10, equity=equity)
        print(json.dumps(result, indent=2, default=str))
        print("NOTE: real candles, modelled costs. Past != future; demo forward still required.")
        return 0
    if args.mode == "sweep":
        # Parameter sweep on real CSV: find robust region, NOT a magic optimum.
        # Ranked by min(train,test) profit factor; needs >=15 trades each fold.
        from .backtest import run_backtest, load_csv
        import copy
        m5 = load_csv(args.csv or "gold_m5_real.csv")
        rows = []
        for min_score in (0.55, 0.62, 0.70, 0.78):
            for tp_rr in (1.2, 1.5, 2.0, 2.5):
                for max_spread in (0.60,):
                    c = copy.deepcopy(cfg)
                    c.min_score, c.tp_rr, c.max_spread = min_score, tp_rr, max_spread
                    c.sessions_utc = [[0, 24]]
                    r = run_backtest(c, m5, spread=0.50, slippage=0.10, equity=795.04)
                    tr, te = r["train"], r["test"]
                    if tr.get("trades", 0) >= 15 and te.get("trades", 0) >= 15:
                        rows.append((min(tr["profit_factor"], te["profit_factor"]),
                                     min_score, tp_rr, tr["trades"], te["trades"],
                                     tr["profit_factor"], te["profit_factor"],
                                     tr["net_pnl"], te["net_pnl"]))
        rows.sort(reverse=True)
        print("minPF score tp_rr train_n test_n trainPF testPF train$ test$")
        for row in rows: print(row)
        print("WARNING: sweep on same data = overfit risk. Prefer broad stable region,")
        print("then confirm on NEW demo forward data before any live decision.")
        return 0
    if args.mode == "research":
        from .backtest import load_csv
        from .research import run_research
        m5 = load_csv(args.csv or "gold_m5_real.csv")
        for r in run_research(cfg, m5):
            print(r["setup"], "| train", r["train"].get("trades"), "PF", r["train"].get("profit_factor"),
                  r["train"].get("net_pnl"), "| test", r["test"].get("trades"),
                  "PF", r["test"].get("profit_factor"), r["test"].get("net_pnl"))
        print("Same costs/sizing/trailing. PF>1 both folds = candidate, still needs demo forward.")
        return 0
    if args.mode == "backtest":
        from .backtest import run_backtest, load_csv
        from .paper import synthetic_candles
        cfg.sessions_utc = [[0, 24]]
        m5 = load_csv(args.csv) if args.csv else synthetic_candles(3000, drift=0.05, seed=21)
        print(json.dumps(run_backtest(cfg, m5), indent=2, default=str)); return 0
    return run_live_like(cfg, args.mode)

if __name__ == "__main__":
    sys.exit(main())
