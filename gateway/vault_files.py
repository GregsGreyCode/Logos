"""The Vault screen (F47 phase 3; called Files until 4 Dec): what people have sent an agent, from its vault.

The vault is in the agent's home volume (``logos-home-<agent>``, under ``vault/``; docs/vault.md). It is reached,
as the brain is, through a short-lived helper container with no network. Listing, thumbnails, opening a file and
searching mount the volume read-only. The one kind of write (Pin, Unpin, Delete, Restore) changes one file's meta
and, for Delete and Restore, moves its original between ``files/`` and ``graveyard/``; it is refused when the
meta changed since it was read, so nothing the agent wrote meanwhile is lost.

Nothing here takes a path from the browser: a file is named by its id (12 hex characters, the start of its
SHA-256), the id is looked up in the vault's own meta, and the path found there must have the one shape the vault
plugin writes (``files/<yyyy>/<mm>/<id><ext>``), resolve inside the vault, and not be a link.

Who may open an agent's files is who may open its brain (dashboard_api._agent_or_404): the agent's own person, or
for the household agent its household; whoever manages Logos gets no exception.

Retention runs in the agent (infra/agent-jobs/vault_digest.py ``tidy``): 90 days after a file was last sent,
unless pinned, then 30 days in the graveyard. The numbers here only say when that will happen.

Every function that runs ``docker`` blocks: call it with ``asyncio.to_thread``.
"""
from __future__ import annotations

import asyncio
import importlib.util
import io
import json
import math
import os
import re
import sqlite3
import tarfile
import tempfile
import time
import urllib.parse
from collections import OrderedDict
from pathlib import Path
from typing import Any, Dict, List, Optional

HELPER = "alpine/git:latest"            # has sh, find, md5sum, base64, realpath, tar; already used for brains
SANDBOX_UID = "10000:10000"             # `hermes`, who owns the agent's home (agent_runtime.SANDBOX_UID)
KEEP_DAYS = 90                          # the same numbers as vault_digest.py (a test keeps them equal)
GRAVE_DAYS = 30
WARN_DAYS = 14                          # "Expires in N days" from this close
DAY = 86400
GONE = ("deleted", "expired")
ID = re.compile(r"^[0-9a-f]{12}$")
KEPT_PATH = re.compile(r"^files/\d{4}/\d{2}/([0-9a-f]{12})(\.[^/\\\x00]{0,9})?$")
MAX_META = 65536
LIST_TTL = 20.0                         # a listing is reused this long (Pin and Delete forget it)
INDEX_TTL = 60.0
MAX_THUMBS = 60                         # thumbnails in one request
IMAGE_EXT = (".jpg", ".jpeg", ".png", ".gif", ".webp", ".heic", ".heif")
# What a browser may show itself; everything else is downloaded. Never HTML or SVG (they could run script here).
INLINE = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".gif": "image/gif", ".webp": "image/webp",
          ".pdf": "application/pdf", ".txt": "text/plain; charset=utf-8"}
# The Vault's overview by type (4 Dec): each file's kind from its extension (else its MIME type), in this order.
TYPES = (
    ("documents", "Documents", ("pdf", "doc", "docx", "odt", "txt", "md", "rtf", "pages", "epub")),
    ("spreadsheets", "Spreadsheets", ("xls", "xlsx", "csv", "ods", "tsv", "numbers")),
    ("presentations", "Presentations", ("ppt", "pptx", "odp", "key")),
    ("images", "Images", ("jpg", "jpeg", "png", "gif", "webp", "heic", "heif", "svg", "bmp", "tif", "tiff")),
    ("audio", "Audio", ("mp3", "m4a", "wav", "ogg", "oga", "opus", "flac", "aac")),
    ("video", "Video", ("mp4", "mov", "m4v", "webm", "mkv", "avi", "3gp")),
    ("archives", "Archives", ("zip", "7z", "tar", "gz", "tgz", "bz2", "xz", "rar")),
    ("code", "Code and data", ("json", "yaml", "yml", "xml", "html", "htm", "js", "py", "css", "sh", "toml", "ini", "sql")),
    ("other", "Other", ()),
)
TYPE_OF_EXT = {ext: key for key, _label, exts in TYPES for ext in exts}
TYPE_OF_MIME = (("image/", "images"), ("audio/", "audio"), ("video/", "video"), ("text/csv", "spreadsheets"),
                ("application/pdf", "documents"), ("text/", "documents"))
