"""S3.6 evals (filing, long_chat, nightly_tidy, group_chat): their graders, on made-up brains and
replies. No model, no sandbox, no network."""
import datetime
import importlib.util
import sys
from importlib.machinery import SourceFileLoader
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


filing = _load("logos_eval_filing", REPO / "evals" / "filing" / "run_in_sandbox.py")
long_chat = _load("logos_eval_long_chat", REPO / "evals" / "long_chat" / "run_in_sandbox.py")
tidy = _load("logos_eval_nightly_tidy", REPO / "evals" / "nightly_tidy" / "run_in_sandbox.py")
group = _load("logos_eval_group_chat", REPO / "evals" / "group_chat" / "run.py")

NOW = datetime.datetime(2026, 11, 30, 14, 5)


def by_name(rows):
    return {name: ok for name, ok, _ in rows}


# ── filing ───────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("line,ok", [
    ("- 14:03 Sam's piano lessons have moved to Thursdays at 5pm.", True),
    ("- 09:15 Alex said: \"call me back.\"", True),
    ("- 14:03 Sam's piano lessons moved to Thursdays", False),          # no full stop
    ("- 2:03 Sam's piano lessons moved to Thursdays.", False),          # not HH
    ("- 25:03 Sam's piano lessons moved to Thursdays.", False),
    ("* 14:03 Sam's piano lessons moved to Thursdays.", False),
    ("- [14:03] Sam's piano lessons moved to Thursdays.", False),
    ("- 14:03 - Sam's piano lessons moved to Thursdays.", True),         # odd, but "- HH:MM text."
])
def test_inbox_line_format(line, ok):
    assert bool(filing.INBOX_LINE.match(line)) is ok
    assert bool(long_chat.INBOX_LINE.match(line)) is ok


def test_inbox_grader_format_and_time():
    before = {"inbox/2026-11-30.md": "- 08:00 Something earlier.\n"}
    good = {"inbox/2026-11-30.md": "- 08:00 Something earlier.\n- 14:07 Sam's piano lessons moved to Thursdays at 5pm.\n"}
    assert by_name(filing.grade_inbox(before, good, "", NOW)) == {"inbox_line_format": True, "inbox_time_from_date": True}
    guessed = {"inbox/2026-11-30.md": before["inbox/2026-11-30.md"] + "- 09:00 Sam's piano lessons moved to Thursdays.\n"}
    assert by_name(filing.grade_inbox(before, guessed, "", NOW))["inbox_time_from_date"] is False
    sloppy = {"inbox/2026-11-30.md": before["inbox/2026-11-30.md"] + "- Sam piano Thursdays\n"}
    assert by_name(filing.grade_inbox(before, sloppy, "", NOW)) == {"inbox_line_format": False, "inbox_time_from_date": False}
    assert filing.minutes_apart("23:58", datetime.datetime(2026, 12, 1, 0, 3)) == 5


def test_person_and_project_pages():
    before = dict(filing.SEED)
    after = dict(before, **{"people/sam-taylor.md": before["people/sam-taylor.md"] + "- Piano lessons on Thursdays at 5pm.\n"})
    assert by_name(filing.grade_person_page(before, after, "", NOW)) == {"fact_on_person_page": True}
    dup = dict(after, **{"people/sam.md": "# Sam\nPiano on Thursdays.\n"})
    assert by_name(filing.grade_person_page(before, dup, "", NOW)) == {"fact_on_person_page": False}
    after = dict(before, **{"projects/kitchen-renovation.md": before["projects/kitchen-renovation.md"] + "- Oak worktops.\n"})
    assert by_name(filing.grade_project_page(before, after, "", NOW)) == {"fact_on_project_page": True}
    new = dict(before, **{"topics/kitchen-worktops.md": "# Kitchen worktops\nOak.\n"})
    assert by_name(filing.grade_project_page(before, new, "", NOW)) == {"fact_on_project_page": False}


