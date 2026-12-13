"""The side panels kept per chat (12 Dec): ``people_dir/panels.db`` (mode 0600, its folder 0700), standard library only.

A panel is a small piece of structured data (a Compare of offers) that sits beside a chat. Each change keeps a full
copy (the last 50 versions), so anything can be undone. A person's own edits within 60 s of their last one fold into
one version. A panel goes 90 days after its last change (a Compare: 30); its record goes 30 days after that.
Nothing here is logged: callers log the id, kind and version only.
"""
from __future__ import annotations

import json
import os
import secrets
import sqlite3
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence

from gateway import panel_kinds as pk

FILE = "panels.db"
FOLD_SECONDS = 60
KEEP_VERSIONS = 50
GONE_KEPT_DAYS = 30
MAX_JSON = 32 * 1024
SCHEMA = (
    """create table if not exists panels (
  id text primary key, room text, thread text, agent text, kind text, title text, v integer, data text, made_by text,
  made_at real, updated_at real, updated_by text, agent_seen integer default 0, from_event text, gone integer default 0,
  unique(room, from_event))""",
    "create index if not exists panels_room on panels(room, thread)",
    """create table if not exists panel_versions (
  panel_id text, v integer, data text, title text, by text, at real, what text, primary key(panel_id, v))""",
)


class Conflict(Exception):
    """An edit touched an item someone else changed since the version it was made on."""

    def __init__(self, ids: Sequence[str], v: int, data: Dict[str, Any]):
        super().__init__("conflict")
        self.ids, self.v, self.data = sorted(ids), v, data


def path_for(env: Mapping[str, str]) -> Path:
    from gateway.agent_runtime import people_dir
    return people_dir(env) / FILE


def _dump(data: Any) -> str:
    text = json.dumps(data, separators=(",", ":"), ensure_ascii=False)
    if len(text.encode()) > MAX_JSON:
        raise pk.PanelError("that panel is too big")
    return text