VAULT_INDEX = Path(__file__).resolve().parent.parent / "infra" / "agent-plugins" / "logos-vault" / "vault_index.py"


class VaultError(Exception):
    """Something the person can be told; ``str()`` is safe to show."""


class Changed(VaultError):
    """The file changed while it was being changed here (the agent wrote to it): try again."""


def volume(agent: str) -> str:
    return f"logos-home-{agent}"


def _out(p: Any) -> str:
    return p.stdout if isinstance(p.stdout, str) else (p.stdout or b"").decode(errors="replace")


def _docker(runtime: Any, agent: str, script: str, env: Optional[Dict[str, str]] = None, *, write: bool = False,
            input: Optional[str] = None, text: bool = True) -> Any:
    vol = volume(agent)
    if runtime.runner.run(["docker", "volume", "inspect", vol]).returncode != 0:
        raise VaultError("This agent keeps no files yet.")
    cmd = ["docker", "run", "--rm", "--network", "none", *(["-i"] if input is not None else []),
           "-v", f"{vol}:/v" + ("" if write else ":ro")]
    for k, v in (env or {}).items():
        cmd += ["-e", f"{k}={v}"]
    cmd += ["--entrypoint", "sh", HELPER, "-c", script]
    if input is not None:
        return runtime.runner.run(cmd, input=input)
    return runtime.runner.run(cmd) if text else runtime.runner.run(cmd, text=False)


# ── the list ─────────────────────────────────────────────────────────────────────────────────

_LIST = r'''
cd /v/vault 2>/dev/null || exit 0
for f in meta/*.json; do
  [ -f "$f" ] && [ ! -L "$f" ] || continue
  printf 'M\t'; head -c 65536 "$f" | tr '\n\t\r' '   '; printf '\n'
done
for f in thumbs/*.jpg; do [ -f "$f" ] && [ ! -L "$f" ] && printf 'T\t%s\n' "${f#thumbs/}"; done
exit 0
'''


def last_sent(meta: dict) -> int:
    """When the file was last sent (or brought back): its 90 days count from then."""
    times = [meta.get("kept_at"), meta.get("restored_at")] + [s.get("at") for s in meta.get("seen") or [] if isinstance(s, dict)]
    return max([int(t) for t in times if isinstance(t, (int, float))] or [0])


def kind_of(meta: dict) -> str:
    mime, name = str(meta.get("mime") or ""), str(meta.get("name") or "").lower()
    if mime.startswith("image/") or name.endswith(IMAGE_EXT):
        return "photo"
    if mime == "application/pdf" or name.endswith(".pdf"):
        return "pdf"
    return "document"


def type_of(ext: str, mime: str = "") -> str:
    """The overview's group for a file: by its extension, else by its MIME type, else "other"."""
    key = TYPE_OF_EXT.get((ext or "").lower().lstrip("."))
    if key:
        return key
    mime = (mime or "").lower()
    return next((k for prefix, k in TYPE_OF_MIME if mime.startswith(prefix)), "other")


def type_counts(rows: List[dict]) -> List[dict]:
    """Each group, in TYPES order, with how many files, their bytes and how many of each extension (``""`` for a file
    with none), most first; a group with no files is left out. Count the rows you mean (the endpoint: the kept ones)."""
    got: Dict[str, dict] = {}
    for r in rows:
        g = got.setdefault(r.get("type") or "other", {"count": 0, "bytes": 0, "exts": {}})
        g["count"] += 1
        g["bytes"] += int(r.get("size") or 0)
        ext = r.get("ext") or ""
        g["exts"][ext] = g["exts"].get(ext, 0) + 1
    return [{"type": key, "label": label, "count": got[key]["count"], "bytes": got[key]["bytes"],
             "exts": dict(sorted(got[key]["exts"].items(), key=lambda kv: (-kv[1], kv[0])))}
            for key, label, _exts in TYPES if key in got]


