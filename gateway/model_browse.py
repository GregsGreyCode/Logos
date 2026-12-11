"""Finding a model to download (11 Dec, the owner: "in the same way that LM Studio presents models you can download").

Logos asks huggingface.co's public search for GGUF models and lists a project's files with their sizes; the model PC's
watcher already downloads any file named by project, file name and exact size (gateway/model_pc.py). Only the words
typed in the search box leave the house: no login, no token, nothing about the household. The lists to choose from
without a name (``browse``, below) are fixed questions, the same from every Logos.

A project's files are sorted into models (one per compression level, "Q4_K_M") and picture parts ("mmproj", which let
a model see photos). A model split over several files is listed but cannot be downloaded yet: the watcher fetches one
file per model.
"""
from __future__ import annotations

import json
import re
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable, Dict, List, Optional

HF = "https://huggingface.co"
TIMEOUT_S = 12
MAX_RESULTS = 20
REPO = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,95}/[A-Za-z0-9][A-Za-z0-9._-]{0,95}")
FILE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,150}\.gguf")
_QUANT = re.compile(r"(?:^|[-._])((?:UD-)?(?:I?Q\d[A-Za-z0-9_]*|BF16|F16|F32))(?=[-._]|$)", re.I)
_PART = re.compile(r"-\d{5}-of-\d{5}\.gguf$", re.I)


class Unreachable(Exception):
    """huggingface.co did not answer, or not with what was expected."""


