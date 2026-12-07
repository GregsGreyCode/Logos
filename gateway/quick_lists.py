"""Lists at once (3 Dec): "add milk to the shopping list", "what's on the list?", without the model.

With Home Assistant's local intents off, every speaker request comes to Logos. Lights, scenes, timers, the time and
the volume were answered without the model; this is the household's lists, so "add milk" does not wait the model's
five seconds (twenty at worst):

- **add**: "add milk to the shopping list", "put bin bags on the list", "add eggs and butter to shopping",
  "ajoute du lait à la liste de courses", "mets du pain sur la liste";
- **remove**: "remove eggs from the shopping list", "take eggs off the list", "enlève les œufs de la liste";
  **tick**: "cross eggs off the list", "coche le pain sur la liste";
- **read**: "what's on the shopping list?", "read me the list", "qu'est-ce qu'il y a sur la liste ?" (up to
  ``READ_MAX`` items said, then how many more).

Only the whole request, and only a list: "add a dentist appointment to my calendar", "what's on tonight" and "put
the kettle on" go to the agent as before. A list named without the word "list" ("add eggs to shopping") counts only
when it is the shopping list or one of the lists the house has.

**Which list.** The lists are the ones the house service keeps (gateway/house_service.py): the household's (Home
Assistant to-do lists) and each person's own (the ``logos-lists`` volume), reached with an agent's own house token,
so exactly what that agent may do. "The list" (no name) and "shopping"/"courses" are the household's shopping list
(the one list whose name says shopping, groceries or courses); with no such list and one household list, that one;
otherwise Logos asks "Which list: …?" and listens for the answer, as the timers ask "the pasta one or the eggs one?".

**Personal lists, only when sure.** Anyone at the speaker may use the household's lists (as anyone may set a timer).
A person's own list is used only when the voice is recognised for certain as that person (``who``: voice id's
"known"; in the chat, the person who wrote), through their own agent's token (the house service decides whose
lists those are, from its config, never from the words). Unsure, a personal list is never read, changed or guessed
at, and nothing is put on a household list instead (a private item would land where everyone sees it): "There's no
household list called games. I only use personal lists when I know who's speaking."

**The chat.** At the speaker, the exchange is posted in the woken agent's chat afterwards, as a timer's is
(gateway/fast_home_api.py ``queue_post``); not a personal list's, unless that agent is the person's own (a household
agent's chat is everyone's). A question asked back ("Which list?") is not posted; its answer is, with the request.

Never logged: the words, the items or the list names. Only the kind ("list_add") and where.
"""
from __future__ import annotations

import logging
import re
import time
from dataclasses import dataclass, field, replace
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from gateway import fast_home as fh

logger = logging.getLogger(__name__)

READ_MAX = 8                    # items read out; then "and 4 more"
MAX_ITEMS = 4                   # more in one sentence: the agent
ITEM_WORDS = 6
ASK_S = 40.0                    # "Which list?" waits this long for its answer
NAMES_FOR = 300.0               # seconds the household's list names are reused to tell "add eggs to shopping"

_WORD = re.compile(r"[^\W_]+")
SHOPPING = re.compile(r"\b(?:shopping|shop|groceries|grocery|courses|commissions)\b")
#: A target that is never a list: the request is for the agent.
NOT_A_LIST = re.compile(r"\b(?:calendar|calendrier|agenda|diary|schedule|reminders?|rappels?|notes?|playlist|queue|"
                        r"favourites|favorites|contacts?|tonight|today|tomorrow|ce soir|demain|aujourd hui|tv|telly|"
                        r"television|news|weather|meteo|radio|music|musique|spotify|netflix|fridge|frigo|oven|four|"
                        r"kettle|bouilloire|lights?|lumieres?|room|piece|kitchen|cuisine|lounge|salon|bedroom|chambre|"
                        r"car|voiture|email|mail|message|timers?|alarms?|minuteurs?|reveils?)\b")
#: Item words that say it is not a shopping item but an appointment or a reminder.
NOT_AN_ITEM = re.compile(r"\b(?:appointment|meeting|event|reminder|rendez vous|rdv|reunion|timer|alarm|minuteur|"
                         r"reveil|lights?|lumiere|minutes?|hours?|seconds?|heures?|secondes?)\b")

