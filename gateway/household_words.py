"""Household words: the names speech-to-text gets wrong, and what it writes instead (28 Nov).

Speech-to-text hears a name it does not know as a word it does ("Zoé" written as "Zoey"). Settings ›
Household words keeps a short list, ``[{"word": "Zoé", "heard_as": ["Zoey", "Joey"], "note": ""}]``,
and every speech-to-text path uses it:

- **Put right afterwards** (:func:`correct`), always: each ``heard_as`` is replaced by its word,
  whole words only, whatever the case, punctuation kept. In the house speaker's speech-to-text
  (gateway/stt.py) and the agents' voice notes and dictation (gateway/voice.py).
- **Listened for** (:func:`hotwords`): Whisper (the voice notes' fallback since 4 Dec) is told the
  words before it starts, so it spells them as written. Parakeet (the speaker, and the voice notes
  since 4 Dec) is not: its hotwords made transcripts worse in tests (docs/voice-notes.md).
- **Told to the agents** (:func:`agent_note`): one line on each turn, "Names here: Zoé (speech-to-text
  may write Zoey), …".

The list lives on the server only (``~/.config/logos/household-words.json``, owner-only), never in
the repo. People's first names and the agents' own names join it by themselves (:func:`defaults`).

**Each household its own** (4 Dec, several households on one Logos: docs/households.md): the first household's list
is the file it always was; another household's is ``household-words-<id>.json`` beside it (:func:`path`). An install
with one household is unchanged. In the voice service's ``words.json`` the dashboard also writes ``households`` (each
household's words and names) and ``agents`` (which household each agent is in), so a voice note is put right with
its agent's household's words (:class:`Watched`); the top-level words are the first household's.

**Names known automatically** (4 Dec): the dashboard also works out a list of names the household
already has (people, agents and the names they wake to, birthdays, anniversaries, the places in its
calendars; gateway/household_words_api.py) and sends it with the words. Parakeet cannot be told
names, so :func:`fix_names` puts a near miss right afterwards ("Leena" -> "Lina"), carefully: only
a capitalised word that is not a common English or French word (``common-words.txt.gz``), close in
spelling (and, for short names, in sound) to exactly one name. Whisper is given them as hotwords
after the household words (:func:`hotwords`). The household words always win: a word they put right
is never changed again, and a name that is one of their "heard as" is not used.

Stdlib only: this file is mounted into the speech-to-text containers beside their server (with
``common-words.txt.gz``).
"""
from __future__ import annotations

import gzip
import json
import os
import re
import unicodedata
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence

FILE = "household-words.json"
FIRST = "household"                     # the first household's id (gateway/households.py): its list is FILE
_HID = re.compile(r"^[a-z][a-z0-9-]{1,20}$")
MAX_WORDS = 100
MAX_HEARD = 10
MAX_LEN = 40
MAX_NOTE = 120
NOTE_MAX_CHARS = 600                    # the agents' line: short, it is on every turn
HOTWORDS_MAX_CHARS = 300                # Whisper's prompt is 224 tokens at most; leave it room
MAX_NAMES = 300                         # names known automatically (fix_names)
MAX_EXCLUDED = 300
COMMON_FILE = Path(__file__).with_name("common-words.txt.gz")


# ── the list ─────────────────────────────────────────────────────────────────────────────────

def _text(value: Any, limit: int) -> str:
    if not isinstance(value, str):
        return ""
    s = unicodedata.normalize("NFC", " ".join(value.split()))
    return s if len(s) <= limit else ""


def _key(s: str) -> str:
    return unicodedata.normalize("NFC", " ".join(s.split())).casefold()


def clean(raw: Any) -> List[Dict[str, Any]]:
    """A list as it may be kept: each word once (1-40 characters), up to ten ``heard_as`` each (not the
    word itself, each once), an optional short note. Anything else is dropped, never an error."""
    out: List[Dict[str, Any]] = []
    seen = set()
    for item in raw if isinstance(raw, list) else []:
        if not isinstance(item, Mapping):
            continue
        word = _text(item.get("word"), MAX_LEN)
        if not word or _key(word) in seen:
            continue
        seen.add(_key(word))
        heard: List[str] = []
        got = {_key(word)}
        raw_heard = item.get("heard_as")
        if isinstance(raw_heard, str):
            raw_heard = raw_heard.split(",")
        for h in raw_heard if isinstance(raw_heard, list) else []:
            h = _text(h, MAX_LEN).strip(" ,.;:!?")
            if h and _key(h) not in got and len(heard) < MAX_HEARD:
                got.add(_key(h))
                heard.append(h)
        entry: Dict[str, Any] = {"word": word, "heard_as": heard}
        note = _text(item.get("note"), MAX_NOTE)
        if note:
            entry["note"] = note
        out.append(entry)
        if len(out) >= MAX_WORDS:
            break
    return out