def _days_left(until: float, now: float) -> int:
    return max(0, math.ceil((until - now) / DAY))


def row_of(meta: dict, thumb: bool, now: float) -> Optional[dict]:
    """One file as the screen shows it, or None for a meta that is not one the vault plugin wrote."""
    fid = str(meta.get("id") or "")
    m = KEPT_PATH.match(str(meta.get("path") or ""))
    if not ID.match(fid) or not m or m.group(1) != fid:
        return None
    seen = [s for s in meta.get("seen") or [] if isinstance(s, dict)]
    senders = sorted({str(s.get("from") or "") for s in seen if s.get("from")} or ({str(meta["from"])} if meta.get("from") else set()))
    name = str(meta.get("name") or fid)[:120]
    note = str(meta.get("note") or "")
    ext = (m.group(2) or "").lstrip(".").lower()
    out = {"id": fid, "name": name, "title": str(meta.get("title") or name)[:120], "kind": kind_of(meta),
           "ext": ext, "type": type_of(ext, str(meta.get("mime") or "")), "size": int(meta.get("size") or 0),
           "caption": str(meta.get("caption") or "")[:300], "from": senders[:5], "times": max(1, len(seen)),
           "sent_at": last_sent(meta), "kept_at": int(meta.get("kept_at") or 0), "pinned": bool(meta.get("pinned")),
           "thumb": bool(thumb), "read": meta.get("state") in ("done", "failed"),
           "note": note if note.startswith("brain/files/") and note.endswith(".md") else ""}
    if meta.get("state") in GONE:
        since = int(meta.get("deleted_at") or meta.get("expired_at") or now)
        out.update(deleted=True, why=str(meta["state"]), deleted_at=since,
                   gone_in_days=_days_left(since + GRAVE_DAYS * DAY, now))
    else:
        out["deleted"] = False
        if not out["pinned"]:
            until = out["sent_at"] + KEEP_DAYS * DAY
            out["expires_at"] = until
            if until - now <= WARN_DAYS * DAY:
                out["expires_in_days"] = _days_left(until, now)
    return out


def parse_listing(text: str, now: float = 0.0) -> Dict[str, Any]:
    """The listing script's output: ``{"rows": [...], "metas": {id: meta}}``, newest first."""
    now = now or time.time()
    metas, thumbs = {}, set()
    for line in text.splitlines():
        tag, _, rest = line.partition("\t")
        if tag == "T" and rest.endswith(".jpg") and ID.match(rest[:-4]):
            thumbs.add(rest[:-4])
        elif tag == "M":
            try:
                meta = json.loads(rest)
            except ValueError:
                continue
            if isinstance(meta, dict) and ID.match(str(meta.get("id") or "")):
                metas[meta["id"]] = meta
    rows = [r for r in (row_of(m, fid in thumbs, now) for fid, m in metas.items()) if r]
    rows.sort(key=lambda r: (-r["sent_at"], r["id"]))
    return {"rows": rows, "metas": {r["id"]: metas[r["id"]] for r in rows}}


_lists: Dict[str, tuple] = {}


def listing(runtime: Any, agent: str, fresh: bool = False) -> Dict[str, Any]:
    hit = _lists.get(agent)
    if hit and not fresh and time.time() - hit[0] < LIST_TTL:
        return hit[1]
    p = _docker(runtime, agent, _LIST)
    if p.returncode != 0:
        raise VaultError("The files could not be read just now.")
    got = parse_listing(_out(p))
    _lists[agent] = (time.time(), got)
    return got


def forget(agent: str) -> None:
    _lists.pop(agent, None)