_ADD = [r"^(?:add|put|stick|pop|write|throw|chuck|bung) (?P<items>.+?) (?:on|onto|to|in|into) (?P<list>.+)$",
        r"^(?:ajoute|ajouter|ajoutez|rajoute|rajouter|rajoutez|mets|met|mettez|mettre|note|notez|noter|inscris) "
        r"(?P<items>.+?) (?:a|sur|dans|en) (?P<list>.+)$"]
_REMOVE = [r"^(?:remove|delete|take|scratch|strike|get rid of) (?:off )?(?P<items>.+?) (?:off|from|off of|out of) (?P<list>.+)$",
           r"^(?:enleve|enlever|enlevez|retire|retirer|retirez|supprime|supprimer|supprimez|efface|effacer|ote) "
           r"(?P<items>.+?) (?:de|du|des|sur|dans) (?P<list>.+)$"]
_TICK = [r"^(?:tick|cross|check|mark) (?:off )?(?P<items>.+?)(?: off| as done)? (?:on|off|from|off of) (?P<list>.+)$",
         r"^(?:coche|cocher|cochez|raye|rayer|rayez|barre|barrer|barrez) (?P<items>.+?) (?:de|du|des|sur|dans) (?P<list>.+)$"]
_READ = [r"^(?:what s|whats|what is|what are|what have we got|what do we have|what do we need|what s left|"
         r"tell me what s|tell me whats|tell me what is|anything) (?:on|in) (?P<list>.+)$",
         r"^(?:read me out|read me|read out|read|go through|tell me|list) (?P<list>.+)$",
         r"^(?:qu est ce qu il y a|qu est ce qui est|qu y a t il|il y a quoi|y a quoi|quoi|c est quoi|"
         r"qu est ce qu on a|qu est ce qu il reste|qu est ce qu il faut acheter) (?:sur|dans) (?P<list>.+)$",
         r"^(?:lis moi|lisez moi|lis|lisez|lire|donne moi|dis moi) (?P<list>.+)$"]
_GRAMMAR: List[Tuple[str, "re.Pattern[str]", bool]] = []
for _kind, _pats in (("add", _ADD), ("remove", _REMOVE), ("tick", _TICK), ("read", _READ)):
    for _p in _pats:
        _GRAMMAR.append((_kind, re.compile(_p), False))
        if "(?P<items>.+?)" in _p:                     # "le pain de mie de la liste": the last "de" splits it
            _GRAMMAR.append((_kind, re.compile(_p.replace("(?P<items>.+?)", "(?P<items>.+)")), True))
_FRENCH = re.compile(r"^(?:ajout|rajout|mets|met|mett|not|inscri|enlev|retir|supprim|effac|ote|coch|ray|barr|qu|"
                     r"il y a|y a|quoi|c est|lis|lire|donne|dis)")
_LEAD = {"the", "my", "our", "this", "that", "la", "ma", "notre", "nos", "mes", "les", "le", "l", "a", "au", "sur"}
_ITEM_LEAD = {"some", "the", "more", "some more", "du", "de", "la", "des", "d", "l", "les", "le", "encore"}
_SPLIT = {"and", "et", "plus", "&"}


def fold(word: str) -> str:
    return fh.plain(word.lower().replace("œ", "oe").replace("æ", "ae"))


@dataclass
class Ask:
    action: str                 # add, remove, tick, read
    items: List[str]            # as said (accents kept), capitalised
    name: str                   # the list named, folded and bare ("shopping", "courses", "games"), "" for "the list"
    listword: bool              # "list" / "liste" was said
    mine: Optional[bool]        # "my list" True, "our list" False, else None
    lang: str = "en"


def _words(text: Any) -> Tuple[List[str], List[str]]:
    """The words as said (accents kept) and folded (compared), politeness off both ends."""
    raw = _WORD.findall(str(text or "").replace(",", " and ").replace("&", " and "))
    folded = [fold(w) for w in raw]
    for _ in range(2):
        s = " ".join(folded)
        m = fh._POLITE_HEAD.match(s)
        if m:
            n = len(m.group(0).split())
            raw, folded = raw[n:], folded[n:]
        s = " ".join(folded)
        m = fh._POLITE_TAIL.search(s)
        if m and m.group(0).strip():
            n = len(m.group(0).split())
            raw, folded = raw[:-n], folded[:-n]
        while folded and folded[-1] in _SPLIT:       # "…, please": the comma's "and" left behind
            raw, folded = raw[:-1], folded[:-1]
    return raw, folded


