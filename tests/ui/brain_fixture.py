"""A made-up brain for the screen checks (Brain phase 1, 4 Dec): about 200 pages in nested folders, links between
them, a daily folder big enough to group by month and a recipes folder big enough for "Newest 10 · Show all". Served
by serve.py for Gary's agent, answering as gateway/brain_api.py does (listing with an ETag, pages, search, backlinks,
changes, pins and recent). Nothing in it is real."""
import datetime
import hashlib
import json
import re
import time

NOW = int(time.time())
QUOTES = """# Quotes

Three quotes for the kitchen refit; we pick one by the end of January. See [Timeline](Timeline.md) and [[Worktops]], and *ask* about [[Extractor fans]].

## Summary

- Cheapest: **Builder B**, but six weeks later start
- Best reviewed: Builder A
  - recommended by [[Tom (neighbour)]]
  - two reviews _online_
- [ ] Ask Builder C about the extractor fan
- [x] Send the floor plan to all three

## Builder A

- Quote: 14,200 including fitting
- Can start 12 January
- Reviews: [a review site](https://example.com/reviews)

## Builder B

- Quote: 12,900, fitting extra
- Earliest start late February

### Payment terms

- A third up front

## Builder C

- Quote: 13,600
- Waiting on the extractor question

## Decisions

> Worktops are oak, not quartz.

- 2026-11-30: decided worktops are oak, not quartz
"""
LONG_EXTRA = "\n".join(f"- Note {i}: something long enough to make this a long page, line {i}." for i in range(40))


def _pages():
    out = {}

    def add(path, title, ago_h, text=None):
        out[path] = {"path": path, "title": title, "modified": NOW - int(ago_h * 3600),
                     "text": text if text is not None else f"# {title}\n\nA made-up page about {title.lower()}.\n"}
    add("README.md", "How this brain works", 900, "# How this brain works\n\nStart at [[About me]] or [Quotes](projects/House/Kitchen refit/Quotes.md).\n")
    add("about-me.md", "About me", 400)
    for folder, titles in (("people", ["Sam Rivers", "Priya Shah", "Jo Baker", "Tom (neighbour)", "Lena Fischer", "Marco Rossi", "Kai Tanaka", "Nina Park"]),
                           ("topics", ["Lessons", "Open questions", "Car", "Boiler and heating", "Insurance", "Bins and recycling", "Running", "Books to read"]),
                           ("projects", ["Garden shed", "Summer trip", "Tax return 2026", "New laptop"])):
        for i, t in enumerate(titles):
            add(f"{folder}/{t}.md", t, 10 + i * 13)
    for sub, titles in (("projects/House/Kitchen refit", ["Worktops", "Electrician", "Timeline"]),
                        ("projects/House/Kitchen refit/Suppliers", ["Appliances", "Tiles", "Worktop firms"]),
                        ("projects/House/Garden", ["Planting plan", "Shed base", "Irrigation"]),
                        ("projects/House/Loft", ["Insulation", "Skylight"]),
                        ("projects/Travel/Summer trip", ["Ferries", "Packing list", "Itinerary"]),
                        ("topics/Health", ["Allergies", "Vaccinations"]),
                        ("topics/Money", ["Budget 2027", "Pensions", "Savings goals"])):
        for i, t in enumerate(titles):
            add(f"{sub}/{t}.md", t, 30 + i * 7)
    add("projects/House/Kitchen refit/Quotes.md", "Quotes", 2, QUOTES)
    add("projects/House/Kitchen refit/Timeline.md", "Timeline", 168, "# Timeline\n\nBack to [[Quotes|the quotes]].\n")
    add("topics/Budget notes.md", "Budget notes", 50, "# Budget notes\n\nKitchen: see [Quotes](../projects/House/Kitchen%20refit/Quotes.md).\n")
    add("topics/Long page.md", "Long page", 60, "# Long page\n\nIntro line.\n\n## First part\n\n" + LONG_EXTRA + "\n\n## Second part\n\n" + LONG_EXTRA + "\n\n## Third part\n\n- the end\n")
    for i in range(70):
        d = (datetime.date.today() - datetime.timedelta(days=i)).isoformat()
        add(f"daily/{d}.md", d, i * 24 + 2, f"# {d}\n\n- A made-up day.\n" + ("- added Builder C to [[Quotes]]\n" if i == 2 else ""))
    for i in range(6):
        d = (datetime.date.today() - datetime.timedelta(days=i)).isoformat()
        add(f"inbox/{d}.md", d, i * 24 + 1)
    for i, t in enumerate(["Apple crumble", "Banana bread", "Beef stew", "Carrot soup", "Chili", "Dal", "Egg fried rice", "Fish pie", "Flapjacks",
                           "Gnocchi", "Granola", "Hummus", "Irish stew", "Jambalaya", "Kedgeree", "Lasagne", "Lemon tart", "Mac and cheese",
                           "Minestrone", "Nachos", "Omelette", "Pancakes", "Pesto pasta", "Quiche", "Risotto", "Roast chicken", "Shepherd's pie",
                           "Shortbread", "Tacos", "Tomato soup", "Udon", "Veg curry", "Waffles", "Yoghurt pots", "Zucchini fritters", "Éclairs"]):
        add(f"topics/Recipes/{t}.md", t, 3 + i * 5)
    out["projects/Garden shed.sync-conflict-20261201-101010-ABC123.md"] = {"conflict": True}
    return out


