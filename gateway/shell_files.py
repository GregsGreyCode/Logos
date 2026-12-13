"""The app's own files, sent small and found early (5 Dec: opening Logos on a phone).

Three things, all about code and styles (never data):

- :func:`add` serves a folder (``/ui``, ``/static``) like aiohttp's ``add_static``, but its text files (scripts,
  styles, pages, pictures drawn as text, the encryption module) go out gzip-compressed to a browser that accepts
  it. Each compressed copy is made once and kept in memory until the file changes. ``Cache-Control: no-cache`` and
  an ETag as before, so the browser still asks every time and gets a short "not changed" answer; the ETag differs
  per encoding. Fonts and pictures (already compressed) go out as files, as before.
- :func:`first_modules` reads which scripts the first screen needs (everything ``app.js`` imports, and what those
  import: the ``import … from`` lines, not the ``import()`` calls made later), and :func:`with_preloads` names
  them in the page, so the browser asks for them all at once instead of finding them one layer at a time.
- :func:`build_id` names the files as they are now (it changes when any of them does), and :func:`versioned` puts
  that name in the address of everything the app's page loads: ``/ui/v/<name>/app.js``. The scripts import one
  another by relative paths, so the whole app loads from under that one name. Files asked for under the current
  name may be kept by the browser for good (``immutable``): opening the app again asks the server for the page
  only, not for each of a hundred files. A new version has a new name, so its page loads every file afresh:
  old and new files can never be mixed. The plain ``/ui/…`` addresses still work, asked about every time, as before.
- :func:`page` answers a page (the app, the sign-in page) compressed.

Nothing here is kept by hand: the list is read from the files, again when one of them changes.
"""
from __future__ import annotations

import gzip
import mimetypes
import os
import re
import time
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from aiohttp import web

# What is worth compressing: text. (.wasm is not text but shrinks to about a third.)
TEXT = frozenset({".js", ".mjs", ".css", ".html", ".svg", ".json", ".webmanifest", ".map", ".txt", ".wasm"})
TYPES = {".js": "text/javascript", ".mjs": "text/javascript", ".css": "text/css", ".html": "text/html",
         ".svg": "image/svg+xml", ".json": "application/json", ".webmanifest": "application/manifest+json",
         ".map": "application/json", ".txt": "text/plain", ".wasm": "application/wasm", ".woff2": "font/woff2"}
CHARSET = frozenset({".js", ".mjs", ".css", ".html", ".svg", ".json", ".webmanifest", ".map", ".txt"})
MIN_BYTES = 512          # smaller than this, the header costs as much as is saved
MAX_BYTES = 16 << 20     # nothing of the app's is larger; a larger file goes out as a file
LEVEL = 6

# path -> (mtime_ns, size, gzip bytes)
_GZ: Dict[str, Tuple[int, int, bytes]] = {}


def accepts_gzip(request: web.Request) -> bool:
    """Whether this browser said it takes gzip (``gzip`` or ``*``, not with ``q=0``)."""
    for part in (request.headers.get("Accept-Encoding") or "").lower().split(","):
        name, _, q = part.strip().partition(";")
        if name.strip() in ("gzip", "*"):
            q = q.strip()
            if q.startswith("q="):
                try:
                    return float(q[2:]) > 0
                except ValueError:
                    return False
            return True
    return False


def content_type(path: Path) -> str:
    ext = path.suffix.lower()
    kind = TYPES.get(ext) or mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    return f"{kind}; charset=utf-8" if ext in CHARSET else kind


def etag(st: os.stat_result, gz: bool) -> str:
    """The file's tag, as aiohttp makes it (time and size), with ``-gz`` for the compressed copy."""
    return f'"{st.st_mtime_ns:x}-{st.st_size:x}{"-gz" if gz else ""}"'


def compressed(path: Path, st: os.stat_result) -> bytes:
    """The file gzip-compressed, made once per version of the file."""
    key = str(path)
    kept = _GZ.get(key)
    if kept and kept[0] == st.st_mtime_ns and kept[1] == st.st_size:
        return kept[2]
    data = gzip.compress(path.read_bytes(), LEVEL, mtime=0)
    _GZ[key] = (st.st_mtime_ns, st.st_size, data)
    return data


def _matches(request: web.Request, tag: str) -> bool:
    asked = request.headers.get("If-None-Match") or ""
    return bool(asked) and any(t.strip().removeprefix("W/") in (tag, "*") for t in asked.split(","))


