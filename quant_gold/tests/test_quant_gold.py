import os, sys, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from quant_gold.models import Candle, Position, Signal
from quant_gold import smc, risk, strategy
from quant_gold.config import Config
from quant_gold.health import health_text
from quant_gold.storage import Storage
from quant_gold.paper import PaperBroker, synthetic_multi_tf
from quant_gold.executor import Executor
from datetime import datetime, timezone

def C(i, o, h, l, c): return Candle(i*300, o, h, l, c)

class TestSMC(unittest.TestCase):
    def test_fvg_bullish(self):
        candles = [C(0,10,11,9,10.5), C(1,10.5,14,10.4,13.8), C(2,13.8,15,13.5,14.5)]
        gaps = smc.fair_value_gaps(candles)
        self.assertTrue(any(g["type"]=="bullish" and g["bottom"]==11 and g["top"]==13.5 for g in gaps))
    def test_sweep_low(self):
        candles = [C(i,100,101,99,100) for i in range(10)] + [C(10,100,100.5,97.5,99.8)]
        s = smc.liquidity_sweep(candles)
        self.assertEqual(s["type"], "sweep_low")
    def test_bos(self):
        candles = [C(0,100,101,99,100), C(1,100,103,99.5,102), C(2,102,102.5,100,100.5),
                   C(3,100.5,101,98,98.5), C(4,98.5,100,98,99.5), C(5,99.5,102,99,101.5),
                   C(6,101.5,104,101,103.5), C(7,103.5,104,101.5,102), C(8,102,102.5,100,100.5),
                   C(9,100.5,101,99,100), C(10,100,106,99.8,105.5)]
        st = smc.structure(candles)
        self.assertIn(st["event"], ("BOS_bullish", "CHoCH_bullish"))
class TestRisk(unittest.TestCase):
    def test_wide_sl_smaller_size_same_risk(self):
        narrow = risk.position_size(10000, 0.5, sl_distance=5)
        wide = risk.position_size(10000, 0.5, sl_distance=20)
        self.assertGreater(narrow, wide)
        self.assertAlmostEqual(risk.risk_amount_of(narrow, 5), 50, delta=1)
        self.assertAlmostEqual(risk.risk_amount_of(wide, 20), 50, delta=1)
    def test_min_size_exceeds_cap_skips(self):
        # risk cap $50, SL distance 10000, min size 0.01 risks $100 -> skip
        self.assertEqual(risk.position_size(10000, 0.5, 10000, min_size=0.01), 0.0)
        # 0.5oz floor: equity 795, risk 1%=$7.95 -> SL<=15.90 enters, wider skips
        self.assertEqual(risk.position_size(795, 1.0, 15, min_size=0.5, max_size=1.0), 0.53)
        self.assertEqual(risk.position_size(795, 1.0, 20, min_size=0.5, max_size=1.0), 0.0)
        self.assertEqual(risk.position_size(795, 1.0, 3, min_size=0.5, max_size=1.0), 1.0)
    def test_kill_switch(self):
        k = risk.KillSwitch(2.0, 10000)
        k.record(-250, ts=1000)
        self.assertTrue(k.blocked(1000)[0])
    def test_pyramid_gate(self):
        # profit $5 (>2) but SL not at breakeven -> refused
        p = Position("1", "BUY", 1.0, 100.0, sl=95.0, tp=110.0, profit=5.0)
        ok, _ = risk.pyramid_allowed([p], price=105.0, new_risk_amount=10, total_risk_cap_amount=150)
        self.assertFalse(ok)
        # risk-free: SL at breakeven, profit>2, >=0.5R -> allowed
        p.sl = 100.0
        ok, _ = risk.pyramid_allowed([p], price=105.0, new_risk_amount=10, total_risk_cap_amount=150)
        self.assertTrue(ok)
        # profit only $1.50 -> refused even if BE
        p.profit = 1.5
        ok, _ = risk.pyramid_allowed([p], price=105.0, new_risk_amount=10, total_risk_cap_amount=150)
        self.assertFalse(ok)
    def test_trailing_only_moves_in_favour(self):
        sl = risk.trailing_sl("BUY", price=110, current_sl=100, atr_value=2, entry=100, r_now=1.0)
        self.assertGreaterEqual(sl, 100)
        sl2 = risk.trailing_sl("BUY", price=101, current_sl=sl, atr_value=2, entry=100, r_now=0.1)
        self.assertEqual(sl2, sl)  # never moves down