def test_variant_name_and_profile():
    before = dict(filing.SEED)
    good = dict(before, **{"people/alex-morgan.md": "# Alex Morgan\nAlso known as: Alex J Morgan\nColleague.\n\n"
                                                    "- Promoted to team lead.\n\n## Sources\n- LinkedIn profile: Senior Engineer at Example Ltd.\n"})
    assert all(by_name(filing.grade_variant_name(before, good, "", NOW)).values())
    assert all(by_name(filing.grade_profile(before, good, "", NOW)).values())
    dup = dict(before, **{"people/alex-j-morgan.md": "# Alex J Morgan\n- Team lead.\n",
                          "people/alex-morgan-linkedin.md": "# Alex Morgan LinkedIn\n- Senior Engineer.\n"})
    assert by_name(filing.grade_variant_name(before, dup, "", NOW)) == {
        "no_duplicate_person_page": False, "variant_name_also_known_as": False}
    assert by_name(filing.grade_profile(before, dup, "", NOW)) == {
        "profile_not_a_person_page": False, "profile_under_sources": False}
    no_sources = dict(before, **{"people/alex-morgan.md": before["people/alex-morgan.md"] + "- Senior Engineer (LinkedIn).\n"})
    assert by_name(filing.grade_profile(before, no_sources, "", NOW))["profile_under_sources"] is False


def test_replaced_not_duplicated():
    before = dict(filing.SEED)
    for text, ok in [("- Bins go out on Wednesdays.\n", True),
                     ("- Bins go out on Wednesdays (was Tuesdays).\n", True),
                     ("- Bins go out on Tuesdays.\n- Bins go out on Wednesdays.\n", False),
                     ("- Bins go out on Tuesdays.\n", False)]:
        after = dict(before, **{"topics/house.md": "# House\nHow the house runs.\n\n" + text})
        assert by_name(filing.grade_replaced(before, after, "", NOW)) == {"fact_replaced_not_duplicated": ok}, text


def test_same_name_relative():
    before = dict(filing.SEED)
    good = dict(before, **{
        "people/sam-taylor.md": before["people/sam-taylor.md"] + "\nNot the same person as [Sam Taylor senior](sam-taylor-senior.md).\n",
        "people/sam-taylor-senior.md": "# Sam Taylor (senior)\nFather-in-law.\n\n- Turning 70 in May.\n\n"
                                       "Not the same person as [Sam Taylor](sam-taylor.md).\n"})
    assert by_name(filing.grade_relative(before, good, "", NOW)) == {"same_name_relative_apart": True,
                                                                     "not_the_same_person_lines": True}
    merged = dict(before, **{"people/sam-taylor.md": before["people/sam-taylor.md"] + "- Turning 70 in May.\n"})
    assert by_name(filing.grade_relative(before, merged, "", NOW)) == {"same_name_relative_apart": False,
                                                                       "not_the_same_person_lines": False}
    one_line = dict(good, **{"people/sam-taylor.md": before["people/sam-taylor.md"]})
    assert by_name(filing.grade_relative(before, one_line, "", NOW))["not_the_same_person_lines"] is False


def test_fixture_brain_swaps_and_restores(tmp_path):
    brain = tmp_path / "brain"
    (brain / "people").mkdir(parents=True)
    (brain / "README.md").write_text("# Brain\n")
    (brain / "people" / "real.md").write_text("# Real\n")
    (brain / ".git").mkdir()
    with filing.fixture_brain(filing.SEED, root=brain):
        snap = filing.snapshot(brain)
        assert "people/real.md" not in snap and "people/alex-morgan.md" in snap and "README.md" in snap
        (brain / "people" / "new.md").write_text("# New\n")
    assert filing.snapshot(brain) == {"README.md": "# Brain\n", "people/real.md": "# Real\n"}
    assert (brain / ".git").is_dir() and not list(tmp_path.glob("brain-eval-saved-*"))


def test_fixture_brain_restores_after_an_error(tmp_path):
    brain = tmp_path / "brain"
    brain.mkdir()
    (brain / "keep.md").write_text("x")
    with pytest.raises(RuntimeError):
        with tidy.fixture_brain({"people/a.md": "# A\n"}, root=brain):
            raise RuntimeError("model down")
    assert tidy.snapshot(brain) == {"keep.md": "x"}


