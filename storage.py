"""SQLite state: trades, RAM-pending persistence, AI feature weights, events.
Executor (VPS) owns this DB; Local syncs a read-only copy for reports."""
from __future__ import annotations
import json, sqlite3, time

SCHEMA = """
CREATE TABLE IF NOT EXISTS trades(
 id INTEGER PRIMARY KEY, deal_id TEXT UNIQUE, direction TEXT, size REAL,
 entry REAL, sl REAL, tp REAL, exit_price REAL, pnl REAL, r REAL,
 opened_ts REAL, closed_ts REAL, session TEXT, setup TEXT, features TEXT);
CREATE TABLE IF NOT EXISTS pending(
 idempotency_key TEXT PRIMARY KEY, direction TEXT, trigger_price REAL,
 sl REAL, tp REAL, size REAL, score REAL, features TEXT, created_ts REAL,
 expires_ts REAL, status TEXT DEFAULT 'armed');
CREATE TABLE IF NOT EXISTS weights(feature TEXT PRIMARY KEY, weight REAL, wins INTEGER, losses INTEGER);
CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY, ts REAL, kind TEXT, detail TEXT);
CREATE TABLE IF NOT EXISTS kv(k TEXT PRIMARY KEY, v TEXT);
"""

class Storage:
    def __init__(self, path="quant_gold.db"):
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA); self.db.commit()
    def event(self, kind, detail=""):
        self.db.execute("INSERT INTO events(ts,kind,detail) VALUES(?,?,?)", (time.time(), kind, str(detail)))
        self.db.commit()
    def save_pending(self, key, sig, size, expires_ts):
        self.db.execute("""INSERT OR REPLACE INTO pending VALUES(?,?,?,?,?,?,?,?,?,?,'armed')""",
            (key, sig.direction, sig.entry, sig.sl, sig.tp, size, sig.score,
             json.dumps(sig.features), time.time(), expires_ts)); self.db.commit()
    def armed_pending(self):
        return [dict(r) for r in self.db.execute("SELECT * FROM pending WHERE status='armed'")]
    def pending_status(self, key):
        row = self.db.execute("SELECT status FROM pending WHERE idempotency_key=?", (key,)).fetchone()
        return row["status"] if row else None
    def set_pending_status(self, key, status):
        self.db.execute("UPDATE pending SET status=? WHERE idempotency_key=?", (status, key)); self.db.commit()
    def record_trade(self, t: dict):
        cols = ["deal_id","direction","size","entry","sl","tp","exit_price","pnl","r",
                "opened_ts","closed_ts","session","setup","features"]
        vals = [json.dumps(t[c]) if c == "features" and isinstance(t.get(c), dict) else t.get(c) for c in cols]
        self.db.execute(f"INSERT OR REPLACE INTO trades({','.join(cols)}) VALUES({','.join('?'*len(cols))})", vals)
        self.db.commit()
    def trades(self, since=0):
        return [dict(r) for r in self.db.execute("SELECT * FROM trades WHERE closed_ts>=? ORDER BY closed_ts", (since,))]
    def get_weights(self, defaults: dict) -> dict:
        out = dict(defaults)
        for r in self.db.execute("SELECT * FROM weights"): out[r["feature"]] = r["weight"]
        return out
    def update_weights(self, features: dict, won: bool, lr=0.05):
        """Online logistic/Bayesian-style update: nudge weights of present features."""
        for f, v in features.items():
            if v is not True: continue
            row = self.db.execute("SELECT * FROM weights WHERE feature=?", (f,)).fetchone()
            w, wins, losses = (row["weight"], row["wins"], row["losses"]) if row else (0.0, 0, 0)
            w = max(-1.5, min(1.5, w + (lr if won else -lr)))
            wins += 1 if won else 0; losses += 0 if won else 1
            self.db.execute("INSERT OR REPLACE INTO weights VALUES(?,?,?,?)", (f, w, wins, losses))
        self.db.commit()
    def kv_set(self, k, v):
        self.db.execute("INSERT OR REPLACE INTO kv VALUES(?,?)", (k, str(v))); self.db.commit()
    def kv_get(self, k, default=None):
        r = self.db.execute("SELECT v FROM kv WHERE k=?", (k,)).fetchone()
        return r["v"] if r else default
