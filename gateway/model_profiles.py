"""Model profiles (15 Dec, docs/model-profiles.md): the model-specific fixes of the harness, kept apart from the code.

One YAML file per model family in ``infra/model-profiles/`` (``qwen3.6.yaml``, ``qwen4.yaml``, ``default.yaml``). A
profile names the models it is for (patterns; the most particular pattern of all profiles wins), the sampling the
model guard adds with and without thinking, the thinking levels the model takes, and its **fixes**: each with an id,
a kind (``guard``: the model guard does it; ``rule``: the agents' instructions; ``pc``: the model PC or its llama.cpp
build; ``measure``: a figure measured on one model), an on/off switch, its settings, and what, why, since and where.
A profile may take a fix defined in another (``use: qwen3.6/guard-loop-watch``) with its own ``enabled`` and ``settings``.
(``enabled``, not ``on``: YAML reads a key ``on`` as true.)

The owner switches a fix off (or on) per profile on the Models page (Manage › Model fixes). Those choices live outside
the repo, in ``~/.config/logos/model-fixes.json`` (owner-only), like the other settings.

The model guard runs in a container with Python's standard library only, so it does not read YAML: this module writes
what it needs, the profiles with the owner's switches applied, as one JSON file in ``~/.logos/guard-profiles/``
(mounted read-only into the guard at ``/profiles``). The guard looks at the file's time every few seconds and reads it
again when it changed: a switch takes effect within seconds, without a restart. The file is written when the guard is
started or checked (every deploy, so a changed profile takes effect then) and after every switch.

The testing ground reads the fixes as it read the old register (``infra/model-workarounds.yaml``, folded in here):
:func:`registry` gives one entry per fix defined, with the models it was made for.
"""
from __future__ import annotations

import fnmatch
import json
import logging
import os
import time
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional

from gateway.auth import rbac

logger = logging.getLogger(__name__)

REPO = Path(__file__).resolve().parent.parent
DIR = REPO / "infra" / "model-profiles"
SWITCHES = "model-fixes.json"            # in ~/.config/logos
GUARD_DIR = "guard-profiles"             # in ~/.logos: mounted into the guard at /profiles
GUARD_FILE = "profiles.json"
KINDS = ("guard", "rule", "pc", "measure")
DOES = ("sampling", "presence_penalty", "reasoning_levels", "loop_watch", "image_tokens", "heal_tool_calls")
TEXT = ("name", "what", "why", "since", "where")
COUNT_DAYS = 7                           # "how often it acted": the last week


def config_dir(env: Optional[Mapping[str, str]] = None) -> Path:
    env = os.environ if env is None else env
    base = env.get("XDG_CONFIG_HOME") or os.path.join(env.get("HOME", str(Path.home())), ".config")
    return Path(base) / "logos"


def switches_path(env: Optional[Mapping[str, str]] = None) -> Path:
    env = os.environ if env is None else env
    return Path(env["LOGOS_MODEL_FIXES"]) if env.get("LOGOS_MODEL_FIXES") else config_dir(env) / SWITCHES


def guard_dir(env: Optional[Mapping[str, str]] = None) -> Path:
    env = os.environ if env is None else env
    return Path(env.get("LOGOS_HOME") or str(Path(env.get("HOME") or Path.home()) / ".logos")) / GUARD_DIR


def specificity(pattern: str) -> int:
    """How particular a pattern is: its characters that are not wildcards."""
    return sum(1 for c in str(pattern) if c not in "*?[]")


def names_of(model: str) -> List[str]:
    """A model id, and without its provider (``lm-studio/qwen/qwen4-x``: the model gateway's id) when it has one."""
    model = str(model or "")
    return [model] + ([model.split("/", 1)[1]] if model.count("/") >= 2 else [])


def matches(patterns: Iterable[str], model: str) -> bool:
    return any(fnmatch.fnmatchcase(n, str(p)) for p in patterns or [] for n in names_of(model))


# ── reading ──────────────────────────────────────────────────────────────────────────────────

