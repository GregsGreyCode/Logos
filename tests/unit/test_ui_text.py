"""The UI's words do not regrow internals (docs/ui-text.md, 7 Dec 2026).

Explanatory text on screen is for the household, not for whoever reads the code: no file names, component names or
other internals. This scans every string literal in ``gateway/ui/*.js`` that could be shown (it has a space in it,
and it is not a class, an id, an address or a selector) for the words below, and fails on any not allowed for that
file. Comments are not scanned. Deliberately simple: a word that is wanted on screen goes in ALLOWED with a reason;
one that is on its way out goes in PENDING with a date.
"""
import re
from pathlib import Path
from typing import Dict, Iterator, List, Set, Tuple

UI = Path(__file__).resolve().parents[2] / "gateway" / "ui"

# Internals that never appear on screen (docs/ui-text.md, "Words that stay off the screen").
WORDS = ["config.yaml", "~/.config", "llama-swap", "hermes", "Bifrost", "model guard", "model gateway", "OpenShell",
         "sandbox", "Wyoming"]

# Admin pages whose whole purpose is that system may name what the owner must recognise and act on.
ALLOWED: Dict[str, Set[str]] = {
    "models.js": {"llama-swap", "config.yaml"},     # Models: the model server the owner runs, and its settings file
    "models-live.js": {"llama-swap", "config.yaml"},     # Models › Live: the same server and file, named in the ⓘ notes (moved from models.js, 13 Dec)
    "model-pc.js": {"llama-swap", "config.yaml"},   # Models › Model PC: what the PC runs, and what it uses until linked
}

# PENDING (7 Dec 2026): strings in pages whose text review was running in parallel when this guard was added. Those
# reviews clear them; then delete the entry, so the guard covers the file too. An entry that is no longer needed
# does not fail the test (test_pending_still_needed lists them instead).
PENDING: Dict[str, Set[str]] = {
    "home-connectors.js": {"~/.config"},
    "noticeboard.js": {"sandbox"},
    "permissions.js": {"sandbox"},
    "settings-index.js": {"sandbox", "model guard", "OpenShell"},
    "settings.js": {"model guard", "~/.config"},
}

# A string right after one of these is not shown: a class, an id, an address, a key, a selector.
HIDDEN_BEFORE = re.compile(
    r"(?:\b(?:class|className|id|href|src|for|name|role|type|key|value|rel|target|method|accept|autocomplete|inputmode"
    r"|enterkeyhint|d|viewBox|style)\s*:|'(?:data|aria-controls|aria-labelledby|aria-describedby)[\w-]*'\s*:"
    r"|\b(?:querySelector|querySelectorAll|closest|matches|getJSON|api|fetch|import|getAttribute|setAttribute"
    r"|getItem|setItem|removeItem|startsWith|endsWith|includes|add|remove|toggle|contains|matchMedia|test|split"
    r"|replace|indexOf|has|get|set|delete|createElement|createElementNS)\(|===?|!==?|\bcase)\s*$")


def strings(src: str) -> Iterator[Tuple[int, str, str]]:
    """Every string literal outside comments: (line, what comes before it on its line, its text). A template's
    ``${…}`` parts are left out. A quote in a regular expression may start a false string: it ends at the line."""
    i, n, line = 0, len(src), 1
    while i < n:
        c = src[i]
        if c == "\n":
            line += 1
            i += 1
        elif src.startswith("//", i):
            j = src.find("\n", i)
            i = n if j < 0 else j
        elif src.startswith("/*", i):
            j = src.find("*/", i + 2)
            j = n if j < 0 else j + 2
            line += src.count("\n", i, j)
            i = j
        elif c == "/" and re.search(r"(?:^|[(,=:\[!&|?{};+\-*%<>~^]|\breturn)\s*$", src[src.rfind("\n", 0, i) + 1:i]):
            j, cls = i + 1, False                    # a regular expression: to its closing / on the same line
            while j < n and src[j] != "\n" and (src[j] != "/" or cls):
                cls = (cls or src[j] == "[") and src[j] != "]"
                j += 2 if src[j] == "\\" else 1
            i = j + 1
        elif c in "'\"`":
            start_line = line
            before = src[src.rfind("\n", 0, i) + 1:i]
            out: List[str] = []
            j = i + 1
            while j < n:
                d = src[j]
                if d == "\\":
                    out.append(src[j:j + 2])
                    j += 2
                    continue
                if d == c:
                    j += 1
                    break
                if d == "\n":
                    if c != "`":
                        break
                    line += 1
                if c == "`" and src.startswith("${", j):
                    depth, j = 1, j + 2
                    while j < n and depth:
                        depth += {"{": 1, "}": -1}.get(src[j], 0)
                        line += src[j] == "\n"
                        j += 1
                    out.append(" ")
                    continue
                out.append(d)
                j += 1
            yield start_line, before, "".join(out)
            i = j
        else:
            i += 1