PAGES = _pages()
SHELF = {"pins": [], "recent": [], "tabs": None}
# Brain tabs (13 Dec): deleted pages as the real Deleted list gives them (newest first), who has a page open in the editor
# (a check sets it), and the tab lists saved
DELETED = []
BEING_EDITED = {}
TABS = {"puts": []}
# Brain phase 2 (5 Dec): saves as the real one does them (brain_merge), each counted, with a history per page
SAVES = {"puts": [], "editing": [], "history": {}}


def index():
    pages, conflicts, folders = [], [], set()
    for path, p in PAGES.items():
        if p.get("conflict"):
            conflicts.append({"path": path, "of": re.sub(r"\.sync-conflict-[^.]+(?=\.md$)", "", path), "modified": NOW, "title": "Garden shed"})
            continue
        folder = path.rsplit("/", 1)[0] if "/" in path else ""
        pages.append({"path": path, "folder": folder, "title": p["title"], "modified": p["modified"], "size": len(p["text"])})
        while folder:
            folders.add(folder)
            folder = folder.rsplit("/", 1)[0] if "/" in folder else ""
    folders.add("projects/House/Empty")
    pages.sort(key=lambda x: x["path"].lower())
    version = hashlib.sha1(json.dumps([pages, sorted(folders)]).encode()).hexdigest()[:20]
    return {"pages": pages, "folders": sorted(folders), "conflicts": conflicts, "version": version}


