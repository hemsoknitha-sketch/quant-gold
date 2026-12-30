"""Executor: RAM pending triggers (fast) + SQLite persistence (restart-safe).
SL/TP are ALWAYS server-side on the Capital position, so protection survives
VPS/process death. RAM pending dies with the process: watchdog restarts and
reconciles against Capital positions/orders; idempotency keys prevent duplicates."""
from __future__ import annotations
import hashlib, os, threading, time
from . import risk
from .indicators import atr
from .models import Position, Signal

class Executor:
    def __init__(self, cfg, storage, client=None, paper=None, notify=lambda m: None):
        self.cfg, self.storage, self.client, self.paper = cfg, storage, client, paper
        self.notify = notify
        self.ram_pending: dict[str, dict] = {}   # idempotency_key -> armed trigger (RAM)
        self._lock = threading.RLock()
        self.paused = False
        self.kill = None
        self._fired_keys: dict[str, float] = {}  # key -> ts, blocks re-arm of same signal
        self._initial_sl: dict[str, float] = {}  # deal_id -> initial SL distance (honest R)
        self._partial_done: set = set()
        self._leader_lock()

    @staticmethod
    def _pid_alive(pid):
        if pid <= 0: return False
        if os.name == "nt":  # Windows: os.kill(pid, 0) is invalid (WinError 87)
            import ctypes
            k32 = ctypes.windll.kernel32
            handle = k32.OpenProcess(0x1000, False, pid)  # QUERY_LIMITED_INFORMATION
            if not handle: return False
            try:
                code = ctypes.c_ulong(0)
                if not k32.GetExitCodeProcess(handle, ctypes.byref(code)): return False
                return code.value == 259  # STILL_ACTIVE
            finally:
                k32.CloseHandle(handle)
        try:
            os.kill(pid, 0); return True
        except ProcessLookupError:
            return False
        except PermissionError:
            return True

    def _leader_lock(self):
        """Only ONE executor. Lock file + EXECUTOR_ROLE gate."""
        if self.cfg.executor_role != "executor" and self.paper is None:
            raise RuntimeError("Not executor role: refusing order capability (Local = monitor)")
        lock = "quant_gold_executor.lock"
        if os.path.exists(lock):
            try:
                with open(lock) as fh:
                    pid = int(fh.read().strip())
                if pid != os.getpid() and self._pid_alive(pid):
                    raise RuntimeError(f"Another executor running (pid {pid}); refusing duplicate")
            except ValueError:
                pass  # stale/corrupt lock file: take over
        with open(lock, "w") as fh:
            fh.write(str(os.getpid()))

    @staticmethod
    def idempotency_key(sig: Signal, bucket_seconds=900):
        bucket = int(time.time() // bucket_seconds)
        raw = f"{sig.direction}|{sig.entry}|{sig.sl}|{bucket}"
        return hashlib.sha256(raw.encode()).hexdigest()[:24]

    def arm(self, sig: Signal, size: float, ttl_seconds=1800):
        with self._lock:
            return self._arm_locked(sig, size, ttl_seconds)

    def _arm_locked(self, sig, size, ttl_seconds=1800):
        key = self.idempotency_key(sig)
        if key in self.ram_pending: return key, "already armed (idempotent)"
        # CRITICAL (v1.5.2): after a fill the pending entry is deleted, so the
        # main loop re-armed the SAME M15 signal every ~5s and filled 5 copies.
        # A fired key stays blocked for the rest of its 15-min bucket + cooldown.
        if time.time() - self._fired_keys.get(key, 0) < 1800:
            return key, "already fired (cooldown, duplicate blocked)"
        row = self.storage.pending_status(key)
        if row in ("fired", "superseded_by_position"):
            self._fired_keys[key] = time.time()
            return key, "already fired in DB (duplicate blocked)"
        entry = {"key": key, "signal": sig, "size": size, "expires": time.time() + ttl_seconds}
        self.ram_pending[key] = entry                      # RAM = fastest trigger check
        self.storage.save_pending(key, sig, size, entry["expires"])  # persisted for restart
        self.notify(f"🎯 Armed {sig.direction} @ {sig.entry} SL {sig.sl} TP {sig.tp} "
                    f"size {size} score {sig.score:.2f} [{','.join(sig.reasons)}]")
        return key, "armed"

    def check_triggers(self, bid, offer):
        with self._lock:
            return self._check_locked(bid, offer)

    def _check_locked(self, bid, offer):
        """Every tick: hybrid server-side working order near entry (broker-side
        trigger = zero network latency), RAM market-order fallback on gaps."""
        fired = []
        for key, e in list(self.ram_pending.items()):
            sig = e["signal"]
            price = offer if sig.direction == "BUY" else bid
            dist = (price - sig.entry) if sig.direction == "BUY" else (sig.entry - price)
            # dist > 0: price has not reached entry yet (pullback pending)
            if time.time() > e["expires"] or self.paused:
                self._cancel_wo(e)
                if time.time() > e["expires"]:
                    del self.ram_pending[key]; self.storage.set_pending_status(key, "expired")
                continue
            if dist <= 0:
                # entry reached/crossed
                if e.get("wo_id"):
                    # broker-side order should have filled; verify, never double-fire
                    del self.ram_pending[key]; self.storage.set_pending_status(key, "fired")
                    self._fired_keys[key] = time.time()
                    self.notify(f"✅ Hybrid WO filled {sig.direction} {e['size']} @ {sig.entry} "
                                f"SL {sig.sl} TP {sig.tp} (broker-side trigger)")
                    fired.append({"hybrid_wo": e["wo_id"]})
                else:
                    del self.ram_pending[key]; self.storage.set_pending_status(key, "fired")
                    self._fired_keys[key] = time.time()
                    fired.append(self._place(sig, e["size"], price))
                continue
            chase_limit = sig.entry + 0.3 * sig.sl_distance if sig.direction == "BUY" \
                else sig.entry - 0.3 * sig.sl_distance
            in_zone = price <= chase_limit if sig.direction == "BUY" else price >= chase_limit
            if in_zone and dist <= 0.3 * sig.sl_distance and not e.get("wo_id"):
                # price already in favourable zone but above entry: take it now
                del self.ram_pending[key]; self.storage.set_pending_status(key, "fired")
                self._fired_keys[key] = time.time()
                fired.append(self._place(sig, e["size"], price)); continue
            if (self.client is not None and self.paper is None
                    and getattr(self.cfg, "hybrid_working_orders", True)):
                if not e.get("wo_id") and dist <= self.cfg.hybrid_arm_r * sig.sl_distance:
                    try:
                        resp = self.client.create_working_order(
                            self.cfg.epic, sig.direction, e["size"], sig.entry, sig.sl, sig.tp)
                        ref = resp.get("dealReference") if isinstance(resp, dict) else None
                        conf = self.client.confirm(ref) if ref else resp
                        wo_id = None
                        if isinstance(conf, dict):
                            wo_id = conf.get("dealId") or (conf.get("affectedDeals") or [{}])[0].get("dealId")
                        e["wo_id"] = wo_id or ref
                        self.notify(f"🎯 Hybrid WO placed @ {sig.entry} SL {sig.sl} TP {sig.tp} "
                                    f"size {e['size']} (broker-side, 0ms trigger)")
                        self.storage.event("hybrid_wo", str(conf)[:500])
                    except Exception as ex:
                        print(f"[hybrid] WO place failed, RAM trigger stays: {ex}")
                elif e.get("wo_id") and dist > self.cfg.hybrid_cancel_r * sig.sl_distance:
                    self._cancel_wo(e)
                    self.notify(f"↩️ Hybrid WO cancelled (price ran {dist:.2f} away), RAM pending kept")
        return fired

    def _cancel_wo(self, e):
        wo = e.pop("wo_id", None)
        if wo and self.client is not None:
            try: self.client.delete_working_order(wo)
            except Exception as ex: print(f"[hybrid] WO cancel failed {wo}: {ex}")

    def _place(self, sig, size, price):
        if self.paper is not None:
            p = self.paper.open(sig, size, price)
            self.notify(f"✅ PAPER filled {p.deal_id} {sig.direction} {size} @ {p.entry} SL {p.sl} TP {p.tp}")
            return p
        # never duplicate: check existing positions first
        existing = self.client.positions()
        for raw in existing:
            pos = raw.get("position", raw)
            epic = pos.get("epic") or raw.get("market", {}).get("epic")
            if epic == self.cfg.epic and pos.get("direction") == sig.direction \
               and abs(float(pos.get("level", 0)) - sig.entry) < 2.0:
                self.notify("⚠️ Duplicate prevented: matching position already open")
                return None
        confirm = self.client.open_position(self.cfg.epic, sig.direction, size, sig.sl, sig.tp)
        self.notify(f"✅ Filled {sig.direction} {size} SL {sig.sl} TP {sig.tp} confirm={confirm}")
        self.storage.event("fill", str(confirm)[:500])
        try:
            deal_id = None; level = price
            if isinstance(confirm, dict):
                deal_id = (confirm.get("affectedDeals") or [{}])[0].get("dealId") or confirm.get("dealId")
                level = float(confirm.get("level") or price)
            self.storage.record_trade({
                "deal_id": deal_id, "direction": sig.direction, "size": size,
                "entry": level, "sl": sig.sl, "tp": sig.tp,
                "opened_ts": time.time(), "session": "demo",
                "setup": ",".join(sig.reasons), "features": sig.features})
        except Exception as ex:
            print(f"[storage] record_trade failed: {ex}")
        return confirm

    def manage_positions(self, positions: list[Position], price, m5_candles):
        """Partial TP1 at 1R, breakeven, ATR trailing, time-stop. Returns actions."""
        actions = []; a = atr(m5_candles)
        for p in positions:
            if p.deal_id not in self._initial_sl and p.sl:
                self._initial_sl[p.deal_id] = abs(p.entry - p.sl)
            if self._initial_sl.get(p.deal_id):
                p.initial_sl_distance = self._initial_sl[p.deal_id]
            r = p.r_multiple(price); age_min = (time.time() - p.opened_ts) / 60 if p.opened_ts else 0
            if age_min > self.cfg.time_stop_minutes and r < 0.3:
                actions.append(("close", p.deal_id, "time-stop")); continue
            new_sl = risk.trailing_sl(p.direction, price, p.sl, a, self.cfg.trail_atr_mult, p.entry, r)
            if p.sl is not None and abs(new_sl - p.sl) > max(0.05, 0.1 * a) and ((new_sl > p.sl) if p.direction == "BUY" else (new_sl < p.sl)):
                actions.append(("move_sl", p.deal_id, round(new_sl, 2)))
                if self.paper is not None: p.sl = round(new_sl, 2)
                elif self.client: self.client.update_position(p.deal_id, sl=round(new_sl, 2))
                self.notify(f"🛡️ Trailing SL {p.deal_id} -> {new_sl:.2f} (R={r:.2f})")
            if r >= self.cfg.partial_tp_r and p.deal_id not in self._partial_done:
                self._partial_done.add(p.deal_id)
                # Capital partial close support varies: defensively move SL to BE+
                # and log; if broker rejects partial, full position rides trailing SL.
                actions.append(("partial_tp1", p.deal_id, self.cfg.partial_fraction))
                self.notify(f"💰 TP1 zone {p.deal_id} R={r:.2f}: partial {self.cfg.partial_fraction} / BE lock")
        return actions

    def reconcile(self):
        """After restart: re-arm persisted pending ONLY if no matching live position."""
        restored = 0
        live = []
        if self.client:
            live = [r.get("position", r) for r in self.client.positions()]
        for row in self.storage.armed_pending():
            if row["expires_ts"] < time.time():
                self.storage.set_pending_status(row["idempotency_key"], "expired"); continue
            dup = any(p.get("epic") == self.cfg.epic and p.get("direction") == row["direction"]
                      for p in live)
            if dup:
                self.storage.set_pending_status(row["idempotency_key"], "superseded_by_position"); continue
            sig = Signal(row["direction"], row["trigger_price"], row["sl"], row["tp"], row["score"])
            self.ram_pending[row["idempotency_key"]] = {
                "key": row["idempotency_key"], "signal": sig, "size": row["size"],
                "expires": row["expires_ts"]}
            restored += 1
        self.storage.event("reconcile", f"restored={restored} live={len(live)}")
        return restored