def path(env: Optional[Mapping[str, str]] = None, household: Optional[str] = None) -> Path:
    """A household's list: the first household's (or, with no households, the one list) is ``household-words.json``,
    as before households; another's ``household-words-<id>.json``."""
    env = os.environ if env is None else env
    base = env.get("XDG_CONFIG_HOME") or os.path.join(env.get("HOME") or os.path.expanduser("~"), ".config")
    if not household or household == FIRST:
        return Path(base) / "logos" / FILE
    if not _HID.match(household):
        raise ValueError("not a household id")
    return Path(base) / "logos" / f"household-words-{household}.json"


def _read(file: Path) -> Any:
    try:
        return json.loads(Path(file).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def load(file: Path) -> List[Dict[str, Any]]:
    """The saved list; [] when there is none or it cannot be read."""
    data = _read(file)
    return clean(data.get("words") if isinstance(data, Mapping) else data)


def load_names(file: Path) -> List[str]:
    """The names known automatically, where a file carries them (the voice service's ``words.json``)."""
    data = _read(file)
    return clean_names(data.get("names")) if isinstance(data, Mapping) else []


def load_excluded(file: Path) -> List[str]:
    """Names known automatically that the household left out (Settings › Household words)."""
    data = _read(file)
    return clean_names(data.get("exclude"), MAX_EXCLUDED) if isinstance(data, Mapping) else []


def save(file: Path, entries: Any, excluded: Optional[Iterable[str]] = None) -> List[Dict[str, Any]]:
    """Keep the list (cleaned), owner-only, replaced in one go. Returns what was kept. The names left
    out stay as they were unless ``excluded`` is given."""
    file = Path(file)
    kept = clean(entries)
    left_out = load_excluded(file) if excluded is None else clean_names(list(excluded), MAX_EXCLUDED)
    file.parent.mkdir(parents=True, exist_ok=True)
    tmp = file.with_name(file.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump({"words": kept, **({"exclude": left_out} if left_out else {})}, f, indent=1, ensure_ascii=False)
    os.chmod(tmp, 0o600)                 # an old .tmp left by a crash keeps its own mode otherwise
    os.replace(tmp, file)
    return kept


def defaults(people: Iterable[str] = (), agents: Iterable[str] = ()) -> List[Dict[str, Any]]:
    """Words that join by themselves: people's first names and the agents' own names (``source``
    says which), as entries with nothing heard yet."""
    out: List[Dict[str, Any]] = []
    seen = set()
    for source, names in (("person", people), ("agent", agents)):
        for n in names:
            n = _text(n, MAX_LEN)
            if n and _key(n) not in seen:
                seen.add(_key(n))
                out.append({"word": n, "heard_as": [], "source": source})
    return out


def merged(saved: Sequence[Mapping[str, Any]], auto: Sequence[Mapping[str, Any]] = ()) -> List[Dict[str, Any]]:
    """The saved words (a saved one that would also join by itself says where from), then the
    automatic ones not already there."""
    sources = {_key(e["word"]): e.get("source") for e in auto}
    out = []
    for e in saved:
        e = dict(e)
        if sources.get(_key(e["word"])):
            e["source"] = sources[_key(e["word"])]
        out.append(e)
    have = {_key(e["word"]) for e in out}
    out += [dict(e) for e in auto if _key(e["word"]) not in have]
    return out


# ── putting the words right ──────────────────────────────────────────────────────────────────

def plain(s: str) -> str:
    """Without accents: "Zoé" -> "Zoe"."""
    return "".join(c for c in unicodedata.normalize("NFD", s) if not unicodedata.combining(c))


def variants(entries: Sequence[Mapping[str, Any]]) -> Dict[str, str]:
    """``{what speech-to-text may write (casefolded): the word}``. Each ``heard_as``, and the word
    without its accents ("Zoe" for "Zoé"). Never the word itself in another case: "home" stays
    "home" even when an agent is called Home. The first word to claim a spelling keeps it."""
    out: Dict[str, str] = {}
    for e in entries:
        word = e.get("word") or ""
        if not word:
            continue
        for v in [*(e.get("heard_as") or []), plain(word)]:
            k = _key(v)
            if k and k != _key(word) and k not in out:
                out[k] = word
    return out


def _pattern(found: Mapping[str, str]) -> Optional["re.Pattern[str]"]:
    if not found:
        return None
    # Longest first, so "be ray" wins over "ray"; spaces in a variant match any run of spaces.
    alts = [r"\s+".join(re.escape(part) for part in v.split()) for v in sorted(found, key=len, reverse=True)]
    return re.compile(r"(?<!\w)(?:" + "|".join(alts) + r")(?!\w)", re.IGNORECASE)


def correct(text: str, entries: Sequence[Mapping[str, Any]]) -> str:
    """``text`` with each ``heard_as`` (and each word written without its accents) replaced by the
    word: whole words only, whatever the case, punctuation and spacing around it kept. Once, left
    to right, so a replacement is never replaced again. "ZOEY" becomes the word in capitals."""
    if not text:
        return text or ""
    found = variants(entries)
    pat = _pattern(found)
    if pat is None:
        return text
    text = unicodedata.normalize("NFC", text)

    def swap(m: "re.Match[str]") -> str:
        got = m.group(0)
        word = found.get(_key(got))
        if word is None:
            return got
        return word.upper() if len(got) > 1 and got.isupper() else word

    return pat.sub(swap, text)


def hotwords(entries: Sequence[Mapping[str, Any]], limit: int = HOTWORDS_MAX_CHARS, names: Sequence[str] = ()) -> str:
    """The words, then the names known automatically, for Whisper's ``hotwords``: "Zoé, Wren, Quill",
    each once, within ``limit`` characters (the household words first: they win)."""
    out, seen = "", set()
    for w in [*(e.get("word") or "" for e in entries), *names]:
        nxt = f"{out}, {w}" if out else w
        if w and _key(w) not in seen and len(nxt) <= limit:
            seen.add(_key(w))
            out = nxt
    return out


def agent_note(entries: Sequence[Mapping[str, Any]], limit: int = NOTE_MAX_CHARS) -> str:
    """One line for the agents: "Names here: Zoé (speech-to-text may write Zoey or Joey), Wren." """
    parts: List[str] = []
    total = len("Names here: ") + 1
    for e in entries:
        w = e.get("word") or ""
        if not w:
            continue
        extra = []
        if e.get("note"):
            extra.append(str(e["note"]))
        heard = list(e.get("heard_as") or [])
        if heard:
            extra.append("speech-to-text may write " + (", ".join(heard[:-1]) + " or " + heard[-1] if len(heard) > 1 else heard[0]))
        part = f"{w} ({'; '.join(extra)})" if extra else w
        if total + len(part) + 2 > limit:
            break
        parts.append(part)
        total += len(part) + 2
    return ("Names here: " + ", ".join(parts) + ".") if parts else ""


# ── names known automatically (4 Dec) ────────────────────────────────────────────────────────

_COMMON: Optional[frozenset] = None
WORD_RE = re.compile(r"[^\W\d_]+(?:['’-][^\W\d_]+)*")
_POSSESSIVE = re.compile(r"['’]s$", re.IGNORECASE)


def common_words() -> frozenset:
    """Common English and French words, lower case, with and without their accents (``common-words.txt.gz``):
    never turned into a name. Empty if the file is missing (then :func:`fix_names` changes nothing)."""
    global _COMMON
    if _COMMON is None:
        try:
            raw = gzip.decompress(COMMON_FILE.read_bytes()).decode("utf-8")
        except (OSError, ValueError, EOFError):
            raw = ""
        words = {w for w in raw.split("\n") if w and not w.startswith("#")}
        _COMMON = frozenset(words | {plain(w) for w in words})
    return _COMMON


def is_common(word: str, common: Optional[frozenset] = None) -> bool:
    common = common_words() if common is None else common
    w = _POSSESSIVE.sub("", word).casefold()
    return w in common or plain(w) in common


def clean_names(raw: Any, limit: int = MAX_NAMES) -> List[str]:
    """Names as they may be kept: text with a letter in it, 2-40 characters, each once (any case), ``limit`` at most."""
    out: List[str] = []
    seen = set()
    for n in raw if isinstance(raw, (list, tuple)) else []:
        n = _text(n, MAX_LEN).strip(" ,.;:!?")
        if len(n) < 2 or not WORD_RE.search(n) or _key(n) in seen:
            continue
        seen.add(_key(n))
        out.append(n)
        if len(out) >= limit:
            break
    return out


def distance(a: str, b: str, cap: int = 3) -> int:
    """Edits from ``a`` to ``b`` (add, drop or change a letter, or swap two side by side); ``cap + 1`` once over ``cap``."""
    if abs(len(a) - len(b)) > cap:
        return cap + 1
    prev2: List[int] = []
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i] + [0] * len(b)
        for j, cb in enumerate(b, 1):
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb))
            if i > 1 and j > 1 and ca == b[j - 2] and a[i - 2] == cb:
                cur[j] = min(cur[j], prev2[j - 2] + 1)
        if min(cur) > cap:
            return cap + 1
        prev2, prev = prev, cur
    return min(prev[-1], cap + 1)


