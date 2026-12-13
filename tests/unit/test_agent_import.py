"""Bringing an exported agent in (gateway/agent_import.py, 10 Dec): every refusal, each part put back as the doc says
(replace or add), the copy of the agent as it was, the roll back when a part fails, and the flag an agent that has
things of its own needs.

As in test_agent_export.py the helper containers' scripts are run here for real (sh, tar, git, python3's sqlite3),
with the volumes as folders. The file brought in is a real export, made by the exporter from another made-up Logos."""
import gzip
import hashlib
import io
import json
import os
import shutil
import sqlite3
import subprocess
import tarfile
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from gateway import agent_export as ax
from gateway import agent_import as ai
from tests.unit.test_agent_export import N, PASS, Runner, put, world  # noqa: F401  (world: the fixture, the other Logos)

HERE = "here.example.org"
THERE = "there.example.org"
# Annie here is Ann on the Logos she comes from.
ANNIE = {"name": "annie", "display_name": "Annie's agent", "owners": ["annie"],
         "person": {"username": "annie", "matrix_id": f"@annie:{HERE}"},
         "matrix": {"enabled": True, "allowed_users": [f"@annie:{HERE}"], "home_room": f"!home:{HERE}"},
         "calendar": {"enabled": True, "person": "annie"}, "mail": {"enabled": True, "person": "annie"}}
OTHER = {"name": "household", "display_name": "Hearth", "owners": ["annie", "bob"], "role": "household"}


class Docker(Runner):
    """The export test's stand-in for docker, which can also be told to fail one kind of run."""

    def __init__(self, vols):
        super().__init__(vols)
        self.fail = None

    def run(self, argv, *, input=None, text=True):
        argv = list(argv)
        if self.fail is not None and argv[:2] == ["docker", "run"] and self.fail(argv[argv.index("-c") + 1], argv):
            self.calls.append(argv)
            return SimpleNamespace(returncode=1, stdout="", stderr="made to fail")
        return super().run(argv, input=input, text=text)


class Db:
    def __init__(self):
        self.prints = {}

    def get_voice_prints(self):
        return self.prints

    def set_voice_print(self, username, data):
        if data is None:
            self.prints.pop(username, None)
        else:
            self.prints[username] = data

    def get_user_by_username(self, name):
        return {"username": name, "display_name": name.title()}


def git(cwd, *a):
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.org", *a], cwd=cwd, check=True,
                          capture_output=True, text=True).stdout


def tree(root: Path) -> dict:
    """Every file under a folder: {its path: what is in it} (a link: where it points)."""
    out = {}
    for p in sorted(root.rglob("*")):
        rel = str(p.relative_to(root))
        if p.is_symlink():
            out[rel] = "-> " + os.readlink(p)
        elif p.is_file():
            out[rel] = p.read_bytes()
    return out


def conversations(path: Path, rows) -> None:
    """A record of conversations shaped as the agent's is: sessions, and what was said in them."""
    db = sqlite3.connect(path)
    db.execute("CREATE TABLE sessions (id TEXT PRIMARY KEY, source TEXT, user_id TEXT, chat_id TEXT, thread_id TEXT)")
    db.execute("CREATE TABLE messages (id INTEGER PRIMARY KEY, session_id TEXT, role TEXT, content TEXT)")
    for sid, source, user, chat, thread, said in rows:
        db.execute("INSERT INTO sessions VALUES (?, ?, ?, ?, ?)", (sid, source, user, chat, thread))
        for role, content in said:
            db.execute("INSERT INTO messages (session_id, role, content) VALUES (?, ?, ?)", (sid, role, content))
    db.commit()
    db.close()


@pytest.fixture
def there(world):
    """The Logos Ann comes from, with more in her agent than the export test needs."""
    home = world.vols["logos-home-ann"]
    put(home, {"cron/jobs.json": json.dumps({"jobs": [
        {"id": "aaaa1111", "name": "weekly-digest", "deliver": "matrix", "prompt": "the other Logos's digest"},
        {"id": "bbbb2222", "name": "water-plants", "deliver": "origin", "schedule": "0 9 * * 6", "prompt": "Water the plants",
         "origin": {"platform": "matrix", "chat_id": f"!old:{THERE}", "thread_id": "$t1", "user_id": f"@ann:{THERE}"}},
        {"id": "cccc3333", "name": "own-script", "script": "mine.py", "deliver": "local"},
        {"id": "dddd4444", "name": "quiet-note", "deliver": "local", "prompt": "Write the week down"}]}),
        "skills/garden/SKILL.md": "prune", "vault/files/cd/doc.pdf": b"%PDF there", "vault/meta/cd.json": '{"name": "doc.pdf"}'})
    for f in ("state.db", "state.db-wal", "state.db-shm"):
        (home / f).unlink(missing_ok=True)
    conversations(home / "state.db", [
        ("s1", "matrix", f"@ann:{THERE}", f"!old:{THERE}", "$t1", [("user", "good morning from there"), ("assistant", "good morning Ann")]),
        ("s2", "cron", None, None, None, [("user", "run the digest")]),
        ("s3", "cli", "ann", "local-chat", None, [("user", "typed at a terminal")])])
    cal = world.vols["logos-calendar"] / "collections/collection-root/ann"
    put(cal, {"personal/e2.ics": "BEGIN:VCALENDAR ann concert", "work/w1.ics": "BEGIN:VCALENDAR ann review", "work/.Radicale.props": '{"D:displayname": "Work"}'})
    os.remove(cal / "household")                    # a real folder where this Logos has the household's calendar linked
    put(cal, {"household/x1.ics": "BEGIN:VCALENDAR must not reach the household here"})
    put(world.vols["logos-lists"], {"ann.json": json.dumps({"version": 1, "owner": "ann", "lists": [
        {"name": "Shopping", "owner": "ann", "items": [{"text": "tea from there"}]}, {"name": "Books", "owner": "ann", "items": [{"text": "a novel"}]}]})})
    world.ex.db.prints["ann"] = {"v": 2, "samples": [[0.1, 0.2, 0.3]], "threshold": 0.5, "state": "active"}
    return world