def _clean_fix(raw: Mapping[str, Any], profile: str) -> Dict[str, Any]:
    if True in raw or False in raw:
        raise ValueError(f"{profile}/{raw.get('id')}: write enabled, not on (YAML reads on as true)")
    fid = str(raw.get("id") or "").strip()
    kind = str(raw.get("kind") or "")
    if not fid or kind not in KINDS:
        raise ValueError(f"{profile}: a fix needs an id and a kind ({', '.join(KINDS)})")
    does = raw.get("does")
    if does is not None and does not in DOES:
        raise ValueError(f"{profile}/{fid}: does must be one of {', '.join(DOES)}")
    out = {"id": fid, "kind": kind, "does": does, "on": bool(raw.get("enabled", True)),
           "settings": dict(raw.get("settings") or {}), "models": [str(m) for m in raw.get("models") or []],
           "defined_in": profile}
    out.update({k: str(raw.get(k) or "") for k in TEXT})
    out["name"] = out["name"] or fid
    return out


def load(folder: Optional[Path] = None) -> List[Dict[str, Any]]:
    """The profiles, each with its fixes resolved (``use`` taken from the profile that defines it). Raises ValueError
    for a profile that cannot be read: a broken profile must fail its test and the deploy, never be skipped quietly."""
    import yaml
    folder = Path(folder or DIR)
    raw: Dict[str, Dict[str, Any]] = {}
    for path in sorted(folder.glob("*.yaml")):
        data = yaml.safe_load(path.read_text()) or {}
        if not isinstance(data, dict) or not isinstance(data.get("models"), list) or not data["models"]:
            raise ValueError(f"{path.name}: a profile needs models")
        raw[path.stem] = data
    defined = {}
    for pid, data in raw.items():
        for f in data.get("fixes") or []:
            if isinstance(f, dict) and "use" not in f:
                fix = _clean_fix(f, pid)
                defined[f"{pid}/{fix['id']}"] = fix
    out = []
    for pid, data in raw.items():
        sampling = data.get("sampling") or {}
        prof = {"id": pid, "name": str(data.get("name") or pid), "models": [str(m) for m in data["models"]],
                "sampling": {"thinking": dict(sampling.get("thinking") or {}),
                             "no_thinking": dict(sampling.get("no_thinking") or {})},
                "thinking_levels": [str(x) for x in data.get("thinking_levels") or []], "fixes": []}
        seen = set()
        for f in data.get("fixes") or []:
            if not isinstance(f, dict):
                continue
            if "use" in f:
                ref = str(f["use"])
                if ref not in defined:
                    raise ValueError(f"{pid}: uses {ref}, which no profile defines")
                fix = {**defined[ref], "models": [], "settings": dict(defined[ref]["settings"])}
                if "enabled" in f:
                    fix["on"] = bool(f["enabled"])
                if isinstance(f.get("settings"), dict):
                    fix["settings"].update(f["settings"])
                if f.get("models"):
                    fix["models"] = [str(m) for m in f["models"]]
            else:
                fix = dict(defined[f"{pid}/{f.get('id')}"])
            if fix["id"] in seen:
                raise ValueError(f"{pid}: {fix['id']} twice")
            seen.add(fix["id"])
            fix["default_on"] = fix["on"]
            prof["fixes"].append(fix)
        out.append(prof)
    return out


def load_in_force(folder: Optional[Path] = None, proposals_folder: Optional[Path] = None) -> List[Dict[str, Any]]:
    """The profiles with the fixes Model improvement's approved and proven proposals add or change
    (gateway/model_improvement.py in_force). With a folder of profiles of its own (a test) and no proposals folder,
    the profiles alone."""
    profiles = load(folder)
    if folder is not None and proposals_folder is None:
        return profiles
    from gateway import model_improvement
    return model_improvement.in_force(profiles, model_improvement.load_proposals(proposals_folder))


def order(profiles: List[Mapping[str, Any]]) -> List[List[Any]]:
    """``[pattern, profile id]`` most particular first (a tie: the profiles' order)."""
    pairs = [(p, prof["id"], i) for i, prof in enumerate(profiles) for p in prof["models"]]
    return [[p, pid] for p, pid, _ in sorted(pairs, key=lambda x: (-specificity(x[0]), x[2]))]