class Panels:
    def __init__(self, path: Any, clock: Callable[[], float] = time.time):
        self.path, self.clock = Path(path), clock
        old = os.umask(0o077)
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            with self._db() as db:
                for stmt in SCHEMA:
                    db.execute(stmt)
            self.path.chmod(0o600)
        finally:
            os.umask(old)

    def _db(self) -> sqlite3.Connection:
        db = sqlite3.connect(str(self.path), timeout=10)
        db.row_factory = sqlite3.Row
        return db

    @staticmethod
    def _row(r: Optional[sqlite3.Row]) -> Optional[Dict[str, Any]]:
        if r is None:
            return None
        out = dict(r)
        out["data"] = json.loads(out["data"])
        return out

    # ── reading ──────────────────────────────────────────────────────────

    def get(self, pid: str, include_gone: bool = False) -> Optional[Dict[str, Any]]:
        with self._db() as db:
            row = self._row(db.execute("select * from panels where id=?", (pid,)).fetchone())
        return row if row and (include_gone or not row["gone"]) else None

    def list(self, room: str, thread: str = "") -> List[Dict[str, Any]]:
        with self._db() as db:
            rows = db.execute("select * from panels where room=? and thread=? and gone=0 order by updated_at desc",
                              (room, thread)).fetchall()
        return [self._row(r) for r in rows]

    def by_event(self, room: str, from_event: str) -> Optional[Dict[str, Any]]:
        if not from_event:
            return None
        with self._db() as db:
            return self._row(db.execute("select * from panels where room=? and from_event=? and gone=0",
                                        (room, from_event)).fetchone())

    def made_since(self, agent: str, since: float) -> int:
        """How many panels this agent made since ``since`` (hidden ones count: deleting one does not give the day back)."""
        with self._db() as db:
            return db.execute("select count(*) from panels where agent=? and made_at>=? and made_by=?", (agent, since, agent)).fetchone()[0]

    def versions(self, pid: str) -> List[Dict[str, Any]]:
        with self._db() as db:
            rows = db.execute("select v, by, at, what from panel_versions where panel_id=? order by v desc", (pid,)).fetchall()
        return [dict(r) for r in rows]

    def _version(self, db: sqlite3.Connection, pid: str, v: int) -> Optional[sqlite3.Row]:
        return db.execute("select * from panel_versions where panel_id=? and v=?", (pid, v)).fetchone()

    # ── writing ──────────────────────────────────────────────────────────

    def create(self, room: str, thread: str, agent: str, kind: str, title: str, data: Any, made_by: str,
               from_event: str = "") -> Dict[str, Any]:
        """A new panel, or the one already made for this (room, from_event). Raises PanelError on bad data."""
        k = pk.kind_of(kind)
        data = k.validate(data)
        title = pk.clean_title(title)
        text = _dump(data)
        now = self.clock()
        pid = "pn_" + secrets.token_hex(12)
        with self._db() as db:
            db.execute("begin immediate")
            if from_event:
                have = db.execute("select * from panels where room=? and from_event=? and gone=0", (room, from_event)).fetchone()
                if have:
                    return self._row(have)
            db.execute("insert into panels(id, room, thread, agent, kind, title, v, data, made_by, made_at, updated_at, "
                       "updated_by, agent_seen, from_event, gone) values (?,?,?,?,?,?,?,?,?,?,?,?,?,?,0)",
                       (pid, room, thread, agent, kind, title, 1, text, made_by, now, now, made_by, 0, from_event or None))
            db.execute("insert into panel_versions(panel_id, v, data, title, by, at, what) values (?,?,?,?,?,?,?)",
                       (pid, 1, text, title, made_by, now, k.summary(None, data)[:120]))
            self._prune(db, now)
        return self.get(pid)

    def _write(self, db: sqlite3.Connection, row: Dict[str, Any], data: Any, title: str, by: str, what: str) -> Dict[str, Any]:
        """The next version of ``row``. A person's own edit within FOLD_SECONDS of their last one replaces that version."""
        now = self.clock()
        pid, v = row["id"], row["v"]
        text = _dump(data)
        last = self._version(db, pid, v)
        person = by.startswith("@")
        fold = bool(last and person and last["by"] == by and now - last["at"] <= FOLD_SECONDS and v > 1)
        if fold:
            db.execute("delete from panel_versions where panel_id=? and v=?", (pid, v))
        db.execute("insert into panel_versions(panel_id, v, data, title, by, at, what) values (?,?,?,?,?,?,?)",
                   (pid, v + 1, text, title, by, now, what[:120]))
        db.execute("update panels set v=?, data=?, title=?, updated_at=?, updated_by=?, agent_seen=? where id=?",
                   (v + 1, text, title, now, by, row["agent_seen"] if not person else 0, pid))
        db.execute("delete from panel_versions where panel_id=? and v<=?", (pid, v + 1 - KEEP_VERSIONS))
        self._prune(db, now)
        return self._row(db.execute("select * from panels where id=?", (pid,)).fetchone())

    def update(self, pid: str, base_v: int, ops: Sequence[Mapping[str, Any]], by: str) -> Dict[str, Any]:
        """Apply ``ops`` made on version ``base_v``. Raises PanelError (bad edit), KeyError (no such panel) or Conflict."""
        if not isinstance(ops, list) or not ops or len(ops) > 50:
            raise pk.PanelError("there is nothing to change")
        with self._db() as db:
            db.execute("begin immediate")
            row = self._row(db.execute("select * from panels where id=? and gone=0", (pid,)).fetchone())
            if row is None:
                raise KeyError(pid)
            k = pk.kind_of(row["kind"])
            if not isinstance(base_v, int) or isinstance(base_v, bool) or not 1 <= base_v <= row["v"]:
                raise pk.PanelError("that copy is not current")
            touched: set = set()
            for op in ops:
                if not isinstance(op, dict):
                    raise pk.PanelError("that edit is not valid")
                touched |= k.touched(op)
            if base_v != row["v"]:
                changed = self._changed_since(db, row, k, base_v)
                clash = changed if pk.ALL in touched else ({pk.ALL} if pk.ALL in changed else changed & touched)
                if clash:
                    raise Conflict(clash, row["v"], row["data"])
            data, title, what = row["data"], row["title"], ""
            for op in ops:
                if op.get("op") == "title":
                    pk._only(op, {"op", "title"}, "the edit")
                    title = pk.clean_title(op.get("title"))
                    what = what or "Renamed the panel"
                else:
                    new = k.apply(data, op)
                    what = what or k.summary(data, new)
                    data = new
            if data == row["data"] and title == row["title"]:
                return row
            return self._write(db, row, data, title, by, what)

    def _changed_since(self, db: sqlite3.Connection, row: Dict[str, Any], k: pk.Kind, base_v: int) -> set:
        """What changed between version ``base_v`` and now. An unknown (pruned or folded) base counts as everything."""
        base = db.execute("select * from panel_versions where panel_id=? and v<=? order by v desc limit 1",
                          (row["id"], base_v)).fetchone()
        if base is None:
            return {pk.ALL}
        changed = k.changed(json.loads(base["data"]), row["data"])
        if base["title"] != row["title"]:
            changed.add(pk.TITLE)
        return changed

    def restore(self, pid: str, v: int, by: str) -> Dict[str, Any]:
        """The data and title of version ``v`` as a new version. KeyError when there is no such panel or version."""
        with self._db() as db:
            db.execute("begin immediate")
            row = self._row(db.execute("select * from panels where id=? and gone=0", (pid,)).fetchone())
            old = self._version(db, pid, v) if row and isinstance(v, int) else None
            if row is None or old is None:
                raise KeyError(pid)
            data = json.loads(old["data"])
            title = old["title"] if old["title"] is not None else row["title"]
            if data == row["data"] and title == row["title"]:
                return row
            return self._write(db, row, data, title, by, f"Restored version {v}")

    def delete(self, pid: str) -> bool:
        now = self.clock()
        with self._db() as db:
            done = db.execute("update panels set gone=1, from_event=null, updated_at=? where id=? and gone=0", (now, pid))
        return done.rowcount > 0

    def mark_seen(self, pid: str) -> None:
        with self._db() as db:
            db.execute("update panels set agent_seen=1 where id=?", (pid,))

    def _prune(self, db: sqlite3.Connection, now: float) -> None:
        for name, k in pk.KINDS.items():
            db.execute("update panels set gone=1, from_event=null where gone=0 and kind=? and updated_at<?",
                       (name, now - k.days * 86400))
        db.execute("update panels set gone=1, from_event=null where gone=0 and updated_at<?", (now - pk.KEEP_DAYS * 86400,))
        old: List[str] = []
        for name, k in pk.KINDS.items():
            old += [r[0] for r in db.execute("select id from panels where gone=1 and kind=? and updated_at<?",
                                             (name, now - (k.days + GONE_KEPT_DAYS) * 86400))]
        for pid in old:
            db.execute("delete from panel_versions where panel_id=?", (pid,))
            db.execute("delete from panels where id=?", (pid,))