@pytest.fixture
def here(tmp_path):
    """This Logos: Annie's agent, new (a brain nobody wrote in, nothing said to it yet), with her calendar, lists
    and email set up."""
    root = tmp_path / "dest"
    brain = root / "brain"
    put(brain, {"about-me.md": "(nothing yet)", "inbox/readme.md": "notes go here"})
    git(brain, "init", "-q", "-b", "main")
    git(brain, "add", ".")
    git(brain, "commit", "-q", "-m", "Start the brain")
    home = root / "home-vol"
    put(home, {"memories/MEMORY.md": "nothing learnt here yet", "memories/USER.md": "here only",
               "cron/jobs.json": json.dumps({"jobs": [{"id": "9999aaaa", "name": "weekly-digest", "deliver": "matrix", "prompt": "this Logos's digest"}]}),
               "skills/tea/SKILL.md": "the tea skill as it is here", "skills/bundled/web/SKILL.md": "search",
               "vault/files/ab/photo.jpg": b"the photo as it is here", "vault/meta/ab.json": '{"here": true}', "vault/index.db": "index",
               ".env": "API_SERVER_KEY=THIS-INSTALL", "config.yaml": "model: here", "matrix-recovery-key": "HERE-KEY",
               "state.db-wal": "left by the old database"})
    conversations(home / "state.db", [("c1", "cron", None, None, None, [("user", "check the noticeboard"), ("assistant", "nothing new")]),
                                      ("m1", "matrix", f"@annie:{HERE}", f"!home:{HERE}", None, [("user", "[Cron delivery: digest] Your week")])])
    cal = root / "cal"
    put(cal, {"collections/collection-root/annie/personal/e1.ics": "the event as it is here", "collections/collection-root/annie/personal/e0.ics": "only here",
              "collections/collection-root/annie/personal/.Radicale.props": '{"D:displayname": "Annie"}',
              "collections/collection-root/household/calendar/h1.ics": "the household's", "collections/.gitignore": ".Radicale.cache\n"})
    os.symlink("../household/calendar", cal / "collections/collection-root/annie/household")
    git(cal / "collections", "init", "-q", "-b", "main")
    git(cal / "collections", "add", ".")
    git(cal / "collections", "commit", "-q", "-m", "as it was")
    lists = root / "lists"
    put(lists, {"annie.json": json.dumps({"version": 1, "owner": "annie", "lists": [{"name": "shopping", "owner": "annie", "items": [{"text": "milk"}]}]}),
                "bob.json": '{"lists": []}'})
    env = {"HOME": str(root / "h"), "XDG_CONFIG_HOME": str(root / "config"), "LOGOS_PEOPLE_DIR": str(root / "people")}
    repo = root / "repo"
    put(repo, {"pyproject.toml": 'name = "logos"\nversion = "1.0.20"\n', "infra/agent-image/Dockerfile": "FROM nousresearch/hermes-agent:v0.23.1@sha256:abc\n"})
    vols = {"logos-home-annie": home, "logos-brain-annie": brain, "logos-calendar": cal, "logos-lists": lists}
    defs = {"annie": ANNIE, "household": OTHER}
    life = {"phase": "Ready", "calls": [], "up": 0}

    def down(name):
        life["calls"].append(("down", name))
        life["phase"] = "Missing"

    def up(name, load_model=True):
        life["calls"].append(("up", name, load_model))
        if life["up"] == 0:
            life["phase"] = "Ready"
        return life["up"]
    rt = SimpleNamespace(env=env, runner=Docker(vols), repo=repo, defined=lambda: list(defs), load=lambda n: json.loads(json.dumps(defs[n])),
                         phase=lambda name: life["phase"], down=down, up=up)
    clock = {"now": 1_800_000_000.0}
    db = Db()
    mail = []
    im = ai.Importer(rt, db, now=lambda: clock["now"], mail_changed=lambda: mail.append("changed"))
    return SimpleNamespace(im=im, rt=rt, env=env, vols=vols, defs=defs, life=life, clock=clock, db=db, mail=mail, root=root)


def send(here, path: Path, username: str = "annie", by: str = "annie") -> str:
    """A file arrives as the route writes it: in pieces, then it is theirs."""
    uid, part = ai.begin_upload(here.env, username)
    part.write_bytes(Path(path).read_bytes())
    return ai.finish_upload(here.env, username, uid, by, here.clock["now"])["id"]


@pytest.fixture
def sent(there, here):
    """Ann's export from the other Logos, sent here for Annie."""
    meta = there.ex.build("ann", PASS, by="ann")
    path = ax.file_of(there.env, "ann", meta["id"])
    return SimpleNamespace(id=send(here, path), path=path)


ALL = ["definition", "brain", "memories", "conversations", "skills", "vault", "calendar", "lists", "voice"]


def said(db_path: Path):
    db = sqlite3.connect(db_path)
    try:
        return (db.execute("SELECT content FROM messages ORDER BY id").fetchall(),
                db.execute("SELECT id, user_id, chat_id, thread_id FROM sessions ORDER BY id").fetchall())
    finally:
        db.close()


def make(path: Path, manifest: dict, members: list) -> Path:
    """A file put together by hand, as someone who means harm could."""
    with path.open("wb") as raw:
        s = ax.Sealer(raw, PASS, n=N)
        with tarfile.open(fileobj=s, mode="w|") as t:
            for name, data in [("manifest.json", json.dumps(manifest).encode())] + members:
                info = tarfile.TarInfo(name)
                info.size = len(data)
                t.addfile(info, io.BytesIO(data))
        s.close()
    return path


def entry(name: str, file: str, kind: str, data: bytes) -> dict:
    return {"name": name, "file": file, "kind": kind, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}


def a_tar(files: dict, gz: bool = True, link: str = "") -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz" if gz else "w") as t:
        for name, data in files.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            t.addfile(info, io.BytesIO(data))
        if link:
            info = tarfile.TarInfo(link)
            info.type, info.linkname = tarfile.SYMTYPE, "/etc/passwd"
            t.addfile(info)
    return buf.getvalue()


# ── the file: is it one this Logos can take ─────────────────────────────────────────────────────────────────────

OURS = {"logos": "2.0.0", "agent_image": "nousresearch/hermes-agent:v0.23.1"}


@pytest.mark.parametrize("theirs,why", [
    ({"logos": "2.0.1"}, "newer Logos"), ({"logos": "2.1"}, "newer Logos"), ({"logos": "10.0.0"}, "newer Logos"),
    ({"agent_image": "nousresearch/hermes-agent:v0.24.0"}, "newer version"), ({"agent_image": "registry.example.org/mirror/hermes-agent:v1.0"}, "newer version"),
    ({"agent_image": "example/other-agent:v0.1.0"}, "another kind of agent")])
def test_a_file_from_a_newer_logos_or_agent_is_refused(theirs, why):
    with pytest.raises(ai.Refused) as e:
        ai.check_versions({**OURS, **theirs}, OURS)
    assert why in str(e.value) and e.value.code == "newer"


@pytest.mark.parametrize("theirs", [{}, {"logos": "2.0"}, {"logos": "1.9.30"}, {"agent_image": "nousresearch/hermes-agent:v0.9.9"},
                                    {"agent_image": "registry.example.org/mirror/hermes-agent:v0.23.1@sha256:abc"}, {"logos": "", "agent_image": ""}])
def test_a_file_from_the_same_or_an_older_one_is_taken(theirs):
    ai.check_versions({**OURS, **theirs}, OURS)


def test_opening_says_what_is_in_it_and_what_each_part_would_do(here, sent):
    got = here.im.open("annie", sent.id, PASS)
    assert got["from"]["username"] == "ann" and got["from"]["agent_display_name"] == "Juno" and got["from"]["created"] == 1_800_000_000
    assert got["fresh"] is True and got["needs_replace"] is False and got["keep_days"] == 30
    assert got["has"] == {"conversations": 0, "brain_commits": 0}              # what a job was told, or sent, is nobody's conversation
    parts = {p["name"]: p for p in got["parts"]}
    assert list(parts) == ALL + ["mail"] and all(p["bytes"] > 0 and p["what"] and p["does"] for p in parts.values())
    assert {n for n, p in parts.items() if p["how"] == "replace"} == {"brain", "memories", "conversations"}
    assert parts["mail"]["credential"] is True and all(p["can"] for p in parts.values())
    assert PASS not in json.dumps(got) and here.life["calls"] == []            # nothing is stopped to look
    assert tree(here.vols["logos-home-annie"])["memories/MEMORY.md"] == b"nothing learnt here yet"