def list_target(words: Sequence[str]) -> Optional[Tuple[str, bool, Optional[bool]]]:
    """``(name, listword, mine)`` for the list part ("the shopping list", "ma liste de courses"), None when it is no
    list ("my calendar")."""
    w = list(words)
    mine: Optional[bool] = None
    while w and w[0] in _LEAD:
        if w[0] in ("my", "ma", "mes"):
            mine = True
        elif w[0] in ("our", "notre", "nos"):
            mine = False
        w = w[1:]
    listword = False
    if w and w[-1] in ("list", "lists"):
        listword, w = True, w[:-1]
    elif w and w[0] in ("liste", "listes"):
        listword, w = True, w[1:]
        while w and w[0] in ("de", "des", "du", "d", "pour", "a", "la", "l"):
            w = w[1:]
    if w and w[0] in ("household", "shared", "maison", "commune"):
        mine, w = False, w[1:]
    name = " ".join(w)
    if any(x in ("list", "lists", "liste", "listes") for x in w):
        return None                                  # "mie de la liste": the list part started later
    if len(w) > 4 or (name and NOT_A_LIST.search(name)) or (not name and not listword):
        return None
    return name, listword, mine


def _items(raw: Sequence[str], folded: Sequence[str]) -> Optional[List[str]]:
    out: List[str] = []
    cur_r: List[str] = []
    cur_f: List[str] = []
    for r, f in list(zip(raw, folded)) + [("and", "and")]:
        if f in _SPLIT:
            while len(cur_f) > 1 and (cur_f[0] in _ITEM_LEAD or " ".join(cur_f[:2]) in _ITEM_LEAD):
                cur_r, cur_f = cur_r[1:], cur_f[1:]
            if len(cur_f) == 2 and cur_f[0] in ("a", "an", "un", "une"):
                cur_r, cur_f = cur_r[1:], cur_f[1:]
            if not cur_f or len(cur_f) > ITEM_WORDS or NOT_AN_ITEM.search(" ".join(cur_f)):
                return None
            item = " ".join(cur_r)
            out.append(item[:1].upper() + item[1:])
            cur_r, cur_f = [], []
        else:
            cur_r.append(r)
            cur_f.append(f)
    return out if 0 < len(out) <= MAX_ITEMS else None


def parse(text: Any) -> Optional[Ask]:
    """A whole list request, or None (anything else: the agent's)."""
    raw, folded = _words(text)
    s = " ".join(folded)
    if not s or len(folded) > 16:
        return None
    for kind, pat, _greedy in _GRAMMAR:
        m = pat.match(s)
        if not m:
            continue
        start = len(s[:m.start("list")].split())
        target = list_target(folded[start:])
        if target is None:
            continue
        name, listword, mine = target
        items: List[str] = []
        if kind != "read":
            i0, i1 = len(s[:m.start("items")].split()), len(s[:m.end("items")].split())
            got = _items(raw[i0:i1], folded[i0:i1])
            if got is None:
                continue
            items = got
        elif not listword and not SHOPPING.search(name):
            continue                                 # "read me the news": only a list is read out
        return Ask(kind, items, name, listword, mine, "fr" if _FRENCH.match(s) else "en")
    return None


# ── what is said ─────────────────────────────────────────────────────────────────────────────

def bare(name: str) -> str:
    """How a list's name is compared: "The Shopping List" -> "shopping"."""
    w = [fold(x) for x in _WORD.findall(str(name or ""))]
    w = [x for x in w if x not in ("the", "our", "my", "list", "lists", "liste", "la", "ma", "notre")]
    while w and w[0] in ("de", "des", "du", "d"):
        w = w[1:]
    return " ".join(w)


def label(name: str, lang: str = "en") -> str:
    """"the shopping list", "la liste de courses", "la liste « Games »"."""
    if lang == "fr":
        return "la liste de courses" if SHOPPING.search(bare(name)) and re.search(r"cours", fold(name)) else \
            f"la liste « {name} »"
    low = str(name).strip().lower()
    return f"the {low}" if re.search(r"\blists?$", low) else f"the {low} list"


def joined(items: Sequence[str], lang: str = "en") -> str:
    items = [str(i).lower() if str(i)[1:2].islower() or len(str(i)) == 1 else str(i) for i in items]
    if len(items) == 1:
        return items[0]
    return ", ".join(items[:-1]) + (" et " if lang == "fr" else " and ") + items[-1]