def shown(before: str, text: str) -> bool:
    """Could this string be read on screen? Words with a space between them, not in a place that is never shown."""
    if " " not in text.strip():
        return False
    if HIDDEN_BEFORE.search(before):
        return False
    return not re.match(r"^(?:https?://|/api/|#/|\./|\.\./)", text)


def offenders(path: Path) -> List[Tuple[str, int, str]]:
    found = []
    for line, before, text in strings(path.read_text(encoding="utf-8")):
        if not shown(before, text):
            continue
        for w in WORDS:
            if re.search(r"(?<![\w-])" + re.escape(w) + r"(?![\w-])", text, re.I):
                found.append((w, line, text.strip()[:100]))
    return found


def test_no_internals_on_screen():
    bad = []
    for path in sorted(UI.glob("*.js")):
        ok = ALLOWED.get(path.name, set()) | PENDING.get(path.name, set())
        bad += [f"{path.name}:{line}: {w!r} in {text!r}" for w, line, text in offenders(path) if w not in ok]
    assert not bad, ("Internals in on-screen text (docs/ui-text.md): move them to docs/ or a code comment, or put "
                     "the reason in ALLOWED.\n" + "\n".join(bad))


def test_pending_still_needed():
    """Not a failure: once a parallel review has cleared a file, its PENDING entry can go (it is printed here)."""
    stale = []
    for name, words in PENDING.items():
        path = UI / name
        have = {w for w, _, _ in offenders(path)} if path.exists() else set()
        stale += [f"{name}: {w}" for w in sorted(words - have)]
    if stale:
        print("PENDING entries no longer needed:", ", ".join(stale))


def test_the_scanner_sees_what_is_shown():
    src = ("// a comment naming hermes\n"
           "h('p', {}, 'The model guard restarted.');\n"
           "h('div', { class: 'sandbox thing' });\n"
           "if (kind === 'llama-swap') x();\n"
           "const t = `Runs in the ${where} sandbox now`;\n"
           "/* hermes\n Bifrost */ h('p', {}, \"plain words\");\n")
    got = [(w, line) for line, before, text in strings(src) if shown(before, text)
           for w in WORDS if w.lower() in text.lower()]
    assert got == [("model guard", 2), ("sandbox", 5)]


# The Routines page and its builder (13 Dec 2026, docs/routines.md): words that name the layers underneath, not the thing.
ROUTINES_FILES = ["routines.js", "routines-home.js", "built-in.js", "quick-commands.js"]
ROUTINES_WORDS = ["quick command", "spoken routine", "Upkeep", "Logos answers"]


def test_the_routines_page_does_not_name_its_layers():
    bad = []
    for name in ROUTINES_FILES:
        for line, before, text in strings((UI / name).read_text(encoding="utf-8")):
            if shown(before, text):
                bad += [f"{name}:{line}: {w!r} in {text.strip()[:80]!r}" for w in ROUTINES_WORDS if w.lower() in text.lower()]
    assert not bad, "\n".join(bad)