def profile_for(model: str, profiles: List[Mapping[str, Any]]) -> Optional[Mapping[str, Any]]:
    by_id = {p["id"]: p for p in profiles}
    for pattern, pid in order(profiles):
        if matches([pattern], model):
            return by_id[pid]
    return None


# ── the owner's switches ─────────────────────────────────────────────────────────────────────

def load_switches(path: Optional[Path] = None) -> Dict[str, Any]:
    """``{"switches": {profile: {fix: bool}}, "changed": {"profile/fix": {"at", "by"}}}``."""
    try:
        data = json.loads(Path(path or switches_path()).read_text())
    except (OSError, ValueError):
        data = {}
    if not isinstance(data, dict):
        data = {}
    sw = data.get("switches") if isinstance(data.get("switches"), dict) else {}
    return {"switches": {str(p): {str(f): bool(v) for f, v in fixes.items()} for p, fixes in sw.items() if isinstance(fixes, dict)},
            "changed": data.get("changed") if isinstance(data.get("changed"), dict) else {}}


def save_switch(profile: str, fix: str, on: bool, by: str = "", path: Optional[Path] = None,
                profiles: Optional[List[Mapping[str, Any]]] = None) -> Dict[str, Any]:
    """Set one fix of one profile on or off. Back at the profile's own setting, the entry is dropped."""
    profiles = profiles if profiles is not None else load()
    prof = next((p for p in profiles if p["id"] == profile), None)
    f = next((x for x in prof["fixes"] if x["id"] == fix), None) if prof else None
    if f is None:
        raise KeyError(f"{profile}/{fix}")
    path = Path(path or switches_path())
    data = load_switches(path)
    mine = data["switches"].setdefault(profile, {})
    if bool(on) == f["default_on"]:
        mine.pop(fix, None)
    else:
        mine[fix] = bool(on)
    if not mine:
        data["switches"].pop(profile, None)
    data["changed"][f"{profile}/{fix}"] = {"at": int(time.time()), "by": by, "on": bool(on)}
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as fh:
        json.dump(data, fh, indent=1)
    os.replace(tmp, path)
    return data


def apply_switches(profiles: List[Mapping[str, Any]], switches: Mapping[str, Any]) -> List[Dict[str, Any]]:
    sw = (switches or {}).get("switches") or {}
    out = []
    for prof in profiles:
        mine = sw.get(prof["id"]) or {}
        out.append({**prof, "fixes": [{**f, "on": bool(mine[f["id"]]) if f["id"] in mine else f["default_on"]}
                                      for f in prof["fixes"]]})
    return out


# ── for the guard ────────────────────────────────────────────────────────────────────────────

def compiled(profiles: Optional[List[Mapping[str, Any]]] = None, switches: Optional[Mapping[str, Any]] = None,
             folder: Optional[Path] = None, proposals_folder: Optional[Path] = None) -> Dict[str, Any]:
    """What the guard reads (model_guard.Profiles): the profiles' guard and measure fixes (with the approved proposals'),
    switches applied, and the patterns most particular first. Words (what, why) stay here: the guard needs none."""
    profiles = load_in_force(folder, proposals_folder) if profiles is None else profiles
    profiles = apply_switches(profiles, switches if switches is not None else load_switches())
    return {"order": order(profiles),
            "profiles": {p["id"]: {"sampling": p["sampling"], "thinking_levels": p["thinking_levels"],
                                   "fixes": [{"id": f["id"], "does": f["does"], "on": f["on"], "settings": f["settings"],
                                              "models": f["models"]} for f in p["fixes"] if f["does"]]}
                         for p in profiles}}


