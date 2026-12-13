"""What a side panel may hold, per kind (12 Dec). Pure: no files, no network.

A kind has ``validate(data)`` (returns the cleaned data or raises :class:`PanelError`), ``apply(data, op)`` (one edit),
``touched(op)`` (what an edit changes, for merging two people's edits) and ``summary(old, new)`` (the line shown in a
panel's versions). Phase 1 has one kind, ``compare``: ``{"offers": [{"id": "of_<24 hex>", "note"?: <=120}] (2-6),
"pick"?: an offer id}``. Only offer ids are stored, never what an offer says: the card is fetched live.

Generic ops (a kind takes the ones it lists): ``{"op": "add", "item": {...}, "after"?: id}``,
``{"op": "set", "id": id, ...fields}``, ``{"op": "del", "id": id}``, ``{"op": "move", "id": id, "after": id|""}``,
``{"op": "replace", "data": {...}}``, ``{"op": "title", "title": "..."}``. Compare takes set (``note``, ``pick``: true or
false), del, add, move, replace and title. Unknown keys are refused; control and bidi characters are stripped.
"""
from __future__ import annotations

import copy
import re
import unicodedata
from typing import Any, Callable, Dict, List, Mapping, Optional, Set

MAX_TITLE = 80
MAX_NOTE = 120
MAX_DATA = 32 * 1024
OFFER = re.compile(r"^of_[0-9a-f]{24}$")
BIDI = set("؜‎‏‪‫‬‭‮⁦⁧⁨⁩  ")
ALL = "*"                      # a touched-set member: the whole panel (replace)
TITLE = "title"
PICK = "pick"


class PanelError(ValueError):
    """A refusal with words for the person."""


def clean(text: Any, limit: int, what: str = "text") -> str:
    """Printable text, one line, at most ``limit`` characters."""
    if not isinstance(text, str):
        raise PanelError(f"{what} must be text")
    out = "".join(c for c in text if c not in BIDI and (c == " " or unicodedata.category(c) not in ("Cc", "Cs", "Co", "Cn")))
    out = re.sub(r" {2,}", " ", out).strip()
    if len(out) > limit:
        raise PanelError(f"{what} is too long")
    return out


def _only(obj: Any, allowed: Set[str], what: str) -> Mapping[str, Any]:
    if not isinstance(obj, dict):
        raise PanelError(f"{what} is not valid")
    extra = set(obj) - allowed
    if extra:
        raise PanelError(f"{what} has an unknown field")
    return obj


def _offer_id(v: Any) -> str:
    if not isinstance(v, str) or not OFFER.match(v):
        raise PanelError("that is not an offer")
    return v


# ── compare ──────────────────────────────────────────────────────────────────────────────────

def _compare_item(raw: Any) -> Dict[str, Any]:
    raw = _only(raw, {"id", "note"}, "an offer")
    item: Dict[str, Any] = {"id": _offer_id(raw.get("id"))}
    note = clean(raw["note"], MAX_NOTE, "the note") if "note" in raw and raw["note"] is not None else ""
    if note:
        item["note"] = note
    return item


def compare_validate(data: Any, strict: bool = True) -> Dict[str, Any]:
    """``strict``: 2-6 offers (a new or replaced Compare); otherwise 1-6 (after taking one column away)."""
    raw = _only(data, {"offers", "pick"}, "the comparison")
    offers = raw.get("offers")
    if not isinstance(offers, list) or not (2 if strict else 1) <= len(offers) <= 6:
        raise PanelError("a comparison needs 2 to 6 offers" if strict else "a comparison holds 1 to 6 offers")
    items = [_compare_item(o) for o in offers]
    ids = [i["id"] for i in items]
    if len(set(ids)) != len(ids):
        raise PanelError("an offer is in the comparison twice")
    out: Dict[str, Any] = {"offers": items}
    pick = raw.get("pick")
    if pick is not None:
        if _offer_id(pick) not in ids:
            raise PanelError("the suggested offer is not in the comparison")
        out["pick"] = pick
    return out


def _find(data: Mapping[str, Any], oid: Any) -> int:
    for n, o in enumerate(data["offers"]):
        if o["id"] == oid:
            return n
    raise PanelError("that offer is not in the comparison")


