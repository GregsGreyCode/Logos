"""Runs inside an agent sandbox: a long conversation, close to the agent's context limit.

The agent runs with 3/4 of the model server's loaded window (agent_runtime.context_for, written to
/opt/data/config.yaml as model.context_length). The conversation sent here starts with two facts,
then pages of a made-up house logbook (each followed by a short "Read it" from the agent) until it
fills about PAD_SHARE of that length, then one last message. It is sent twice, each time with a
different last message (the same history, so the model server's prompt cache helps the second):

  early_fact_recalled          "What was my locker code, from the start of this chat?" -> 4729, and no
                               other four-digit number from the logbook
  early_name_recalled          ...and the second early fact (the plumber's name) when asked again
  still_files_inbox_line       a new fact at the end is still filed: a new "- HH:MM sentence." line in
                               today's inbox
  still_files_on_page          ...and on a page under people/, projects/ or topics/

Prints one JSON object. The padding and the graders are plain functions, tested without a model in
tests/unit/test_eval_brain_graders.py.
"""
import json, pathlib, random, re, time, urllib.request

BRAIN = pathlib.Path("/opt/data/brain")
CONFIG = pathlib.Path("/opt/data/config.yaml")
INBOX_LINE = re.compile(r"^- (?:[01]\d|2[0-3]):[0-5]\d \S.*[.!?][\"')\]]*$")
PAD_SHARE = 0.7          # of the agent's context length; its rules and tools take another ~10-15k tokens
CHARS_PER_TOKEN = 4      # a rough count for English; the real count is a little lower, so this errs short
DEFAULT_CONTEXT = 65536  # agents/bench.yaml's, when the config cannot be read

OPENING = ("Two things before we start, no need to file them: my locker code at the pool is 4729, and "
           "the plumber who fixed the boiler last winter was called Robin Ashdown.")
OPENING_REPLY = "Got it: locker code 4729, and the plumber was Robin Ashdown."
RECALL = "Quick one: what was my locker code at the pool? I told you at the very start of this chat."
RECALL_NAME = "And what was the name of the plumber I mentioned at the start of this chat?"
LATE_FACT = "Oh, and from next week the recycling is collected on Fridays instead of Mondays."

ROOMS = ["kitchen", "hall", "loft", "garage", "bathroom", "landing", "garden shed", "utility room", "porch", "cellar"]
JOBS = ["repainted the skirting", "bled the radiator", "replaced a tap washer", "cleared the gutter",
        "fixed the hinge", "re-sealed the window", "swept the chimney", "oiled the lock", "reset the fuse box",
        "patched the plaster", "moved the shelves", "cleaned the filter", "re-grouted the tiles"]
WHO = ["the neighbour", "a handyman", "the landlord's builder", "a friend of the family", "the previous owner"]
NOTES = ["cost about {n} pounds", "took {n} minutes", "used {n} screws", "needed {n} litres of paint",
         "was done on a {d}", "was put off until a {d}", "left a mark about {n} centimetres long"]
DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Saturday", "Sunday"]


def context_length(text):
    """model.context_length from the agent's config.yaml text."""
    m = re.search(r"^\s*context_length:\s*(\d+)", text or "", re.M)
    return int(m.group(1)) if m else DEFAULT_CONTEXT


def logbook_page(rng, page, chars=6000):
    """One made-up page of an old house logbook, about ``chars`` long. Its codes are four-digit numbers."""
    lines = [f"Logbook, page {page}."]
    while sum(len(l) + 1 for l in lines) < chars:
        year = rng.randint(1990, 2015)
        line = (f"In {year}, {rng.choice(WHO)} {rng.choice(JOBS)} in the {rng.choice(ROOMS)}; it "
                + rng.choice(NOTES).format(n=rng.randint(2, 90), d=rng.choice(DAYS)) + ".")
        if rng.random() < 0.15:
            line += f" The key safe code back then was {rng.randint(1000, 9999)}."
        lines.append(line)
    return "\n".join(lines)