def write_guard_file(folder: Optional[Path] = None, data: Optional[Mapping[str, Any]] = None) -> Path:
    """Write the guard's file (world-readable: the guard runs as its own user; nothing in it is private)."""
    folder = Path(folder or guard_dir())
    folder.mkdir(parents=True, exist_ok=True)
    os.chmod(folder, 0o755)
    path = folder / GUARD_FILE
    text = json.dumps(compiled() if data is None else data, indent=1, sort_keys=True)
    try:
        if path.read_text() == text:
            return path                  # unchanged: the guard need not read it again
    except OSError:
        pass
    tmp = path.with_name(path.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o644)
    with os.fdopen(fd, "w") as fh:
        fh.write(text)
    os.chmod(tmp, 0o644)
    os.replace(tmp, path)
    return path


# ── for the testing ground ───────────────────────────────────────────────────────────────────

def registry(profiles: Optional[List[Mapping[str, Any]]] = None) -> List[Dict[str, Any]]:
    """One entry per fix defined (not those a profile takes from another), as the old register had them: id, what,
    where, kind, the models it is for (the fix's own, else its profile's), since ("6 Dec, why")."""
    try:
        profiles = load() if profiles is None else profiles
    except (OSError, ValueError) as e:
        logger.warning("model profiles: not read (%s)", e)
        return []
    out = []
    for prof in profiles:
        for f in prof["fixes"]:
            if f["defined_in"] != prof["id"]:
                continue
            since = ", ".join(x for x in (f["since"], f["why"]) if x)
            out.append({"id": f["id"], "what": f["what"], "where": f["where"], "kind": f["kind"],
                        "models": list(f["models"] or prof["models"]), "since": since, "profile": prof["id"]})
    return out


# ── the page ─────────────────────────────────────────────────────────────────────────────────

def view(profiles: List[Mapping[str, Any]], switches: Mapping[str, Any], current: str = "",
         candidates: Iterable[str] = (), acted: Optional[Mapping[str, Mapping[str, int]]] = None) -> Dict[str, Any]:
    """The Models page's Model fixes: each profile (the agents' model's first, then the candidates', then the rest),
    whether the agents use it now or a candidate does, and its fixes with how often each acted this week.
    ``acted``: {model: {fix id: n}} from the guard's log (model_stats)."""
    profiles = apply_switches(profiles, switches)
    cands = [c for c in candidates or [] if c]
    using = profile_for(current, profiles) if current else None
    cand_of: Dict[str, List[str]] = {}
    for c in cands:
        p = profile_for(c, profiles)
        if p:
            cand_of.setdefault(p["id"], []).append(c)
    counts: Dict[str, Dict[str, int]] = {}
    for model, fixes in (acted or {}).items():
        p = profile_for(model, profiles)
        if not p:
            continue
        mine = counts.setdefault(p["id"], {})
        for fid, n in (fixes or {}).items():
            mine[fid] = mine.get(fid, 0) + int(n or 0)
    changed = (switches or {}).get("changed") or {}
    rows = []
    for p in profiles:
        fixes = []
        for f in p["fixes"]:
            row = {k: f[k] for k in ("id", "kind", "does", "on", "default_on", "settings", "models", *TEXT)}
            row["from"] = f["defined_in"] if f["defined_in"] != p["id"] else ""
            if f.get("proposal"):                    # made or changed by an approved Model improvement proposal
                row["proposal"] = f["proposal"]
            row["acted"] = (counts.get(p["id"]) or {}).get(f["id"], 0) if f["does"] else None
            ch = changed.get(f"{p['id']}/{f['id']}")
            if ch and f["on"] != f["default_on"]:
                row["changed"] = {"at": ch.get("at"), "by": ch.get("by", "")}
            fixes.append(row)
        rows.append({"id": p["id"], "name": p["name"], "models": p["models"], "sampling": p["sampling"],
                     "thinking_levels": p["thinking_levels"], "fixes": fixes,
                     "in_use": bool(using and using["id"] == p["id"]), "candidates": cand_of.get(p["id"], [])})
    rank = lambda r: (0 if r["in_use"] else 1 if r["candidates"] else 3 if r["id"] == "default" else 2)
    rows.sort(key=rank)
    return {"current": current, "candidates": cands, "days": COUNT_DAYS, "profiles": rows}