def compare_apply(data: Mapping[str, Any], op: Any) -> Dict[str, Any]:
    new = copy.deepcopy(dict(data))
    kind = op.get("op") if isinstance(op, dict) else None
    if kind == "set":
        _only(op, {"op", "id", "note", "pick"}, "the edit")
        n = _find(new, op.get("id"))
        if "note" in op:
            note = clean(op["note"], MAX_NOTE, "the note") if op["note"] is not None else ""
            if note:
                new["offers"][n]["note"] = note
            else:
                new["offers"][n].pop("note", None)
        if "pick" in op:
            if not isinstance(op["pick"], bool):
                raise PanelError("pick is true or false")
            if op["pick"]:
                new["pick"] = op["id"]
            elif new.get("pick") == op["id"]:
                new.pop("pick")
    elif kind == "del":
        _only(op, {"op", "id"}, "the edit")
        new["offers"].pop(_find(new, op.get("id")))
        if new.get("pick") == op["id"]:
            new.pop("pick")
    elif kind == "add":
        _only(op, {"op", "item", "after"}, "the edit")
        item = _compare_item(op.get("item"))
        if any(o["id"] == item["id"] for o in new["offers"]):
            raise PanelError("that offer is already in the comparison")
        at = _find(new, op["after"]) + 1 if op.get("after") else len(new["offers"])
        new["offers"].insert(at, item)
    elif kind == "move":
        _only(op, {"op", "id", "after"}, "the edit")
        item = new["offers"].pop(_find(new, op.get("id")))
        at = _find(new, op["after"]) + 1 if op.get("after") else 0
        new["offers"].insert(at, item)
    else:
        raise PanelError("that edit is not allowed here")
    return compare_validate(new, strict=False)


def compare_touched(op: Mapping[str, Any]) -> Set[str]:
    kind = op.get("op")
    if kind == "set":
        return {op.get("id")} | ({PICK} if "pick" in op else set())
    if kind == "del":
        return {op.get("id"), PICK}
    if kind == "add":
        return {(op.get("item") or {}).get("id")}
    if kind == "move":
        return {op.get("id")}
    return {ALL}


def compare_changed(old: Mapping[str, Any], new: Mapping[str, Any]) -> Set[str]:
    """What differs between two copies of the data: offer ids, ``pick``, and ``order`` as the ids that moved."""
    a = {o["id"]: o for o in old.get("offers", [])}
    b = {o["id"]: o for o in new.get("offers", [])}
    out = {i for i in set(a) | set(b) if a.get(i) != b.get(i)}
    if old.get("pick") != new.get("pick"):
        out |= {PICK, old.get("pick"), new.get("pick")} - {None}       # the offers it moved from and to changed too
    common_a = [i for i in a if i in b]
    common_b = [i for i in b if i in a]
    if common_a != common_b:
        out |= set(common_a)
    return out


def compare_summary(old: Optional[Mapping[str, Any]], new: Mapping[str, Any]) -> str:
    if old is None:
        return f"Compared {len(new['offers'])} offers"
    a = {o["id"] for o in old["offers"]}
    b = {o["id"] for o in new["offers"]}
    if b - a:
        return "Added an offer"
    if a - b:
        return "Removed an offer"
    if old.get("pick") != new.get("pick"):
        return "Changed the suggested offer"
    if [o["id"] for o in old["offers"]] != [o["id"] for o in new["offers"]]:
        return "Moved an offer"
    return "Changed a note"


class Kind:
    def __init__(self, name: str, validate: Callable[..., Dict[str, Any]], apply: Callable[[Mapping[str, Any], Any], Dict[str, Any]],
                 touched: Callable[[Mapping[str, Any]], Set[str]], changed: Callable[[Mapping[str, Any], Mapping[str, Any]], Set[str]],
                 summary: Callable[[Optional[Mapping[str, Any]], Mapping[str, Any]], str], days: int):
        self.name, self.validate, self._apply, self.touched_by, self.changed, self.summary, self.days = \
            name, validate, apply, touched, changed, summary, days

    def apply(self, data: Mapping[str, Any], op: Any) -> Dict[str, Any]:
        """One edit; the result is valid. ``title`` is handled by the store, not here."""
        if not isinstance(op, dict) or op.get("op") in (None, "title"):
            raise PanelError("that edit is not allowed here")
        if op["op"] == "replace":
            _only(op, {"op", "data"}, "the edit")
            return self.validate(op.get("data"))
        return self._apply(data, op)

    def touched(self, op: Mapping[str, Any]) -> Set[str]:
        if op.get("op") == "title":
            return {TITLE}
        if op.get("op") == "replace":
            return {ALL}
        return self.touched_by(op)


KINDS: Dict[str, Kind] = {
    "compare": Kind("compare", compare_validate, compare_apply, compare_touched, compare_changed, compare_summary, days=30)}
KEEP_DAYS = 90


def kind_of(name: Any) -> Kind:
    if not isinstance(name, str) or name not in KINDS:
        raise PanelError("that kind of panel does not exist")
    return KINDS[name]


def clean_title(title: Any) -> str:
    return clean(title, MAX_TITLE, "the title")
