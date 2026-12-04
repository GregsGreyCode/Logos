"""The Logos homelab alerts service: what the household agent knows about the homelab's alerts.

The homelab's alerts (Mimir's Alertmanager) and the weekly patcher's notices went only to the admin's
phone (Pushover). This service keeps a copy, so the household agent can answer "is anything wrong
with the homelab?" or "did the patching go through?". Pushover is unchanged.

Two listeners, both standard library only:

  * **Ingest** (``ALERTS_INGEST_PORT``, published on the LAN): the homelab posts here with the
    ingest token (``Authorization: Bearer <token>``). Nothing an agent can reach.

      - ``POST /ingest/alertmanager``: an Alertmanager webhook (version 4). Each alert is stored by
        ``fingerprint`` + ``startsAt``; a later "resolved" for it closes it.
      - ``POST /ingest/notice``: ``{"source": "patcher", "title": "...", "message": "...",
        "priority": 0}`` (priority -2..2, as Pushover's).

  * **MCP** (``ALERTS_PORT``, on the Docker bridge): the agent, with its own bearer token. Read only:
    ``recent_alerts`` (what is firing now and what happened in the last hours) and
    ``alert_history`` (the last days). An agent can never add, change or silence anything.

Everything is kept 30 days (``KEEP_DAYS``) in SQLite (``$ALERTS_DB``). Text is cut to
``MAX_TEXT`` characters and at most ``MAX_PER_POST`` alerts are taken from one post.
"""
from __future__ import annotations

import hmac
import json
import os
import sqlite3
import threading
import time
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, List, Optional, Tuple

PROTOCOL_VERSION = "2025-06-18"
KEEP_DAYS = 30
MAX_TEXT = 1000
MAX_FIELD = 200
MAX_PER_POST = 200
MAX_BODY = 1_000_000
MAX_ROWS = 100              # rows in one tool answer
DAY = 24 * 3600


def clip(value: Any, n: int = MAX_FIELD) -> str:
    text = " ".join(str(value or "").split()) if n <= MAX_FIELD else str(value or "").strip()
    return text if len(text) <= n else text[: n - 1] + "…"


def parse_time(value: Any) -> Optional[float]:
    """An RFC 3339 time from Alertmanager, or None (its zero time 0001-01-01 means "not ended")."""
    text = str(value or "").strip()
    if not text or text.startswith("0001-"):
        return None
    text = text.replace("Z", "+00:00")
    if "." in text:                                  # Go writes nanoseconds; Python takes micro
        head, rest = text.split(".", 1)
        digits = "".join(c for c in rest if c.isdigit())
        tail = rest[len(digits):]
        text = f"{head}.{digits[:6]}{tail}"
    try:
        t = datetime.fromisoformat(text)
    except ValueError:
        return None
    if t.tzinfo is None:
        t = t.replace(tzinfo=timezone.utc)
    return t.timestamp()