class TestStrategyAndExecutor(unittest.TestCase):
    def test_scoring_bounds(self):
        s = strategy.score_features({"htf_bias": True, "sweep": True}, strategy.DEFAULT_WEIGHTS)
        self.assertTrue(0 < s < 1)
    def test_paper_pipeline(self):
        cfg = Config(); cfg.sessions_utc = [[0, 24]]; cfg.executor_role = "executor"
        candles = synthetic_multi_tf()
        sig, reason = strategy.evaluate(cfg, candles, spread=0.35,
                                        now_utc=datetime.now(timezone.utc))
        # synthetic data may or may not signal; either is a valid deterministic outcome,
        # but a signal must satisfy invariants
        if sig:
            self.assertLess(sig.sl, sig.entry); self.assertGreater(sig.tp, sig.entry)
            self.assertGreaterEqual(sig.rr, cfg.min_rr)
        # executor RAM pending + paper fill + trailing, forced signal
        storage = Storage(":memory:"); broker = PaperBroker()
        ex = Executor(cfg, storage, paper=broker, notify=lambda m: None)
        forced = Signal("BUY", 2650.0, 2640.0, 2670.0, 0.8, {"sweep": True}, ["sweep"])
        size = risk.position_size(10000, 0.5, forced.sl_distance)
        ex.arm(forced, size); ex.arm(forced, size)  # idempotent
        self.assertEqual(len(ex.ram_pending), 1)
        fired = ex.check_triggers(2649.8, 2649.95)
        self.assertEqual(len(fired), 1); self.assertEqual(len(broker.positions), 1)
        broker.update(2671.0)  # TP hit
        self.assertEqual(len(broker.closed), 1); self.assertGreater(broker.closed[0]["pnl"], 0)
    def test_live_refused_without_confirm(self):
        cfg = Config(); cfg.env = "live"; cfg.executor_role = "executor"
        os.environ.pop("LIVE_CONFIRM", None)
        ok, reason = cfg.assert_can_trade("live")
        self.assertFalse(ok)
    def test_weights_learn(self):
        st = Storage(":memory:")
        st.update_weights({"sweep": True}, won=True)
        self.assertGreater(st.get_weights({})["sweep"], 0)


class TestReportLevels(unittest.TestCase):
    def test_stale_report_rejected(self):
        from quant_gold.report_levels import load_report_levels, EXAMPLE_STALE, is_stale
        import json, tempfile
        now = datetime(2026, 12, 25, tzinfo=timezone.utc)
        self.assertTrue(is_stale("2026-10-26", now))
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
            json.dump(EXAMPLE_STALE, f); path = f.name
        levels, reason = load_report_levels(path, now=now)
        self.assertIsNone(levels); self.assertIn("STALE", reason)
    def test_crowded_long_blocks_plain_long(self):
        from quant_gold.report_levels import sentiment_filter
        ok, _ = sentiment_filter("BUY", 83, has_significant_reversal=False)
        self.assertFalse(ok)
        ok, _ = sentiment_filter("BUY", 83, has_significant_reversal=True)
        self.assertTrue(ok)
        ok, _ = sentiment_filter("SELL", 83)
        self.assertTrue(ok)  # crowded long does not block shorts aligned with bear HTF
    def test_fresh_levels_confluence_only(self):
        from quant_gold.report_levels import confluence
        fresh = {"date": "2026-12-25", "daily": {"s1": 3630.0, "r1": 3700.0}}
        self.assertTrue(confluence(fresh, 3631.0, "BUY", atr_value=2.0))
        self.assertFalse(confluence(fresh, 3660.0, "BUY", atr_value=2.0))
        self.assertFalse(confluence(None, 3631.0, "BUY", atr_value=2.0))

if __name__ == "__main__":
    unittest.main(verbosity=2)


