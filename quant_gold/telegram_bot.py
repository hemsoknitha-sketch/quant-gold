"""Telegram BOT control (optional; disabled without token).
Only TELEGRAM_ALLOWED_CHAT_ID may command. Token lives in .env only, never git."""
from __future__ import annotations
import json, os, urllib.request, urllib.parse

class TelegramBot:
    def __init__(self):
        self.token = os.environ.get("TELEGRAM_BOT_TOKEN", "")
        self.allowed = os.environ.get("TELEGRAM_ALLOWED_CHAT_ID", "")
        self.offset = 0
    @property
    def enabled(self): return bool(self.token)
    def _api(self, method, params):
        url = f"https://api.telegram.org/bot{self.token}/{method}"
        data = json.dumps(params).encode()
        req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=20) as r:
            resp = json.loads(r.read().decode())
        if not resp.get("ok"):
            raise RuntimeError(f"{method}: {resp.get('description')}")
        return resp
    def reset_menu(self):
        """Clear stale cached commands/menu, register fresh command list."""
        if not self.enabled: return
        commands = [
            {"command": "start", "description": "Start / help"},
            {"command": "vip", "description": "Become VIP"},
            {"command": "redeem", "description": "Redeem license code"},
            {"command": "signal", "description": "Pending gold signal (VIP)"},
            {"command": "price", "description": "Gold price now"},
            {"command": "support", "description": "Contact support"},
            {"command": "health", "description": "VPS + Capital live health (admin)"},
            {"command": "status", "description": "Bot status"},
            {"command": "positions", "description": "Open positions"},
            {"command": "report", "description": "Performance report"},
            {"command": "pause", "description": "Pause new entries"},
            {"command": "resume", "description": "Resume entries"},
            {"command": "closeall", "description": "Close all (needs CONFIRM)"},
            {"command": "mode", "description": "Trading mode"},
        ]
        try:
            self._api("deleteWebhook", {"drop_pending_updates": True})
            self._api("deleteMyCommands", {})
            self._api("setMyCommands", {"commands": commands})
            self._api("setChatMenuButton", {"menu_button": {"type": "commands"}})
            got = self._api("getMyCommands", {}).get("result", [])
            print(f"[telegram] menu/commands reset OK: {[c['command'] for c in got]}")
        except Exception as e:
            print(f"[telegram] menu reset failed: {e}")
    def send(self, text):
        self.send_to(self.allowed, text)
    def send_to(self, chat_id, text):
        if not self.enabled or not chat_id: return
        try: self._api("sendMessage", {"chat_id": chat_id, "text": text[:4000]})
        except Exception as e: print(f"[telegram] send failed: {e}")
    def poll_commands(self):
        """Returns [(chat_id, username, command)]; authorization enforced by caller roles."""
        if not self.enabled: return []
        try:
            resp = self._api("getUpdates", {"offset": self.offset, "timeout": 0})
        except Exception as e:
            print(f"[telegram] getUpdates failed: {e}"); return []
        cmds = []
        for upd in resp.get("result", []):
            self.offset = upd["update_id"] + 1
            msg = upd.get("message", {})
            chat_id = str(msg.get("chat", {}).get("id", ""))
            text = (msg.get("text") or "").strip()
            username = msg.get("from", {}).get("username", "")
            if text.startswith("/"): cmds.append((chat_id, username, text))
        return cmds

def handle_command(cmd, executor, status_fn, close_all_fn):
    parts = cmd.split(); name = parts[0].lower()
    if name == "/health": return status_fn(health=True)
    if name == "/status": return status_fn()
    if name == "/positions": return status_fn(positions_only=True)
    if name == "/report": return status_fn(report=True)
    if name == "/mode": return status_fn(mode_only=True)
    if name == "/pause": executor.paused = True; return "⏸️ Paused: no new entries (open SL/TP still server-side)"
    if name == "/resume": executor.paused = False; return "▶️ Resumed"
    if name == "/closeall":
        if len(parts) > 1 and parts[1] == "CONFIRM": return close_all_fn()
        return "⚠️ Send /closeall CONFIRM to close everything"
    return "Commands: /health /status /positions /report /pause /resume /closeall CONFIRM /mode"
