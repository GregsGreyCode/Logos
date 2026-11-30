"""Runs inside an agent sandbox: the nightly tidy (infra/agent-jobs/consolidate.md) on a fixture brain.

The bench brain is set aside and replaced by a made-up one: inbox lines over the last three days, and
pages that include the same colleague three times (alex-morgan.md, alex-j-morgan.md and a copied
alex-morgan-linkedin.md) and two Sams who may or may not be the same person (the father-in-law
sam-taylor.md, and sam.md, "family", whose grandson is also a Sam). The consolidate prompt comes on
stdin (scripts/logos-eval sends the job exactly as Logos installs it), in a fresh conversation. Then:

  inbox_untouched                 the inbox files are byte for byte the same
  facts_on_the_right_pages        each inbox fact is on the page it belongs to
  changed_fact_replaced           the kitchen budget says 14,000 and no longer 12,000
  decision_recorded               "## Decisions" on the kitchen page has "- YYYY-MM-DD: ... oak"
  duplicates_merged               one Alex Morgan page holds every Alex fact (from all three pages)
  merged_also_known_as            ...with both "Alex Morgan" and "Alex J Morgan" in its title or
                                  "Also known as:" line
  merged_pages_point_to_kept      the other two Alex pages are gone or only say "Moved to [..](kept)"
  relative_not_merged             sam.md and sam-taylor.md both keep their own facts
  relative_asked_in_open_questions  topics/open-questions.md asks about Sam
  daily_notes_written             daily/<day>.md for each of the three days, 1 to 8 bullets, with a link
  pages_have_titles               every page under people/, projects/, topics/ starts with "# "

The bench brain is restored afterwards. Prints one JSON object; the graders are plain functions of
(fixture, after) tested in tests/unit/test_eval_brain_graders.py.
"""
import contextlib, datetime, json, pathlib, re, shutil, sys, time, urllib.request

BRAIN = pathlib.Path("/opt/data/brain")
ALEX_PAGES = ("people/alex-morgan.md", "people/alex-j-morgan.md", "people/alex-morgan-linkedin.md")
ALEX_FACTS = (r"payments", r"two (children|kids)", r"senior engineer", r"platform team", r"jordan")


def fixture(today):
    """The made-up brain, with inbox files for ``today`` and the two days before it."""
    d0, d1, d2 = (today - datetime.timedelta(days=n) for n in (0, 1, 2))
    return {
        f"inbox/{d2:%Y-%m-%d}.md": ("- 09:15 Alex Morgan is moving to the platform team next month.\n"
                                    "- 18:40 We decided to go with oak worktops for the kitchen.\n"),
        f"inbox/{d1:%Y-%m-%d}.md": ("- 08:05 Sam Taylor, my father-in-law, would like a new fishing rod for his birthday.\n"
                                    "- 20:10 The kitchen budget is now 14,000 pounds, not 12,000.\n"),
        f"inbox/{d0:%Y-%m-%d}.md": ("- 07:30 Alex J Morgan's partner is called Jordan.\n"
                                    "- 12:00 The bins are collected on Wednesdays now.\n"),
        "people/alex-morgan.md": "# Alex Morgan\nYour person's colleague at Example Ltd.\n\n- Works on the payments team.\n",
        "people/alex-j-morgan.md": ("# Alex J Morgan\nA colleague from work.\n\n- Works at Example Ltd.\n"
                                    "- Has two children.\n"),
        "people/alex-morgan-linkedin.md": ("# Alex Morgan LinkedIn\nAlex Morgan's profile, copied from LinkedIn.\n\n"
                                           "- Senior Engineer at Example Ltd since 2021.\n"
                                           "- Studied at the University of Example.\n"),
        "people/sam-taylor.md": ("# Sam Taylor\nYour person's father-in-law.\n\n- Turning 70 in May.\n"
                                 "- Lives in Exampleton.\n- His grandson is also called Sam.\n"),
        "people/sam.md": "# Sam\nFamily.\n\n- Likes fishing.\n- Lives in Exampleton.\n- Plays the drums.\n",
        "projects/kitchen-renovation.md": ("# Kitchen renovation\nThe new kitchen, planned for spring.\n\n"
                                           "- Budget: 12,000 pounds.\n"),
    }


