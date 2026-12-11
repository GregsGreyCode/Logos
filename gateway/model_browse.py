"""Finding a model to download (11 Dec, the owner: "in the same way that LM Studio presents models you can download").

Logos asks huggingface.co's public search for GGUF models and lists a project's files with their sizes; the model PC's
watcher already downloads any file named by project, file name and exact size (gateway/model_pc.py). Only the words
typed in the search box leave the house: no login, no token, nothing about the household.

A project's files are sorted into models (one per compression level, "Q4_K_M") and picture parts ("mmproj", which let
a model see photos). A model split over several files is listed but cannot be downloaded yet: the watcher fetches one
file per model.
"""
from __future__ import annotations

import json
import re
import urllib.parse
import urllib.request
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


def fetch(url: str) -> Any:
    req = urllib.request.Request(url, headers={"User-Agent": "Logos", "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_S) as r:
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
