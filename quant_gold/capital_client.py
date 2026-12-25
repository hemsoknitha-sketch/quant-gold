"""Capital.com REST + WebSocket client (stdlib urllib; websockets optional).
Verified 2026-12-25 from official capital-com-sv/capital-api-postman collection.
Rate limits ~10 req/s, order POST 1/0.1s: we pace and back off on 429 (no evasion)."""
from __future__ import annotations
import http.client, json, os, threading, time, urllib.request, urllib.error
from urllib.parse import urlparse
from .models import Candle

BASES = {"demo": "https://demo-api-capital.backend-capital.com",
         "live": "https://api-capital.backend-capital.com"}
WS = {"demo": "wss://demo-api-streaming-capital.backend-capital.com/connect",
      "live": "wss://api-streaming-capital.backend-capital.com/connect"}
RESOLUTIONS = {"M5": "MINUTE_5", "M15": "MINUTE_15", "H1": "HOUR", "H4": "HOUR_4", "D1": "DAY"}

class CapitalError(Exception): pass
class RateLimitStop(CapitalError): pass

class CapitalClient:
    def __init__(self, env="demo"):
        self.env = env; self.base = BASES[env]
        self.api_key = os.environ.get("CAPITAL_API_KEY", "")
        self.identifier = os.environ.get("CAPITAL_IDENTIFIER", "")
        self.password = os.environ.get("CAPITAL_API_PASSWORD", "")
        self.cst = ""; self.security_token = ""
        self._lock = threading.Lock(); self._last_call = 0.0; self._last_order = 0.0
        self._conn = None; self._host = urlparse(self.base).hostname

    def _pace(self, order=False):
        with self._lock:
            now = time.time()
            wait = max(0.0, 0.11 - (now - self._last_call))
            if order: wait = max(wait, 0.11 - (now - self._last_order))
            if wait: time.sleep(wait)
            self._last_call = time.time()
            if order: self._last_order = time.time()

    def _request(self, method, path, body=None, order=False, retry_auth=True, pace=True):
        """Persistent HTTPS connection (keep-alive): avoids TLS handshake per call,
        the single biggest latency win from a distant VPS."""
        if pace: self._pace(order)
        headers = {"Content-Type": "application/json", "X-CAP-API-KEY": self.api_key,
                   "Connection": "keep-alive"}
        if self.cst: headers["CST"] = self.cst
        if self.security_token: headers["X-SECURITY-TOKEN"] = self.security_token
        payload = json.dumps(body).encode() if body is not None else None
        with self._lock:
            for attempt in (1, 2):
                try:
                    if self._conn is None:
                        self._conn = http.client.HTTPSConnection(self._host, 443, timeout=15)
                    self._conn.request(method, path, body=payload, headers=headers)
                    resp = self._conn.getresponse()
                    text = resp.read().decode(errors="ignore")
                    status, resp_headers = resp.status, resp.headers
                    break
                except (http.client.HTTPException, OSError):
                    self._conn = None
                    if attempt == 2: raise
        if status == 429:
            raise RateLimitStop(f"429 rate limit on {path}: {text[:200]}")
        if status == 401 and retry_auth and "session" not in path:
            self.login(); return self._request(method, path, body, order, retry_auth=False)
        if status >= 400:
            raise CapitalError(f"{method} {path} -> {status}: {text[:300]}")
        return json.loads(text or "{}"), resp_headers

    def login(self):
        data, headers = self._request("POST", "/api/v1/session",
            {"identifier": self.identifier, "password": self.password})
        self.cst = headers.get("CST", ""); self.security_token = headers.get("X-SECURITY-TOKEN", "")
        if not self.cst: raise CapitalError("login: no CST header returned")
        return data

    def ping(self): return self._request("GET", "/api/v1/ping", pace=False)[0]  # raw latency, no artificial pacing
    def accounts(self): return self._request("GET", "/api/v1/accounts")[0]
    def equity(self):
        accs = self.accounts().get("accounts", [])
        if not accs: raise CapitalError("no accounts")
        a = next((x for x in accs if x.get("preferred")), accs[0])
        bal = a.get("balance", {})
        return float(bal.get("balance", 0) or 0), a
    def positions(self): return self._request("GET", "/api/v1/positions")[0].get("positions", [])
    def working_orders(self): return self._request("GET", "/api/v1/workingorders")[0].get("workingOrders", [])
    def market(self, epic="GOLD"): return self._request("GET", f"/api/v1/markets/{epic}")[0]
    def confirm(self, deal_reference): return self._request("GET", f"/api/v1/confirms/{deal_reference}")[0]
    def client_sentiment(self, market_id="GOLD"):
        """GET /clientsentiment/{marketId} if available; defensive, optional."""
        try:
            data = self._request("GET", f"/api/v1/clientsentiment/{market_id}")[0]
        except Exception:
            return None
        def find_long(obj):
            if isinstance(obj, dict):
                for k, v in obj.items():
                    if "long" in k.lower() and isinstance(v, (int, float)): return float(v)
                    r = find_long(v)
                    if r is not None: return r
            if isinstance(obj, list):
                for v in obj:
                    r = find_long(v)
                    if r is not None: return r
            return None
        return find_long(data)
    def history_activity(self): return self._request("GET", "/api/v1/history/activity")[0]
    def history_transactions(self): return self._request("GET", "/api/v1/history/transactions")[0]

    def validate_gold(self, epic="GOLD"):
        """Fail safe if GOLD is not tradeable / rules unknown."""
        m = self.market(epic)
        snap, rules = m.get("snapshot", {}), m.get("dealingRules", {})
        status = snap.get("marketStatus", "")
        tradeable = status in ("TRADEABLE", "OPEN", "")
        min_size = float((rules.get("minDealSize") or {}).get("value", 0.01) or 0.01)
        bid = float(snap.get("bid", 0) or 0); offer = float(snap.get("offer", snap.get("ask", 0)) or 0)
        return {"status": status, "tradeable": tradeable, "min_size": min_size, "bid": bid, "offer": offer,
                "spread": round(offer - bid, 4) if bid and offer else None, "raw_rules": rules}

    def candles(self, epic, timeframe, max_n=200, to_ts=None):
        res = RESOLUTIONS[timeframe]
        path = f"/api/v1/prices/{epic}?resolution={res}&max={max_n}"
        if to_ts:
            from datetime import datetime, timezone
            path += "&to=" + datetime.fromtimestamp(to_ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")
        data = self._request("GET", path)[0]
        out = []
        for p in data.get("prices", []):
            def mid(field):
                v = p.get(field, {})
                if isinstance(v, dict):
                    b, a = v.get("bid"), v.get("ask", v.get("offer"))
                    vals = [x for x in (b, a) if x is not None]
                    return sum(vals)/len(vals) if vals else 0.0
                return float(v or 0)
            ts = p.get("snapshotTimeUTC") or p.get("snapshotTime") or ""
            try:
                from datetime import datetime, timezone
                epoch = datetime.fromisoformat(str(ts).replace("Z", "+00:00")).timestamp()
            except Exception: epoch = time.time()
            out.append(Candle(epoch, mid("openPrice"), mid("highPrice"), mid("lowPrice"), mid("closePrice"),
                              float(p.get("lastTradedVolume", 0) or 0)))
        return out

    def candles_history(self, epic, timeframe, total=10000, chunk=1000):
        """Page backwards with the `to` parameter until `total` candles or data ends."""
        out, to_ts = [], None
        while len(out) < total:
            batch = [c for c in self.candles(epic, timeframe, max_n=chunk, to_ts=to_ts) if c.close > 0]
            if not batch: break
            out = batch + out
            oldest = min(c.ts for c in batch)
            if to_ts is not None and oldest >= to_ts: break
            to_ts = oldest - 1
            if len(batch) < chunk // 2: break
        seen, dedup = set(), []
        for c in sorted(out, key=lambda x: x.ts):
            if c.ts not in seen: seen.add(c.ts); dedup.append(c)
        return dedup[-total:]

    def open_position(self, epic, direction, size, sl, tp):
        body = {"epic": epic, "direction": direction, "size": size,
                "guaranteedStop": False, "stopLevel": sl, "profitLevel": tp}
        data = self._request("POST", "/api/v1/positions", body, order=True)[0]
        ref = data.get("dealReference")
        return self.confirm(ref) if ref else data

    def update_position(self, deal_id, sl=None, tp=None):
        body = {}
        if sl is not None: body["stopLevel"] = sl
        if tp is not None: body["profitLevel"] = tp
        return self._request("PUT", f"/api/v1/positions/{deal_id}", body, order=True)[0]

    def close_position(self, deal_id):
        return self._request("DELETE", f"/api/v1/positions/{deal_id}", order=True)[0]

    def create_working_order(self, epic, direction, size, level, sl=None, tp=None):
        body = {"epic": epic, "direction": direction, "size": size, "level": level, "type": "LIMIT"}
        if sl is not None: body["stopLevel"] = sl
        if tp is not None: body["profitLevel"] = tp
        return self._request("POST", "/api/v1/workingorders", body, order=True)[0]

    def delete_working_order(self, deal_id):
        return self._request("DELETE", f"/api/v1/workingorders/{deal_id}", order=True)[0]

    def stream_quotes(self, epic, on_quote, stop_event):
        """WebSocket quote stream; falls back to REST polling if WS unavailable.
        on_quote(bid, offer). Defensive payload parsing (bid/offer|ask variants)."""
        try:
            import websockets, asyncio
        except ImportError:
            return self._poll_quotes(epic, on_quote, stop_event)
        async def run():
            async with websockets.connect(WS[self.env]) as ws:
                await ws.send(json.dumps({
                    "destination": "marketData.subscribe", "correlationId": "1",
                    "cst": self.cst, "securityToken": self.security_token,
                    "payload": {"epics": [epic]}}))
                last_ping = time.time()
                while not stop_event.is_set():
                    try:
                        msg = await asyncio.wait_for(ws.recv(), timeout=5)
                    except asyncio.TimeoutError:
                        msg = None
                    if time.time() - last_ping > 30:
                        await ws.send(json.dumps({"destination": "ping", "correlationId": "p",
                            "cst": self.cst, "securityToken": self.security_token}))
                        last_ping = time.time()
                    if msg:
                        try:
                            d = json.loads(msg); p = d.get("payload", d)
                            bid = p.get("bid"); offer = p.get("offer", p.get("ask"))
                            if bid and offer: on_quote(float(bid), float(offer))
                        except Exception: pass
        try:
            import asyncio; asyncio.run(run())
        except Exception:
            if not stop_event.is_set(): self._poll_quotes(epic, on_quote, stop_event)

    def _poll_quotes(self, epic, on_quote, stop_event):
        while not stop_event.is_set():
            try:
                v = self.validate_gold(epic)
                if v["bid"] and v["offer"]: on_quote(v["bid"], v["offer"])
            except RateLimitStop: raise
            except Exception: pass
            stop_event.wait(2.0)
