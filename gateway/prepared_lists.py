"""Lists kept by Logos itself, for a household without Home Assistant (F50 phase 4, docs/households.md).

A household with the Lists add-on but not Home Assistant has its lists "prepared": the Lists screen and Home's
Lists card work on them the same way, Logos keeps them in ``<people dir>/lists/<household>.json`` (0600), and
a copy goes to the household agent's brain (``lists.md``, as the Home Assistant lists do) so it knows them.
They move into Home Assistant by hand once the household has it.

Shared lists only (no personal ones: those need a person's own agent working Home Assistant).
"""
from __future__ import annotations

import json
import os
import re
import threading
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Tuple

from gateway import households as hh

NOTE = "Kept by Logos until your household has Home Assistant."
MAX_LISTS = 30
MAX_ITEMS = 300
_LOCK = threading.Lock()
HEADER = ("# Shared lists\n\nA copy of the household's lists, kept by Logos (no Home Assistant yet). Do not edit it "
          "here: changes are overwritten. Change the lists on the Lists screen.\n")


def path(env: Mapping[str, str], hid: str) -> Path:
    return hh._people_dir(env) / "lists" / f"{hid}.json"


def load(env: Mapping[str, str], hid: str) -> List[Dict[str, Any]]:
    try:
        data = json.loads(path(env, hid).read_text())
        return [l for l in data.get("lists") or [] if isinstance(l, dict) and l.get("name")]
    except (OSError, ValueError, AttributeError):
        return []


def save(env: Mapping[str, str], hid: str, lists: List[Dict[str, Any]]) -> None:
    p = path(env, hid)
    p.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    tmp = p.with_suffix(".tmp")
    old = os.umask(0o077)
    try:
        tmp.write_text(json.dumps({"lists": lists}, indent=1, ensure_ascii=False))
    finally:
        os.umask(old)
    os.replace(tmp, p)


def listing(lists: List[Dict[str, Any]], done: bool = True) -> Dict[str, Any]:
    """The shape the Lists screen (and, with ``done`` False, Home's card) is given by Home Assistant's lists."""
    out = []
    for l in lists:
        items = [{"text": i["text"], "due": i.get("due") or "", "details": i.get("details") or "", "done": bool(i.get("done"))}
                 for i in l.get("items") or [] if done or not i.get("done")]
        out.append({"name": l["name"], "kind": "shared", "id": l["name"], "items": items})
    return {"lists": out, "note": NOTE, "prepared": True}


def _find(lists: List[Dict[str, Any]], name: str) -> Dict[str, Any]:
    for l in lists:
        if l["name"].casefold() == str(name).casefold():
            return l
    raise ValueError(f"There is no list called “{name}”.")


def _item(l: Mapping[str, Any], text: str) -> Dict[str, Any]:
    hits = [i for i in l.get("items") or [] if i["text"].casefold() == text.casefold()]
    if not hits:
        raise ValueError(f"“{text}” is not on {l['name']}.")
    return hits[0]