def test_a_wrong_passphrase_a_damaged_file_and_a_file_that_is_gone(here, sent, tmp_path):
    with pytest.raises(ax.WrongPassphrase):
        here.im.open("annie", sent.id, "not the passphrase")
    with pytest.raises(ax.WrongPassphrase):
        here.im.apply("annie", sent.id, "not the passphrase", ALL)
    with pytest.raises(ai.Refused) as e:
        here.im.open("annie", "0123456789abcdef", PASS)                         # not the file they sent
    assert e.value.code == "no_file"
    blob = bytearray(sent.path.read_bytes())
    blob[len(blob) // 2] ^= 1
    bad = tmp_path / "bad.logos-agent"
    bad.write_bytes(bytes(blob))
    before = tree(here.root)
    uid = send(here, bad)
    with pytest.raises(ax.Damaged):
        here.im.open("annie", uid, PASS)
    with pytest.raises(ax.Damaged):
        here.im.apply("annie", uid, PASS, ALL)
    assert here.life["calls"] == []                                             # found before the agent is stopped
    after = tree(here.root)
    assert {k: v for k, v in after.items() if not k.startswith("people/imports/")} == {k: v for k, v in before.items() if not k.startswith("people/imports/")}
    assert ai.copies(here.env, "annie") == []
    bad.write_bytes(b"NOTLOGOS" + bytes(blob[8:]))
    with pytest.raises(ax.UnknownFormat):
        here.im.open("annie", send(here, bad), PASS)


def test_a_newer_file_is_refused_when_opened_and_when_applied(here, sent):
    put(here.rt.repo, {"pyproject.toml": 'version = "1.0.19"\n'})
    for call in (lambda: here.im.open("annie", sent.id, PASS), lambda: here.im.apply("annie", sent.id, PASS, ALL)):
        with pytest.raises(ai.Refused) as e:
            call()
        assert e.value.code == "newer" and "1.0.20" in str(e.value)
    assert here.life["calls"] == []


def test_someone_without_an_agent_or_whose_agent_never_started(here, sent):
    assert "no agent of their own" in here.im.why_not("bob")
    here.vols.pop("logos-brain-annie")
    assert "not been started yet" in here.im.why_not("annie")
    with pytest.raises(ai.Refused) as e:
        here.im.apply("annie", sent.id, PASS, ALL)
    assert e.value.code == "no_agent"


@pytest.mark.parametrize("parts", [None, [], "brain", ["brain", 3], ["nothing"], ["brain", "plugins"]])
def test_the_parts_must_be_named_and_in_the_file(here, sent, parts):
    with pytest.raises(ai.Refused) as e:
        here.im.apply("annie", sent.id, PASS, parts)
    assert e.value.code == "no_parts" and here.life["calls"] == []


# ── a new agent: each part put back ─────────────────────────────────────────────────────────────────────────────

def test_everything_is_brought_into_a_new_agent(here, sent):
    home, brain = here.vols["logos-home-annie"], here.vols["logos-brain-annie"]
    steps = []
    out = here.im.apply("annie", sent.id, PASS, ALL, by="annie", progress=steps.append)
    assert out["ok"] and [p["name"] for p in out["parts"]] == ALL and out["notes"] == []
    assert steps[0] == "Looking at the agent here" and "Keeping a copy of the agent as it is" in steps and steps[-1] == "Starting the agent"
    assert steps.index("Stopping the agent") < steps.index("Keeping a copy of the agent as it is") < steps.index("Putting back: its brain, with its history")
    assert here.life["calls"] == [("down", "annie"), ("up", "annie", False)] and here.life["phase"] == "Ready"
    result = {p["name"]: p["result"] for p in out["parts"]}

    # The brain is the file's, with its history; the one that was here is a branch of the same history.
    assert (brain / "about-me.md").read_text() == "Ann likes tea." and not (brain / "inbox/readme.md").exists()
    assert git(brain, "log", "--format=%s").split() == ["first"] and git(brain, "status", "--porcelain") == ""
    branch = git(brain, "branch", "--list", "before-import-*", "--format=%(refname:short)").strip()
    assert branch and branch in result["brain"] and git(brain, "log", "--format=%s", branch).strip() == "Start the brain"
    assert git(brain, "show", f"{branch}:about-me.md") == "(nothing yet)"

    # The memories are the file's (nothing of the old ones left among them).
    assert sorted(p.name for p in (home / "memories").iterdir()) == ["MEMORY.md"] and (home / "memories/MEMORY.md").read_text() == "tea"

    # The jobs: this Logos's own stay, the agent's own are added and speak here, the rest is left out.
    jobs = {j["name"]: j for j in json.loads((home / "cron/jobs.json").read_text())["jobs"]}
    assert set(jobs) == {"weekly-digest", "water-plants", "quiet-note"} and jobs["weekly-digest"]["prompt"] == "this Logos's digest"
    assert jobs["water-plants"]["deliver"] == "matrix" and "origin" not in jobs["water-plants"] and jobs["water-plants"]["schedule"] == "0 9 * * 6"
    assert jobs["quiet-note"]["deliver"] == "local" and THERE not in (home / "cron/jobs.json").read_text()
    assert "2 scheduled jobs added, 2 left out" in result["memories"]

    # The conversations are the file's; the room, thread and person of the other chat server are gone from them.
    messages, sessions = said(home / "state.db")
    assert ("good morning from there",) in messages and ("check the noticeboard",) not in messages
    assert sessions == [("s1", None, None, None), ("s2", None, None, None), ("s3", "ann", "local-chat", None)]
    assert not (home / "state.db-wal").exists() and not (home / "state.db.import").exists() and "1 of them" in result["conversations"]

    # Skills, photos and documents: what is not here is added, what is here is not touched.
    assert (home / "skills/garden/SKILL.md").read_text() == "prune" and (home / "skills/tea/SKILL.md").read_text() == "the tea skill as it is here"
    assert not (home / "skills/tea/scripts").exists() and (home / "skills/bundled/web/SKILL.md").exists() and not (home / ".import-skills").exists()
    assert result["skills"] == "1 added, 1 here already"
    assert (home / "vault/files/cd/doc.pdf").read_bytes() == b"%PDF there" and (home / "vault/files/ab/photo.jpg").read_bytes() == b"the photo as it is here"
    assert (home / "vault/meta/ab.json").read_text() == '{"here": true}' and result["vault"] == "1 added, 1 here already"

    # What is this install's own was never in the file and is as it was.
    assert (home / ".env").read_text() == "API_SERVER_KEY=THIS-INSTALL" and (home / "config.yaml").read_text() == "model: here"
    assert (home / "matrix-recovery-key").read_text() == "HERE-KEY" and not (home / "plugins").exists() and not (home / "scripts").exists()

    # Their calendars: events added, the one here kept, the household's calendar (a link here) never written through.
    cal = here.vols["logos-calendar"] / "collections/collection-root"
    assert (cal / "annie/personal/e2.ics").read_text().endswith("concert") and (cal / "annie/personal/e1.ics").read_text() == "the event as it is here"
    assert json.loads((cal / "annie/personal/.Radicale.props").read_text()) == {"D:displayname": "Annie"}
    assert (cal / "annie/work/w1.ics").exists() and json.loads((cal / "annie/work/.Radicale.props").read_text()) == {"D:displayname": "Work"}
    assert sorted(p.name for p in (cal / "household/calendar").iterdir()) == ["h1.ics"] and (cal / "annie/household").is_symlink()
    assert result["calendar"] == "2 events added, 1 here already, 1 left out (not an event of a calendar of their own)"
    assert git(cal.parent, "log", "--format=%s").splitlines()[0] == "Calendars brought in for annie" and git(cal.parent, "status", "--porcelain") == ""

    # Their lists: the one of a name that is here stays as it is here.
    lists = json.loads((here.vols["logos-lists"] / "annie.json").read_text())
    assert [(l["name"], l["owner"], l["items"][0]["text"]) for l in lists["lists"]] == [("shopping", "annie", "milk"), ("Books", "annie", "a novel")]
    assert lists["owner"] == "annie" and result["lists"] == "1 added, 1 here already"
    assert json.loads((here.vols["logos-lists"] / "bob.json").read_text()) == {"lists": []}

    # Their voice: the samples, and it learns this house again.
    assert here.db.prints["annie"]["samples"] == [[0.1, 0.2, 0.3]] and here.db.prints["annie"]["state"] == "learning"

    # Its name; and no sign-in to their mail, which was not asked for.
    from gateway import agent_settings, mail_host
    assert agent_settings.overlay(here.env, "annie") == {"display_name": "Juno"} and result["definition"] == "Its name is now Juno"
    assert mail_host.boxes_of(here.env, "annie") == [] and here.mail == []

    # The copy of the agent as it was, for 30 days; the file that was sent is gone, and nothing unencrypted is left.
    copy = ai.copies(here.env, "annie")[0]
    assert out["copy"]["id"] == copy["id"] and copy["delete_after"] == 1_800_000_000 + 30 * 86400 and copy["by"] == "annie" and copy["why"] == "import"
    d = ai.copies_folder(here.env) / "annie" / copy["id"]
    assert sorted(p.name for p in d.iterdir()) == ["brain.tar.gz", "home.tar", "lists.json", "meta.json"]
    assert all(oct(p.stat().st_mode & 0o777) == "0o600" for p in d.iterdir()) and oct(d.stat().st_mode & 0o777) == "0o700"
    with tarfile.open(d / "home.tar") as t:
        assert t.extractfile("./memories/MEMORY.md").read() == b"nothing learnt here yet" and t.extractfile("./.env").read() == b"API_SERVER_KEY=THIS-INSTALL"
    assert ai.upload_of(here.env, "annie") is None and not list((ai.folder(here.env) / "annie").iterdir())
    assert PASS not in json.dumps(out) + (d / "meta.json").read_text()


def test_the_mailbox_sign_in_only_when_it_is_chosen(here, sent):
    from gateway import mail_host
    mail_host.save_box(here.env, "annie", {"kind": "gmail", "address": "annie@example.org", "app_password": "HERE"})
    out = here.im.apply("annie", sent.id, PASS, ["lists"])
    assert [p["name"] for p in out["parts"]] == ["lists"] and len(mail_host.boxes_of(here.env, "annie")) == 1


def test_a_mailbox_is_added_beside_the_ones_here(there, here):
    from gateway import mail_host
    put(Path(there.env["XDG_CONFIG_HOME"]) / "logos" / "mail", {
        "ann/0123abcd.json": json.dumps({"kind": "gmail", "address": "ann@example.org", "app_password": "MAIL-LOGIN", "id": "0123abcd"}),
        "ann/4567cdef.json": json.dumps({"kind": "gmail", "address": "Annie@Example.org", "app_password": "THEIRS"}),
        "ann/89ab0123.json": json.dumps({"kind": "gmail", "address": "half@example.org"})})
    mine = mail_host.save_box(here.env, "annie", {"kind": "gmail", "address": "annie@example.org", "app_password": "HERE"})
    meta = there.ex.build("ann", PASS)
    uid = send(here, ax.file_of(there.env, "ann", meta["id"]))
    out = here.im.apply("annie", uid, PASS, ["mail"])
    boxes = {b["address"]: b for b in mail_host.boxes_of(here.env, "annie")}
    assert set(boxes) == {"annie@example.org", "ann@example.org"} and boxes["annie@example.org"]["app_password"] == "HERE"
    assert boxes["annie@example.org"]["id"] == mine["id"] and boxes["ann@example.org"]["app_password"] == "MAIL-LOGIN"
    assert out["parts"][0]["result"] == "1 mailbox connected, 1 here already, 1 that cannot be used left out" and here.mail == ["changed"]
    assert here.life["calls"] == [("down", "annie"), ("up", "annie", False)] and len(ai.copies(here.env, "annie")) == 1
    here.defs["annie"] = {k: v for k, v in ANNIE.items() if k != "mail"}        # no email for their agent here: refused, not left lying
    uid = send(here, ax.file_of(there.env, "ann", meta["id"]))
    assert [p["can"] for p in here.im.open("annie", uid, PASS)["parts"] if p["name"] == "mail"] == [False]
    with pytest.raises(ai.Refused) as e:
        here.im.apply("annie", uid, PASS, ["mail"])
    assert e.value.code == "part" and "Email is not set up" in str(e.value)


def test_an_agent_stopped_on_purpose_stays_stopped(here, sent):
    here.life["phase"] = "Stopped"
    out = here.im.apply("annie", sent.id, PASS, ["brain", "skills"])
    assert out["ok"] and here.life["calls"] == [] and (here.vols["logos-brain-annie"] / "about-me.md").read_text() == "Ann likes tea."


def test_an_agent_that_does_not_start_again_is_said(here, sent):
    here.life["up"] = 1
    out = here.im.apply("annie", sent.id, PASS, ["skills"])
    assert out["ok"] and out["notes"] == ["The agent did not start again; see Agents."]


# ── an agent that has things of its own ─────────────────────────────────────────────────────────────────────────

def used(here, talk=True, notes=True):
    home, brain = here.vols["logos-home-annie"], here.vols["logos-brain-annie"]
    if notes:
        put(brain, {"people/annie.md": "Annie moved in March."})
        git(brain, "add", ".")
        git(brain, "commit", "-q", "-m", "Brain update: 1 file(s)")
        put(brain, {"inbox/today.md": "not yet committed"})
    if talk:
        db = sqlite3.connect(home / "state.db")
        db.execute("INSERT INTO messages (session_id, role, content) VALUES ('m1', 'user', 'what is for dinner?')")
        db.commit()
        db.close()


def test_an_agent_with_things_of_its_own_needs_to_be_told_twice(here, sent):
    used(here)
    got = here.im.open("annie", sent.id, PASS)
    assert got["fresh"] is False and got["needs_replace"] is True and got["has"] == {"conversations": 1, "brain_commits": 1}
    parts = {p["name"]: p for p in got["parts"]}
    assert parts["conversations"]["can"] is False and "conversations of its own" in parts["conversations"]["why_not"] and parts["brain"]["can"]
    before = tree(here.root)
    for parts_asked, replace, code in ((["brain"], False, "needs_replace"), (["skills"], False, "needs_replace"),
                                       (["brain", "conversations"], True, "part")):
        with pytest.raises(ai.Refused) as e:
            here.im.apply("annie", sent.id, PASS, parts_asked, replace=replace)
        assert e.value.code == code
        with pytest.raises(ai.Refused):
            here.im.check("annie", sent.id, PASS, parts_asked, replace=replace)
    assert tree(here.root) == before and here.life["calls"] == [] and ai.copies(here.env, "annie") == []
    assert here.im.check("annie", sent.id, PASS, ["skills", "brain"], replace=True) == ["brain", "skills"]


def test_with_the_flag_the_brain_is_replaced_and_the_old_one_is_still_there(here, sent):
    used(here)
    home, brain = here.vols["logos-home-annie"], here.vols["logos-brain-annie"]
    out = here.im.apply("annie", sent.id, PASS, ["brain", "memories", "skills"], replace=True)
    assert out["ok"] and (brain / "about-me.md").read_text() == "Ann likes tea." and not (brain / "people/annie.md").exists()
    branch = git(brain, "branch", "--list", "before-import-*", "--format=%(refname:short)").strip()
    assert git(brain, "log", "--format=%s", branch).splitlines() == ["Before another brain was brought in", "Brain update: 1 file(s)", "Start the brain"]
    assert git(brain, "show", f"{branch}:people/annie.md") == "Annie moved in March." and git(brain, "show", f"{branch}:inbox/today.md") == "not yet committed"
    messages, _ = said(home / "state.db")
    assert ("what is for dinner?",) in messages                                 # its conversations were not asked for: as they were
    with tarfile.open(ai.copies_folder(here.env) / "annie" / out["copy"]["id"] / "brain.tar.gz") as t:
        assert t.extractfile("./people/annie.md").read() == b"Annie moved in March."


def test_only_conversations_of_its_own_stop_the_conversations(here, sent):
    used(here, talk=False)
    out = here.im.apply("annie", sent.id, PASS, ["conversations"], replace=True)
    assert out["ok"] and ("good morning from there",) in said(here.vols["logos-home-annie"] / "state.db")[0]
    assert (here.vols["logos-brain-annie"] / "people/annie.md").exists()        # the brain was not asked for


def test_a_voice_profile_they_have_here_is_not_written_over(here, sent):
    here.db.prints["annie"] = {"samples": [[0.9]], "threshold": 0.4}
    assert [p["can"] for p in here.im.open("annie", sent.id, PASS)["parts"] if p["name"] == "voice"] == [False]
    with pytest.raises(ai.Refused) as e:
        here.im.apply("annie", sent.id, PASS, ["voice"])
    assert e.value.code == "part" and here.db.prints["annie"]["samples"] == [[0.9]]


def test_someone_without_a_calendar_or_lists_here(here, sent):
    import shutil
    shutil.rmtree(here.vols["logos-calendar"] / "collections/collection-root/annie")
    here.vols.pop("logos-lists")
    parts = {p["name"]: p for p in here.im.open("annie", sent.id, PASS)["parts"]}
    assert not parts["calendar"]["can"] and not parts["lists"]["can"] and "no calendar here" in parts["calendar"]["why_not"]
    for name in ("calendar", "lists"):
        with pytest.raises(ai.Refused):
            here.im.apply("annie", sent.id, PASS, [name])
    assert here.life["calls"] == []


def test_a_name_that_is_taken_here_is_not_given(here, sent):
    here.defs["household"] = {**OTHER, "display_name": "Juno"}
    out = here.im.apply("annie", sent.id, PASS, ["definition"])
    from gateway import agent_settings
    assert out["parts"][0]["result"].startswith("Its name stays Annie's agent:") and agent_settings.overlay(here.env, "annie") == {}


# ── the copy, and the way back ──────────────────────────────────────────────────────────────────────────────────

def test_without_the_copy_nothing_is_brought_in(here, sent):
    used(here)
    before = tree(here.root)
    here.rt.runner.fail = lambda script, argv: "/x-out/home.tar" in script
    with pytest.raises(ai.Refused) as e:
        here.im.apply("annie", sent.id, PASS, ALL[:3] + ALL[4:], replace=True)
    assert e.value.code == "copy" and "nothing was brought in" in str(e.value)
    after = tree(here.root)
    assert {k: v for k, v in after.items() if not k.startswith("people/imports/")} == {k: v for k, v in before.items() if not k.startswith("people/imports/")}
    assert here.life["calls"] == [("down", "annie"), ("up", "annie", False)] and here.db.prints == {}
    assert ai.copies(here.env, "annie") == [] and not list((ai.copies_folder(here.env) / "annie").iterdir())
    assert ai.upload_of(here.env, "annie")["id"] == sent.id                     # the file is still here to try again


@pytest.mark.parametrize("failing", ["vault", "lists", "brain", "conversations"])
def test_when_a_part_fails_everything_is_as_it_was(here, sent, failing):
    used(here, talk=False)
    from gateway import agent_settings
    marks = {"vault": "/x-in/vault.tar", "lists": "lists-new.json", "brain": "/x-in/brain.bundle", "conversations": "/x-in/state.db.gz"}
    before = tree(here.root)
    log = git(here.vols["logos-brain-annie"], "log", "--format=%s")
    here.rt.runner.fail = lambda script, argv: marks[failing] in script
    with pytest.raises(ai.Refused) as e:
        here.im.apply("annie", sent.id, PASS, ALL, replace=True)
    assert e.value.code == "rolled_back" and "Nothing was brought in: the agent is as it was." in str(e.value)
    here.rt.runner.fail = None
    after = tree(here.root)
    skip = ("people/imports/", "cal/collections/.git/", "brain/.git/")
    same = lambda t: {k: v for k, v in t.items() if not k.startswith(skip)}       # noqa: E731
    assert same(after) == same(before)
    brain, cal = here.vols["logos-brain-annie"], here.vols["logos-calendar"] / "collections"
    assert git(brain, "log", "--format=%s") == log and git(brain, "branch", "--list", "before-import-*") == ""
    assert git(brain, "status", "--porcelain").strip() == "?? inbox/today.md"   # even what was not committed yet
    assert git(cal, "status", "--porcelain") == "" and not (cal / "collection-root/annie/work").exists()
    assert here.db.prints == {} and agent_settings.overlay(here.env, "annie") == {}
    assert here.life["calls"] == [("down", "annie"), ("up", "annie", False)] and ai.copies(here.env, "annie") == []
    assert here.im.apply("annie", sent.id, PASS, ALL, replace=True)["ok"]       # and it can be tried again


def test_when_putting_back_fails_too_the_copy_is_kept_and_named(here, sent):
    def fail(script, argv):
        if "/x-in/vault.tar" in script:
            return True
        return "find /x-vol" in script                                          # and the way back
    here.rt.runner.fail = fail
    with pytest.raises(ai.Refused) as e:
        here.im.apply("annie", sent.id, PASS, ["brain", "vault"])
    copy = ai.copies(here.env, "annie")[0]
    assert e.value.code == "rolled_back_partly" and copy["id"] in str(e.value) and "the agent" in str(e.value)


def test_lists_that_cannot_be_written_leave_nothing_to_put_back(here, sent):
    """A folder where the lists file is written first: the write fails before anything of theirs changed, so the
    way back has nothing to do (it used to run into the same folder, and say the agent was only partly put back)."""
    lists = here.vols["logos-lists"]
    (lists / ".annie.import").mkdir()
    before = tree(here.root)
    with pytest.raises(ai.Refused) as e:
        here.im.apply("annie", sent.id, PASS, ["skills", "calendar", "lists"])
    assert e.value.code == "rolled_back" and "Their lists could not be put back. Nothing was brought in: the agent is as it was." in str(e.value)
    skip = ("people/imports/", "cal/collections/.git/")
    same = lambda t: {k: v for k, v in t.items() if not k.startswith(skip)}       # noqa: E731
    assert same(tree(here.root)) == same(before)                                # the skills and the events went back too
    assert (lists / ".annie.import").is_dir() and not list((lists / ".annie.import").iterdir())
    undone = [c for c in here.rt.runner.calls if "-c" in c and "lists-old.json" in c[c.index("-c") + 1]]
    assert undone == [] and ai.copies(here.env, "annie") == []                  # no second run into the same folder
    (lists / ".annie.import").rmdir()
    assert here.im.apply("annie", sent.id, PASS, ["lists"])["parts"][0]["result"] == "1 added, 1 here already"


def test_lists_are_put_back_when_it_is_not_known_how_the_write_ended(here, sent):
    """The run itself breaking (not the script saying no) may have been after the file was moved: then the file as
    it was is written again, which is right either way."""
    lists = here.vols["logos-lists"] / "annie.json"
    was = lists.read_text()
    run = here.rt.runner.run

    def breaks_after(argv, **k):
        out = run(argv, **k)
        if "-c" in argv and "lists-new.json" in argv[argv.index("-c") + 1]:
            assert "Books" in lists.read_text()
            raise OSError("the run broke")
        return out
    here.rt.runner.run = breaks_after
    with pytest.raises(ai.Refused) as e:
        here.im.apply("annie", sent.id, PASS, ["lists"])
    assert e.value.code == "rolled_back" and lists.read_text() == was


@pytest.mark.parametrize("in_the_way", [".annie.import", "annie.json"])
def test_the_lists_helper_says_no_when_a_folder_is_where_a_file_goes(here, tmp_path, in_the_way):
    """``cp`` and ``mv`` put a file INSIDE a folder of the name they were given and call that done."""
    lists, work = here.vols["logos-lists"], tmp_path / "in"
    put(work, {"lists-new.json": '{"lists": ["new"]}'})
    (lists / "annie.json").unlink()
    (lists / in_the_way).mkdir()
    put(lists / in_the_way, {"theirs": "as it was"})
    mounts = ["-v", "logos-lists:/x-lists", "-v", f"{work}:/x-in:ro"]
    for file in ("lists-new.json", None):                                       # writing, and taking the file away
        p = here.rt.runner.run(here.im._helper(mounts, ai._lists_script("annie", file)))
        assert p.returncode != 0 and "a folder is in the way" in p.stderr
        assert sorted(x.name for x in lists.iterdir()) == sorted([in_the_way, "bob.json"])
        assert [x.name for x in (lists / in_the_way).iterdir()] == ["theirs"]
    shutil.rmtree(lists / in_the_way)
    assert here.rt.runner.run(here.im._helper(mounts, ai._lists_script("annie", "lists-new.json"))).returncode == 0
    assert (lists / "annie.json").read_text() == '{"lists": ["new"]}' and oct((lists / "annie.json").stat().st_mode & 0o777) == "0o600"
    assert sorted(x.name for x in lists.iterdir()) == ["annie.json", "bob.json"]    # nothing left beside it
    assert here.rt.runner.run(here.im._helper(mounts, ai._lists_script("annie", None))).returncode == 0 and not (lists / "annie.json").exists()


def test_a_copy_can_be_deleted_before_its_thirty_days(here, sent):
    first = here.im.apply("annie", sent.id, PASS, ["skills"])["copy"]["id"]
    here.clock["now"] += 60
    second = here.im.put_back("annie", first)["copy"]["id"]
    d = ai.copies_folder(here.env) / "annie"
    for bad in ("0123456789abcdef", "../annie", "", ".", f"../annie/{first}"):
        assert ai.delete_copy(here.env, "annie", bad) is False
    assert ai.delete_copy(here.env, "bob", first) is False                      # a copy is its person's
    assert [c["id"] for c in ai.copies(here.env, "annie")] == [second, first]
    assert ai.delete_copy(here.env, "annie", first) is True and [c["id"] for c in ai.copies(here.env, "annie")] == [second]
    assert [p.name for p in d.iterdir()] == [second] and ai.delete_copy(here.env, "annie", first) is False
    with pytest.raises(ai.Refused) as e:
        here.im.put_back("annie", first)                                        # and cannot be put back any more
    assert e.value.code == "no_copy"
    assert ai.delete_copy(here.env, "annie", second) is True and not d.exists()


def test_the_copy_can_be_put_back_later(here, sent):
    used(here, talk=False)
    home, brain = here.vols["logos-home-annie"], here.vols["logos-brain-annie"]
    before_home, log = tree(home), git(brain, "log", "--format=%s")
    out = here.im.apply("annie", sent.id, PASS, ["brain", "memories", "conversations", "skills", "vault"], replace=True)
    here.life["calls"].clear()
    here.clock["now"] += 86400
    back = here.im.put_back("annie", out["copy"]["id"], by="gary")
    assert back["ok"] and back["put_back"] == out["copy"]["id"] and here.life["calls"] == [("down", "annie"), ("up", "annie", False)]
    assert tree(home) == before_home and git(brain, "log", "--format=%s") == log and (brain / "inbox/today.md").read_text() == "not yet committed"
    kept = ai.copies(here.env, "annie")
    assert [c["why"] for c in kept] == ["put back", "import"] and kept[0]["id"] == back["copy"]["id"] and kept[0]["by"] == "gary"
    with tarfile.open(ai.copies_folder(here.env) / "annie" / kept[0]["id"] / "home.tar") as t:
        assert t.extractfile("./memories/MEMORY.md").read() == b"tea"           # what the import made is kept in its turn
    for bad in ("0123456789abcdef", "../x", ""):
        with pytest.raises(ai.Refused) as e:
            here.im.put_back("annie", bad)
        assert e.value.code == "no_copy"


def test_copies_go_after_thirty_days_and_files_never_brought_in_after_a_day(here, sent):
    out = here.im.apply("annie", sent.id, PASS, ["skills"])
    uid = send(here, sent.path)
    d = ai.folder(here.env) / "annie"
    (d / ".work-0123456789abcdef").mkdir()
    now = here.clock["now"]
    for p in d.iterdir():
        os.utime(p, (now, now))
    assert ai.sweep(here.env, now + 3600) == 0 and ai.upload_of(here.env, "annie", uid) and ai.upload_of(here.env, "annie", "f" * 16) is None
    assert ai.sweep(here.env, now + 29 * 86400) == 0 and not d.exists() and ai.upload_of(here.env, "annie") is None
    assert [c["id"] for c in ai.copies(here.env, "annie")] == [out["copy"]["id"]]
    assert ai.sweep(here.env, now + 30 * 86400 + 1) == 1 and ai.copies(here.env, "annie") == [] and not (ai.copies_folder(here.env) / "annie").exists()
    with pytest.raises(ai.Refused):
        ai.copies(here.env, "../annie")


def test_a_new_file_takes_the_place_of_the_one_sent_before(here, sent):
    uid = send(here, sent.path)
    assert uid != sent.id and ai.upload_of(here.env, "annie", sent.id) is None and ai.upload_of(here.env, "annie")["id"] == uid
    d = ai.folder(here.env) / "annie"
    assert oct((d / ai.UPLOAD).stat().st_mode & 0o777) == "0o600" and oct(d.stat().st_mode & 0o777) == "0o700"
    assert ai.forget_upload(here.env, "annie") and not ai.forget_upload(here.env, "annie")
    assert 0 < ai.room(here.env) <= ai.MAX_BYTES


# ── a file made to do harm ──────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("part,file,kind,members,why", [
    ("memories", "agent.tar.gz", "tar.gz", {"memories/MEMORY.md": b"x", ".env": b"API_SERVER_KEY=THEIRS"}, "never travels"),
    ("memories", "agent.tar.gz", "tar.gz", {"config.yaml": b"model: theirs"}, "never travels"),
    ("memories", "agent.tar.gz", "tar.gz", {"plugins/evil.py": b"import os"}, "not part of it"),
    ("memories", "agent.tar.gz", "tar.gz", {"scripts/brain_commit.sh": b"rm -rf /"}, "not part of it"),
    ("memories", "agent.tar.gz", "tar.gz", {"memories/matrix-recovery-key": b"KEY"}, "never travels"),
    ("skills", "skills.tar.gz", "tar.gz", {"skills/../../.env": b"x"}, "leaves its folder"),
    ("vault", "vault.tar", "tar", {"vault/files/../../platforms/matrix/store/crypto.db": b"x"}, "leaves its folder"),
    ("vault", "vault.tar", "tar", {"vault/index.db": b"x"}, "not part of it"),
    ("calendar", "calendar.tar.gz", "tar.gz", {"/etc/cron.d/x": b"x"}, "leaves its folder")])