def said_added(added: Sequence[str], already: Sequence[str], name: str, lang: str) -> str:
    if lang == "fr":
        out = f"Ajouté à {label(name, lang)} : {joined(added, lang)}." if added else ""
        if already:
            out += (" " if out else "") + f"Déjà sur la liste : {joined(already, lang)}."
        return out
    out = f"Added {joined(added)} to {label(name)}." if added else ""
    if already:
        verb = "was" if len(already) == 1 else "were"
        out += (" " if out else "") + (f"{joined(already).capitalize()} {verb} already on {'it' if added else label(name)}.")
    return out


def said_removed(done: Sequence[str], missing: Sequence[str], name: str, lang: str, tick: bool = False) -> str:
    if lang == "fr":
        out = f"{'Coché' if tick else 'Retiré'} de {label(name, lang)} : {joined(done, lang)}." if done else ""
        if missing:
            out += (" " if out else "") + f"Pas sur la liste : {joined(missing, lang)}."
        return out
    out = (f"Ticked {joined(done)} off {label(name)}." if tick else f"Removed {joined(done)} from {label(name)}.") if done else ""
    if missing:
        verb = "isn't" if len(missing) == 1 else "aren't"
        out += (" " if out else "") + f"{joined(missing).capitalize()} {verb} on {label(name)}."
    return out


def said_read(items: Sequence[str], name: str, lang: str) -> str:
    if not items:
        return f"{label(name, lang).capitalize()} est vide." if lang == "fr" else f"{label(name).capitalize()} is empty."
    shown = list(items[:READ_MAX])
    more = len(items) - len(shown)
    if lang == "fr":
        if more:
            return f"Sur {label(name, lang)}, {len(items)} choses : {', '.join(joined([i]) for i in shown)}, et {more} autres."
        return f"Sur {label(name, lang)} : {joined(shown, lang)}."
    if more:
        return f"{len(items)} things on {label(name)}: {', '.join(joined([i]) for i in shown)}, and {more} more."
    return f"On {label(name)}: {joined(shown)}."


def which_list(names: Sequence[str], lang: str) -> str:
    names = [n.lower() for n in names[:4]]
    said = names[0] if len(names) == 1 else ", ".join(names[:-1]) + (" ou " if lang == "fr" else " or ") + names[-1]
    return f"Quelle liste : {said} ?" if lang == "fr" else f"Which list: {said}?"


def no_such(name: str, lang: str, personal_possible: bool) -> str:
    if lang == "fr":
        out = f"Il n'y a pas de liste « {name} » pour la maison." if name else "Il n'y a pas encore de liste."
        return out + (" Je n'utilise les listes personnelles que quand je sais qui parle." if personal_possible else "")
    out = f"There's no household list called {name}." if name else "There are no lists yet."
    return out + (" I only use personal lists when I know who's speaking." if personal_possible else "")


def no_personal(name: str, lang: str, known: bool) -> str:
    """The answer to "my list" with no personal list to use (7 Dec review: never the household's instead)."""
    if not known:
        return ("Je n'utilise les listes personnelles que quand je sais qui parle." if lang == "fr"
                else "I only use personal lists when I know who's speaking.")
    if lang == "fr":
        return f"Il n'y a pas de liste personnelle « {name} »." if name else "Il n'y a pas encore de liste personnelle."
    return f"There's no personal list called {name}." if name else "There's no personal list yet."


# ── choosing the list ────────────────────────────────────────────────────────────────────────

@dataclass
class Option:
    name: str
    kind: str                   # shared, personal
    agent: str                  # whose house token reaches it
    open: List[str] = field(default_factory=list)


def choose(ask: Ask, options: Sequence[Option]) -> List[Option]:
    """The lists ``ask`` could mean: one (do it), several (ask which), none."""
    if ask.mine is True:                    # 7 Dec review: no personal list, no household list instead
        options = [o for o in options if o.kind == "personal"]
    elif ask.mine is False:
        options = [o for o in options if o.kind == "shared"]
    shop = [o for o in options if SHOPPING.search(bare(o.name))]
    if not ask.name or SHOPPING.search(ask.name):
        exact = [o for o in shop if bare(o.name) == ask.name] if ask.name else []
        if len(exact) == 1:
            return exact
        if shop:
            shared = [o for o in shop if o.kind == "shared"]
            return shared if len(shared) == 1 else shop
        if ask.name:
            return []
        shared = [o for o in options if o.kind == "shared"]
        return shared if len(shared) == 1 else list(options)
    hits = [o for o in options if bare(o.name) == ask.name] or \
        [o for o in options if re.search(rf"\b{re.escape(ask.name)}\b", bare(o.name))]
    if len(hits) > 1 and ask.mine is None:
        shared = [o for o in hits if o.kind == "shared"]
        hits = shared if len(shared) == 1 else hits
    return hits


