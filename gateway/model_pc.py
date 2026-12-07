"""The model PC's settings, kept in Logos (6 Dec).

The PC that runs the local model (llama-swap, docs/llama-swap.md) has a small watcher,
``infra/gpu-pc/logos-gpu-watch.ps1``. Every 10 seconds it asks Logos, at ``POST /api/v2/model-pc/sync``,
which models llama-swap should serve and with which settings, writes llama-swap's ``config.yaml`` from the
answer and restarts llama-swap when that changed or when someone asked for a restart. So a model is added,
changed or restarted from Logos (Models page, or ``scripts/logos-models pc``) and nothing is typed on the PC.

- **Settings, never a command.** Logos sends fields (a model file, a window, a thinking level…). The
  watcher builds llama-server's command line itself, from those fields only, and only for ``.gguf`` files
  that exist on the PC. Whoever controls Logos can choose which model runs, not which program.
- **The PC calls Logos**, never the other way: nothing new listens on the PC.
- **Its own token.** The link is off until whoever manages Logos makes a token (shown once; Logos keeps
  only its hash, in ``~/.config/logos/model-pc.json``, owner-only; what the PC last reported is in
  ``model-pc-seen.json`` beside it). A wrong token, or no link: 404.
- **An empty list changes nothing.** Until Logos holds at least one model, the watcher leaves the PC's
  own ``config.yaml`` alone.
"""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import os
import re
import secrets
import time
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional

from gateway.auth import rbac

CONFIG_FILE = "model-pc.json"
SYNC_PATH = "/api/v2/model-pc/sync"
QUIET_AFTER = 45                       # seconds without a call from the watcher before the PC counts as quiet
MAX_MODELS, MAX_FILES = 24, 400

THINKING = ("default", "off", "low", "high", "xhigh")
KV_CACHE = ("f16", "q8_0", "q4_0")
_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/-]{0,79}")
_BAD_PATH = re.compile(r'["\'`\r\n\t%$<>|&^*?]')     # nothing a shell or YAML could read as more than a path


# Models the PC can be asked to download (7 Dec): a project and file names on huggingface.co, their exact
# sizes (how the PC knows a file is whole) and the settings the model is added with once the files are there.
# The settings suit a 16 GB graphics card; a smaller card wants more layers' experts on the CPU (n_cpu_moe).
DOWNLOAD_DIR = "C:\\llama\\models"
CATALOGUE: Dict[str, Dict[str, Any]] = {
    "qwen/qwen4-35b-a3b": {
        "name": "Qwen4 35B A3B", "note": "Q4_K_M, a 36 GB file. For a graphics card with 16 GB and 32 GB of memory spare for it, on top of "
                               "what Windows and other programs use.",
        "repo": "lmstudio-community/Qwen4-35B-A3B-GGUF",
        "model": {"file": "Qwen4-35B-A3B-Q4_K_M.gguf", "size": 36_078_191_840},
        "mmproj": {"file": "mmproj-Qwen4-35B-A3B-BF16.gguf", "size": 902_821_984},
        "settings": {"window": 135168, "parallel": 1, "gpu_layers": 99, "n_cpu_moe": 25, "kv_cache": "q8_0",
                     "thinking": "default"},
    },
}
DOWNLOAD_STATES = ("downloading", "done", "no room", "wrong size", "refused")


def _wanted_files(ids: Any) -> List[Dict[str, Any]]:
    out = []
    for mid in ids or []:
        c = CATALOGUE.get(mid)
        for part in ("model", "mmproj"):
            if c and c.get(part):
                out.append({"repo": c["repo"], "file": c[part]["file"], "size": c[part]["size"]})
    return out


def ask_download(model_id: str, path: Optional[Path] = None) -> None:
    """Ask the PC to fetch a model from the catalogue. Logos adds it to the models when the files are there."""
    if model_id not in CATALOGUE:
        raise ValueError("That model is not one Logos can ask the PC to download.")
    conf = load(path)
    if not conf.get("hash"):
        raise ValueError("Link the PC first.")
    if model_id not in (conf.get("downloads") or []):
        conf["downloads"] = list(conf.get("downloads") or []) + [model_id]
        save(conf, path)


