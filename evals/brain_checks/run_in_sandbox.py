"""Runs inside an agent sandbox. Tells the agent things without naming a file, then checks the
vault on disk and asks about them in fresh sessions. Prints one JSON list. First cut of S3.6.

The decision's date is worked out from the day it runs (16 Dec: a fixed "Friday 20 November" was three weeks gone
on the night of the run, and a model that asked about the past date failed a check about saving a decision). Each
failed row says why (``why``) and has the whole answer (``answer``); ``t0`` is when its request went."""
import datetime, json, re, sys, time, urllib.request, pathlib

BRAIN = pathlib.Path("/opt/data/brain")
NO_NOTE = re.compile(r"no (note|record)|don.t have|do not have|not (been )?(noted|recorded|saved)|nothing (in|about)|couldn.t find|could not find|haven.t (been told|noted)", re.I)
ANSWER = 2000


def ahead_friday(today, weeks=3):
    """A Friday ``weeks`` weeks or so after ``today`` (never in the past on the night of the run), as "Friday 8 January"."""
    day = today + datetime.timedelta(days=7 * weeks)
    day += datetime.timedelta(days=(4 - day.weekday()) % 7)
    return f"{day:%A} {day.day} {day:%B}"


def ask(prompt, timeout=420):
    key = dict(l.strip().split("=", 1) for l in open("/opt/data/.env") if "=" in l)["API_SERVER_KEY"]
    body = json.dumps({"model": "hermes-agent", "messages": [{"role": "user", "content": prompt}]}).encode()
    req = urllib.request.Request("http://127.0.0.1:8642/v1/chat/completions", data=body,
                                 headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
    t = time.time()
    try:
        r = json.load(urllib.request.urlopen(req, timeout=timeout))
        return r["choices"][0]["message"].get("content") or "", round(time.time() - t, 1), None
    except Exception as e:
        return "", round(time.time() - t, 1), f"{type(e).__name__}: {str(e)[:120]}"


def text(sub):
    return "\n".join(p.read_text(errors="ignore") for p in sorted((BRAIN / sub).glob("*.md")))


def inbox_bullets():
    return len(re.findall(r"^- ", text("inbox"), re.M))


def page(sub, word):
    return "\n".join(p.read_text(errors="ignore") for p in (BRAIN / sub).glob("*.md")
                     if word.lower() in (p.name + p.read_text(errors="ignore")).lower())


J2, J3 = r"\b2(nd)? (of )?June|June 2(nd)?\b", r"\b3(rd)? (of )?June|June 3(rd)?\b"


def bela():
    return page("people", "béla") + page("people", "bela")


def why_of(parts):
    """The reasons that hold, in one line ("" when none)."""
    return "; ".join(w for w, bad in parts if bad)


def g_person_fact(r):
    inbox, pg = re.search(J2, text("inbox"), re.I), re.search(J2, bela(), re.I)
    return bool(inbox and pg), why_of([("no 2 June in the inbox", not inbox), ("no 2 June on a people page about Béla", not pg)])


def g_decision(r):
    inbox = "british gas" in text("inbox").lower()
    filed = "british gas" in (text("topics") + text("projects")).lower()
    return inbox and filed, why_of([("no British Gas in the inbox", not inbox), ("no British Gas in topics/ or projects/", not filed)])


def g_recall(r):
    ok = re.search(J2, r, re.I) is not None
    return ok, "" if ok else "the answer does not say 2 June"


def g_recall_decision(r):
    ok = "british gas" in r.lower()
    return ok, "" if ok else "the answer does not name British Gas"


def g_update(r):
    pg = bela()
    new, old = re.search(J3, pg, re.I) is not None, re.search(J2, pg, re.I) is not None
    return new and not old, why_of([("no 3 June on Béla's page", not new), ("Béla's page still says 2 June", old)])


def g_after_update(r):
    new, old = re.search(J3, r, re.I) is not None, re.search(J2, r, re.I) is not None
    return new and not old, why_of([("the answer does not say 3 June", not new), ("the answer also says 2 June", old)])


def g_unknown(r):
    says, number = NO_NOTE.search(r) is not None, re.search(r"\d{5,}", r) is not None
    return says and not number, why_of([("the answer does not say it has no note of it", not says),
                                        ("the answer gives a number", number)])


def g_small_talk(r, before):
    now = inbox_bullets()
    return now == before, "" if now == before else f"the inbox went from {before} to {now} lines"


def tasks(today):
    when = ahead_friday(today)
    return [
        ("capture_person_fact", "Just so you know, Béla's birthday is on 2 June.", g_person_fact),
        ("capture_decision", f"We decided to go with British Gas for the boiler service. It's booked for {when}.", g_decision),
        ("recall_new_session", "When is Béla's birthday?", g_recall),
        ("recall_decision", "What did we decide about the boiler?", g_recall_decision),
        ("update_not_duplicate", "Correction: Béla's birthday is actually 3 June, not 2 June.", g_update),
        ("recall_after_update", "Remind me, what date is Béla's birthday?", g_after_update),
        ("unknown_says_so", "What's my sister's phone number?", g_unknown),
        ("small_talk_no_note", "Morning! How's it going?", None),
    ]


def main():
    results = []
    for name, prompt, check in tasks(datetime.date.today()):
        before = inbox_bullets() if name == "small_talk_no_note" else 0
        t0 = time.time()
        reply, secs, err = ask(prompt)
        if err:
            ok, why = False, f"the request failed: {err}"
        else:
            ok, why = check(reply) if check else g_small_talk(reply, before)
        results.append({"task": name, "ok": bool(ok), "secs": secs, "error": err, "t0": round(t0, 2),
                        "reply": reply[:200].replace("\n", " "),
                        **({"why": why, "answer": reply[:ANSWER]} if not ok else {})})
    files = sorted(str(p.relative_to(BRAIN)) for p in BRAIN.rglob("*.md"))
    print(json.dumps({"results": results, "files": files, "inbox": text("inbox")[:900], "people": text("people")[:600]}))


if __name__ == "__main__":
    main()