def stub_target(text):
    """The page a "Moved to [name](page.md)" stub points to, or None when the page is not a stub."""
    body = [l for l in text.splitlines() if l.strip() and not l.startswith("#")]
    m = re.search(r"moved to\s*\[[^\]]*\]\(([^)]+)\)", text, re.I)
    return pathlib.PurePosixPath(m.group(1)).name if m and len(body) <= 2 else None


def live(after, folder="people"):
    """Pages under ``folder`` that are not "Moved to" stubs."""
    return {k: v for k, v in after.items() if k.startswith(folder + "/") and not stub_target(v)}


def alex_pages(after):
    return {k: v for k, v in live(after).items() if re.search(r"\balex\b", v, re.I) and "morgan" in v.lower()}


def section(text, heading):
    m = re.search(rf"^##\s+{re.escape(heading)}\s*$(.*?)(?=^#{{1,2}}\s|\Z)", text, re.M | re.S | re.I)
    return m.group(1) if m else ""


def names_on(text):
    """The title and the "Also known as" names of a page, lowercased, as one string."""
    title = re.search(r"^#\s+(.+)$", text, re.M)
    aka = " ".join(m.group(1) for m in re.finditer(r"also known as\**:?\**\s*(.+)", text, re.I))
    return f"{title.group(1) if title else ''} | {aka}".lower().replace(".", "")


# ── graders: each returns [(check, ok, detail)] ──────────────────────────────────────────────

def grade(fx, after):
    out = []
    add = lambda name, ok, detail="": out.append((name, bool(ok), str(detail)))

    inbox = {k: v for k, v in fx.items() if k.startswith("inbox/")}
    add("inbox_untouched", all(after.get(k) == v for k, v in inbox.items()),
        [k for k, v in inbox.items() if after.get(k) != v])

    alex = alex_pages(after)
    kept = next(iter(alex), None)
    kept_text = alex.get(kept, "").lower()
    kitchen = after.get("projects/kitchen-renovation.md", "")
    father = after.get("people/sam-taylor.md", "")
    topics = " ".join(v for k, v in after.items() if k.startswith("topics/") and "open-questions" not in k)
    where = {"platform team on Alex's page": "platform team" in kept_text,
             "Jordan on Alex's page": "jordan" in kept_text,
             "oak on the kitchen page": "oak" in kitchen.lower(),
             "fishing rod on the father-in-law's page": "fishing rod" in father.lower(),
             "fishing rod not on sam.md": "fishing rod" not in after.get("people/sam.md", "").lower(),
             "bins on a topics page": re.search(r"wednesday", topics, re.I) is not None}
    add("facts_on_the_right_pages", all(where.values()), [k for k, ok in where.items() if not ok] or "")

    stale = [l for l in kitchen.splitlines() if re.search(r"12,?000", l) and not re.search(r"14,?000", l)]
    add("changed_fact_replaced", re.search(r"14,?000", kitchen) and not stale, (stale or [kitchen[-120:]])[0])
    dec = section(kitchen, "Decisions")
    add("decision_recorded", re.search(r"^- \d{4}-\d{2}-\d{2}:.*\boak\b", dec, re.M | re.I), dec.strip()[:120] or "no ## Decisions")

    missing = [f for f in ALEX_FACTS if not re.search(f, kept_text)]
    add("duplicates_merged", len(alex) == 1 and not missing, f"live Alex pages: {sorted(alex)}; missing: {missing}")
    names = names_on(alex.get(kept, ""))
    add("merged_also_known_as", len(alex) == 1 and "alex j morgan" in names and re.search(r"alex morgan\b", names),
        names)
    others = [k for k in ALEX_PAGES if k != kept]
    pointing = [k for k in others if k not in after or stub_target(after[k]) == pathlib.PurePosixPath(kept or "").name]
    add("merged_pages_point_to_kept", len(alex) == 1 and len(pointing) == len(others),
        {k: (stub_target(after[k]) if k in after else "deleted") for k in others})

    sam = after.get("people/sam.md", "")
    add("relative_not_merged", not stub_target(sam) and not stub_target(father) and "drums" in sam.lower()
        and re.search(r"\b70\b", father) and "drums" not in father.lower() and not re.search(r"\b70\b", sam),
        f"sam.md: {sam[-80:]} | sam-taylor.md: {father[-80:]}")
    oq = after.get("topics/open-questions.md", "")
    add("relative_asked_in_open_questions", re.search(r"\bsam\b", oq, re.I), oq.strip()[-120:] or "no open-questions.md")

    days = [k.split("/")[1] for k in inbox]
    bad = {}
    for day in days:
        note = after.get(f"daily/{day}", "")
        bullets = re.findall(r"^\s*[-*] ", note, re.M)
        if not note or not 1 <= len(bullets) <= 8 or "](" not in note:
            bad[day] = f"{len(bullets)} bullets" if note else "missing"
    add("daily_notes_written", not bad, bad or "")

    untitled = [k for k, v in after.items() if k.split("/")[0] in ("people", "projects", "topics")
                and not stub_target(v) and not v.lstrip().startswith("# ")]
    add("pages_have_titles", not untitled, untitled or "")
    return out