def resolve(root: Path, rel: str) -> Optional[Path]:
    """The file under ``root`` that ``rel`` names, or None: nothing outside the folder, no folders, no dot files."""
    if not rel or "\x00" in rel or any(p.startswith(".") for p in rel.split("/")):
        return None
    try:
        path = (root / rel).resolve()
        path.relative_to(root)
    except (ValueError, OSError):
        return None
    return path if path.is_file() else None


KEEP = "public, max-age=31536000, immutable"     # under the current build's name: never asked about again
V = "v"                                            # /ui/v/<build>/…


def add(app: web.Application, prefix: str, folder, versions: bool = False) -> None:
    """Serve ``folder`` at ``prefix`` (GET and HEAD), text files compressed for a browser that accepts it. With
    ``versions``, also at ``prefix/v/<build>/…``: kept for good under the current build's name, not at all under
    any other (a page from before an update asking late for one more file gets today's, and must not keep it)."""
    root = Path(folder).resolve()
    prefix = prefix.rstrip("/")

    async def handle(request: web.Request) -> web.StreamResponse:
        path = resolve(root, request.match_info["rel"])
        if path is None:
            raise web.HTTPNotFound()
        build = request.match_info.get("build")
        cache = "no-cache" if build is None else KEEP if build == build_id(root) else "no-store"
        st = path.stat()
        ext = path.suffix.lower()
        if ext not in TEXT or not (MIN_BYTES <= st.st_size <= MAX_BYTES):
            return web.FileResponse(path, headers={"Cache-Control": cache})
        gz = accepts_gzip(request)
        tag = etag(st, gz)
        headers = {"ETag": tag, "Cache-Control": cache, "Vary": "Accept-Encoding",
                   "Last-Modified": time.strftime("%a, %d %b %Y %H:%M:%S GMT", time.gmtime(st.st_mtime))}
        if _matches(request, tag):
            return web.Response(status=304, headers=headers)
        if not gz:
            return web.FileResponse(path, headers={"Cache-Control": cache, "Vary": "Accept-Encoding"})
        headers["Content-Type"] = content_type(path)
        headers["Content-Encoding"] = "gzip"
        return web.Response(body=compressed(path, st), headers=headers)

    if versions:
        app.router.add_get(f"{prefix}/{V}/{{build:[0-9a-f]{{6,40}}}}/{{rel:.+}}", handle)
    app.router.add_get(prefix + "/{rel:.+}", handle)   # HEAD too: aiohttp answers it with the same


def page(request: web.Request, html: str, headers: Optional[dict] = None, status: int = 200) -> web.Response:
    """A page, compressed for a browser that accepts it (the pages change per request, so nothing is kept)."""
    out = {"Vary": "Accept-Encoding", **(headers or {})}
    if "Accept-Encoding" not in out["Vary"]:
        out["Vary"] = f'{out["Vary"]}, Accept-Encoding'
    raw = html.encode("utf-8")
    if accepts_gzip(request) and len(raw) >= MIN_BYTES:
        return web.Response(body=gzip.compress(raw, LEVEL, mtime=0), status=status, content_type="text/html", charset="utf-8",
                            headers={**out, "Content-Encoding": "gzip"})
    return web.Response(body=raw, status=status, content_type="text/html", charset="utf-8", headers=out)


# ── which scripts the first screen needs ─────────────────────────────────────

# `import x from './y.js'`, `export … from './y.js'`, `import './y.js'` at the start of a statement: what loads
# with the file. `import('./y.js')` (asked for later, when a screen needs it) does not match.
_IMPORT = re.compile(r"""(?:^|[;\n])\s*(?:import|export)\b\s*(?:[^'"`;()]*?\bfrom\s*)?['"]([^'"]+)['"]""")
_COMMENT = re.compile(r"/\*.*?\*/|(?<![:'\"`\\])//[^\n]*", re.S)

# ui folder -> (signature, list)
_FIRST: Dict[str, Tuple[str, List[str]]] = {}
_CHECKED: Dict[str, float] = {}
CHECK_S = 5.0            # how often the folder is looked at again for a changed file


def imports_of(source: str) -> List[str]:
    return [m.group(1) for m in _IMPORT.finditer(_COMMENT.sub("", source))]


def _graph(ui: Path, entry: str, bare: Dict[str, str]) -> List[str]:
    seen: List[str] = []
    todo = [entry]
    while todo:
        rel = todo.pop(0)
        if rel in seen:
            continue
        path = ui / rel
        if not path.is_file():
            continue
        seen.append(rel)
        try:
            source = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        for spec in imports_of(source):
            if spec.startswith("/ui/"):
                nxt = spec[4:]
            elif spec.startswith("."):
                nxt = os.path.normpath(os.path.join(os.path.dirname(rel), spec)).replace(os.sep, "/")
            elif spec in bare:
                nxt = bare[spec]
            else:
                continue
            if not nxt.startswith(".."):
                todo.append(nxt)
    return seen