_SOUNDS = [("sch", "sh"), ("ph", "f"), ("th", "t"), ("ck", "k"), ("qu", "k"), ("q", "k"), ("x", "ks"), ("w", "v"),
           ("z", "s")]
_VOWELS = [("eau", "o"), ("au", "o"), ("ee", "i"), ("ea", "i"), ("ie", "i"), ("ei", "i"), ("oo", "u"), ("ou", "u"),
           ("ai", "e"), ("ay", "e")]


def sound(word: str) -> str:
    """A rough key for how a word sounds in English or French: "Leena" and "Lina" share "lina", "Katrine" and
    "Catrin" share "katrin". Only used beside the spelling (:func:`near`), never alone."""
    s = re.sub(r"[^a-z]", "", plain(word).casefold())
    for a, b in _SOUNDS:
        s = s.replace(a, b)
    s = re.sub(r"c(?=[eiy])", "s", s).replace("c", "k").replace("y", "i")
    s = re.sub(r"(?<!s)h", "", s)
    for a, b in _VOWELS:
        s = s.replace(a, b)
    if len(s) > 2 and s.endswith("e"):
        s = s[:-1]
    return re.sub(r"(.)\1+", r"\1", s)


def near(heard: str, name: str) -> Optional[int]:
    """How far ``heard`` is from ``name`` (both lower case, without accents) when it is close enough to be put
    right, else None. Careful, as a wrong name is worse than a missed one: names of 4 letters or more; up to
    7 letters, two letters off at most and the same sound ("Leena", "Lyna" for Lina; never "Mina", nor
    "Katrina" for Katrine); longer, one letter off with the same first letter, or two with the same sound."""
    n = len(name.replace(" ", ""))
    if n < 4 or abs(len(heard) - len(name)) > 2:
        return None
    d = distance(heard, name, 2)
    if d == 0:
        return 0
    same = sound(heard) == sound(name)
    ok = same if n <= 7 else (same or (d <= 1 and heard[:1] == name[:1]))
    return d if ok else None


