"""Three-way merge of a brain page (Brain phase 2, 5 Dec): what a person typed and what changed on the page
underneath them (the agent, or the same page edited on another device), both starting from the text they opened.

Line based. Each side's changes are the differences from the shared starting text (``difflib``); changes that do
not touch the same lines are both kept. Two changes to the same lines, or two additions at the same place, are a
clash unless both sides wrote the same thing: the result then lists the clash for the person to pick
(``{"mine", "theirs"}``) between the parts that merged cleanly (``{"text"}``).

Standard library only; no I/O.
"""

from __future__ import annotations

import difflib
import re
from typing import Any, Dict, List, Tuple

_HEADING = re.compile(r"^#{1,6}\s+(.*?)\s*#*\s*$")


def norm(text: str) -> str:
    """Line ends as ``\\n`` and a final newline, so both sides compare line for line."""
    text = str(text or "").replace("\r\n", "\n").replace("\r", "\n")
    return text if not text or text.endswith("\n") else text + "\n"


def _lines(text: str) -> List[str]:
    return norm(text).splitlines(keepends=True)


def _changes(base: List[str], other: List[str], side: str) -> List[Tuple[int, int, List[str], str]]:
    """``(start, end, new lines, side)`` for each place ``other`` differs from ``base`` (``base[start:end]``
    replaced by the new lines; ``start == end`` is an addition before line ``start``)."""
    sm = difflib.SequenceMatcher(None, base, other, autojunk=False)
    return [(i1, i2, other[j1:j2], side) for op, i1, i2, j1, j2 in sm.get_opcodes() if op != "equal"]


def _touches(start: int, end: int, g0: int, g1: int) -> bool:
    """Does a change of ``[start, end)`` meet the group of changes spanning ``[g0, g1)``?"""
    if start < g1 and g0 < end:                       # the same lines
        return True
    if start == end and g0 < start < g1:              # an addition inside the lines the group changes
        return True
    if g0 == g1 and start < g0 < end:                 # the group is an addition inside these lines
        return True
    return start == end == g0 == g1                   # two additions at the same place


def _apply(base: List[str], g0: int, g1: int, changes) -> List[str]:
    out, at = [], g0
    for s, e, new, _side in sorted(changes, key=lambda c: (c[0], c[1])):
        out += base[at:s] + new
        at = e
    return out + base[at:g1]


def merge3(base: str, theirs: str, mine: str) -> Dict[str, Any]:
    """Merge ``mine`` (the person's text) and ``theirs`` (the page as it is now), both made from ``base``.

    Returns ``{"clean": bool, "text": str, "parts": [...]}``. ``text`` is the merged page when clean; when not,
    it is the page with the person's version of each clash (so nothing they typed is lost). ``parts`` is the
    page in order: ``{"text": ...}`` for what merged, ``{"mine", "theirs", "heading", "line", "nth"}`` for a clash
    (``heading``: the section it is in; ``line``: its first line's number in the merged page, from 1; ``nth``: which
    line of its section it is, blank lines not counted: "Summary, 3rd line").
    """
    b, t, m = _lines(base), _lines(theirs), _lines(mine)
    if t == m:
        return {"clean": True, "text": "".join(t), "parts": [{"text": "".join(t)}]}
    changes = sorted(_changes(b, t, "theirs") + _changes(b, m, "mine"), key=lambda c: (c[0], c[1]))
    groups: List[List[Tuple[int, int, List[str], str]]] = []
    spans: List[List[int]] = []
    for c in changes:
        if groups and _touches(c[0], c[1], *spans[-1]):
            groups[-1].append(c)
            spans[-1] = [min(spans[-1][0], c[0]), max(spans[-1][1], c[1])]
        else:
            groups.append([c])
            spans.append([c[0], c[1]])

    parts: List[Dict[str, Any]] = []
    out: List[str] = []
    heading, since = "", 0

    def keep(lines: List[str]) -> None:
        nonlocal heading, since
        if not lines:
            return
        for line in lines:
            hm = _HEADING.match(line.rstrip("\n"))
            if hm:
                heading, since = hm.group(1), 0
            elif line.strip():
                since += 1
        out.extend(lines)
        if parts and "text" in parts[-1]:
            parts[-1]["text"] += "".join(lines)
        else:
            parts.append({"text": "".join(lines)})

    at, clean = 0, True
    for group, (g0, g1) in zip(groups, spans):
        keep(b[at:g0])
        sides = {c[3] for c in group}
        mine_lines = _apply(b, g0, g1, [c for c in group if c[3] == "mine"])
        theirs_lines = _apply(b, g0, g1, [c for c in group if c[3] == "theirs"])
        if len(sides) == 1:
            keep(mine_lines if "mine" in sides else theirs_lines)
        elif mine_lines == theirs_lines:
            keep(mine_lines)
        else:
            clean = False
            parts.append({"mine": "".join(mine_lines), "theirs": "".join(theirs_lines),
                          "heading": heading, "line": len(out) + 1, "nth": since + 1})
            out.extend(mine_lines)
            since += sum(1 for l in mine_lines if l.strip())
        at = g1
    keep(b[at:])
    return {"clean": clean, "text": "".join(out), "parts": parts}


def resolve(parts: List[Dict[str, Any]], choice: str) -> str:
    """The page with every clash settled the same way: ``"both"`` (yours first, then theirs), ``"mine"`` or
    ``"theirs"``. (The screen does the same in brain-edit.js.)"""
    out = []
    for p in parts:
        if "text" in p:
            out.append(p["text"])
        elif choice == "mine":
            out.append(p["mine"])
        elif choice == "theirs":
            out.append(p["theirs"])
        else:
            out.append(p["mine"] + p["theirs"])
    return "".join(out)