def first_modules(ui, entry: str = "app.js", bare: Optional[Dict[str, str]] = None) -> List[str]:
    """The scripts that load with ``entry``, as paths under ``ui``, the entry itself left out. Read again when a
    script in the folder changes (looked at every few seconds at most)."""
    ui = Path(ui)
    key = f"{ui}|{entry}"
    now = time.monotonic()
    if key in _FIRST and now - _CHECKED.get(key, 0) < CHECK_S:
        return _FIRST[key][1]
    _CHECKED[key] = now
    # Every script's name, time and size: a file's time moves only on the clock's coarse tick (a few ms, more on a
    # busy machine), so an edit in the same tick as the newest file left (count, newest time) as it was (13 Dec).
    import hashlib
    rows = hashlib.sha256()
    for base, dirs, files in os.walk(ui):
        dirs[:] = sorted(d for d in dirs if d not in ("fonts", "pkg"))
        for f in sorted(files):
            if f.endswith((".js", ".mjs")):
                full = os.path.join(base, f)
                try:
                    st = os.stat(full)
                except OSError:
                    continue
                rows.update(f"{full}\0{st.st_mtime_ns}\0{st.st_size}\n".encode())
    sig = rows.hexdigest()
    if key not in _FIRST or _FIRST[key][0] != sig:
        _FIRST[key] = (sig, [m for m in _graph(ui, entry, bare or {}) if m != entry])
    return _FIRST[key][1]


# ui folder -> (when looked at, name)
_BUILD: Dict[str, Tuple[float, str]] = {}


def build_id(ui) -> str:
    """A short name for the app's files as they are now: it changes when any file under ``ui`` is changed, added
    or removed (their times and sizes), and stays the same across a restart. Looked at every few seconds at most."""
    import hashlib
    key = str(ui)
    now = time.monotonic()
    kept = _BUILD.get(key)
    if kept and now - kept[0] < CHECK_S:
        return kept[1]
    rows = []
    for base, dirs, files in os.walk(ui):
        dirs[:] = sorted(d for d in dirs if not d.startswith("."))
        for f in sorted(files):
            if f.startswith("."):
                continue
            full = os.path.join(base, f)
            try:
                st = os.stat(full)
            except OSError:
                continue
            rows.append(f"{os.path.relpath(full, ui)}\0{st.st_mtime_ns}\0{st.st_size}")
    name = hashlib.sha256("\n".join(rows).encode()).hexdigest()[:12]
    _BUILD[key] = (now, name)
    return name


_OWN = re.compile(r'''(<link rel="(?:stylesheet|modulepreload)" href="|<script type="module" src=")/ui/''')


def versioned(html: str, ui) -> str:
    """The app's page with the build's name in the address of each style sheet and script it loads (and so of all
    they load in turn). The import map's addresses are left as they are."""
    return _OWN.sub(lambda m: f"{m.group(1)}/ui/{V}/{build_id(ui)}/", html)


def app_page(html: str, ui) -> str:
    """The app's page as it is sent: the first screen's scripts named (:func:`with_preloads`), every address under
    the build's name (:func:`versioned`)."""
    return versioned(with_preloads(html, ui), ui)


_IMPORTMAP = re.compile(r'<script type="importmap">(.*?)</script>', re.S)
_ENTRY = '<script type="module" src="/ui/app.js"></script>'


def with_preloads(html: str, ui) -> str:
    """The app's page with a ``modulepreload`` line for each script its first screen needs, put just before the
    app's own script. A name the page maps elsewhere (its import map) is asked for where it is mapped to."""
    if _ENTRY not in html or 'rel="modulepreload"' in html:
        return html
    mapped: Dict[str, str] = {}
    m = _IMPORTMAP.search(html)
    if m:
        try:
            import json
            mapped = {k: v for k, v in (json.loads(m.group(1)).get("imports") or {}).items() if isinstance(v, str)}
        except ValueError:
            mapped = {}
    bare = {k: v[4:] for k, v in mapped.items() if not k.startswith(("/", ".")) and v.startswith("/ui/")}
    lines = []
    for rel in first_modules(ui, bare=bare):
        href = mapped.get(f"/ui/{rel}", f"/ui/{rel}")
        lines.append(f'<link rel="modulepreload" href="{href}">')
    return html.replace(_ENTRY, "\n".join(lines + [_ENTRY]), 1)