def _shape(name: str, got: str) -> str:
    return name.upper() if len(got) > 1 and got.isupper() else name


def _name_key(name: str) -> str:
    return " ".join(plain(w).casefold() for w in WORD_RE.findall(name))


def fix_names(text: str, names: Sequence[str], entries: Sequence[Mapping[str, Any]] = (),
              common: Optional[frozenset] = None) -> str:
    """``text`` with near misses of known names put right. The names are the household words (``entries``)
    and the names known automatically. Changed: a word (or two or three side by side, for a name of that
    many words, or two words heard for one long name) that starts with a capital, is not a common word (not
    all common, for a few words), is not part of a link or an address, and is :func:`near` exactly one name
    (two names as close: left alone). A word spelled as a name is left alone (only its accents are put
    back); a name that is one of the household words' "heard as" is not used, so they always win. Without
    the common-words list nothing is changed."""
    if not text or not (names or entries):
        return text or ""
    common = common_words() if common is None else common
    if not common:
        return text
    taken = set(variants(entries))                         # what the household words put right: theirs
    targets: Dict[int, Dict[str, str]] = {}                # word count -> {key: name}
    for name in [*(e.get("word") or "" for e in entries), *names]:
        key = _name_key(name)
        n = len(key.split())
        if not key or n > 3 or _key(name) in taken or key in taken:
            continue
        targets.setdefault(n, {}).setdefault(key, name)
    if not targets:
        return text
    text = unicodedata.normalize("NFC", text)
    words = list(WORD_RE.finditer(text))
    out: List[str] = []
    pos = i = 0
    while i < len(words):
        step = 0
        for n in (3, 2, 1):
            run = words[i:i + n]
            if len(run) < n or any(text[a.end():b.start()].strip() for a, b in zip(run, run[1:])):
                continue
            got = text[run[0].start():run[-1].end()]
            last = run[-1].group(0)
            m = _POSSESSIVE.search(last)
            tail = last[m.start():] if m and len(last) > 4 else ""
            core = got[:len(got) - len(tail)]
            if not core[:1].isupper() or all(is_common(w.group(0), common) for w in run):
                continue
            before, after = text[max(run[0].start() - 1, 0):run[0].start()], text[run[-1].end():run[-1].end() + 2]
            if before in ("/", "@", ".", "#", "_") or after[:1] in ("@", "/", "_") or (after[:1] == "." and after[1:2].isalnum()):
                continue
            key = _name_key(core)
            pool = dict(targets.get(n, {}))
            if key in pool:                                # spelled as a name already: its accents at most
                name = pool[key]
                if core.casefold() != name.casefold():
                    out += [text[pos:run[0].start()], _shape(name, core), tail]
                    pos = run[-1].end()
                step = n
                break
            if _key(core) in taken:
                step = n
                break
            if n == 2:                                     # two words heard for one long name ("Anne Lise")
                pool = {k: v for k, v in targets.get(1, {}).items() if len(k) >= 6}
                key = key.replace(" ", "")
            best: Dict[int, set] = {}
            for k, name in pool.items():
                d = near(key, k)
                if d is not None:
                    best.setdefault(d, set()).add(name)
            if n == 2 and len(targets.get(2, {})):
                spaced = _name_key(core)
                for k, name in targets[2].items():
                    d = near(spaced, k)
                    if d is not None:
                        best.setdefault(d, set()).add(name)
            if not best:
                continue
            found = best[min(best)]
            if len(found) != 1:
                continue
            out += [text[pos:run[0].start()], _shape(found.pop(), core), tail]
            pos, step = run[-1].end(), n
            break
        i += step or 1
    out.append(text[pos:])
    return "".join(out)


