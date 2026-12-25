"""Real live VPS + Capital health for Telegram /health.
Every section is isolated: a failure in one never crashes the bot or hides others.
All values are read live at command time (no cached/fabricated numbers)."""
from __future__ import annotations
import os, platform, socket, statistics, subprocess, time
from datetime import datetime, timezone, timedelta

STARTED = time.time()

def _safe(fn, fallback="n/a"):
    try:
        v = fn()
        return fallback if v is None else v
    except Exception as e:
        return f"ERROR: {e}"

def _meminfo():
    info = {}
    with open("/proc/meminfo", encoding="utf-8") as fh:
        for line in fh:
            parts = line.split()
            if len(parts) >= 2:
                info[parts[0].rstrip(":")] = int(parts[1]) * 1024  # kB -> bytes
    return info

def _fmt_bytes(n):
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if abs(n) < 1024:
            return f"{n:.1f}{unit}"
        n /= 1024
    return f"{n:.1f}PB"

def _fmt_uptime(seconds):
    seconds = int(seconds)
    d, rem = divmod(seconds, 86400)
    h, rem = divmod(rem, 3600)
    m, s = divmod(rem, 60)
    return (f"{d}d " if d else "") + f"{h}h{m:02d}m{s:02d}s"

def _rss_mb():
    with open("/proc/self/status", encoding="utf-8") as fh:
        for line in fh:
            if line.startswith("VmRSS:"):
                return int(line.split()[1]) / 1024
    return None

def _git_sha():
    out = subprocess.run(["git", "rev-parse", "--short", "HEAD"],
                         capture_output=True, text=True, timeout=5)
    return out.stdout.strip() or None

def _version():
    with open("VERSION", encoding="utf-8") as fh:
        return fh.read().strip()

def _tcp_ping_ms(host, port=443, timeout=3):
    t0 = time.perf_counter()
    with socket.create_connection((host, port), timeout=timeout):
        pass
    return (time.perf_counter() - t0) * 1000

def _timed_ms(fn, samples=3):
    vals = []
    for _ in range(samples):
        t0 = time.perf_counter(); fn(); vals.append((time.perf_counter() - t0) * 1000)
    return statistics.median(vals), min(vals), max(vals)

def health_text(cfg, mode, executor, client, storage=None):
    lines = ["🩺 quant-gold /health (live)"]
    now_utc = datetime.now(timezone.utc)
    now_kh = now_utc.astimezone(timezone(timedelta(hours=7)))
    lines.append(f"🕐 {now_kh:%Y-%m-%d %H:%M:%S} KH | {now_utc:%H:%M:%S} UTC")

    def vps():
        mem = _meminfo()
        total, avail = mem.get("MemTotal", 0), mem.get("MemAvailable", 0)
        swap_total, swap_free = mem.get("SwapTotal", 0), mem.get("SwapFree", 0)
        st = os.statvfs("/")
        disk_total, disk_free = st.f_blocks * st.f_frsize, st.f_bavail * st.f_frsize
        load = os.getloadavg()
        with open("/proc/uptime", encoding="utf-8") as fh:
            uptime = float(fh.read().split()[0])
        return [
            f"🖥️ VPS {socket.gethostname()} | {platform.system()} {platform.release()}",
            f"⏱️ Uptime VPS {_fmt_uptime(uptime)} | Bot {_fmt_uptime(time.time() - STARTED)}",
            f"🧠 RAM used {_fmt_bytes(total - avail)}/{_fmt_bytes(total)} "
            f"({(total - avail) * 100 / total:.0f}%) | free {_fmt_bytes(avail)}",
            f"💾 Swap used {_fmt_bytes(swap_total - swap_free)}/{_fmt_bytes(swap_total)}",
            f"💿 Disk used {_fmt_bytes(disk_total - disk_free)}/{_fmt_bytes(disk_total)} "
            f"({(disk_total - disk_free) * 100 / disk_total:.0f}%) | free {_fmt_bytes(disk_free)}",
            f"⚙️ Load 1/5/15m: {load[0]:.2f}/{load[1]:.2f}/{load[2]:.2f} | CPUs {os.cpu_count()}",
            f"🐍 Bot RSS {_rss_mb():.1f}MB | PID {os.getpid()}",
        ]
    result = _safe(vps, [])
    lines += result if isinstance(result, list) else [f"🖥️ VPS {result}"]

    lines.append(f"🤖 mode={mode} env={cfg.env} role={cfg.executor_role} "
                 f"paused={executor.paused} pending={len(executor.ram_pending)}")
    lines.append(f"📦 version={_safe(_version)} git={_safe(_git_sha)}")
    lines.append(f"🎯 risk {cfg.risk_per_trade_pct}%/trade daily-stop {cfg.daily_loss_pct}% "
                 f"size {cfg.min_entry_size}-{cfg.max_entry_size}oz max-pos {cfg.max_positions}")

    def capital():
        info = client.validate_gold(cfg.epic)
        equity, _ = client.equity()
        positions = client.positions()
        orders = client.working_orders()
        sentiment = client.client_sentiment(cfg.epic)
        return [
            f"🏦 Capital {cfg.env.upper()} session OK | equity ${equity:,.2f}",
            f"🥇 GOLD {info['status']} bid {info['bid']} offer {info['offer']} "
            f"spread ${info['spread']:.2f} min-size {info['min_size']}",
            f"📌 Positions {len(positions)} | Working orders {len(orders)} | "
            f"Client long {sentiment:.1f}%" if sentiment is not None else
            f"📌 Positions {len(positions)} | Working orders {len(orders)}",
        ]
    result = _safe(capital, [])
    lines += result if isinstance(result, list) else [f"🏦 Capital {result}"]

    def pings():
        out = []
        med, lo, hi = _timed_ms(client.ping)
        out.append(f"📡 Ping Capital API: {med:.0f}ms (min {lo:.0f} / max {hi:.0f}, x3)")
        host = "demo-api-capital.backend-capital.com" if cfg.env == "demo" else "api-capital.backend-capital.com"
        out.append(f"📡 TCP {host}: {_tcp_ping_ms(host):.0f}ms")
        out.append(f"📡 TCP api.telegram.org: {_tcp_ping_ms('api.telegram.org'):.0f}ms")
        out.append(f"📡 TCP 1.1.1.1 (internet): {_tcp_ping_ms('1.1.1.1'):.0f}ms")
        t0 = time.perf_counter(); socket.gethostbyname(host)
        out.append(f"📡 DNS resolve: {(time.perf_counter() - t0) * 1000:.0f}ms")
        return out
    result = _safe(pings, [])
    lines += result if isinstance(result, list) else [f"📡 Ping {result}"]

    if storage is not None:
        def db():
            trades = storage.trades(0)
            return f"🗄️ DB trades recorded: {len(trades)}"
        lines.append(_safe(db))
    return "\n".join(lines)