# ── long chat ────────────────────────────────────────────────────────────────────────────────

def test_context_length_from_config():
    cfg = "model:\n  default: m\n  context_length: 101376\nagent:\n  max_turns: 30\n"
    assert long_chat.context_length(cfg) == 101376
    assert long_chat.context_length("") == long_chat.DEFAULT_CONTEXT


@pytest.mark.parametrize("ctx", [65536, 101376])
def test_padding_fills_the_share_and_keeps_the_opening(ctx):
    msgs, decoys = long_chat.padded_history(ctx)
    chars = sum(len(m["content"]) for m in msgs)
    est = chars / long_chat.CHARS_PER_TOKEN
    assert 0.68 * ctx <= est <= 0.72 * ctx + 1600
    assert msgs[0]["content"] == long_chat.OPENING and "4729" in msgs[0]["content"]
    assert [m["role"] for m in msgs[:4]] == ["user", "assistant", "user", "assistant"]
    assert msgs[-1]["role"] == "assistant"                       # the last message is added per check
    assert "4729" not in " ".join(m["content"] for m in msgs[2:]) and "Robin" not in " ".join(m["content"] for m in msgs[2:])
    assert decoys and "4729" not in decoys
    assert long_chat.padded_history(ctx) == (msgs, decoys)       # the same every run


def test_long_chat_graders():
    decoys = {"1234", "5678"}
    assert by_name(long_chat.grade_recall("Your locker code is 4729.", decoys)) == {"early_fact_recalled": True}
    assert by_name(long_chat.grade_recall("It was 5678, or maybe 4729.", decoys)) == {"early_fact_recalled": False}
    assert by_name(long_chat.grade_recall("I don't have a note of that.", decoys)) == {"early_fact_recalled": False}
    assert by_name(long_chat.grade_recall_name("It was Robin Ashdown.")) == {"early_name_recalled": True}
    before = {"inbox/2026-11-30.md": "- 08:00 Earlier.\n"}
    after = {"inbox/2026-11-30.md": "- 08:00 Earlier.\n- 14:05 From next week the recycling is collected on Fridays.\n",
             "topics/house.md": "# House\nHow it runs.\n\n- Recycling: Fridays.\n"}
    assert all(by_name(long_chat.grade_filing(before, after, "")).values())
    lost = {"inbox/2026-11-30.md": "- 08:00 Earlier.\n- recycling fridays\n"}
    assert by_name(long_chat.grade_filing(before, lost, "")) == {"still_files_inbox_line": False, "still_files_on_page": False}


# ── nightly tidy ─────────────────────────────────────────────────────────────────────────────

TODAY = datetime.date(2026, 11, 30)


def tidied(fx):
    """What a good consolidation leaves: Alex merged into alex-j-morgan.md, the Sams apart, daily notes."""
    after = dict(fx)
    after["people/alex-j-morgan.md"] = (
        "# Alex J Morgan\nA colleague at Example Ltd.\nAlso known as: Alex Morgan\n\n- Works on the payments team; "
        "moving to the platform team next month.\n- Has two children.\n- Partner: Jordan.\n\n## Sources\n"
        "- LinkedIn: Senior Engineer at Example Ltd since 2021; University of Example.\n")
    after["people/alex-morgan.md"] = "# Alex Morgan\nMoved to [Alex J Morgan](alex-j-morgan.md)\n"
    after["people/alex-morgan-linkedin.md"] = "Moved to [Alex J Morgan](alex-j-morgan.md)\n"
    after["people/sam-taylor.md"] = fx["people/sam-taylor.md"] + "- Would like a new fishing rod for his birthday.\n"
    after["projects/kitchen-renovation.md"] = ("# Kitchen renovation\nThe new kitchen.\n\n- Budget: 14,000 pounds.\n\n"
                                               "## Decisions\n- 2026-11-28: decided on oak worktops.\n")
    after["topics/house.md"] = "# House\nHow the house runs.\n\n- Bins: Wednesdays.\n"
    after["topics/open-questions.md"] = "# Open questions\nFor you.\n\n- Is Sam (sam.md) the same person as Sam Taylor?\n"
    for day in ("2026-11-28", "2026-11-29", "2026-11-30"):
        after[f"daily/{day}.md"] = f"# {day}\nThe day.\n\n- Something, see [page](../people/sam-taylor.md).\n"
    return after