def list_files(runtime: Any, agent: str) -> Dict[str, Any]:
    return answer(listing(runtime, agent, fresh=True)["rows"])


def answer(rows: List[dict]) -> Dict[str, Any]:
    """The listing as the endpoint sends it: every file (each with its ``type``), the kept ones counted by type
    (``types``), every group's name in order (``type_names``) and the retention numbers."""
    return {"files": rows, "types": type_counts([r for r in rows if not r.get("deleted")]),
            "type_names": [[key, label] for key, label, _exts in TYPES],
            "keep_days": KEEP_DAYS, "grave_days": GRAVE_DAYS, "warn_days": WARN_DAYS}


def etag(body: Dict[str, Any]) -> str:
    """A weak ETag of the listing: the same files with the same details (expiry days too) give the same tag."""
    import hashlib
    return 'W/"' + hashlib.sha256(json.dumps(body, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:24] + '"'


# ── thumbnails ───────────────────────────────────────────────────────────────────────────────

_THUMBS = r'''
cd /v/vault/thumbs 2>/dev/null || exit 0
for id in $IDS; do
  f="$id.jpg"; [ -f "$f" ] && [ ! -L "$f" ] || continue
  printf '%s\t' "$id"; base64 "$f" | tr -d '\n'; printf '\n'
done
exit 0
'''
_thumb_cache: "OrderedDict[tuple, str]" = OrderedDict()
THUMB_CACHE = 600


def thumbnails(runtime: Any, agent: str, ids: List[str]) -> Dict[str, str]:
    """``{id: base64 JPEG}`` for those of ``ids`` that have one (made by the digest job), in one container."""
    ids = list(dict.fromkeys(i for i in ids if ID.match(i)))[:MAX_THUMBS]
    out = {i: _thumb_cache[(agent, i)] for i in ids if (agent, i) in _thumb_cache}
    need = [i for i in ids if i not in out]
    if need:
        p = _docker(runtime, agent, _THUMBS, {"IDS": " ".join(need)})
        for line in _out(p).splitlines() if p.returncode == 0 else []:
            fid, _, data = line.partition("\t")
            if fid in need and data and re.fullmatch(r"[A-Za-z0-9+/=]+", data):
                out[fid] = data
                _thumb_cache[(agent, fid)] = data
                while len(_thumb_cache) > THUMB_CACHE:
                    _thumb_cache.popitem(last=False)
    return out


# ── opening a file ───────────────────────────────────────────────────────────────────────────

_READ = r'''
cd /v/vault 2>/dev/null || exit 4
for f in "$P" "graveyard/${P##*/}"; do
  [ -f "$f" ] && [ ! -L "$f" ] || continue
  case "$(realpath "$f")" in /v/vault/files/*|/v/vault/graveyard/*) exec cat "$f" ;; esac
done
exit 4
'''


def _meta(runtime: Any, agent: str, fid: str) -> dict:
    if not ID.match(fid or ""):
        raise VaultError("There is no such file.")
    metas = listing(runtime, agent)["metas"]
    if fid not in metas:
        metas = listing(runtime, agent, fresh=True)["metas"]
    if fid not in metas:
        raise VaultError("There is no such file.")
    return metas[fid]


def content_type(name: str) -> tuple:
    """(type, inline?) for a file: only pictures, PDFs and plain text open in the browser."""
    ext = os.path.splitext(name.lower())[1]
    if ext in INLINE:
        return INLINE[ext], True
    return "application/octet-stream", False


# An iPhone (HEIC) photo: most browsers cannot show one, so the digest job keeps a JPEG copy of it
# (vault/previews/<id>.jpg) and opening the photo shows that; Download still gives the original.
_PREVIEW = r'''
f="/v/vault/previews/$ID.jpg"
[ -f "$f" ] && [ ! -L "$f" ] || exit 4
exec cat "$f"
'''


def read_preview(runtime: Any, agent: str, fid: str) -> Optional[Dict[str, Any]]:
    """The JPEG copy of an iPhone (HEIC) photo, as ``read_file`` gives a file, or None when it has none."""
    meta = _meta(runtime, agent, fid)
    p = _docker(runtime, agent, _PREVIEW, {"ID": meta["id"]}, text=False)
    data = p.stdout if isinstance(p.stdout, bytes) else str(p.stdout or "").encode()
    if p.returncode != 0 or not data.startswith(b"\xff\xd8\xff"):
        return None
    name = os.path.splitext(str(meta.get("name") or fid))[0] + ".jpg"
    return {"data": data, "name": name, "type": "image/jpeg", "inline": True}


def is_heif(meta: dict) -> bool:
    name, path = str(meta.get("name") or "").lower(), str(meta.get("path") or "").lower()
    return (name.endswith((".heic", ".heif")) or path.endswith((".heic", ".heif"))
            or str(meta.get("mime") or "").lower() in ("image/heic", "image/heif"))


def read_file(runtime: Any, agent: str, fid: str, *, download: bool = True) -> Dict[str, Any]:
    """The file to send. Opened (not downloaded), an iPhone photo is its JPEG copy when it has one."""
    meta = _meta(runtime, agent, fid)
    if not download and (meta.get("preview") is True or is_heif(meta)):
        got = read_preview(runtime, agent, fid)
        if got:
            return got
    p = _docker(runtime, agent, _READ, {"P": meta["path"]}, text=False)
    if p.returncode != 0:
        raise VaultError("This file is no longer in the vault.")
    data = p.stdout if isinstance(p.stdout, bytes) else str(p.stdout).encode()
    name = str(meta.get("name") or fid)
    ctype, inline = content_type(name)
    return {"data": data, "name": name, "type": ctype, "inline": inline}


# ── Pin, Unpin, Delete, Restore ──────────────────────────────────────────────────────────────

_ONE = r'''
cd /v/vault 2>/dev/null || exit 4
m="meta/$ID.json"; [ -f "$m" ] && [ ! -L "$m" ] || exit 4
md5sum "$m" | cut -c1-32; head -c 65536 "$m"
'''
_CHANGE = r'''
cd /v/vault 2>/dev/null || exit 4
m="meta/$ID.json"; [ -f "$m" ] && [ ! -L "$m" ] || exit 4
[ "$(md5sum "$m" | cut -c1-32)" = "$SUM" ] || exit 3
g="graveyard/${P##*/}"
case "$MOVE" in
  bury)
    if [ -f "$P" ] && [ ! -L "$P" ]; then
      mkdir -p graveyard && chown "$OWNER" graveyard && chmod 700 graveyard && mv "$P" "$g" || exit 5
    fi ;;
  raise)
    if [ -f "$g" ] && [ ! -L "$g" ] && [ ! -e "$P" ]; then
      d="${P%/*}"; mkdir -p "$d" && chown "$OWNER" files "${d%/*}" "$d" && chmod 700 "$d" && mv "$g" "$P" || exit 5
    fi ;;
esac
cat > "$m.tmp" && chown "$OWNER" "$m.tmp" && chmod 600 "$m.tmp" && mv "$m.tmp" "$m" || exit 5
'''
ACTIONS = ("pin", "unpin", "delete", "restore")


def changed_meta(meta: dict, action: str, who: str, now: float) -> tuple:
    """(the meta after ``action``, the move to make: "", "bury" or "raise"). Raises VaultError when it makes no sense."""
    meta, gone = dict(meta), meta.get("state") in GONE
    if action == "pin":
        if gone:
            raise VaultError("Restore it first, then pin it.")
        meta.update(pinned=True, pinned_at=int(now), pinned_by=who)
        return meta, ""
    if action == "unpin":
        for k in ("pinned", "pinned_at", "pinned_by"):
            meta.pop(k, None)
        return meta, ""
    if action == "delete":
        if gone:
            raise VaultError("It is already deleted.")
        meta.update(state_before=meta.get("state") or "new", state="deleted", deleted_at=int(now), deleted_by=who)
        for k in ("pinned", "pinned_at", "pinned_by"):
            meta.pop(k, None)
        return meta, "bury"
    if action == "restore":
        if not gone:
            raise VaultError("It is not deleted.")
        meta["state"] = meta.pop("state_before", None) or "new"
        for k in ("deleted_at", "deleted_by", "expired_at"):
            meta.pop(k, None)
        meta["restored_at"] = int(now)             # its 90 days start again
        return meta, "raise"
    raise VaultError("That cannot be done to a file.")


def change(runtime: Any, agent: str, fid: str, action: str, who: str, now: float = 0.0) -> Dict[str, Any]:
    """Pin, Unpin, Delete (to the graveyard) or Restore one file; returns its row as the screen shows it."""
    if action not in ACTIONS or not ID.match(fid or ""):
        raise VaultError("That cannot be done to a file.")
    now = now or time.time()
    p = _docker(runtime, agent, _ONE, {"ID": fid})
    if p.returncode != 0:
        raise VaultError("There is no such file.")
    total, _, raw = _out(p).partition("\n")
    try:
        meta = json.loads(raw)
    except ValueError:
        raise VaultError("This file's details could not be read.")
    if not isinstance(meta, dict) or meta.get("id") != fid or not KEPT_PATH.match(str(meta.get("path") or "")):
        raise VaultError("This file's details could not be read.")
    new, move = changed_meta(meta, action, who, now)
    q = _docker(runtime, agent, _CHANGE, {"ID": fid, "SUM": total.strip(), "P": meta["path"], "MOVE": move,
                                          "OWNER": SANDBOX_UID}, write=True, input=json.dumps(new, ensure_ascii=False))
    forget(agent)
    if q.returncode == 3:
        raise Changed("This file changed just now. Try again.")
    if q.returncode != 0:
        raise VaultError("It could not be changed just now.")
    return row_of(new, False, now) or {}


# ── search: the agent's own index, by words and by meaning ───────────────────────────────────
# The index (vault/index.db, kept by the digest job) is copied out read-only and searched here with the same code
# the agent's vault_search tool uses (vault_index.rank), the question turned into a vector by the same embedder.

_INDEX = r'''
cd /v/vault 2>/dev/null || exit 0
set --
for f in index.db index.db-wal; do [ -f "$f" ] && [ ! -L "$f" ] && set -- "$@" "$f"; done
[ $# -gt 0 ] && exec tar -cf - "$@"
exit 0
'''
_indexes: Dict[str, tuple] = {}
_vi = None


def index_module():
    global _vi
    if _vi is None:
        spec = importlib.util.spec_from_file_location("logos_vault_index_gw", VAULT_INDEX)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _vi = mod
    return _vi


def _index_copy(runtime: Any, agent: str) -> Optional[str]:
    hit = _indexes.get(agent)
    if hit and time.time() - hit[0] < INDEX_TTL and os.path.exists(hit[1]):
        return hit[1]
    p = _docker(runtime, agent, _INDEX, text=False)
    data = p.stdout if isinstance(p.stdout, bytes) else b""
    if p.returncode != 0 or not data:
        return None
    folder = tempfile.mkdtemp(prefix="logos-vault-")
    os.chmod(folder, 0o700)
    with tarfile.open(fileobj=io.BytesIO(data)) as t:
        for m in t.getmembers():
            if m.isfile() and m.name in ("index.db", "index.db-wal"):
                with t.extractfile(m) as src, open(os.path.join(folder, m.name), "wb") as dst:
                    dst.write(src.read())
    if hit:
        import shutil
        shutil.rmtree(os.path.dirname(hit[1]), ignore_errors=True)
    path = os.path.join(folder, "index.db")
    _indexes[agent] = (time.time(), path)
    return path


def _plain_match(row: dict, words: List[str]) -> bool:
    text = " ".join([row["name"], row["title"], row["caption"], " ".join(row["from"])]).lower()
    return all(w in text for w in words)


def search(runtime: Any, agent: str, query: str, embedder: Any = None) -> Dict[str, Any]:
    """``{"results": [{"id", "snippet", "matched", "why"}], "search": how, "words": [...]}``: the index's best first, then any file whose
    name, words or sender match (a file sent a minute ago, or one in the graveyard, which the index leaves out)."""
    query = " ".join((query or "").split())[:200]
    if len(query) < 2:
        return {"results": [], "search": ""}
    rows = listing(runtime, agent)["rows"]
    known = {r["id"] for r in rows}
    results, how = [], "words"
    path = _index_copy(runtime, agent)
    if path:
        vi = index_module()
        db = sqlite3.connect(path)
        try:
            ranked, how = vi.rank(db, query, embedder)
        except sqlite3.DatabaseError:
            ranked = []
        finally:
            db.close()
        results = [{"id": fid, "snippet": vi._clip(snip, 160), "matched": matched}
                   for fid, snip, matched in ranked if fid in known]
    words = [w for w in re.findall(r"\w+", query.lower()) if len(w) > 1]
    have = {r["id"] for r in results}
    results += [{"id": r["id"], "snippet": "", "matched": "words"} for r in rows
                if r["id"] not in have and words and _plain_match(r, words)]
    by_id = {r["id"]: r for r in rows}
    results = results[:50]
    for res in results:
        res["why"] = why_matched(by_id[res["id"]], res["snippet"], res["matched"], words)
    return {"results": results, "search": how, "words": words[:12]}


def _has(text: str, words: List[str]) -> bool:
    text = (text or "").lower()
    return any(w in text for w in words)


def why_matched(row: dict, snippet: str, matched: str, words: List[str]) -> List[dict]:
    """Why a search found a file, for the screen (4 Dec): ``[{"where", "text"}]`` from what it already shows
    (its name or title, the words it was sent with, who sent it) and the index's snippet, never more of the file:
    ``name``, ``sent_with`` (up to 120 characters), ``from``, ``note`` (the snippet, where the words were found in the
    file's note) and ``meaning`` (found by meaning only: the snippet is the closest piece of its note)."""
    out = []
    if _has(row.get("title"), words) or _has(row.get("name"), words):
        out.append({"where": "name", "text": row.get("title") or row.get("name") or ""})
    caption = row.get("caption") or ""
    if _has(caption, words):
        out.append({"where": "sent_with", "text": caption if len(caption) <= 120 else caption[:120].rsplit(" ", 1)[0] + "…"})
    senders = [f for f in row.get("from") or [] if _has(f, words)]
    if senders:
        out.append({"where": "from", "text": ", ".join(senders)})
    if snippet and matched == "meaning":
        out.append({"where": "meaning", "text": snippet})
    elif snippet and (_has(snippet, words) or not out):
        out.append({"where": "note", "text": snippet})
    elif matched == "meaning" and not out:
        out.append({"where": "meaning", "text": ""})
    return out


# ── the endpoints ────────────────────────────────────────────────────────────────────────────

def _runtime(request: Any) -> Any:
    from gateway import agent_chat
    return agent_chat.runtime_of(request.app.get("sandbox_backend"))


async def _agent(request: Any) -> tuple:
    from gateway import dashboard_api                   # the brain's rule: only the agent's own person(s)
    return await dashboard_api._agent_or_404(request)


def _error(e: VaultError, status: int = 404) -> Any:
    from aiohttp import web
    return web.json_response({"error": "files_unavailable", "message": str(e)}, status=status)


async def handle_list(request: Any) -> Any:
    """GET /api/v2/agents/{name}/files: with an ETag; asked again with If-None-Match, an unchanged vault is a 304."""
    from aiohttp import web
    name, _info, _user = await _agent(request)
    try:
        body = await asyncio.to_thread(list_files, _runtime(request), name)
    except VaultError as e:
        return _error(e)
    tag = etag(body)
    headers = {"ETag": tag, "Cache-Control": "private, no-cache"}
    asked = [t.strip() for t in request.headers.get("If-None-Match", "").split(",")]
    if tag in asked:
        return web.Response(status=304, headers=headers)
    return web.json_response(body, headers=headers)


def _embedder(runtime: Any, definition: dict) -> Any:
    from gateway import embed_host
    if not embed_host.uses_embed(definition or {}):
        return None
    try:
        return index_module().http_embedder(embed_host.EmbedHost(runtime).base_url(), timeout=5)
    except Exception:
        return None


async def handle_search(request: Any) -> Any:
    """GET /api/v2/agents/{name}/files/search?q=bin+rota"""
    from aiohttp import web
    name, info, _user = await _agent(request)
    runtime = _runtime(request)
    q = request.query.get("q", "")

    def go():
        return search(runtime, name, q, _embedder(runtime, info.get("definition") or {}))
    try:
        return web.json_response(await asyncio.to_thread(go))
    except VaultError as e:
        return _error(e)


async def handle_thumbs(request: Any) -> Any:
    """GET /api/v2/agents/{name}/files/thumbs?ids=a1b2c3d4e5f6,…"""
    from aiohttp import web
    name, _info, _user = await _agent(request)
    ids = (request.query.get("ids") or "").split(",")
    try:
        got = await asyncio.to_thread(thumbnails, _runtime(request), name, ids)
    except VaultError:
        got = {}
    return web.json_response({"thumbs": got}, headers={"Cache-Control": "private, no-store"})


async def handle_content(request: Any) -> Any:
    """GET /api/v2/agents/{name}/files/{fid}/content[?download=1]: the original."""
    from aiohttp import web
    name, _info, _user = await _agent(request)
    try:
        f = await asyncio.to_thread(read_file, _runtime(request), name, request.match_info["fid"],
                                    download=request.query.get("download") == "1")
    except VaultError as e:
        return _error(e)
    inline = f["inline"] and request.query.get("download") != "1"
    quoted = urllib.parse.quote(f["name"], safe="")
    ascii_name = re.sub(r'[^A-Za-z0-9 ._()-]', "_", f["name"]) or "file"
    return web.Response(body=f["data"], headers={
        "Content-Type": f["type"],
        "Content-Disposition": f"{'inline' if inline else 'attachment'}; filename=\"{ascii_name}\"; filename*=UTF-8''{quoted}",
        "X-Content-Type-Options": "nosniff",
        "Content-Security-Policy": "sandbox; default-src 'none'; img-src 'self' data:; style-src 'unsafe-inline'",
        "Cache-Control": "private, no-store",
        "Referrer-Policy": "no-referrer"})


async def handle_change(request: Any) -> Any:
    """POST /api/v2/agents/{name}/files/{fid}/{action}: pin, unpin, delete (to the graveyard), restore."""
    from aiohttp import web
    name, _info, user = await _agent(request)
    fid, action = request.match_info["fid"], request.match_info["action"]
    try:
        row = await asyncio.to_thread(change, _runtime(request), name, fid, action, user["username"])
    except Changed as e:
        return _error(e, 409)
    except VaultError as e:
        return _error(e, 400)
    from gateway import dashboard_api
    await asyncio.to_thread(dashboard_api.auth_db.write_audit_log, user["id"], f"vault_file_{action}",
                            target_type="vault_file", target_id=f"{name}:{fid}", ip_address=request.remote)
    return web.json_response({"ok": True, "file": row})


def register(app: Any) -> None:
    from gateway.auth.middleware import require_csrf
    fid = "{fid:[0-9a-f]{12}}"
    app.router.add_get("/api/v2/agents/{name}/files", handle_list)
    app.router.add_get("/api/v2/agents/{name}/files/search", handle_search)
    app.router.add_get("/api/v2/agents/{name}/files/thumbs", handle_thumbs)
    app.router.add_get(f"/api/v2/agents/{{name}}/files/{fid}/content", handle_content)
    app.router.add_post(f"/api/v2/agents/{{name}}/files/{fid}/{{action:pin|unpin|delete|restore}}", require_csrf(handle_change))