def get(path, query, headers):
    """(status, body or None, extra headers) for a GET under /api/v2/agents/gary/brain, else None."""
    import sys
    from gateway import brain_reader as b
    base = "/api/v2/agents/gary/brain"
    if path == base:
        idx = index()
        tag = f'"{idx["version"]}"'
        h = {"ETag": tag, "Cache-Control": "private, no-cache"}
        if headers.get("If-None-Match") == tag:
            return 304, None, h
        return 200, idx, h
    if path == base + "/deleted":
        return 200, {"pages": [{k: v for k, v in d.items() if k != "text"} for d in DELETED]}, {}
    if path == base + "/page":
        gone = next((d for d in DELETED if d["path"] == query.get("path", "") and query.get("rev") in (d["last_rev"],)), None)
        if gone:
            return 200, {"path": gone["path"], "title": gone["title"], "text": gone["text"], "rev": gone["last_rev"],
                         "version": hashlib.sha256(gone["text"].encode()).hexdigest()}, {}
        p = PAGES.get(query.get("path", ""))
        if not p or p.get("conflict"):
            return 404, {"error": "no_page", "message": "There is no page there."}, {}
        rel = p["path"]
        if query.get("rev"):
            old = next((c for c in SAVES["history"].get(rel, []) if c["rev"] == query["rev"]), None)
            if not old:
                return 404, {"error": "no_page"}, {}
            return 200, {"path": rel, "title": p["title"], "text": old["text"], "rev": old["rev"],
                         "version": hashlib.sha256(old["text"].encode()).hexdigest()}, {}
        SHELF["recent"] = ([rel] + [x for x in SHELF["recent"] if x != rel])[:12]
        return 200, {"path": rel, "folder": rel.rsplit("/", 1)[0] if "/" in rel else "", "title": p["title"], "text": p["text"],
                     "modified": p["modified"], "version": hashlib.sha256(p["text"].encode()).hexdigest(),
                     "last_by": p.get("last_by"), "key": rel in b.KEY_PAGES, "agent_managed": b.agent_managed(rel)}, {}
    if path == base + "/history":
        return 200, {"path": query.get("path", ""), "changes": SAVES["history"].get(query.get("path", ""), [])[::-1]}, {}
    if path == base + "/shelf":
        return 200, SHELF, {}
    if path == base + "/changes":
        recent = sorted((p for p in PAGES.values() if not p.get("conflict")), key=lambda p: -p["modified"])[:6]
        return 200, {"changes": [{"path": p["path"], "title": p["title"], "when": p["modified"], "summary": "A made-up change.", "added": 2, "removed": 0} for p in recent],
                     "conflicts": index()["conflicts"]}, {}
    if path == base + "/search":
        q = query.get("q", "").lower()
        hits = [{"path": p["path"], "title": p["title"], "folder": p["path"].rsplit("/", 1)[0] if "/" in p["path"] else "",
                 "snippet": next((l for l in p["text"].splitlines() if q in l.lower()), "")}
                for p in PAGES.values() if not p.get("conflict") and q and q in p["text"].lower()][:40]
        return 200, {"hits": hits}, {}
    if path == base + "/backlinks":
        target = query.get("path", "")
        pages = index()["pages"]
        res = b.Resolver(pages)
        links = []
        for p in PAGES.values():
            if p.get("conflict") or p["path"] == target:
                continue
            for line in p["text"].splitlines():
                if any(res.resolve(k, t, p["path"]) == target for k, t in b.links_in(line)):
                    links.append({"path": p["path"], "title": p["title"], "folder": "", "context": b._context(line)})
                    break
        return 200, {"path": target, "links": links, "more": False}, {}
    return None


def _remember(path, text, who):
    hist = SAVES["history"].setdefault(path, [])
    hist.append({"rev": hashlib.sha1(f"{len(hist)}{text}".encode()).hexdigest()[:12], "when": int(time.time()), "who": who,
                 "added": 1, "removed": 0, "path": path, "text": text})


def put(path, body):
    from gateway import brain_merge, brain_reader as b
    if path == "/api/v2/agents/gary/brain/page":
        p = PAGES.get(str(body.get("path") or ""))
        if not p or p.get("conflict"):
            return 404, {"error": "no_page", "message": "There is no page there."}
        SAVES["puts"].append({k: body.get(k) for k in ("path", "text", "base_version", "editing")})
        mine, now = brain_merge.norm(body.get("text", "")), p["text"]
        try:
            b.check_key_page(p["path"], mine)
        except b.KeyPage as e:
            return 400, {"error": "key_page", "message": str(e)}
        base = body.get("base_text")
        expect = body.get("base_version") or hashlib.sha256(str(base).encode()).hexdigest()
        out = {"ok": True, "path": p["path"]}
        if hashlib.sha256(now.encode()).hexdigest() != expect:
            m = brain_merge.merge3(base or "", now, mine)
            if not m["clean"]:
                return 409, {"error": "conflict", "message": "Changed on the same lines.", "parts": m["parts"], "theirs_text": now,
                             "version": hashlib.sha256(now.encode()).hexdigest()}
            mine = m["text"]
            out.update(merged=True, text=mine)
        if not _remember_once(p["path"]):
            _remember(p["path"], now, "agent")
        p.update(text=mine, modified=int(time.time()), last_by="Gary")
        _remember(p["path"], mine, "Gary")
        out.update(version=hashlib.sha256(mine.encode()).hexdigest(), modified=p["modified"])
        return 200, out
    if path == "/api/v2/agents/gary/brain/tabs":
        TABS["puts"].append(body)
        SHELF["tabs"] = body if any(body.get("panes") or []) else None
        return 200, {"ok": True}
    if path == "/api/v2/agents/gary/brain/pins":
        p = str(body.get("path") or "")
        SHELF["pins"] = [x for x in SHELF["pins"] if x != p] + ([p] if body.get("pinned") else [])
        return 200, {"pins": SHELF["pins"]}
    return None