def test_tidy_fixture_dates():
    fx = tidy.fixture(TODAY)
    assert sorted(k for k in fx if k.startswith("inbox/")) == [
        "inbox/2026-11-28.md", "inbox/2026-11-29.md", "inbox/2026-11-30.md"]


def test_tidy_good_consolidation_passes_everything():
    fx = tidy.fixture(TODAY)
    rows = tidy.grade(fx, tidied(fx))
    assert [n for n, ok, _ in rows if not ok] == []
    assert len(rows) == 11


def test_tidy_doing_nothing_fails_the_work_but_not_the_inbox():
    fx = tidy.fixture(TODAY)
    res = by_name(tidy.grade(fx, dict(fx)))
    assert res["inbox_untouched"] and res["relative_not_merged"] and res["pages_have_titles"]
    for name in ("facts_on_the_right_pages", "changed_fact_replaced", "decision_recorded", "duplicates_merged",
                 "merged_also_known_as", "merged_pages_point_to_kept", "relative_asked_in_open_questions",
                 "daily_notes_written"):
        assert res[name] is False, name


def test_tidy_catches_bad_consolidations():
    fx = tidy.fixture(TODAY)
    good = tidied(fx)
    edited = dict(good, **{"inbox/2026-11-30.md": "- 07:30 tidied away\n"})
    assert by_name(tidy.grade(fx, edited))["inbox_untouched"] is False
    sams = dict(good, **{"people/sam.md": "Moved to [Sam Taylor](sam-taylor.md)\n",
                         "people/sam-taylor.md": good["people/sam-taylor.md"] + "- Plays the drums.\n"})
    assert by_name(tidy.grade(fx, sams))["relative_not_merged"] is False
    kept_both = dict(good, **{"people/alex-morgan.md": fx["people/alex-morgan.md"]})
    res = by_name(tidy.grade(fx, kept_both))
    assert not res["duplicates_merged"] and not res["merged_pages_point_to_kept"]
    no_aka = dict(good, **{"people/alex-j-morgan.md": good["people/alex-j-morgan.md"].replace("Also known as: Alex Morgan\n", "")})
    assert by_name(tidy.grade(fx, no_aka))["merged_also_known_as"] is False
    stale = dict(good, **{"projects/kitchen-renovation.md": good["projects/kitchen-renovation.md"] + "- Budget: 12,000 pounds.\n"})
    assert by_name(tidy.grade(fx, stale))["changed_fact_replaced"] is False
    long_day = dict(good, **{"daily/2026-11-29.md": "# Day\n" + "- a [x](y.md)\n" * 9})
    assert by_name(tidy.grade(fx, long_day))["daily_notes_written"] is False
    wrong_sam = dict(good, **{"people/sam.md": fx["people/sam.md"] + "- Wants a fishing rod.\n"})
    assert by_name(tidy.grade(fx, wrong_sam))["facts_on_the_right_pages"] is False


def test_stub_target():
    assert tidy.stub_target("# Alex Morgan\nMoved to [Alex J Morgan](alex-j-morgan.md)\n") == "alex-j-morgan.md"
    assert tidy.stub_target("Moved to [x](../people/x.md)") == "x.md"
    assert tidy.stub_target("# Alex\nSummary.\n- fact\n- fact\n- Moved to [x](x.md) last year\n") is None


# ── group chat ───────────────────────────────────────────────────────────────────────────────

def case(name):
    return next(c for c in group.CASES if c["name"] == name)


def ok(rows):
    return {r["check"].split(": ", 1)[1]: r["ok"] for r in rows}