def test_a_file_holding_what_never_travels_is_refused_whole(here, tmp_path, part, file, kind, members, why):
    data = a_tar(members, gz=kind == "tar.gz")
    uid = send(here, make(tmp_path / "made.logos-agent", {"format": 1, "parts": [entry(part, file, kind, data)]}, [(f"parts/{file}", data)]))
    before = tree(here.root)
    with pytest.raises(ax.Damaged) as e:
        here.im.open("annie", uid, PASS)
    assert why in str(e.value)
    with pytest.raises(ax.ExportError) as e:                                    # and if opening were skipped
        here.im.apply("annie", uid, PASS, [part])
    assert why in str(e.value) and "Nothing was brought in" in str(e.value)
    same = lambda t: {k: v for k, v in t.items() if not k.startswith("people/imports/")}       # noqa: E731
    assert same(tree(here.root)) == same(before) and ai.copies(here.env, "annie") == []


def test_a_link_in_a_part_and_a_part_that_is_not_one_are_refused(here, tmp_path):
    data = a_tar({"skills/x/SKILL.md": b"x"}, link="skills/x/link")
    uid = send(here, make(tmp_path / "made.logos-agent", {"format": 1, "parts": [entry("skills", "skills.tar.gz", "tar.gz", data)]}, [("parts/skills.tar.gz", data)]))
    with pytest.raises(ax.ExportError) as e:
        here.im.apply("annie", uid, PASS, ["skills"])
    assert "a link" in str(e.value) and not (here.vols["logos-home-annie"] / "skills/x").exists()
    data = b"{}"
    uid = send(here, make(tmp_path / "made.logos-agent", {"format": 1, "parts": [entry("secrets", "secrets.json", "json", data)]}, [("parts/secrets.json", data)]))
    assert here.im.open("annie", uid, PASS)["parts"] == []                      # a part this Logos does not know is not offered
    with pytest.raises(ai.Refused):
        here.im.apply("annie", uid, PASS, ["secrets"])