def put_right(text: str, entries: Sequence[Mapping[str, Any]], names: Sequence[str] = ()) -> str:
    """All that is done after speech-to-text: the household words (:func:`correct`), then near misses of the
    names (:func:`fix_names`)."""
    text = correct(text, entries) if entries else (text or "")
    return fix_names(text, names, entries) if (names or entries) else text


# ── inside the speech-to-text containers ─────────────────────────────────────────────────────

class Watched:
    """A list kept in a file that something else replaces (the voice service's volume): read again
    when the file changes, checked at most every ``every_s`` seconds. [] while there is none.

    With several households the file also has ``households`` ({id: {words, names}}) and ``agents`` ({agent: id}):
    ``entries(agent=…)`` and ``names(agent=…)`` give that agent's household's; an agent not listed (or no agent) gets
    the top-level ones (the first household's)."""

    def __init__(self, file: str, every_s: float = 5.0):
        self.file, self.every_s = file, every_s
        self._stamp: Any = None
        self._checked = -1e9
        self._entries: List[Dict[str, Any]] = []
        self._names: List[str] = []
        self._homes: Dict[str, Any] = {}
        self._agents: Dict[str, str] = {}

    def _check(self, now: Optional[float]) -> None:
        import time
        now = time.monotonic() if now is None else now
        if now - self._checked >= self.every_s:
            self._checked = now
            try:
                st = os.stat(self.file)
                stamp = (st.st_mtime_ns, st.st_size)
            except OSError:
                stamp = None
            if stamp != self._stamp:
                self._stamp = stamp
                self._entries = load(Path(self.file)) if stamp else []
                self._names = load_names(Path(self.file)) if stamp else []
                data = _read(Path(self.file)) if stamp else None
                homes = data.get("households") if isinstance(data, Mapping) else None
                agents = data.get("agents") if isinstance(data, Mapping) else None
                self._homes = {str(h): (clean(v.get("words")), clean_names(v.get("names")))
                               for h, v in (homes.items() if isinstance(homes, Mapping) else []) if isinstance(v, Mapping)}
                self._agents = {str(a): str(h) for a, h in (agents.items() if isinstance(agents, Mapping) else [])}

    def _home(self, agent: Optional[str]) -> Optional[Any]:
        hid = self._agents.get(str(agent)) if agent else None
        return self._homes.get(hid) if hid else None

    def entries(self, now: Optional[float] = None, agent: Optional[str] = None) -> List[Dict[str, Any]]:
        self._check(now)
        home = self._home(agent)
        return home[0] if home is not None else self._entries

    def names(self, now: Optional[float] = None, agent: Optional[str] = None) -> List[str]:
        """The names known automatically, sent with the words."""
        self._check(now)
        home = self._home(agent)
        return home[1] if home is not None else self._names