def _current_and_candidates(app: Any) -> tuple:
    from gateway import testing_ground as tg
    try:
        current = tg.current_model(tg._definitions(app))
    except Exception:
        current = ""
    try:
        cands = list((tg._store(app).settings() or {}).get("candidates") or [])
    except Exception:
        cands = []
    return current, cands


def improvement(app: Any) -> Dict[str, Any]:
    """Model improvement's part of the page (proposals waiting, the last review); ``{"on": False}`` while it is off."""
    from gateway import model_improvement as mi
    settings = mi.load_settings(app.get("model_improvement_path"))
    if mi.backend_of(settings) == "off":
        return {"on": False}
    folder = app.get("model_improvement_dir")
    return mi.page_view(settings, mi.load_proposals(folder), folder)


async def _view(app: Any) -> Dict[str, Any]:
    import asyncio
    folder = app.get("model_profiles_dir")
    sw_path = app.get("model_fixes_path")
    profiles = await asyncio.to_thread(load_in_force, folder, app.get("model_improvement_dir"))
    switches = await asyncio.to_thread(load_switches, sw_path)
    current, cands = await asyncio.to_thread(_current_and_candidates, app)
    stats = app.get("model_stats")
    acted = await asyncio.to_thread(stats.fixes_acted, COUNT_DAYS) if stats is not None and hasattr(stats, "fixes_acted") else {}
    out = view(profiles, switches, current, cands, acted)
    try:
        imp = await asyncio.to_thread(improvement, app)
    except (OSError, ValueError) as e:
        logger.warning("model improvement: not read (%s)", e)
        imp = {"on": False}
    waiting = imp.pop("proposed", None) or []
    configs = imp.pop("configs", None) or []
    for row in out["profiles"]:
        row["proposed"] = [p for p in waiting if p.get("profile") == row["id"]]
        # 18 Dec: a candidate's PC setting answered (approved: tried on the next test night; proven or dropped lately)
        row["configs"] = [c for c in configs if c.get("profile") == row["id"]]
    if imp.get("on"):                        # stage 2: how each fix in use does in real use, and its last proof
        try:
            judged = await asyncio.to_thread(_usage, app, profiles, switches, stats)
        except (OSError, ValueError) as e:
            logger.warning("model improvement: usage not read (%s)", e)
            judged = {}
        from gateway import model_improvement as mi
        proofs = {}
        rows = await asyncio.to_thread(mi.load_proposals, app.get("model_improvement_dir"))
        for p in rows:
            if p.get("kind") == "pc_config":         # a PC setting is no fix: its own rows (configs)
                continue
            if (p.get("proof") or {}).get("last"):
                proofs[f"{p.get('profile')}/{p.get('fix')}"] = {"verdict": p["proof"]["last"].get("verdict"), "why": p["proof"]["last"].get("why"),
                                                                "at": p["proof"].get("at") or (p["proof"]["pairs"][-1].get("night_at") if p["proof"].get("pairs") else None),
                                                                "state": p.get("state"), "kind": p.get("kind")}
            elif p.get("kind") == "reprove" and p.get("state") == "approved":
                proofs[f"{p.get('profile')}/{p.get('fix')}"] = {"verdict": "due", "state": "approved", "kind": "reprove"}
        for row in out["profiles"]:
            for f in row["fixes"]:
                if (judged.get(row["id"]) or {}).get(f["id"]):
                    f["use"] = judged[row["id"]][f["id"]]
                if proofs.get(f"{row['id']}/{f['id']}"):
                    f["proof"] = proofs[f"{row['id']}/{f['id']}"]
                # Prove again: offered exactly when the server would take it (on, doubtful, not waiting already)
                f["can_reprove"] = mi.can_reprove(f, f.get("use"), mi.proving_again(rows, row["id"], f["id"]))
    out["improvement"] = imp
    return out


def _usage(app: Any, profiles: List[Mapping[str, Any]], switches: Mapping[str, Any], stats: Any) -> Dict[str, Any]:
    from gateway import model_improvement as mi
    if stats is None or not hasattr(stats, "fix_usage"):
        return {}
    in_force = apply_switches(profiles, switches)
    return mi.usage_view(in_force, stats.fix_usage(COUNT_DAYS), stats.fix_usage(2 * mi.BEFORE_AFTER_DAYS, by_day=True),
                         mi.switched_on(switches, mi.load_proposals(app.get("model_improvement_dir"))))