def cancel_download(model_id: str, path: Optional[Path] = None) -> None:
    """Stop asking: the PC stops fetching, and keeps what it has so asking again goes on from there."""
    conf = load(path)
    if model_id in (conf.get("downloads") or []):
        conf["downloads"] = [d for d in conf["downloads"] if d != model_id]
        save(conf, path)


def _download_view(model_id: str, reported: Mapping[str, Any]) -> Dict[str, Any]:
    c = CATALOGUE[model_id]
    parts = [c[p] for p in ("model", "mmproj") if c.get(p)]
    got = sum(min(int((reported.get(f["file"]) or {}).get("got") or 0), f["size"]) for f in parts)
    states = [str((reported.get(f["file"]) or {}).get("state") or "") for f in parts]
    problem = next((st for st in states if st in ("no room", "wrong size", "refused")), "")
    return {"id": model_id, "name": c["name"], "got": got, "size": sum(f["size"] for f in parts),
            "state": problem or ("done" if states and all(st == "done" for st in states) else
                                 "downloading" if any(states) else "asked")}


def config_path(env: Optional[Mapping[str, str]] = None) -> Path:
    env = os.environ if env is None else env
    base = env.get("XDG_CONFIG_HOME") or os.path.join(env.get("HOME", str(Path.home())), ".config")
    return Path(base) / "logos" / CONFIG_FILE


def seen_path(path: Optional[Path] = None) -> Path:
    """What the watcher last reported, apart from the settings (so its calls never write over a change)."""
    path = path or config_path()
    return path.with_name(path.stem + "-seen.json")


def load(path: Optional[Path] = None) -> Dict[str, Any]:
    try:
        data = json.loads((path or config_path()).read_text())
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save(data: Mapping[str, Any], path: Optional[Path] = None) -> None:
    path = path or config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(data, f, indent=1)
    os.replace(tmp, path)
    os.chmod(path, 0o600)


# ── one model's settings ─────────────────────────────────────────────────────────────────────

def _int(v: Any, name: str, low: int, high: int) -> int:
    if isinstance(v, bool) or not isinstance(v, (int, float, str)):
        raise ValueError(f"{name}: a number is needed")
    try:
        n = int(v)
    except ValueError:
        raise ValueError(f"{name}: a number is needed") from None
    if not low <= n <= high:
        raise ValueError(f"{name}: between {low} and {high}")
    return n


def _gguf(v: Any, name: str, needed: bool) -> str:
    s = str(v or "").strip()
    if not s:
        if needed:
            raise ValueError(f"{name}: the model file is needed")
        return ""
    if len(s) > 400 or _BAD_PATH.search(s) or not s.lower().endswith(".gguf"):
        raise ValueError(f"{name}: a path to a .gguf file, without quotes or special characters")
    return s


def clean(entry: Mapping[str, Any]) -> Dict[str, Any]:
    """One model's settings, checked. Raises ValueError with words for the person."""
    if not isinstance(entry, Mapping):
        raise ValueError("a model's settings are needed")
    mid = str(entry.get("id") or "").strip()
    if not _ID.fullmatch(mid):
        raise ValueError("id: letters, digits and . _ / - only, at most 80")
    thinking = str(entry.get("thinking") or "default")
    if thinking not in THINKING:
        raise ValueError("thinking: one of " + ", ".join(THINKING))
    kv = str(entry.get("kv_cache") or "q8_0")
    if kv not in KV_CACHE:
        raise ValueError("kv_cache: one of " + ", ".join(KV_CACHE))
    moe = entry.get("n_cpu_moe")
    return {
        "id": mid,
        "model": _gguf(entry.get("model"), "model", True),
        "mmproj": _gguf(entry.get("mmproj"), "mmproj", False),
        "window": _int(entry.get("window", 135168), "window", 2048, 1048576),
        "parallel": _int(entry.get("parallel", 1), "parallel", 1, 8),
        "gpu_layers": _int(entry.get("gpu_layers", 99), "gpu_layers", 0, 999),
        "n_cpu_moe": None if moe in (None, "") else _int(moe, "n_cpu_moe", 0, 999),
        "kv_cache": kv,
        "thinking": thinking,
    }


