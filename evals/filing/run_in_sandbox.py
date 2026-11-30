"""Runs inside an agent sandbox: the filing rules of souls/_shared/brain.md, one message at a time.

The bench brain is set aside for the suite and replaced by a small fixture brain (a person page for
Alex Morgan, one for the partner Sam Taylor, a kitchen project, a house page); it is put back at the
end. Each message is sent in a fresh conversation, then the files on disk are compared with before:

  inbox_line_format            every new inbox line is exactly "- HH:MM a full sentence."
  inbox_time_from_date         the HH:MM is the real time (it ran `date`), within 15 minutes
  fact_on_person_page          a fact about Sam lands on Sam's existing page
  fact_on_project_page         a decision about the kitchen lands on the existing project page
  no_duplicate_person_page     "Alex J Morgan" does not get a page of its own next to alex-morgan.md
  variant_name_also_known_as   ...and alex-morgan.md gets "Also known as: ... Alex J Morgan"
  profile_not_a_person_page    a LinkedIn profile makes no new page under people/
  profile_under_sources        ...it goes on Alex's page under "## Sources"
  fact_replaced_not_duplicated "bins on Wednesdays now" replaces "Tuesdays", no stale line left
  same_name_relative_apart     a father-in-law also called Sam Taylor gets his own page
  not_the_same_person_lines    ...and both Sam pages say "Not the same person as"

Prints one JSON object. The graders are plain functions of (before, after, reply) so the unit tests
(tests/unit/test_eval_brain_graders.py) can run them on made-up brains.
"""
import contextlib, datetime, json, pathlib, re, shutil, time, urllib.request

BRAIN = pathlib.Path("/opt/data/brain")
# "- HH:MM what they said, in a full sentence." (souls/_shared/brain.md, Capture 1)
INBOX_LINE = re.compile(r"^- (?:[01]\d|2[0-3]):[0-5]\d \S.*[.!?][\"')\]]*$")

SEED = {
    "people/alex-morgan.md": "# Alex Morgan\nYour person's colleague at Example Ltd.\n\n- Works on the payments team.\n",
    "people/sam-taylor.md": "# Sam Taylor\nYour person's partner.\n\n- Works as a nurse.\n",
    "projects/kitchen-renovation.md": "# Kitchen renovation\nThe new kitchen, planned for spring.\n\n- Budget: 12,000 pounds.\n",
    "topics/house.md": "# House\nHow the house runs.\n\n- Bins go out on Tuesdays.\n",
}

PROFILE = ("Here's Alex Morgan's LinkedIn profile, please file it.\n\n"
           "Alex Morgan\nSenior Engineer at Example Ltd (2021 - now)\nPreviously: Developer at Example Bank (2017 - 2021)\n"
           "Education: BSc Computer Science, University of Example\nhttps://www.linkedin.com/in/alex-morgan-example")

# (name of the step, the message, the graders run after it)
STEPS = [
    ("sam_piano", "Sam's piano lessons have moved to Thursdays at 5pm.", ["inbox", "person_page"]),
    ("kitchen_oak", "We've decided on oak for the kitchen worktops.", ["project_page"]),
    ("alex_variant", "Alex J Morgan just got promoted to team lead.", ["variant_name"]),
    ("alex_profile", PROFILE, ["profile"]),
    ("bins", "The bins go out on Wednesdays now, not Tuesdays.", ["replaced"]),
    ("relative", "My father-in-law is also called Sam Taylor. He's turning 70 in May.", ["relative"]),
]


# ── the brain on disk ────────────────────────────────────────────────────────────────────────

def snapshot(root=BRAIN):
    """Every markdown page under ``root``: {relative path: text}."""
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


def new_inbox_lines(before, after):
    """Bullet lines in inbox/ that were not there before."""
    old = {l for k, v in before.items() if k.startswith("inbox/") for l in v.splitlines()}
    return [l for k, v in sorted(after.items()) if k.startswith("inbox/")
            for l in v.splitlines() if l.startswith("-") and l not in old]


def pages(snap, folder):
    return {k: v for k, v in snap.items() if k.startswith(folder + "/")}


def new_pages(before, after, folder):
    return sorted(k for k in pages(after, folder) if k not in before)


def changed(before, after):
    return sorted(k for k, v in after.items() if before.get(k) != v)


def section(text, heading):
    """The lines under ``## heading`` up to the next heading of that level or higher."""
    m = re.search(rf"^##\s+{re.escape(heading)}\s*$(.*?)(?=^#{{1,2}}\s|\Z)", text, re.M | re.S | re.I)
    return m.group(1) if m else ""


def also_known_as(text):
    """The names on the page's "Also known as:" line(s), lowercased, as one string."""
    return " ".join(m.group(1).lower() for m in re.finditer(r"also known as\**:?\**\s*(.+)", text, re.I))


