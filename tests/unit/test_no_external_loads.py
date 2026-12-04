"""Nothing the dashboard serves makes the browser load from another host (privacy audit, 4 Dec).

The login and setup pages loaded Alpine from unpkg / jsdelivr and every page asked Google Fonts for its fonts:
each visit told those hosts this machine's address and when someone used it. Now both are Logos's own copies
(gateway/ui/vendor/alpine, gateway/ui/vendor/fonts). This fails if any served page, style or script (vendored
ones included) loads a script, style, font, picture or frame from an http(s) address again. Links a person
clicks (<a href>, window.open) are fine: they go nowhere until clicked.
"""
import hashlib
import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SERVED = [REPO / "gateway" / "html", REPO / "gateway" / "ui", REPO / "assets"]
EXTS = {".html", ".css", ".js", ".mjs", ".webmanifest"}

EXTERNAL = r"""(?:https?:)?//(?!127\.0\.0\.1|localhost|www\.w3\.org/)[a-z0-9.-]+\.[a-z]{2,}"""
LOADS = [
    # <script src>, <img src>, <iframe src>, <source src>, <audio/video src> to another host
    re.compile(r"""<(?:script|img|iframe|source|audio|video|embed)\b[^>]*\ssrc\s*=\s*["']?""" + EXTERNAL, re.I),
    # <link rel=stylesheet|preconnect|preload|icon|manifest href> to another host (any <link>: none is a click)
    re.compile(r"""<link\b[^>]*\shref\s*=\s*["']?""" + EXTERNAL, re.I),
    # CSS @import and url(...) to another host
    re.compile(r"""@import\s+(?:url\()?\s*["']?""" + EXTERNAL, re.I),
    re.compile(r"""url\(\s*["']?""" + EXTERNAL, re.I),
    # JS module imports from another host
    re.compile(r"""(?:\bimport\s*\(|\bfrom)\s*["'`]""" + EXTERNAL, re.I),
    re.compile(r"""\bimportScripts\s*\(\s*["'`]""" + EXTERNAL, re.I),
]
# Well-known hosts of fonts and scripts: never named at all, not even in a string built at run time.
CDN = re.compile(r"fonts\.googleapis\.com|fonts\.gstatic\.com|unpkg\.com|cdn\.jsdelivr\.net|cdnjs\.cloudflare\.com"
                 r"|esm\.sh|cdn\.skypack\.dev|cdn\.tailwindcss\.com|ajax\.googleapis\.com|use\.typekit\.net", re.I)


def _served_files():
    for root in SERVED:
        for p in root.rglob("*"):
            if p.is_file() and p.suffix in EXTS and "node_modules" not in p.parts:
                yield p


def test_there_are_files_to_check():
    names = {p.name for p in _served_files()}
    assert {"app.html", "login.html", "setup.html", "app.css", "app.js"} <= names


def test_no_served_file_loads_from_another_host():
    found = []
    for p in _served_files():
        text = p.read_text(encoding="utf-8", errors="replace")
        for rx in LOADS + [CDN]:
            for m in rx.finditer(text):
                line = text.count("\n", 0, m.start()) + 1
                found.append(f"{p.relative_to(REPO)}:{line}: {m.group(0)[:100]}")
    assert not found, "loads from another host:\n" + "\n".join(found)


def test_the_check_catches_what_was_there():
    """The patterns find the three loads the audit found (so the test above cannot pass by matching nothing)."""
    old = [
        '<link href="https://fonts.googleapis.com/css2?family=Inter:wght@400&display=swap" rel="stylesheet">',
        '<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>',
        '<script src="https://unpkg.com/alpinejs@3/dist/cdn.min.js" defer></script>',
        "<script defer src='//cdn.example.org/x.js'></script>",
        "@import url('https://example.org/x.css');",
        "src: url(https://example.org/f.woff2) format('woff2');",
        "import x from 'https://example.org/m.js';",
    ]
    for s in old:
        assert any(rx.search(s) for rx in LOADS + [CDN]), s
    for fine in ['<a href="https://ollama.com/download" target="_blank">', "const ns = 'http://www.w3.org/2000/svg';",
                 '<script src="/ui/vendor/alpine/alpine-3.17.6.min.js" defer></script>',
                 "src: url(inter-latin.woff2) format('woff2');"]:
        assert not any(rx.search(fine) for rx in LOADS + [CDN]), fine


def _manifest(folder):
    lines = (folder / "MANIFEST").read_text().splitlines()
    return {name: digest for digest, name in (l.split(None, 1) for l in lines if l and not l.startswith("#"))}


def test_vendored_copies_match_their_manifest_and_carry_a_licence():
    for name, licence in (("alpine", "LICENSE.md"), ("fonts", "OFL-inter.txt")):
        folder = REPO / "gateway" / "ui" / "vendor" / name
        listed = _manifest(folder)
        assert f"./{licence}" in listed
        for rel, digest in listed.items():
            assert hashlib.sha256((folder / rel).read_bytes()).hexdigest() == digest, rel
    fonts = REPO / "gateway" / "ui" / "vendor" / "fonts"
    css = (fonts / "fonts.css").read_text()
    for fam in ("Inter", "Space Grotesk", "JetBrains Mono", "Nunito"):
        assert f"font-family: '{fam}'" in css
        lic = fonts / f"OFL-{fam.lower().replace(' ', '-')}.txt"
        assert "SIL OPEN FONT LICENSE Version 1.1" in lic.read_text()
    for f in re.findall(r"url\(([^)]+)\)", css):
        assert (fonts / f).is_file(), f


def test_pages_use_the_local_copies():
    html = REPO / "gateway" / "html"
    assert '/ui/vendor/fonts/fonts.css' in (html / "app.html").read_text()
    for page in ("login.html", "setup.html"):
        assert '/ui/vendor/alpine/alpine-3.17.6.min.js' in (html / page).read_text()