def change(lists: List[Dict[str, Any]], action: str, args: Mapping[str, Any]) -> str:
    """Apply one change (the Lists screen's actions, checked by gateway.home.list_args); raises ValueError in plain
    words. Returns a note."""
    if action == "create":
        if any(l["name"].casefold() == args["name"].casefold() for l in lists):
            raise ValueError(f"There is already a list called “{args['name']}”.")
        if len(lists) >= MAX_LISTS:
            raise ValueError(f"{MAX_LISTS} lists at most.")
        lists.append({"name": args["name"], "items": []})
        return f"“{args['name']}” made."
    if action == "delete":
        l = _find(lists, args["name"])
        lists.remove(l)
        return f"“{l['name']}” deleted."
    if action == "rename":                      # 9 Dec: the same list under another name, its items as they are
        l, new = _find(lists, args["name"]), args["new_name"]
        if any(x is not l and x["name"].casefold() == new.casefold() for x in lists):
            raise ValueError(f"There is already a list called “{new}”.")
        if not re.fullmatch(r"(?:[^\W_]|[ '\u2019&-])+", new):
            raise ValueError("A list name is letters, numbers, spaces and ' & - only.")
        l["name"] = new
        return ""
    if action == "move":
        raise ValueError("Personal lists need your own agent.")
    l = _find(lists, args["list"])
    items = l.setdefault("items", [])
    if action in ("add", "untick"):
        for raw in args["items"]:
            # A plain item, or (4 Dec: moved from another list, or a deleted list put back) one with its due date and notes
            text = str(raw.get("item") if isinstance(raw, dict) else raw)
            extra = {k: str(raw.get(k) or "") for k in ("due", "details") if isinstance(raw, dict) and raw.get(k)}
            hit = [i for i in items if i["text"].casefold() == text.casefold()]
            if hit:
                hit[0]["done"] = False                          # added again: back on the list
                hit[0].update(extra)
            elif len(items) >= MAX_ITEMS:
                raise ValueError(f"{MAX_ITEMS} items at most on a list.")
            else:
                items.append({"text": text, "done": False, **extra})
        return ""
    if action == "tick":
        for text in args["items"]:
            _item(l, text)["done"] = True
        return ""
    if action == "remove":
        for text in args["items"]:
            items.remove(_item(l, text))
        return ""
    if action == "reorder":
        i = _item(l, args["item"])
        if i.get("done"):
            raise ValueError(f"“{i['text']}” is ticked off; only items still to do can be moved.")
        items.remove(i)
        if args.get("to") == "top":
            at = next((n for n, x in enumerate(items) if not x.get("done")), 0)
        elif args.get("to") == "bottom":
            at = max((n + 1 for n, x in enumerate(items) if not x.get("done")), default=0)
        else:
            near = _item(l, args.get("after") or args.get("before") or "")
            at = items.index(near) + (1 if args.get("after") else 0)
        items.insert(at, i)
        return ""
    if action == "change":
        i = _item(l, args["item"])
        if args.get("new_title"):
            i["text"] = args["new_title"]
        for k in ("details", "due"):
            if k in args:
                i[k] = args[k]
        return ""
    raise ValueError("Unknown change.")


# ── who has prepared lists ───────────────────────────────────────────────────────────────────

def household_of(runtime: Any, username: str) -> Tuple[Optional[str], str]:
    """Blocking: ``(household id, lists mode)`` of this person ("off", "prepared" or "live"); ``(None, "")``
    with no households file (then lists are as before) or when they are in none."""
    env = getattr(runtime, "env", None)
    if runtime is None or env is None or hh.read(env) is None:
        return None, ""
    from gateway.households_api import agents_of
    agents = agents_of(runtime)
    data = hh.current(runtime.env, agents)
    hid = (hh.homes_of(data, agents) or {}).get(username)
    if not hid:
        return None, ""
    return hid, hh.lists_mode(hh.addons_of(data, hid, runtime.env))


def mirror(runtime: Any, hid: str, lists: List[Dict[str, Any]]) -> bool:
    """Blocking, best effort: the copy in the household agent's brain."""
    agent = hh.agent_name(hid)
    vol = f"logos-brain-{agent}"
    try:
        if agent not in runtime.defined() or runtime.runner.run(["docker", "volume", "inspect", vol]).returncode != 0:
            return False
        lines = [HEADER]
        for l in lists:
            lines.append(f"\n## {l['name']}\n")
            lines += [f"- [{'x' if i.get('done') else ' '}] {i['text']}" for i in l.get("items") or []]
        runtime.put(vol, "lists.md", "\n".join(lines) + "\n")
        return True
    except Exception:
        return False


def get(runtime: Any, username: str, done: bool = True) -> Optional[Dict[str, Any]]:
    """Blocking: the person's household's prepared lists, or None when theirs are not prepared."""
    hid, mode = household_of(runtime, username)
    if mode != "prepared":
        return None
    return listing(load(runtime.env, hid), done)


def apply(runtime: Any, username: str, action: str, args: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    """Blocking: one change; None when this person's lists are not prepared ones."""
    hid, mode = household_of(runtime, username)
    if mode != "prepared":
        return None
    with _LOCK:
        lists = load(runtime.env, hid)
        try:
            note = change(lists, action, args)
        except (ValueError, KeyError) as e:
            return {"error": "refused", "message": str(e).strip("'")}
        save(runtime.env, hid, lists)
    mirror(runtime, hid, lists)
    return {"ok": True, **({"note": note} if note else {})}