@rbac.require_admin("models")
async def handle_get(request: Any) -> Any:
    """GET /api/v2/models/profiles — the model profiles, their fixes and switches, how often each acted this week."""
    from aiohttp import web
    try:
        return web.json_response(await _view(request.app))
    except (OSError, ValueError) as e:
        return web.json_response({"error": f"The model profiles could not be read: {e}"}, status=500)


@rbac.require_admin("models")
async def handle_switch(request: Any) -> Any:
    """PUT /api/v2/models/profiles/{profile}/fixes/{fix} {"on": bool} — one fix on or off for one profile. The guard
    takes it up within seconds (its file is written again)."""
    import asyncio
    from aiohttp import web
    from gateway import dashboard_api
    try:
        body = await request.json()
    except ValueError:
        body = None
    if not isinstance(body, dict) or not isinstance(body.get("on"), bool):
        return web.json_response({"error": "Say on or off."}, status=400)
    app = request.app
    user = dashboard_api._user(request) or {}
    folder, sw_path = app.get("model_profiles_dir"), app.get("model_fixes_path")
    try:
        profiles = await asyncio.to_thread(load_in_force, folder, app.get("model_improvement_dir"))
        switches = await asyncio.to_thread(save_switch, request.match_info["profile"], request.match_info["fix"],
                                           body["on"], str(user.get("username") or ""), sw_path, profiles)
    except KeyError:
        return web.json_response({"error": "There is no such fix."}, status=404)
    try:
        await asyncio.to_thread(write_guard_file, app.get("model_guard_profiles_dir"), compiled(profiles, switches))
    except OSError as e:
        logger.warning("model profiles: the guard's file was not written (%s)", e)
        return web.json_response({"error": "Saved, but the guard did not get it: it takes it at the next deploy."}, status=500)
    return web.json_response(await _view(app))


@rbac.require_admin("models")
async def handle_reprove(request: Any) -> Any:
    """POST /api/v2/models/profiles/{profile}/fixes/{fix}/reprove — prove a fix in use again on the next test night,
    with and without it (Model improvement; a doubtful one). Nothing changes until the owner decides."""
    import asyncio
    from aiohttp import web
    from gateway import dashboard_api, model_improvement as mi
    app = request.app
    if mi.backend_of(await asyncio.to_thread(mi.load_settings, app.get("model_improvement_path"))) == "off":
        return web.json_response({"error": "Model improvement is off."}, status=409)
    user = dashboard_api._user(request) or {}
    pid, fid = request.match_info["profile"], request.match_info["fix"]
    try:
        profiles = await asyncio.to_thread(load_in_force, app.get("model_profiles_dir"), app.get("model_improvement_dir"))
        switches = await asyncio.to_thread(load_switches, app.get("model_fixes_path"))
        judged = await asyncio.to_thread(_usage, app, profiles, switches, app.get("model_stats"))
    except (OSError, ValueError) as e:
        return web.json_response({"error": f"The model profiles could not be read: {e}"}, status=500)
    current, cands = await asyncio.to_thread(_current_and_candidates, app)
    try:
        await asyncio.to_thread(mi.reprove, pid, fid, str(user.get("username") or ""), apply_switches(profiles, switches),
                                current, cands, app.get("model_improvement_dir"), None, (judged.get(pid) or {}).get(fid))
    except KeyError:
        return web.json_response({"error": "There is no such fix."}, status=404)
    except ValueError as e:
        return web.json_response({"error": str(e)}, status=400)
    return web.json_response(await _view(app))


def register(app: Any) -> None:
    from gateway.auth.middleware import require_csrf
    app.router.add_post("/api/v2/models/profiles/{profile}/fixes/{fix}/reprove", require_csrf(handle_reprove))
    app.router.add_get("/api/v2/models/profiles", handle_get)
    app.router.add_put("/api/v2/models/profiles/{profile}/fixes/{fix}", require_csrf(handle_switch))
