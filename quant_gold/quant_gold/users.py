"""VIP licensing + user security. Roles: admin > vip > free; blocked = banned.
License plans: monthly=30d, yearly=365d, lifetime=100y. Codes are one-time,
stored only as salted SHA-256 hashes. Rate-limit + audit every command."""
from __future__ import annotations
import hashlib, secrets, time
from datetime import datetime, timezone, timedelta

PLANS = {"monthly": 30, "yearly": 365, "lifetime": 36500}
SUPPORT = "@AngkorQuantSupport"

SCHEMA = """
CREATE TABLE IF NOT EXISTS users(
 chat_id TEXT PRIMARY KEY, username TEXT, role TEXT DEFAULT 'free',
 plan TEXT, expires_ts REAL, joined_ts REAL, last_seen_ts REAL,
 blocked INTEGER DEFAULT 0, strikes INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS license_codes(
 code_hash TEXT PRIMARY KEY, plan TEXT, created_ts REAL,
 used_by TEXT, used_ts REAL);
CREATE TABLE IF NOT EXISTS audit(
 id INTEGER PRIMARY KEY, ts REAL, chat_id TEXT, action TEXT, detail TEXT);
"""

class Users:
    def __init__(self, storage, admin_chat_id):
        self.db = storage.db
        self.admin = str(admin_chat_id or "")
        self.db.executescript(SCHEMA); self.db.commit()
        self._rate = {}  # chat_id -> [timestamps]

    def audit(self, chat_id, action, detail=""):
        self.db.execute("INSERT INTO audit(ts,chat_id,action,detail) VALUES(?,?,?,?)",
                        (time.time(), str(chat_id), action, str(detail)[:300]))
        self.db.commit()

    def touch(self, chat_id, username=""):
        chat_id = str(chat_id); now = time.time()
        row = self.db.execute("SELECT * FROM users WHERE chat_id=?", (chat_id,)).fetchone()
        role = "admin" if chat_id == self.admin else (row["role"] if row else "free")
        if row:
            self.db.execute("UPDATE users SET username=?, role=?, last_seen_ts=? WHERE chat_id=?",
                            (username or row["username"], role, now, chat_id))
        else:
            self.db.execute("INSERT INTO users VALUES(?,?,?,NULL,NULL,?,?,0,0)",
                            (chat_id, username, role, now, now))
            self.audit(chat_id, "join", username)
        self.db.commit()
        return self.get(chat_id)

    def get(self, chat_id):
        row = self.db.execute("SELECT * FROM users WHERE chat_id=?", (str(chat_id),)).fetchone()
        return dict(row) if row else None

    def is_admin(self, chat_id):
        return str(chat_id) == self.admin and bool(self.admin)

    def is_vip(self, chat_id):
        if self.is_admin(chat_id):
            return True
        u = self.get(chat_id)
        return bool(u and not u["blocked"] and u["role"] == "vip"
                    and u["expires_ts"] and u["expires_ts"] > time.time())

    def rate_limited(self, chat_id, limit=20, window=60):
        """Anti-spam: >limit commands/window -> strike; 3 strikes -> blocked."""
        chat_id = str(chat_id); now = time.time()
        hits = [t for t in self._rate.get(chat_id, []) if now - t < window]
        hits.append(now); self._rate[chat_id] = hits
        if len(hits) <= limit:
            return False
        u = self.get(chat_id)
        strikes = (u["strikes"] if u else 0) + 1
        blocked = 1 if strikes >= 3 and not self.is_admin(chat_id) else 0
        self.db.execute("UPDATE users SET strikes=?, blocked=MAX(blocked,?) WHERE chat_id=?",
                        (strikes, blocked, chat_id)); self.db.commit()
        self.audit(chat_id, "spam_strike", f"strikes={strikes} blocked={blocked}")
        return True

    # ---- licensing ----
    @staticmethod
    def _hash(code):
        return hashlib.sha256(("quant-gold|" + code.strip().upper()).encode()).hexdigest()

    def create_code(self, plan):
        if plan not in PLANS:
            raise ValueError(f"plan must be one of {list(PLANS)}")
        code = "QG-" + plan[:2].upper() + "-" + secrets.token_hex(6).upper()
        self.db.execute("INSERT INTO license_codes VALUES(?,?,?,NULL,NULL)",
                        (self._hash(code), plan, time.time())); self.db.commit()
        return code

    def redeem(self, chat_id, code):
        chat_id = str(chat_id)
        row = self.db.execute("SELECT * FROM license_codes WHERE code_hash=?",
                              (self._hash(code),)).fetchone()
        if not row:
            self.audit(chat_id, "redeem_fail", "bad code"); return None, "❌ Invalid license code."
        if row["used_by"]:
            self.audit(chat_id, "redeem_fail", "code reused"); return None, "❌ Code already used."
        plan = row["plan"]
        self.db.execute("UPDATE license_codes SET used_by=?, used_ts=? WHERE code_hash=?",
                        (chat_id, time.time(), self._hash(code)))
        expires = self.grant(chat_id, plan)
        self.audit(chat_id, "redeem_ok", plan)
        return plan, expires

    def grant(self, chat_id, plan):
        chat_id = str(chat_id)
        u = self.get(chat_id) or self.touch(chat_id)
        base = max(time.time(), u["expires_ts"] or 0)  # extend, never shorten
        expires = base + PLANS[plan] * 86400
        self.db.execute("UPDATE users SET role='vip', plan=?, expires_ts=?, blocked=0 WHERE chat_id=?",
                        (plan, expires, chat_id)); self.db.commit()
        self.audit(chat_id, "grant", plan)
        return expires

    def revoke(self, chat_id):
        self.db.execute("UPDATE users SET role='free', plan=NULL, expires_ts=NULL WHERE chat_id=?",
                        (str(chat_id),)); self.db.commit()
        self.audit(chat_id, "revoke")

    def set_blocked(self, chat_id, blocked=True):
        self.db.execute("UPDATE users SET blocked=? WHERE chat_id=?",
                        (1 if blocked else 0, str(chat_id))); self.db.commit()
        self.audit(chat_id, "block" if blocked else "unblock")

    def vip_chat_ids(self):
        now = time.time()
        ids = [r["chat_id"] for r in self.db.execute(
            "SELECT chat_id FROM users WHERE blocked=0 AND role='vip' AND expires_ts>?",
            (now,))]
        if self.admin and self.admin not in ids:
            ids.append(self.admin)
        return ids

    def list_users(self, limit=30):
        return [dict(r) for r in self.db.execute(
            "SELECT * FROM users ORDER BY joined_ts DESC LIMIT ?", (limit,))]

    def stats(self):
        now = time.time()
        q = lambda sql, p=(): self.db.execute(sql, p).fetchone()[0]
        return {
            "total": q("SELECT COUNT(*) FROM users"),
            "vip_active": q("SELECT COUNT(*) FROM users WHERE role='vip' AND expires_ts>? AND blocked=0", (now,)),
            "blocked": q("SELECT COUNT(*) FROM users WHERE blocked=1"),
            "codes_unused": q("SELECT COUNT(*) FROM license_codes WHERE used_by IS NULL"),
            "codes_used": q("SELECT COUNT(*) FROM license_codes WHERE used_by IS NOT NULL"),
        }

def fmt_expiry(ts):
    if not ts:
        return "-"
    dt = datetime.fromtimestamp(ts, timezone(timedelta(hours=7)))
    days = max(0, int((ts - time.time()) / 86400))
    return f"{dt:%Y-%m-%d} ({days}d left)" if days < 3650 else "Lifetime ♾️"