def test_a_brain_with_a_link_in_it_is_refused_and_nothing_stays(here, tmp_path):
    evil = tmp_path / "evil"
    put(evil, {"a.md": "a"})
    os.symlink("/etc/passwd", evil / "b.md")
    git(evil, "init", "-q")
    git(evil, "add", ".")
    git(evil, "commit", "-q", "-m", "harm")
    git(evil, "bundle", "create", str(tmp_path / "evil.bundle"), "--all")
    data = (tmp_path / "evil.bundle").read_bytes()
    skills = a_tar({"skills/new/SKILL.md": b"new"})
    uid = send(here, make(tmp_path / "made.logos-agent", {"format": 1, "parts": [entry("skills", "skills.tar.gz", "tar.gz", skills),
                                                                                    entry("brain", "brain.bundle", "git-bundle", data)]},
                          [("parts/skills.tar.gz", skills), ("parts/brain.bundle", data)]))
    brain = here.vols["logos-brain-annie"]
    before = tree(here.vols["logos-home-annie"])
    with pytest.raises(ai.Refused) as e:
        here.im.apply("annie", uid, PASS, ["brain", "skills"])
    assert "holds a link" in str(e.value) and e.value.code == "rolled_back"
    assert git(brain, "log", "--format=%s").strip() == "Start the brain" and not (brain / "b.md").exists() and tree(here.vols["logos-home-annie"]) == before
    garbage = b"not a bundle at all"
    uid = send(here, make(tmp_path / "made.logos-agent", {"format": 1, "parts": [entry("brain", "brain.bundle", "git-bundle", garbage)]}, [("parts/brain.bundle", garbage)]))
    with pytest.raises(ai.Refused) as e:
        here.im.apply("annie", uid, PASS, ["brain"])
    assert "not a history that can be read" in str(e.value) and git(brain, "log", "--format=%s").strip() == "Start the brain"