def pick(text: Any, options: Sequence[Option]) -> Optional[List[Option]]:
    """The answer to "Which list: …?": one list, ``[]`` for none, None when it is not an answer."""
    s = " ".join(fold(w) for w in _WORD.findall(str(text or "")))
    s = re.sub(r"^(?:the|la|le|on the|sur la|to the|a la) ", "", s)
    s = re.sub(r"(?: (?:one|list|please|merci|stp))+$", "", s).strip()
    if fh._NEITHER.match(s):
        return []
    n = bare(s)
    hits = [o for o in options if bare(o.name) == n] or [o for o in options if n and n in bare(o.name)]
    return hits[:1] if len(hits) == 1 else None


# ── running it ───────────────────────────────────────────────────────────────────────────────

@dataclass
class Pending:
    agent: str
    ask: Ask
    options: List[Option]
    text: str
    who: str
    at: float


def uses_lists(definition: Mapping[str, Any]) -> bool:
    d = definition or {}
    house = d.get("house") or {}
    return d.get("sandbox") is not False and bool(house.get("enabled")) and \
        "todo" in [str(x) for x in (house.get("domains") or [])]


class Lists:
    """One per gateway, beside the quick commands (``app["fast_home"].lists``). Blocking: call in a thread."""

    def __init__(self, fast: Any):
        self.fast = fast
        self.asks: Dict[str, Pending] = {}
        self._names: Dict[str, Tuple[List[str], float]] = {}

    # whose lists

    def _own_agent(self, definition: Mapping[str, Any], agent: str, who: str) -> str:
        """The agent whose token reaches ``who``'s personal lists: the woken one when it is theirs, else their own
        agent (one owner, the lists). "" when there is none or nobody is sure."""
        from gateway import house_host
        if not who:
            return ""
        if house_host.list_owner(definition) == who:
            return agent
        try:
            from gateway.households_api import agents_of
            for name, d in sorted(agents_of(self.fast.runtime_of()).items()):
                if house_host.list_owner(d) == who and uses_lists(d):
                    return name
        except Exception:
            pass
        return ""

    def _options(self, agent: str, own: str) -> List[Option]:
        out: List[Option] = []
        got = self.fast.call(agent, "list_items", {"shared": True})
        for l in got.get("lists") or []:
            if l.get("kind", "shared") == "shared":
                out.append(Option(str(l.get("list") or ""), "shared", agent, [_title(i) for i in l.get("open") or []]))
        self._names[agent] = ([o.name for o in out], time.monotonic())
        if own:
            try:
                mine = self.fast.call(own, "list_items", {"shared": False})
            except Exception:            # the house service said no (no personal lists): the household's only
                mine = {}
            for l in mine.get("lists") or []:
                if l.get("kind") == "personal":
                    out.append(Option(str(l.get("list") or ""), "personal", own, [_title(i) for i in l.get("open") or []]))
        return out

    def _known(self, agent: str, name: str) -> Optional[bool]:
        """Whether ``name`` is one of the household's lists, from the names read lately (None: not read lately)."""
        got = self._names.get(agent)
        if got is None or time.monotonic() - got[1] > NAMES_FOR:
            return None
        return any(bare(n) == name or re.search(rf"\b{re.escape(name)}\b", bare(n)) for n in got[0])

    # the entry point

    def attempt(self, agent: str, text: str, context: str, who: str = "", lang: str = "",
                definition: Optional[Mapping[str, Any]] = None) -> Any:
        """The list request in ``text`` done and answered, or ``Result()`` (not one: the agent answers). Never raises."""
        from gateway.fast_home_api import Result
        try:
            return self._attempt(agent, text, context, who, lang, definition)
        except Exception as e:
            logger.warning("lists: failed (%s); the agent will answer", type(e).__name__)
            return Result()

    def _attempt(self, agent: str, text: str, context: str, who: str, lang: str,
                 definition: Optional[Mapping[str, Any]]) -> Any:
        from gateway.fast_home_api import HouseRefused, Result
        text = " ".join(str(text or "").split())[:300]
        now = self.fast.clock()
        with self.fast.lock:
            pending = self.asks.pop(context, None)
        if pending is not None and pending.agent == agent and now - pending.at <= ASK_S and text:
            chosen = pick(text, pending.options)
            if chosen is not None:
                if not chosen:
                    self.fast.count("list_none", context)
                    return Result(True, "D'accord, je n'y touche pas." if pending.ask.lang == "fr" else "Okay, I left it.",
                                  "list_none", asked=pending.text)
                return self._do(agent, pending.ask, chosen[0], context, pending.text, pending.who, definition, asked=True)
        ask = parse(text)
        if ask is None:
            return Result()
        if lang in ("en", "fr"):
            ask.lang = lang                          # the speaker's answer language (French may be switched off)
        definition = definition if definition is not None else self.fast.definition(agent)
        if not uses_lists(definition):
            return Result()
        if not ask.listword and ask.name and not SHOPPING.search(ask.name) and self._known(agent, ask.name) is False:
            return Result()                          # "add a coat to the hall": not a list this house has
        own = self._own_agent(definition, agent, who)
        try:
            options = self._options(agent, own)
        except HouseRefused as e:
            logger.info("lists: %s: the lists could not be read (%s)", agent, str(e)[:80])
            return Result()
        hits = choose(ask, options)
        if not hits:
            if not ask.listword and not (ask.name and SHOPPING.search(ask.name)) and ask.name:
                return Result()                      # not a list after all: the agent's
            maybe_personal = not own and (ask.mine is True or bool(ask.name))
            self.fast.count("list_unknown", context)
            if ask.mine is True and (own or not ask.name or choose(replace(ask, mine=None), options)):
                return Result(True, no_personal(ask.name, ask.lang, bool(own)), "list_unknown")
            return Result(True, no_such(ask.name, ask.lang, maybe_personal and _people_have_lists(definition)),
                          "list_unknown")
        if len(hits) > 1:
            with self.fast.lock:
                self.asks[context] = Pending(agent, ask, hits, text, who, now)
            self.fast.count("list_which", context)
            return Result(True, which_list([o.name for o in hits], ask.lang), "list_which", ask=True)
        return self._do(agent, ask, hits[0], context, text, who, definition)

    def _do(self, agent: str, ask: Ask, opt: Option, context: str, text: str, who: str,
            definition: Optional[Mapping[str, Any]], asked: bool = False) -> Any:
        from gateway.fast_home_api import HouseRefused, Result
        shared = opt.kind == "shared"
        lang = ask.lang
        try:
            if ask.action == "read":
                reply, intent = said_read(opt.open, opt.name, lang), "list_read"
            elif ask.action == "add":
                out = self.fast.call(opt.agent, "add_items", {"list": opt.name, "items": ask.items, "shared": shared})
                added = list(out.get("added") or []) + list(out.get("back_on_the_list") or [])
                reply, intent = said_added(added, list(out.get("already_on_it") or []), opt.name, lang), "list_add"
                self.fast.record_list(agent, context, who, text, "list_add", opt, added)
            else:
                done, missing = [], []
                tool = "tick_items" if ask.action == "tick" else "remove_items"
                for item in ask.items:
                    try:
                        got = self.fast.call(opt.agent, tool, {"list": opt.name, "items": [item], "shared": shared})
                        done += list(got.get("ticked") or got.get("removed") or [])
                    except HouseRefused:
                        missing.append(item)
                reply = said_removed(done, missing, opt.name, lang, tick=ask.action == "tick")
                intent = "list_tick" if ask.action == "tick" else "list_remove"
                if done:
                    self.fast.record_list(agent, context, who, text, intent, opt, done)
        except HouseRefused as e:
            logger.info("lists: %s: the house service refused (%s); the agent will answer", agent, str(e)[:80])
            return Result()
        self.fast.count(intent, context)
        from gateway import house_host
        private = opt.kind == "personal" and house_host.list_owner(definition or {}) != who
        return Result(True, reply, intent, asked=text if asked else "", private=private)


def _title(i: Any) -> str:
    return str(i.get("item") or "") if isinstance(i, dict) else str(i)


def _people_have_lists(definition: Mapping[str, Any]) -> bool:
    """Personal lists could be meant: the house has people (a household agent's, or a personal agent's owner)."""
    return bool((definition or {}).get("owners"))