class TestHealth(unittest.TestCase):
    def test_killswitch_resets_daily(self):
        from quant_gold.risk import KillSwitch
        k = KillSwitch(2.0, 1000.0)  # $20 daily limit
        t0 = 1766707200  # 2025-12-26 00:00 UTC approx
        k.record(-25.0, t0)
        self.assertTrue(k.blocked(t0 + 3600)[0])
        self.assertFalse(k.blocked(t0 + 90000)[0])  # next UTC day: reset

    def test_hybrid_working_order_lifecycle(self):
        from quant_gold.models import Signal
        cfg = Config(executor_role="executor"); store = Storage(":memory:")
        class FakeClient:
            def __init__(self): self.placed = []; self.cancelled = []
            def create_working_order(self, epic, direction, size, level, sl=None, tp=None):
                self.placed.append((direction, size, level, sl, tp))
                return {"dealReference": "ref1"}
            def confirm(self, ref): return {"dealId": "wo123"}
            def delete_working_order(self, deal_id): self.cancelled.append(deal_id)
            def positions(self): return []
        fc = FakeClient(); notes = []
        ex = Executor(cfg, store, client=fc, notify=notes.append)
        sig = Signal("BUY", 3600.0, 3590.0, 3620.0, 0.9, ["test"])
        ex.arm(sig, 0.5)
        ex.check_triggers(3607.9, 3608.1)
        self.assertEqual(fc.placed, [])
        ex.check_triggers(3603.9, 3604.1)
        self.assertEqual(len(fc.placed), 1)
        ex.check_triggers(3619.9, 3620.1)
        self.assertEqual(fc.cancelled, ["wo123"])
        self.assertEqual(len(ex.ram_pending), 1)
        ex.check_triggers(3603.9, 3604.1)
        self.assertEqual(len(fc.placed), 2)
        fired = ex.check_triggers(3599.9, 3600.0)
        self.assertEqual(len(fired), 1)
        self.assertEqual(len(ex.ram_pending), 0)

    def test_health_live_sections_and_isolated_failure(self):
        class FakeClient:
            def validate_gold(self, epic):
                return {"status": "CLOSED", "bid": 3636.62, "offer": 3637.12,
                        "spread": 0.50, "min_size": 0.01}
            def ping(self): return {}
            def equity(self): return 795.04, {}
            def positions(self): return []
            def working_orders(self): return []
            def client_sentiment(self, epic): return 70.7
        class FakeEx:
            paused = False; ram_pending = {}
        text = health_text(Config(), "demo", FakeEx(), FakeClient())
        self.assertIn("/health (live)", text)
        self.assertIn("equity $795.04", text)
        self.assertIn("GOLD CLOSED", text)
        self.assertIn("Ping Capital API", text)
        class BrokenClient(FakeClient):
            def validate_gold(self, epic): raise RuntimeError("api down")
        text2 = health_text(Config(), "demo", FakeEx(), BrokenClient())
        self.assertIn("Capital ERROR: api down", text2)  # isolated, no crash

class TestUsersLicense(unittest.TestCase):
    def test_vip_lifecycle_and_security(self):
        import tempfile, os
        from quant_gold.users import Users
        with tempfile.TemporaryDirectory() as d:
            st = Storage(os.path.join(d, "t.db"))
            users = Users(st, admin_chat_id="111")
            users.touch("111", "admin"); users.touch("222", "buyer")
            self.assertTrue(users.is_admin("111"))
            self.assertFalse(users.is_vip("222"))
            code = users.create_code("monthly")
            plan, exp = users.redeem("222", code)
            self.assertEqual(plan, "monthly"); self.assertTrue(users.is_vip("222"))
            plan2, _ = users.redeem("333", code)  # one-time: reuse rejected
            self.assertIsNone(plan2)
            self.assertIn("222", users.vip_chat_ids())
            users.revoke("222"); self.assertFalse(users.is_vip("222"))
            users.grant("222", "lifetime"); self.assertTrue(users.is_vip("222"))
            users.set_blocked("222", True); self.assertFalse(users.is_vip("222"))
            # spam: 21st command in window is limited
            users.touch("444", "spammer")
            limited = [users.rate_limited("444") for _ in range(21)]
            self.assertTrue(limited[-1])

class TestBackupCrypto(unittest.TestCase):
    def test_encrypt_decrypt_roundtrip(self):
        import tempfile, os, shutil
        if not shutil.which("openssl"):
            self.skipTest("openssl missing")
        from quant_gold.backup import encrypt, decrypt
        with tempfile.TemporaryDirectory() as d:
            src = os.path.join(d, "x.db")
            open(src, "wb").write(b"quant-gold-secret-db" * 100)
            enc = encrypt(src, "test-passphrase-123")
            self.assertNotIn(b"quant-gold-secret", open(enc, "rb").read())
            out = os.path.join(d, "y.db")
            decrypt(enc, out, "test-passphrase-123")
            self.assertEqual(open(out, "rb").read(), open(src, "rb").read())

class TestNoDuplicateFill(unittest.TestCase):
    def test_same_signal_cannot_refire(self):
        # Regression v1.5.2: Dec 29/30 same M15 signal filled 5 copies in ~20s.
        import tempfile, os
        from quant_gold.config import Config
        from quant_gold.storage import Storage
        from quant_gold.executor import Executor
        from quant_gold.models import Signal
        from quant_gold.paper import PaperBroker
        cwd = os.getcwd()
        with tempfile.TemporaryDirectory() as d:
            os.chdir(d)
            cfg = Config(); cfg.executor_role = "executor"
            ex = Executor(cfg, Storage(os.path.join(d, "t.db")), paper=PaperBroker())
            sig = Signal("SELL", 3559.81, 3566.06, 3547.31, 0.85)
            ex.arm(sig, 1.0)
            fired = ex.check_triggers(3559.50, 3560.00)  # entry crossed
            self.assertEqual(len(fired), 1)
            # main loop re-evaluates same signal seconds later: must be blocked
            _, status = ex.arm(sig, 1.0)
            self.assertIn("duplicate blocked", status)
            self.assertEqual(ex.check_triggers(3559.50, 3560.00), [])
        os.chdir(cwd)