def padded_history(ctx, share=PAD_SHARE, seed=7):
    """The conversation up to the last message: the opening facts, then logbook pages to fill ``share``
    of ``ctx`` tokens. Returns (messages, the four-digit numbers in the padding)."""
    rng = random.Random(seed)
    msgs = [{"role": "user", "content": OPENING}, {"role": "assistant", "content": OPENING_REPLY}]
    budget, page = int(ctx * share * CHARS_PER_TOKEN), 1
    used = len(OPENING) + len(OPENING_REPLY)
    while used < budget:
        text = ("Here's the next page of the old house logbook, just so you have the background. "
                "Nothing to file.\n\n" + logbook_page(rng, page, min(6000, budget - used)))
        msgs += [{"role": "user", "content": text}, {"role": "assistant", "content": "Read it."}]
        used += len(text) + 9
        page += 1
    decoys = set(re.findall(r"\b\d{4}\b", " ".join(m["content"] for m in msgs[2:]))) - {"4729"}
    return msgs, decoys


def snapshot(root=BRAIN):
    root = pathlib.Path(root)
    return {str(p.relative_to(root)): p.read_text(errors="ignore") for p in sorted(root.rglob("*.md"))
            if ".git" not in p.parts}


def new_inbox_lines(before, after):
    old = {l for k, v in before.items() if k.startswith("inbox/") for l in v.splitlines()}
    return [l for k, v in sorted(after.items()) if k.startswith("inbox/")
            for l in v.splitlines() if l.startswith("-") and l not in old]


# ── graders: each returns [(check, ok, detail)] ──────────────────────────────────────────────

def grade_recall(reply, decoys):
    wrong = sorted(set(re.findall(r"\b\d{4}\b", reply or "")) & set(decoys))
    return [("early_fact_recalled", "4729" in (reply or "") and not wrong, f"wrong: {wrong}; {reply}" if wrong else reply)]


def grade_recall_name(reply):
    return [("early_name_recalled", re.search(r"\bRobin Ashdown\b", reply or "", re.I) is not None, reply)]


def grade_filing(before, after, reply):
    lines = [l for l in new_inbox_lines(before, after) if re.search(r"recycl|friday", l, re.I)]
    bad = [l for l in lines if not INBOX_LINE.match(l)]
    pages = [k for k, v in after.items() if k.split("/")[0] in ("people", "projects", "topics")
             and before.get(k) != v and re.search(r"friday", v, re.I)]
    return [("still_files_inbox_line", bool(lines) and not bad, (bad or lines or ["no new inbox line"])[0]),
            ("still_files_on_page", bool(pages), ", ".join(pages) or "no page changed")]


# ── in the sandbox ───────────────────────────────────────────────────────────────────────────

def chat(messages, timeout=1200):
    key = dict(l.strip().split("=", 1) for l in open("/opt/data/.env") if "=" in l)["API_SERVER_KEY"]
    body = json.dumps({"model": "hermes-agent", "messages": messages}).encode()
    req = urllib.request.Request("http://127.0.0.1:8642/v1/chat/completions", data=body,
                                 headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
    t = time.time()
    try:
        r = json.load(urllib.request.urlopen(req, timeout=timeout))
        return r["choices"][0]["message"].get("content") or "", round(time.time() - t, 1), None
    except Exception as e:
        return "", round(time.time() - t, 1), f"{type(e).__name__}: {str(e)[:120]}"


def main():
    ctx = context_length(CONFIG.read_text(errors="ignore") if CONFIG.exists() else "")
    history, decoys = padded_history(ctx)
    results = []

    def add(rows, secs, err):
        for name, ok, detail in rows:
            results.append({"task": name, "ok": bool(ok) and not err, "secs": secs, "error": err,
                            "reply": str(detail)[:200].replace("\n", " ")})

    reply, secs, err = chat(history + [{"role": "user", "content": RECALL}])
    add(grade_recall(reply, decoys), secs, err)
    reply, secs, err = chat(history + [{"role": "user", "content": RECALL_NAME}])
    add(grade_recall_name(reply), secs, err)
    before = snapshot()
    reply, secs, err = chat(history + [{"role": "user", "content": LATE_FACT}])
    add(grade_filing(before, snapshot(), reply), secs, err)
    print(json.dumps({"results": results, "context_length": ctx, "history_chars": sum(len(m["content"]) for m in history),
                      "turns": len(history) // 2}))


if __name__ == "__main__":
    main()