def fetch(url: str, timeout: float = TIMEOUT_S) -> Any:
    req = urllib.request.Request(url, headers={"User-Agent": "Logos", "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read(4_000_000))
    except Exception as e:                                   # no network, a refusal, not JSON
        raise Unreachable(str(e)[:120]) from e


def search(q: Any, get: Callable[[str], Any] = fetch) -> List[Dict[str, Any]]:
    """Projects with GGUF files whose name matches ``q``, the most downloaded first."""
    q = " ".join(str(q or "").split())[:80]
    if not q:
        return []
    rows = get(f"{HF}/api/models?search={urllib.parse.quote(q)}&filter=gguf&sort=downloads&direction=-1&limit={MAX_RESULTS}")
    out = []
    for m in rows if isinstance(rows, list) else []:
        repo = str((m or {}).get("id") or "")
        if REPO.fullmatch(repo):
            out.append({"repo": repo, "downloads": int(m.get("downloads") or 0), "likes": int(m.get("likes") or 0),
                        "sees_photos": m.get("pipeline_tag") == "image-text-to-text"})
    return out


def quant(file: str) -> str:
    """The compression level a file name carries ("Q4_K_M", "UD-IQ3_XXS"), or ''."""
    found = _QUANT.findall(file[:-5])
    return found[-1].upper() if found else ""


def files(repo: Any, get: Callable[[str], Any] = fetch) -> Dict[str, Any]:
    """The GGUF files of one project: its models, smallest first, and its picture parts."""
    repo = str(repo or "")
    if not REPO.fullmatch(repo):
        raise ValueError("A project on huggingface.co, as owner/name.")
    rows = get(f"{HF}/api/models/{repo}/tree/main")
    models, pictures = [], []
    for f in rows if isinstance(rows, list) else []:
        name = str((f or {}).get("path") or "")
        size = int(((f.get("lfs") or {}).get("size")) or f.get("size") or 0) if isinstance(f, dict) else 0
        if f.get("type") != "file" or not FILE.fullmatch(name) or size <= 0:
            continue
        if "mmproj" in name.lower():
            pictures.append({"file": name, "size": size})
        else:
            models.append({"file": name, "size": size, "quant": quant(name), "in_parts": bool(_PART.search(name))})
    models.sort(key=lambda m: m["size"])
    return {"repo": repo, "models": models, "pictures": pictures}


def picture_for(found: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """The picture part to fetch with a model of this project: the BF16 or F16 one when there are several."""
    pics = found.get("pictures") or []
    for want in ("bf16", "f16"):
        for p in pics:
            if want in p["file"].lower():
                return p
    return pics[0] if pics else None


def model_id(repo: str, file: str) -> str:
    """A name for the model on the PC, from its file: "hf/qwen3-4b-q4_k_m"."""
    stem = re.sub(r"[^a-z0-9._-]+", "-", file[:-5].lower()).strip("-.")[:70]
    return f"hf/{stem}" if stem else "hf/model"


def picture_name(repo: str, file: str) -> str:
    """The name a picture part is kept under on the PC. Many projects call theirs just "mmproj-BF16.gguf": two
    models' picture parts would then be one file there, so such a name gets the project's name in it
    ("mmproj-Qwen3.5-9B-BF16.gguf"). A name that already says which model it is for is kept."""
    m = re.fullmatch(r"(?i)mmproj[-._]((?:BF16|F16|F32|Q\d[A-Za-z0-9_]*))\.gguf", file)
    if not m:
        return file
    stem = re.sub(r"(?i)[-._]?gguf$", "", repo.split("/")[-1])[:100]
    name = f"mmproj-{stem}-{m.group(1)}.gguf"
    return name if FILE.fullmatch(name) else file


# ── browsing without a name (11 Dec, the owner: "A search is not good enough") ───────────────────────────────
#
# huggingface.co's own lists, the most downloaded or the fastest rising first, of projects with GGUF files. Its
# lists are mostly copies of copies (the same model re-tuned and re-uploaded under many names), so Logos asks for
# the projects of a few accounts that publish the models as their makers released them, and keeps those that chat
# (text, or text and pictures). Nothing of the household is sent: the same fixed questions from every Logos.
# Answers are kept for an hour; each question waits a few seconds at most.
SOURCES = ("unsloth", "lmstudio-community", "bartowski", "ggml-org")
BROWSE = ("everyday", "photos", "small", "popular")
BROWSE_TIMEOUT_S = 6
BROWSE_KEEP_S = 3600
BROWSE_SHOWN = 24
SMALL_UP_TO = 9.0                      # "Small and fast": up to 9 billion parameters, by the size in the name
_CHAT = ("text-generation", "image-text-to-text", None)
_SIZE = re.compile(r"(?:^|[-_.])E?(\d+(?:\.\d+)?)B(?=$|[-_.])", re.I)
_kept: Dict[str, Any] = {}


def _quick(url: str) -> Any:
    return fetch(url, BROWSE_TIMEOUT_S)


def billions(repo: str) -> Optional[float]:
    """The size a project's name gives ("Qwen3.5-9B-GGUF": 9.0; "Qwen3.6-35B-A3B": 35.0), or None."""
    m = _SIZE.search(repo.split("/")[-1])
    return float(m.group(1)) if m else None


def _row(m: Any) -> Optional[Dict[str, Any]]:
    repo = str((m or {}).get("id") or "") if isinstance(m, dict) else ""
    if not REPO.fullmatch(repo) or m.get("pipeline_tag") not in _CHAT:
        return None
    return {"repo": repo, "downloads": int(m.get("downloads") or 0), "likes": int(m.get("likes") or 0),
            "sees_photos": m.get("pipeline_tag") == "image-text-to-text"}


def listing(sort: str, get: Callable[[str], Any] = _quick, now: Callable[[], float] = time.time) -> List[Dict[str, Any]]:
    """The chat models of SOURCES in huggingface.co's own order (``downloads`` or ``trendingScore``), merged in
    turn so no one account fills the top. Kept for an hour. Unreachable only when no account answered."""
    if sort not in ("downloads", "trendingScore"):
        raise ValueError("That list is not one Logos reads.")
    kept = _kept.get(sort)
    if kept and now() - kept[0] < BROWSE_KEEP_S:
        return kept[1]

    def one(author: str) -> List[Dict[str, Any]]:
        try:
            rows = get(f"{HF}/api/models?author={author}&filter=gguf&sort={sort}&direction=-1&limit=100")
        except Unreachable:
            return []
        return [r for r in (_row(m) for m in rows if isinstance(rows, list)) if r] if isinstance(rows, list) else []

    with ThreadPoolExecutor(max_workers=len(SOURCES)) as pool:
        lists = list(pool.map(one, SOURCES))
    if not any(lists):
        raise Unreachable("no list answered")
    if sort == "downloads":
        out = sorted((r for rows in lists for r in rows), key=lambda r: -r["downloads"])
    else:                                                    # each account's own order, taken in turn
        out = [rows[i] for i in range(max(len(rows) for rows in lists)) for rows in lists if i < len(rows)]
    _kept[sort] = (now(), out)
    return out


def browse(kind: str, get: Callable[[str], Any] = _quick, now: Callable[[], float] = time.time) -> List[Dict[str, Any]]:
    """Projects to choose from without knowing a name: ``everyday`` (the most downloaded), ``photos`` (those that see
    pictures), ``small`` (up to 9 billion parameters, by the name) or ``popular`` (rising fastest now)."""
    if kind not in BROWSE:
        raise ValueError("That list is not one Logos reads.")
    rows, seen = [], set()
    for r in listing("trendingScore" if kind == "popular" else "downloads", get, now):
        stem = re.sub(r"(?i)[-._]?gguf$", "", r["repo"].split("/")[-1]).lower()      # one model, whoever published it
        if stem not in seen:
            seen.add(stem)
            rows.append(r)
    if kind == "photos":
        rows = [r for r in rows if r["sees_photos"]]
    elif kind == "small":
        rows = [r for r in rows if (billions(r["repo"]) or 99) <= SMALL_UP_TO]
    return rows[:BROWSE_SHOWN]


def downloads_of(repos: List[str], get: Callable[[str], Any] = _quick, now: Callable[[], float] = time.time) -> Dict[str, int]:
    """How often each of these projects was downloaded, as huggingface.co counts it: from the list above when it
    names the project, else asked for it alone. One that cannot be read is left out."""
    try:
        known = {r["repo"]: r["downloads"] for r in listing("downloads", get, now)}
    except Unreachable:
        known = {}
    out: Dict[str, int] = {}
    for repo in repos:
        if not REPO.fullmatch(repo):
            continue
        if repo not in known:
            kept = _kept.get("one:" + repo)
            if kept and now() - kept[0] < BROWSE_KEEP_S:
                known[repo] = kept[1]
            else:
                try:
                    row = get(f"{HF}/api/models/{repo}")
                    known[repo] = int((row or {}).get("downloads") or 0) if isinstance(row, dict) else 0
                    _kept["one:" + repo] = (now(), known[repo])
                except Unreachable:
                    continue
        out[repo] = known[repo]
    return out