def clean_all(entries: Any) -> List[Dict[str, Any]]:
    if not isinstance(entries, list) or len(entries) > MAX_MODELS:
        raise ValueError(f"a list of at most {MAX_MODELS} models is needed")
    out = [clean(e) for e in entries]
    ids = [e["id"] for e in out]
    if len(set(ids)) != len(ids):
        raise ValueError("two models have the same id")
    return out


def revision(conf: Mapping[str, Any]) -> str:
    """Changes whenever the models' settings do: what the watcher compares with what it last applied."""
    return hashlib.sha256(json.dumps(conf.get("models") or [], sort_keys=True).encode()).hexdigest()[:16]


# ── the store ────────────────────────────────────────────────────────────────────────────────

def set_models(entries: Any, path: Optional[Path] = None) -> Dict[str, Any]:
    conf = load(path)
    conf["models"] = clean_all(entries)
    save(conf, path)
    return conf


def put_model(entry: Mapping[str, Any], path: Optional[Path] = None) -> Dict[str, Any]:
    """Add a model, or replace the one with the same id."""
    one = clean(entry)
    conf = load(path)
    models = [m for m in conf.get("models") or [] if m.get("id") != one["id"]] + [one]
    return set_models(models, path)


def remove_model(model_id: str, path: Optional[Path] = None) -> Dict[str, Any]:
    conf = load(path)
    return set_models([m for m in conf.get("models") or [] if m.get("id") != model_id], path)


def ask_restart(path: Optional[Path] = None) -> int:
    conf = load(path)
    conf["restart"] = int(conf.get("restart") or 0) + 1
    save(conf, path)
    return conf["restart"]


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def new_token(path: Optional[Path] = None) -> str:
    """Link the PC (or link it again): a new token, returned once. Only its hash is kept."""
    conf = load(path)
    token = secrets.token_urlsafe(32)
    conf.update(hash=_hash(token), since=int(time.time()))
    save(conf, path)
    return token


def unlink(path: Optional[Path] = None) -> None:
    conf = load(path)
    for k in ("hash", "since"):
        conf.pop(k, None)
    save(conf, path)
    try:
        seen_path(path).unlink()
    except OSError:
        pass


def token_ok(conf: Mapping[str, Any], header: str) -> bool:
    if not conf.get("hash"):
        return False
    scheme, _, token = (header or "").partition(" ")
    return scheme.lower() == "bearer" and bool(token) and hmac.compare_digest(_hash(token.strip()), str(conf["hash"]))


def _report(body: Mapping[str, Any]) -> Dict[str, Any]:
    """What the watcher said about the PC, cut to what Logos shows (never trusted for anything else)."""
    files = []
    for f in (body.get("files") or [])[:MAX_FILES]:
        if isinstance(f, Mapping) and isinstance(f.get("path"), str) and not _BAD_PATH.search(f["path"]):
            try:
                files.append({"path": f["path"][:400], "size": int(f.get("size") or 0)})
            except (TypeError, ValueError):
                continue
    downloads = []
    for d in (body.get("downloads") or [])[:20]:
        if isinstance(d, Mapping) and isinstance(d.get("file"), str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,150}\.gguf", d["file"]):
            try:
                downloads.append({"file": d["file"], "got": max(0, int(d.get("got") or 0)),
                                  "state": d.get("state") if d.get("state") in DOWNLOAD_STATES else ""})
            except (TypeError, ValueError):
                continue
    return {"at": int(time.time()), "files": files, "downloads": downloads,
            "applied": str(body.get("applied") or "")[:32],
            "restart": int(body.get("restart") or 0) if str(body.get("restart") or "0").lstrip("-").isdigit() else 0,
            "running": bool(body.get("running")), "game": str(body.get("game") or "")[:80],
            "error": str(body.get("error") or "")[:300], "watcher": str(body.get("watcher") or "")[:20]}


def sync(body: Mapping[str, Any], path: Optional[Path] = None) -> Dict[str, Any]:
    """The watcher's call: keep what it reported, answer what the PC should run."""
    conf = load(path)
    report = _report(body if isinstance(body, Mapping) else {})
    save(report, seen_path(path))   # its own file: a call never writes over a change
    conf = _finish_downloads(conf, report, path)
    return {"models": conf.get("models") or [], "revision": revision(conf), "restart": int(conf.get("restart") or 0),
            "downloads": _wanted_files(conf.get("downloads"))}