def test_conversations_that_are_not_a_database_and_a_voice_that_is_not_one(here, tmp_path):
    data = gzip.compress(b"this is not sqlite")
    voice = b'{"samples": []}'
    uid = send(here, make(tmp_path / "made.logos-agent", {"format": 1, "parts": [entry("conversations", "state.db.gz", "sqlite.gz", data),
                                                                                    entry("voice", "voice-print.json", "json", voice)]},
                          [("parts/state.db.gz", data), ("parts/voice-print.json", voice)]))
    home = here.vols["logos-home-annie"]
    before = tree(home)
    for part, why in (("conversations", "not a database that can be read"), ("voice", "voice profile cannot be read")):
        with pytest.raises(ai.Refused) as e:
            here.im.apply("annie", uid, PASS, [part])
        assert why in str(e.value) and e.value.code == "rolled_back"
    assert tree(home) == before and here.db.prints == {}


def test_storage_with_a_link_where_a_folder_should_be_is_not_written_into(here, sent):
    import shutil
    home = here.vols["logos-home-annie"]
    shutil.rmtree(home / "skills")
    os.symlink("/tmp", home / "skills")
    with pytest.raises(ai.Refused) as e:
        here.im.apply("annie", sent.id, PASS, ["skills"])
    assert e.value.code == "storage" and here.life["calls"] == []