def iso(ts: Optional[float]) -> str:
    return "" if ts is None else datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class Store:
    def __init__(self, path: str, clock=time.time):
        self.clock = clock
        self.lock = threading.Lock()
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS alerts (
                key TEXT PRIMARY KEY, name TEXT, severity TEXT, summary TEXT, labels TEXT,
                status TEXT, starts REAL, ends REAL, updated REAL);
            CREATE TABLE IF NOT EXISTS notices (
                id INTEGER PRIMARY KEY AUTOINCREMENT, source TEXT, title TEXT, message TEXT,
                priority INTEGER, at REAL);
            CREATE INDEX IF NOT EXISTS alerts_updated ON alerts(updated);
            CREATE INDEX IF NOT EXISTS notices_at ON notices(at);
        """)

    def prune(self) -> None:
        cut = self.clock() - KEEP_DAYS * DAY
        self.db.execute("DELETE FROM alerts WHERE updated < ?", (cut,))
        self.db.execute("DELETE FROM notices WHERE at < ?", (cut,))

    # ── ingest ──

    def add_alertmanager(self, body: Any) -> int:
        if not isinstance(body, dict) or not isinstance(body.get("alerts"), list):
            raise ValueError("not an Alertmanager webhook: no alerts list")
        now, n = self.clock(), 0
        with self.lock, self.db:
            for a in body["alerts"][:MAX_PER_POST]:
                if not isinstance(a, dict):
                    continue
                labels = {clip(k, 60): clip(v) for k, v in (a.get("labels") or {}).items()} if isinstance(a.get("labels"), dict) else {}
                ann = a.get("annotations") if isinstance(a.get("annotations"), dict) else {}
                starts = parse_time(a.get("startsAt")) or now
                status = "resolved" if str(a.get("status") or body.get("status")) == "resolved" else "firing"
                ends = parse_time(a.get("endsAt")) if status == "resolved" else None
                fp = clip(a.get("fingerprint") or json.dumps(labels, sort_keys=True), 120)
                key = f"{fp}@{int(starts)}"
                summary = clip(ann.get("summary") or ann.get("description") or "", MAX_TEXT)
                self.db.execute(
                    "INSERT INTO alerts(key, name, severity, summary, labels, status, starts, ends, updated) "
                    "VALUES (?,?,?,?,?,?,?,?,?) ON CONFLICT(key) DO UPDATE SET "
                    "summary=excluded.summary, labels=excluded.labels, severity=excluded.severity, "
                    "status=excluded.status, ends=excluded.ends, updated=excluded.updated",
                    (key, labels.get("alertname", "unnamed"), labels.get("severity", ""), summary,
                     json.dumps(labels, sort_keys=True, ensure_ascii=False), status, starts, ends, now))
                n += 1
            self.prune()
        return n

    def add_notice(self, body: Any) -> None:
        if not isinstance(body, dict):
            raise ValueError("a notice is a JSON object")
        title, message = clip(body.get("title")), clip(body.get("message"), MAX_TEXT)
        if not title and not message:
            raise ValueError("a notice needs a title or a message")
        try:
            priority = max(-2, min(2, int(body.get("priority") or 0)))
        except (TypeError, ValueError):
            priority = 0
        with self.lock, self.db:
            self.db.execute("INSERT INTO notices(source, title, message, priority, at) VALUES (?,?,?,?,?)",
                            (clip(body.get("source") or "homelab", 40), title, message, priority, self.clock()))
            self.prune()

    # ── what the agent reads ──

    def _alert_view(self, row) -> Dict[str, Any]:
        name, severity, summary, labels, status, starts, ends = row
        out = {"alert": name, "status": status, "severity": severity, "summary": summary,
               "started": iso(starts)}
        if ends:
            out["ended"] = iso(ends)
        try:
            lab = json.loads(labels)
        except ValueError:
            lab = {}
        where = {k: v for k, v in lab.items() if k in ("host_name", "instance", "job", "pool", "vdev", "agent", "service")}
        if where:
            out["where"] = where
        return out

    def recent(self, hours: float) -> Dict[str, Any]:
        hours = max(1.0, min(float(hours or 24), 24.0 * KEEP_DAYS))
        since = self.clock() - hours * 3600
        cols = "name, severity, summary, labels, status, starts, ends"
        with self.lock:
            firing = self.db.execute(f"SELECT {cols} FROM alerts WHERE status='firing' ORDER BY starts DESC LIMIT ?",
                                     (MAX_ROWS,)).fetchall()
            resolved = self.db.execute(f"SELECT {cols} FROM alerts WHERE status='resolved' AND updated >= ? "
                                       "ORDER BY updated DESC LIMIT ?", (since, MAX_ROWS)).fetchall()
            notices = self.db.execute("SELECT source, title, message, priority, at FROM notices WHERE at >= ? "
                                      "ORDER BY at DESC LIMIT ?", (since, MAX_ROWS)).fetchall()
        return {"hours": hours,
                "firing_now": [self._alert_view(r) for r in firing],
                "resolved": [self._alert_view(r) for r in resolved],
                "notices": [{"source": s, "title": t, "message": m, "priority": p, "at": iso(a)}
                            for s, t, m, p, a in notices],
                "note": ("Alerts come from the homelab's monitoring (Alertmanager); notices from homelab jobs "
                         "such as the weekly patcher. The Household Admin also gets each of them on their phone.")}

    def history(self, days: float) -> Dict[str, Any]:
        days = max(1.0, min(float(days or 7), float(KEEP_DAYS)))
        out = self.recent(days * 24)
        out["days"] = days
        return out


# Settings › Permissions (4 Dec): what an agent is told when the household admin turned its alerts off.
ALERTS_OFF = ("the homelab's alerts are turned off for you in Settings › Permissions (Home network, Homelab alerts). "
              "Whoever manages Logos, or the household's admin, can turn them back on there; whoever manages Logos still gets every alert on their phone. Say so "
              "if asked, and do not try again.")


class Service:
    def __init__(self, store: Store, agents: Dict[str, Dict[str, Any]], ingest_token: str, log=print,
                 off_file: Optional[str] = None):
        self.store, self.agents, self.ingest_token, self.log = store, agents, ingest_token, log
        # A small file beside the config, written by the host (gateway/alerts_host.py) from the permissions table:
        # {"off": [agents]}. Read at each call, so a change needs no restart (a restart would miss what the homelab
        # posts meanwhile). No file, or one that cannot be read: nothing is turned off.
        self.off_file = off_file

    def turned_off(self, agent: str) -> bool:
        if not self.off_file:
            return False
        try:
            with open(self.off_file) as f:
                return agent in (json.load(f).get("off") or [])
        except (OSError, ValueError, AttributeError, TypeError):
            return False

    def agent_for_token(self, token: str) -> Optional[str]:
        for name, a in self.agents.items():
            if token and a.get("token") and hmac.compare_digest(token.encode(), a["token"].encode()):
                return name
        return None

    def ingest_ok(self, token: str) -> bool:
        return bool(token and self.ingest_token) and hmac.compare_digest(token.encode(), self.ingest_token.encode())


TOOLS = [
    {"name": "recent_alerts",
     "description": ("The homelab's alerts and job notices (for example the weekly patching): what is firing "
                     "right now, and what fired, resolved or was reported in the last `hours` (default 24). "
                     "Read only."),
     "inputSchema": {"type": "object", "properties": {
         "hours": {"type": "number", "description": "How far back, in hours (1 to 720). Default 24."}}}},
    {"name": "alert_history",
     "description": "The same, for the last `days` (1 to 30, default 7): to see whether something keeps happening.",
     "inputSchema": {"type": "object", "properties": {
         "days": {"type": "number", "description": "How many days back (1 to 30). Default 7."}}}},
]


def handle_rpc(svc: Service, agent: str, req: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    method, rid = req.get("method"), req.get("id")
    if rid is None:
        return None
    if method == "initialize":
        version = (req.get("params") or {}).get("protocolVersion") or PROTOCOL_VERSION
        result: Any = {"protocolVersion": version, "capabilities": {"tools": {}},
                       "serverInfo": {"name": "logos-alerts", "version": "1"}}
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = {"tools": [] if svc.turned_off(agent) else TOOLS}
    elif method == "tools/call":
        params = req.get("params") or {}
        args = params.get("arguments") or {}
        name = params.get("name")
        calls = {"recent_alerts": lambda: svc.store.recent(args.get("hours") or 24),
                 "alert_history": lambda: svc.store.history(args.get("days") or 7)}
        if name not in calls:
            return {"jsonrpc": "2.0", "id": rid, "error": {"code": -32602, "message": f"unknown tool: {name}"}}
        if svc.turned_off(agent):
            svc.log(f"{agent} {name} refused: turned off in Permissions")
            return {"jsonrpc": "2.0", "id": rid,
                    "result": {"content": [{"type": "text", "text": f"Not done: {ALERTS_OFF}"}], "isError": True}}
        try:
            payload = calls[name]()
            result = {"content": [{"type": "text", "text": json.dumps(payload, ensure_ascii=False)}], "isError": False}
        except Exception as e:                       # never leak a traceback to the agent
            svc.log(f"{agent} {name} FAILED: {type(e).__name__}: {e}")
            result = {"content": [{"type": "text", "text": "Not done: the alerts service hit an error."}],
                      "isError": True}
    else:
        return {"jsonrpc": "2.0", "id": rid, "error": {"code": -32601, "message": f"method not found: {method}"}}
    return {"jsonrpc": "2.0", "id": rid, "result": result}


def _bearer(headers) -> str:
    auth = headers.get("Authorization", "")
    return auth[7:].strip() if auth.lower().startswith("bearer ") else ""


def make_handler(svc: Service, ingest: bool):
    """``ingest`` True: the LAN listener (/ingest/*); False: the agents' MCP listener (/mcp)."""

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *args):
            pass

        def _send(self, status: int, body: Any = None, headers: Tuple[Tuple[str, str], ...] = ()):
            data = b"" if body is None else json.dumps(body).encode()
            self.send_response(status)
            if body is not None:
                self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            for k, v in headers:
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(data)

        def _body(self) -> bytes:
            length = int(self.headers.get("Content-Length") or 0)
            return self.rfile.read(length) if 0 < length <= MAX_BODY else b""

        def do_GET(self):
            if self.path == "/health":
                return self._send(200, {"status": "ok"} if ingest else {"status": "ok", "agents": sorted(svc.agents)})
            self._send(405, {"error": "use POST"}, (("Allow", "POST"),))

        def do_DELETE(self):
            self._send(200, {})

        def do_POST(self):
            path = self.path.split("?")[0].rstrip("/")
            if ingest:
                return self._ingest(path)
            if path != "/mcp":
                return self._send(404, {"error": "not found"})
            agent = svc.agent_for_token(_bearer(self.headers))
            raw = self._body()
            if agent is None:
                return self._send(401, {"error": "unknown or missing token"})
            try:
                req = json.loads(raw)
            except ValueError:
                return self._send(400, {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "parse error"}})
            if isinstance(req, list):
                answers = [x for x in (handle_rpc(svc, agent, r) for r in req if isinstance(r, dict)) if x]
                return self._send(200, answers) if answers else self._send(202)
            answer = handle_rpc(svc, agent, req) if isinstance(req, dict) else None
            return self._send(200, answer) if answer else self._send(202)

        def _ingest(self, path: str):
            if path not in ("/ingest/alertmanager", "/ingest/notice"):
                return self._send(404, {"error": "not found"})
            raw = self._body()
            if not svc.ingest_ok(_bearer(self.headers)):
                return self._send(401, {"error": "unknown or missing token"})
            try:
                body = json.loads(raw)
                if path == "/ingest/alertmanager":
                    n = svc.store.add_alertmanager(body)
                    svc.log(f"alertmanager: {n} alerts ({clip(body.get('status'), 20)})")
                    return self._send(200, {"stored": n})
                svc.store.add_notice(body)
                svc.log(f"notice from {clip(body.get('source') or 'homelab', 40)}: {clip(body.get('title'), 80)}")
                return self._send(200, {"stored": 1})
            except ValueError as e:
                return self._send(400, {"error": str(e)})

    return Handler


def serve(port: int, handler) -> ThreadingHTTPServer:
    server = ThreadingHTTPServer(("0.0.0.0", port), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def main() -> None:
    config = json.load(open(os.environ.get("ALERTS_CONFIG", "/data/config.json")))
    store = Store(os.environ.get("ALERTS_DB", "/data/alerts.db"))
    svc = Service(store, config["agents"], config["ingest_token"], log=lambda m: print(m, flush=True),
                  off_file=os.environ.get("ALERTS_OFF_FILE", "/data/permissions.json"))
    port, ingest_port = int(os.environ.get("ALERTS_PORT", "8102")), int(os.environ.get("ALERTS_INGEST_PORT", "8103"))
    serve(ingest_port, make_handler(svc, ingest=True))
    print(f"alerts service: {len(config['agents'])} agents, MCP on :{port}, ingest on :{ingest_port}", flush=True)
    ThreadingHTTPServer(("0.0.0.0", port), make_handler(svc, ingest=False)).serve_forever()


if __name__ == "__main__":
    main()