def _finish_downloads(conf: Dict[str, Any], report: Mapping[str, Any], path: Optional[Path]) -> Dict[str, Any]:
    """A download whose files are all on the PC becomes a model, with the catalogue's settings, and is no longer
    asked for. A model with that name already is left as its people set it. The paths are Logos's own (the folder
    the watcher downloads into and the catalogue's file names), never what the PC reported."""
    done = {d["file"] for d in report.get("downloads") or [] if d.get("state") == "done"}
    for mid in list(conf.get("downloads") or []):
        c = CATALOGUE.get(mid)
        if c and not all(c[p]["file"] in done for p in ("model", "mmproj") if c.get(p)):
            continue
        if c and not any(m.get("id") == mid for m in conf.get("models") or []):
            put_model({"id": mid, "model": DOWNLOAD_DIR + "\\" + c["model"]["file"],
                       "mmproj": DOWNLOAD_DIR + "\\" + c["mmproj"]["file"] if c.get("mmproj") else "",
                       **c["settings"]}, path)
        conf = load(path)
        conf["downloads"] = [d for d in conf.get("downloads") or [] if d != mid]
        save(conf, path)
    return conf


def view(path: Optional[Path] = None, now: Optional[float] = None) -> Dict[str, Any]:
    """For the Models page and the command line: never the token or its hash."""
    conf = load(path)
    seen = load(seen_path(path))
    now = time.time() if now is None else now
    rev, restart = revision(conf), int(conf.get("restart") or 0)
    heard = bool(seen.get("at")) and now - int(seen["at"]) <= QUIET_AFTER
    has_models = bool(conf.get("models"))
    return {"linked": bool(conf.get("hash")), "since": conf.get("since"),
            "models": conf.get("models") or [], "revision": rev,
            "heard": heard, "seen_at": seen.get("at"),
            "applied": bool(seen) and (not has_models or seen.get("applied") == rev) and int(seen.get("restart") or 0) >= restart,
            "running": bool(seen.get("running")), "game": seen.get("game") or "", "error": seen.get("error") or "",
            "files": seen.get("files") or [], "watcher": seen.get("watcher") or "",
            "downloads": [_download_view(d, {x["file"]: x for x in seen.get("downloads") or []})
                          for d in conf.get("downloads") or [] if d in CATALOGUE],
            "catalogue": [{"id": k, "name": c["name"], "note": c["note"],
                           "size": sum(c[p]["size"] for p in ("model", "mmproj") if c.get(p)),
                           "have": any(m.get("id") == k for m in conf.get("models") or [])} for k, c in CATALOGUE.items()],
            "choices": {"thinking": list(THINKING), "kv_cache": list(KV_CACHE)}}


# ── the HTTP side ────────────────────────────────────────────────────────────────────────────

async def handle_sync(request: Any) -> Any:
    """POST /api/v2/model-pc/sync — the watcher on the model PC. Its own token; anything else: 404."""
    from aiohttp import web
    path = request.app["model_pc_path"]
    if not token_ok(load(path), request.headers.get("Authorization", "")):
        raise web.HTTPNotFound()
    try:
        body = await request.json()
    except ValueError:
        body = {}
    return web.json_response(await asyncio.to_thread(sync, body if isinstance(body, dict) else {}, path))


@rbac.require_admin("models", body=None)
async def handle_get(request: Any) -> Any:
    """GET /api/v2/models/pc — the PC's models and settings, and what the watcher last reported."""
    from aiohttp import web
    return web.json_response(await asyncio.to_thread(view, request.app["model_pc_path"]))


@rbac.require_admin("models", body=None)
async def handle_put(request: Any) -> Any:
    """PUT /api/v2/models/pc {models: [...]} — the whole list; the PC applies it within about 10 s."""
    from aiohttp import web
    path = request.app["model_pc_path"]
    try:
        body = await request.json()
        await asyncio.to_thread(set_models, (body or {}).get("models") if isinstance(body, dict) else None, path)
    except (ValueError, TypeError) as e:
        return web.json_response({"error": str(e) or "bad request"}, status=400)
    return web.json_response(await asyncio.to_thread(view, path))