def delete(path, query):
    """DELETE …/brain/page?path=…[&force=1], answering as brain_api.handle_delete does."""
    from gateway import brain_reader as b
    rel = query.get("path", "")
    if rel in b.KEY_PAGES:
        return 400, {"error": "key_page", "message": "This is a key page the agent relies on: it cannot be deleted."}
    if b.is_vault_note(rel):
        return 400, {"error": "vault_note", "message": "This note belongs to a file in the Vault: delete the file there."}
    p = PAGES.get(rel)
    if not p or p.get("conflict"):
        return 404, {"error": "no_page", "message": "There is no page there."}
    if BEING_EDITED.get(rel) and query.get("force") != "1":
        return 409, {"error": "being_edited", "message": f"{BEING_EDITED[rel]} has this page open in the editor.", "who": BEING_EDITED[rel]}
    n = len(DELETED) + 1
    entry = {"path": rel, "title": p["title"], "folder": rel.rsplit("/", 1)[0] if "/" in rel else "", "when": int(time.time()), "who": "Gary",
             "rev": f"d{n:06x}", "last_rev": f"a{n:06x}", "text": p["text"]}
    del PAGES[rel]
    BEING_EDITED.pop(rel, None)
    DELETED.insert(0, entry)
    entries = (SHELF["tabs"] or {}).get("panes")
    if entries:
        SHELF["tabs"]["panes"] = [[x for x in pane if x != rel] for pane in entries]
    return 200, {"ok": True, "path": rel, "title": p["title"], "rev": entry["rev"], "last_rev": entry["last_rev"]}


def _remember_once(path):
    return bool(SAVES["history"].get(path))


def post(path, body):
    if path == "/api/v2/agents/gary/brain/editing":
        SAVES["editing"].append({"path": body.get("path"), "open": body.get("open")})
        return 200, {"ok": True}
    if path == "/api/v2/agents/gary/brain/page":
        from gateway import brain_reader as b
        try:
            rel = b.new_page_path(str(body.get("folder") or ""), str(body.get("title") or ""))
        except b.BrainError as e:
            return 400, {"error": "not_created", "message": str(e)}
        if rel in PAGES:
            return 400, {"error": "not_created", "message": "A page with that name already exists."}
        title = " ".join(str(body["title"]).split())
        PAGES[rel] = {"path": rel, "title": title, "modified": int(time.time()), "text": f"# {title}\n\n"}
        return 200, {"ok": True, "path": rel, "modified": PAGES[rel]["modified"]}
    if path == "/api/v2/agents/gary/brain/__agent_edit":       # the checks: the agent changes a page meanwhile
        p = PAGES[body["path"]]
        p.update(text=body["text"], modified=int(time.time()))
        return 200, {"ok": True}
    if path == "/api/v2/agents/gary/brain/restore":
        gone = next((d for d in DELETED if d["path"] == body.get("path") and d["rev"] == body.get("rev")), None)
        if not gone:
            return 404, {"error": "no_page", "message": "That page was not deleted."}
        if gone["path"] in PAGES:
            return 409, {"error": "exists", "message": "A page is at that name again.", "path": gone["path"]}
        PAGES[gone["path"]] = {"path": gone["path"], "title": gone["title"], "modified": int(time.time()), "text": gone["text"]}
        DELETED.remove(gone)
        return 200, {"ok": True, "path": gone["path"], "modified": PAGES[gone["path"]]["modified"]}
    if path == "/api/v2/agents/gary/brain/__being_edited":     # the checks: someone else has a page open
        BEING_EDITED[body["path"]] = body["who"]
        return 200, {"ok": True}
    if path == "/api/v2/agents/gary/brain/__deleted_by_other":  # the checks: the page is deleted elsewhere (another device)
        return delete(path, {"path": body["path"], "force": "1"})
    if path == "/api/v2/agents/gary/brain/__saves":
        return 200, {"puts": SAVES["puts"], "editing": SAVES["editing"], "tabs": TABS["puts"]}
    return None


def reset():
    global PAGES
    SHELF["pins"], SHELF["recent"], SHELF["tabs"] = [], [], None
    DELETED.clear(); BEING_EDITED.clear(); TABS["puts"].clear()
    PAGES.clear()
    PAGES.update(_pages())
    SAVES.update(puts=[], editing=[], history={})