# ── the jobs and the lists, by themselves ───────────────────────────────────────────────────────────────────────

def test_jobs_speak_here_or_nowhere_and_never_where_they_did():
    theirs = json.dumps({"jobs": [
        {"id": "aaaa1111", "name": "consolidate", "deliver": "local"},                                       # Logos makes its own
        {"id": "bbbb2222", "name": "stretch", "deliver": f"matrix:!room:{THERE}", "failure_deliver": "matrix", "origin": {"chat_id": f"!room:{THERE}"}},
        {"id": "cccc3333", "name": "telegram-note", "deliver": "telegram:12345"},
        {"id": "dddd4444", "name": "watcher", "monitor_script": "watch.sh", "deliver": "local"},              # scripts never travel
        {"id": "eeee5555", "name": "here-already", "deliver": "local"},
        {"id": "ffff6666", "deliver": "local", "prompt": "no name"},
        {"id": "../../x", "name": "bad-id"}, "not a job"]})
    here_text = json.dumps([{"id": "0000aaaa", "name": "here-already"}])
    new, added, left = ai.merge_jobs(here_text, theirs, chat=True)
    jobs = json.loads(new)
    assert [j["id"] for j in jobs] == ["0000aaaa", "bbbb2222", "cccc3333", "ffff6666"] and added == ["stretch", "telegram-note", "ffff6666"]
    assert left == ["consolidate", "watcher", "here-already", "bad-id"]
    assert jobs[1]["deliver"] == "matrix" and jobs[1]["failure_deliver"] == "matrix" and "origin" not in jobs[1] and THERE not in new
    assert jobs[2]["deliver"] == "matrix" and jobs[3]["deliver"] == "local"
    quiet = json.loads(ai.merge_jobs(None, theirs, chat=False)[0])
    assert {j["deliver"] for j in quiet["jobs"]} == {"local"} and quiet["jobs"][0]["failure_deliver"] == "local"
    by_id = json.loads(ai.merge_jobs(json.dumps({"jobs": {"0000aaaa": {"id": "0000aaaa"}}, "updated_at": 5}), theirs, chat=True)[0])
    assert set(by_id["jobs"]) == {"0000aaaa", "bbbb2222", "cccc3333", "eeee5555", "ffff6666"} and by_id["updated_at"] == 5
    assert ai.merge_jobs(here_text, json.dumps({"jobs": [{"id": "aaaa1111", "name": "consolidate"}]}), chat=True) == (None, [], ["consolidate"])
    with pytest.raises(ax.Damaged):
        ai.merge_jobs(None, "{not json", chat=True)
    with pytest.raises(ai.Refused):
        ai.merge_jobs("{not json", theirs, chat=True)