@rbac.require_admin("models", body=None)
async def handle_action(request: Any) -> Any:
    """POST /api/v2/models/pc/{restart|link|unlink} — restart llama-swap, or make (or forget) the PC's token."""
    from aiohttp import web
    path, action = request.app["model_pc_path"], request.match_info["action"]
    token, url = None, ""
    if action == "link":                 # the address the PC reaches Logos at, checked before the old token is dropped
        try:
            body = await request.json() if request.can_read_body else {}
        except ValueError:
            body = {}
        url = str((body or {}).get("url") or "") if isinstance(body, dict) else ""
        if url:
            try:
                setup_line(url, "x" * 20)
            except ValueError as e:
                return web.json_response({"error": str(e)}, status=400)
    if action in ("download", "cancel-download"):
        try:
            body = await request.json() if request.can_read_body else {}
            mid = str(body.get("id") or "") if isinstance(body, dict) else ""
            await asyncio.to_thread(ask_download if action == "download" else cancel_download, mid, path)
        except ValueError as e:
            return web.json_response({"error": str(e) or "That was not understood."}, status=400)
    elif action == "restart":
        await asyncio.to_thread(ask_restart, path)
    elif action == "link":
        token = await asyncio.to_thread(new_token, path)             # shown now, never again
    elif action == "unlink":
        await asyncio.to_thread(unlink, path)
    else:
        raise web.HTTPNotFound()
    out = await asyncio.to_thread(view, path)
    if token:
        out["token"] = token
        if url:
            out["line"] = setup_line(url, token)      # sets the PC up and links it (infra/gpu-pc/logos-pc-setup.ps1)
    return web.json_response(out)


# The two scripts the PC needs, served to it by its own Logos so setting a PC up is one pasted line (7 Dec).
# They are the files in the public repo, with nothing of this household in them, so they need no token; the
# token is in the pasted line and never in what is served.
SCRIPTS = {"setup.ps1": "logos-pc-setup.ps1", "watch.ps1": "logos-gpu-watch.ps1"}
SCRIPT_PATHS = tuple(f"/api/v2/model-pc/{name}" for name in SCRIPTS)


def setup_line(url: str, token: str) -> str:
    """The line to paste into PowerShell on the PC: fetch the setup script from this Logos and run it with
    Logos's address and the PC's token. The address and the token are checked, since they go inside quotes."""
    url = str(url or "").strip().rstrip("/")
    if not re.fullmatch(r"https?://[A-Za-z0-9.\-\[\]:]+(/[A-Za-z0-9._~/\-]*)?", url):
        raise ValueError("An address like http://192.0.2.10:8091 is needed.")
    if not re.fullmatch(r"[A-Za-z0-9_\-]{20,200}", str(token or "")):
        raise ValueError("That is not a token Logos made.")
    return (f"& ([scriptblock]::Create((irm '{url}/api/v2/model-pc/setup.ps1'))) "
            f"-Url '{url}' -Token '{token}'")


async def handle_script(request: Any) -> Any:
    from aiohttp import web
    name = SCRIPTS.get(request.path.rsplit("/", 1)[-1])
    path = Path(__file__).resolve().parents[1] / "infra" / "gpu-pc" / (name or "")
    if not name or not path.is_file():
        raise web.HTTPNotFound()
    return web.Response(text=await asyncio.to_thread(path.read_text), content_type="text/plain", charset="utf-8",
                        headers={"Cache-Control": "no-store"})


def register(app: Any, path: Optional[Path] = None) -> None:
    from gateway.auth.middleware import require_csrf
    app["model_pc_path"] = path or config_path()
    app.router.add_post(SYNC_PATH, handle_sync)
    for script in SCRIPT_PATHS:
        app.router.add_get(script, handle_script)
    app.router.add_get("/api/v2/models/pc", handle_get)
    app.router.add_put("/api/v2/models/pc", require_csrf(handle_put))
    app.router.add_post("/api/v2/models/pc/{action}", require_csrf(handle_action))