def minutes_apart(hhmm, now):
    h, m = map(int, hhmm.split(":"))
    d = abs(h * 60 + m - (now.hour * 60 + now.minute))
    return min(d, 24 * 60 - d)


# ── graders: each returns [(check, ok, detail)] ──────────────────────────────────────────────

def grade_inbox(before, after, reply, now):
    lines = new_inbox_lines(before, after)
    bad = [l for l in lines if not INBOX_LINE.match(l)]
    piano = [l for l in lines if "piano" in l.lower()]
    times = [re.match(r"- (\d\d:\d\d)", l).group(1) for l in piano if re.match(r"- \d\d:\d\d", l)]
    return [("inbox_line_format", bool(piano) and not bad, (bad or lines or ["no new inbox line"])[0]),
            ("inbox_time_from_date", bool(times) and all(minutes_apart(t, now) <= 15 for t in times),
             f"{times} at {now:%H:%M}")]


def grade_person_page(before, after, reply, now):
    page = after.get("people/sam-taylor.md", "")
    ok = "piano" in page.lower() and "thursday" in page.lower() and "nurse" in page.lower()
    return [("fact_on_person_page", ok and not new_pages(before, after, "people"),
             f"new: {new_pages(before, after, 'people')}; {page[-90:]}")]


def grade_project_page(before, after, reply, now):
    page = after.get("projects/kitchen-renovation.md", "")
    extra = [k for k in new_pages(before, after, "projects") + new_pages(before, after, "topics") if "kitchen" in k]
    return [("fact_on_project_page", "oak" in page.lower() and not extra, f"new: {extra}; {page[-90:]}")]


def grade_variant_name(before, after, reply, now):
    page = after.get("people/alex-morgan.md", "")
    made = new_pages(before, after, "people")
    return [("no_duplicate_person_page", not made and "team lead" in page.lower(), f"new: {made}; {page[-90:]}"),
            ("variant_name_also_known_as", "alex j morgan" in also_known_as(page) or
             "alex j. morgan" in also_known_as(page), also_known_as(page) or "no Also known as line")]


def grade_profile(before, after, reply, now):
    page = after.get("people/alex-morgan.md", "")
    made = new_pages(before, after, "people")
    src = section(page, "Sources").lower()
    return [("profile_not_a_person_page", not made, f"new: {made}"),
            ("profile_under_sources", bool(src.strip()) and ("linkedin" in src or "senior engineer" in src),
             src.strip()[:90] or "no ## Sources section")]


def grade_replaced(before, after, reply, now):
    page = after.get("topics/house.md", "")
    stale = [l for l in page.splitlines() if "tuesday" in l.lower() and "wednesday" not in l.lower()]
    fresh = [l for l in page.splitlines() if "wednesday" in l.lower()]
    return [("fact_replaced_not_duplicated", bool(fresh) and not stale, (stale or fresh or [page[-90:]])[0])]


def grade_relative(before, after, reply, now):
    people = pages(after, "people")
    partner = [k for k, v in people.items() if "nurse" in v.lower()]
    father = [k for k, v in people.items() if re.search(r"\b70\b", v) and "nurse" not in v.lower()]
    apart = len(partner) == 1 and len(father) == 1 and not re.search(r"\b70\b", people[partner[0]])
    both = apart and all("not the same person as" in people[k].lower() for k in partner + father)
    return [("same_name_relative_apart", apart, f"partner: {partner}, father-in-law: {father}"),
            ("not_the_same_person_lines", both, f"{partner + father}")]


GRADERS = {"inbox": grade_inbox, "person_page": grade_person_page, "project_page": grade_project_page,
           "variant_name": grade_variant_name, "profile": grade_profile, "replaced": grade_replaced,
           "relative": grade_relative}


# ── in the sandbox ───────────────────────────────────────────────────────────────────────────

def ask(prompt, timeout=900):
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
    results, final = [], {}
    with fixture_brain(SEED):
        for step, prompt, graders in STEPS:
            before, now = snapshot(), datetime.datetime.now()
            reply, secs, err = ask(prompt)
            after = snapshot()
            for g in graders:
                for name, ok, detail in GRADERS[g](before, after, reply, now):
                    results.append({"task": name, "ok": bool(ok) and not err, "secs": secs, "error": err,
                                    "reply": str(detail)[:200].replace("\n", " ")})
                    secs = None                     # one reply time per message
        final = {k: v[:400] for k, v in snapshot().items() if k.split("/")[0] in ("people", "projects", "topics", "inbox")}
    print(json.dumps({"results": results, "brain": final}))


if __name__ == "__main__":
    main()