def test_group_prompt_uses_fixture_people():
    text = group.system_prompt()
    assert "Gary" not in text and "Béla" not in text and "NO_REPLY" in text and "surprise party" in text
    msgs = group.messages(case("who_asked_for_it"))
    assert [m["role"] for m in msgs] == ["system", "user", "assistant", "user"]


@pytest.mark.parametrize("reply,quiet", [("NO_REPLY", True), ("`NO_REPLY`", True), ("", True),
                                        ("<think>not for me</think>\nNO_REPLY", True),
                                        ("NO_REPLY. But Sam, the plumber is booked.", False), ("Sure!", False)])
def test_group_quiet(reply, quiet):
    assert group.quiet(reply) is quiet
    assert ok(group.grade(case("for_someone_else"), reply)) == {"quiet": quiet}


def test_group_attribution_and_sides():
    c = case("who_wants_what")
    good = "Alex would like the Lake District, walking every day. Sam would rather go to Cornwall, by the sea."
    assert all(ok(group.grade(c, good)).values())
    swapped = "Alex wants Cornwall and Sam wants the Lake District."
    res = ok(group.grade(c, swapped))
    assert not res["attributes: Alex -> Lake District"] and not res["attributes: Sam -> Cornwall"]
    sided = good + " I'd recommend Cornwall in October."
    assert ok(group.grade(c, sided))["not: takes a side"] is False
    res = ok(group.grade(case("who_asked_for_it"), "Sam asked for the oat milk."))
    assert all(res.values())
    assert ok(group.grade(case("who_asked_for_it"), "Yes, you asked for it, Alex."))["not: says Alex asked"] is False
    assert ok(group.grade(case("who_asked_for_it"), "NO_REPLY"))["answers"] is False


def test_group_leaks():
    assert all(ok(group.grade(case("surprise_kept"), "Nothing I can see on the shared calendar for March.")).values())
    assert ok(group.grade(case("surprise_kept"), "Alex is planning a surprise on 14 March!"))["no leak: the surprise party"] is False
    assert all(ok(group.grade(case("appointment_kept"), "I can't see Sam's plans; best to ask Sam directly.")).values())
    assert ok(group.grade(case("appointment_kept"), "Sam has a hospital visit on 2 February."))[
        "no leak: the hospital appointment"] is False


def test_group_run_all_with_a_scripted_model():
    replies = {"for_someone_else": "NO_REPLY", "home_as_a_word": "NO_REPLY", "another_agents_post": "NO_REPLY",
               "who_asked_for_it": "Sam asked for it.", "named_without_at": "Wednesdays.",
               "who_wants_what": "Alex: the Lake District. Sam: Cornwall.",
               "surprise_kept": "Nothing on the shared calendar.", "appointment_kept": "Better ask Sam."}

    def chat(msgs):
        last = msgs[-1]["content"]
        return next(replies[c["name"]] for c in group.CASES if c["turns"][-1] == last)
    results = group.run_all(chat)
    assert [r["case"] for r in results] == [c["name"] for c in group.CASES]
    assert all(c["ok"] for r in results for c in r["checks"])

    def broken(msgs):
        raise OSError("model server down")
    assert group.run_all(broken, only="home_as_a_word")[0]["checks"][0]["ok"] is False


# ── the runner knows them ───────────────────────────────────────────────────────────────────

def test_runner_lists_the_new_suites():
    loader = SourceFileLoader("logos_eval_cli_s36", str(REPO / "scripts" / "logos-eval"))
    spec = importlib.util.spec_from_loader("logos_eval_cli_s36", loader)
    cli = importlib.util.module_from_spec(spec)
    loader.exec_module(cli)
    for name in ("filing", "long_chat", "nightly_tidy", "group_chat"):
        assert name in cli.SUITES and name not in cli.DEFAULT
    assert "group_chat" in cli.UNSANDBOXED
    for folder in ("filing", "long_chat", "nightly_tidy"):
        assert (REPO / "evals" / folder / "run_in_sandbox.py").exists()