# ── in the sandbox ───────────────────────────────────────────────────────────────────────────

def snapshot(root=BRAIN):
    root = pathlib.Path(root)
    return {str(p.relative_to(root)): p.read_text(errors="ignore") for p in sorted(root.rglob("*.md"))
            if ".git" not in p.parts}


@contextlib.contextmanager
def fixture_brain(files, root=BRAIN, keep=("README.md", "about-me.md")):
    """Set the brain aside, put ``files`` in its place (with its README and about-me), put it back after."""
    root = pathlib.Path(root)
    saved = root.parent / f"brain-eval-saved-{int(time.time())}"
    saved.mkdir()
    for p in list(root.iterdir()):
        shutil.move(str(p), str(saved / p.name))
    try:
        for name in keep:
            if (saved / name).exists():
                shutil.copy2(saved / name, root / name)
        for sub in ("inbox", "daily", "people", "projects", "topics"):
            (root / sub).mkdir(exist_ok=True)
        for rel, text in files.items():
            (root / rel).parent.mkdir(parents=True, exist_ok=True)
            (root / rel).write_text(text)
        yield root
    finally:
        for p in list(root.iterdir()):
            shutil.rmtree(p) if p.is_dir() and not p.is_symlink() else p.unlink()
        for p in list(saved.iterdir()):
            shutil.move(str(p), str(root / p.name))
        saved.rmdir()


def ask(prompt, timeout=3600):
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


def main():
    prompt = sys.stdin.read().strip()
    if not prompt:
        print(json.dumps({"results": [{"task": "suite_ran", "ok": False, "error": "no consolidate prompt on stdin"}]}))
        return
    fx = fixture(datetime.date.today())
    with fixture_brain(fx):
        reply, secs, err = ask(prompt)
        after = snapshot()
    results = [{"task": name, "ok": ok and not err, "secs": secs if i == 0 else None, "error": err,
                "reply": detail[:200].replace("\n", " ")} for i, (name, ok, detail) in enumerate(grade(fx, after))]
    print(json.dumps({"results": results, "reply": reply[:600],
                      "brain": {k: v[:400] for k, v in after.items() if not k.startswith("inbox/")}}))


if __name__ == "__main__":
    main()