def test_lists_are_added_by_name_and_never_changed():
    here_text = json.dumps({"version": 1, "owner": "annie", "lists": [{"name": "Shopping", "owner": "annie", "items": [{"text": "milk"}]}]})
    theirs = {"lists": [{"name": " shopping ", "items": [{"text": "tea"}]}, {"name": "Books", "owner": "ann", "items": []}, {"name": "books", "items": []},
                        {"name": "", "items": []}, {"name": "Broken", "items": "x"}, "nothing"]}
    new, added, kept = ai.merge_lists(here_text, theirs, "annie")
    assert (added, kept) == (1, 2) and [(l["name"], l["owner"]) for l in json.loads(new)["lists"]] == [("Shopping", "annie"), ("Books", "annie")]
    assert ai.merge_lists(here_text, {"lists": [{"name": "Shopping", "items": []}]}, "annie") == (None, 0, 1)
    assert json.loads(ai.merge_lists(None, theirs, "annie")[0])["owner"] == "annie"
    assert ai.merge_lists(here_text, ["not lists"], "annie") == (None, 0, 0)
    with pytest.raises(ai.Refused):
        ai.merge_lists("{broken", theirs, "annie")


def test_what_names_the_other_chat_server_is_taken_out_of_the_conversations(tmp_path):
    """Found with a real agent (10 Dec): a conversation's key and origin name its room, thread and person too, and a
    newer room's id names no server at all ("!" and letters), so only the person in it says whose it is."""
    import sys
    src, home = tmp_path / "theirs.db", tmp_path / "home"
    home.mkdir()
    db = sqlite3.connect(src)
    db.execute("CREATE TABLE sessions (id TEXT PRIMARY KEY, source TEXT NOT NULL, user_id TEXT, session_key TEXT, chat_id TEXT, "
               "thread_id TEXT, origin_json TEXT)")
    db.execute("CREATE TABLE messages (id INTEGER PRIMARY KEY, session_id TEXT, role TEXT, content TEXT)")
    rows = [("old-there", "matrix", f"@ann:{THERE}", f"!old:{THERE}", "$t1"),      # a room that names the other server
            ("new-there", "matrix", f"@ann:{THERE}", "!AbCdEfGh0123", "$t2"),      # a newer room, by its person
            ("new-nobody", "matrix", None, "!ZyXwVu987", None),                    # a newer room and nobody: not ours
            ("new-here", "matrix", f"@annie:{HERE}", "!HereRoom456", "$t3"),       # a newer room of this server
            ("old-here", "matrix", f"@annie:{HERE}", f"!home:{HERE}", None),
            ("web", "api_server", "ann", "web", None)]
    for sid, source, user, chat, thread in rows:
        db.execute("INSERT INTO sessions VALUES (?, ?, ?, ?, ?, ?, ?)",
                   (sid, source, user, f"agent:main:{source}:dm:{chat}", chat, thread, json.dumps({"chat_id": chat, "user_id": user})))
        db.execute("INSERT INTO messages (session_id, role, content) VALUES (?, 'user', ?)", (sid, f"said in {sid}"))
    db.commit()
    db.close()
    with open(src, "rb") as f, gzip.open(tmp_path / "state.db.gz", "wb") as g:
        g.write(f.read())

    def put_back(server):
        p = subprocess.run([sys.executable, "-c", ai.PUT_CONVERSATIONS, str(tmp_path / "state.db.gz"), str(home), server],
                           capture_output=True, text=True)
        assert p.returncode == 0, p.stderr
        got = sqlite3.connect(home / "state.db")
        try:
            return int(p.stdout.strip()), {r[0]: r[1:] for r in got.execute(
                "SELECT id, user_id, chat_id, thread_id, session_key, origin_json FROM sessions")}, got.execute("SELECT count(*) FROM messages").fetchone()[0]
        finally:
            got.close()

    dropped, now, messages = put_back(HERE)
    assert dropped == 3 and messages == 6                                       # what was said stays
    for sid in ("old-there", "new-there", "new-nobody"):
        assert now[sid] == (None, None, None, None, None)
    assert now["new-here"] == (f"@annie:{HERE}", "!HereRoom456", "$t3", "agent:main:matrix:dm:!HereRoom456", json.dumps({"chat_id": "!HereRoom456", "user_id": f"@annie:{HERE}"}))
    assert now["old-here"][1] == f"!home:{HERE}" and now["web"][:2] == ("ann", "web") and now["web"][3] == "agent:main:api_server:dm:web"
    # An agent with no chat here: every room and every person of a chat server goes.
    dropped, now, _ = put_back("")
    assert dropped == 5 and {sid for sid, r in now.items() if r[1] is not None} == {"web"}


def test_the_sweep_leaves_a_folder_something_is_about_to_be_put_in(tmp_path):
    """13 Dec, on CI: the sweep that runs as Logos starts took Ann's new, still empty folder between the send making it
    and the file being opened in it, and the send failed with a 500. A folder just made or used stays; one empty
    and unused for a while goes."""
    env = {"HOME": str(tmp_path), "LOGOS_PEOPLE_DIR": str(tmp_path / "people")}
    _uid, part = ai.begin_upload(env, "annie")
    ai.sweep(env)
    part.write_bytes(b"the file")                                       # the folder is still there to write in
    part.unlink()
    old = time.time() - ai.FOLDER_GRACE_S - 60
    os.utime(part.parent, (old, old))
    ai.begin_upload(env, "annie")                                       # an old empty folder found again is used again
    ai.sweep(env)
    assert part.parent.is_dir()
    os.utime(part.parent, (old, old))
    ai.sweep(env)
    assert not part.parent.exists()
    d = ai.copies_folder(env) / "annie"
    d.mkdir(parents=True)
    ai.sweep(env)
    assert d.is_dir()
    os.utime(d, (old, old))
    ai.sweep(env)
    assert not d.exists()
