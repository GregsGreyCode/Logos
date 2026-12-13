"""An agent as one encrypted file (gateway/agent_export.py, 7 Dec): the encryption reads back only what was written,
with the passphrase it was written with; the file holds what travels and nothing that never does, even when that
is lying in the volumes; and it is read back part by part, as an import will read it.

The helper container's script is run here for real (sh, tar, git, python3's sqlite3), with the volumes as folders."""
import io
import json
import os
import sqlite3
import struct
import subprocess
import tarfile
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from gateway import agent_export as ax

N = 1 << 10                 # a quick scrypt for the tests
PASS = "correct horse battery staple"


# ── the encryption ───────────────────────────────────────────────────────────────────────────────────────────────

def seal(data: bytes, passphrase: str = PASS) -> bytes:
    out = io.BytesIO()
    s = ax.Sealer(out, passphrase, n=N)
    for i in range(0, len(data), 300_000):          # written in odd pieces, as tar writes
        s.write(data[i:i + 300_000])
    s.close()
    return out.getvalue()


def unseal(blob: bytes, passphrase: str = PASS) -> bytes:
    return io.BufferedReader(ax.Opener(io.BytesIO(blob), passphrase)).read()


def pieces(blob: bytes):
    """(the header, [each piece as written, with its length])."""
    head = len(ax.MAGIC) + 3 + struct.unpack(">H", blob[len(ax.MAGIC) + 1:len(ax.MAGIC) + 3])[0]
    out, at = [], head
    while at < len(blob):
        size = struct.unpack(">I", blob[at:at + 4])[0]
        out.append(blob[at:at + 4 + size])
        at += 4 + size
    return blob[:head], out


@pytest.mark.parametrize("size", [0, 1, ax.CHUNK - 1, ax.CHUNK, ax.CHUNK + 1, 3 * ax.CHUNK + 5])
def test_what_was_written_is_read_back(size):
    data = os.urandom(size)
    blob = seal(data)
    assert unseal(blob) == data and data[:64] not in blob[64:] or size < 64
    head, ps = pieces(blob)
    assert len(ps) == 1 + max(1, -(-size // ax.CHUNK)) and blob.startswith(ax.MAGIC + b"\x01")


def test_a_wrong_passphrase_opens_nothing():
    with pytest.raises(ax.WrongPassphrase):
        unseal(seal(b"hello" * 1000), "another passphrase")


def test_a_changed_byte_is_noticed_wherever_it_is():
    blob = seal(os.urandom(2 * ax.CHUNK + 10))
    head, ps = pieces(blob)
    first = bytearray(blob)
    first[len(head) + 10] ^= 1                                  # in the first, empty piece: as a wrong passphrase
    with pytest.raises(ax.WrongPassphrase):
        unseal(bytes(first))
    later = bytearray(blob)
    later[len(head) + len(ps[0]) + 40] ^= 1                     # in a later one
    with pytest.raises(ax.Damaged):
        unseal(bytes(later))
    header = bytearray(blob)
    header[len(ax.MAGIC) + 3 + 5] ^= 1                          # the header is bound to every piece
    with pytest.raises(ax.ExportError):
        unseal(bytes(header))


def test_a_file_cut_short_is_noticed():
    blob = seal(os.urandom(2 * ax.CHUNK + 10))
    head, ps = pieces(blob)
    with pytest.raises(ax.Damaged):
        unseal(head + ps[0] + ps[1])                            # at the end of a piece: no last piece
    with pytest.raises(ax.Damaged):
        unseal(blob[:-7])                                       # in the middle of one
    with pytest.raises(ax.Damaged):
        unseal(head)                                            # nothing at all
    with pytest.raises(ax.Damaged):
        unseal(blob + b"more")                                  # something after the last


def test_pieces_in_another_order_are_noticed():
    head, ps = pieces(seal(os.urandom(3 * ax.CHUNK + 10)))
    with pytest.raises(ax.Damaged):
        unseal(head + ps[0] + ps[2] + ps[1] + ps[3])
    with pytest.raises(ax.Damaged):
        unseal(head + ps[0] + ps[1] + ps[1] + ps[2] + ps[3])


def test_another_format_or_a_greedy_header_is_refused():
    blob = seal(b"x")
    with pytest.raises(ax.UnknownFormat):
        unseal(b"NOTLOGOS" + blob[8:])
    with pytest.raises(ax.UnknownFormat):
        unseal(blob[:8] + b"\x02" + blob[9:])
    header = json.dumps({"kdf": "scrypt", "n": 1 << 30, "r": 8, "p": 1, "salt": "AAAAAAAAAAAAAAAAAAAAAA==", "chunk": ax.CHUNK}).encode()
    with pytest.raises(ax.Damaged):                             # asks for a gigabyte of work: never derived
        unseal(ax.MAGIC + b"\x01" + struct.pack(">H", len(header)) + header + b"\x00\x00\x00\x10" + b"0" * 16)


# ── a whole export, with the volumes as folders ─────────────────────────────────────────────────────────────────

class Runner:
    """Docker, played by this machine: a volume is a folder, and a helper container's script is run with its mount
    points turned into those folders."""

    def __init__(self, vols):
        self.vols, self.calls = vols, []

    def run(self, argv, *, input=None, text=True):
        argv = list(argv)
        self.calls.append(argv)
        if argv[:3] == ["docker", "volume", "inspect"]:
            return SimpleNamespace(returncode=0 if argv[3] in self.vols else 1, stdout="", stderr="")
        assert argv[:2] == ["docker", "run"] and "--network" in argv and argv[argv.index("--network") + 1] == "none"
        mounts = {}
        for i, a in enumerate(argv):
            if a == "-v":
                src, dst = argv[i + 1].split(":")[:2]
                mounts[dst] = str(self.vols[src]) if src in self.vols else src
        c = argv.index("-c")
        script = argv[c + 1]
        for dst in sorted(mounts, key=len, reverse=True):
            script = script.replace(dst, mounts[dst])
        p = subprocess.run(["sh", "-c", script, *argv[c + 2:]], capture_output=True, text=True)
        return SimpleNamespace(returncode=p.returncode, stdout=p.stdout, stderr=p.stderr)


class Db:
    def __init__(self):
        self.prints = {"ann": {"samples": [[0.1, 0.2]], "threshold": 0.5}, "bob": {"samples": [[0.9]], "threshold": 0.5}}

    def get_voice_prints(self):
        return self.prints

    def get_user_by_username(self, name):
        return {"username": name, "display_name": name.title()}


def put(root: Path, files: dict) -> None:
    for name, text in files.items():
        p = root / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(text if isinstance(text, bytes) else text.encode())


ANN = {"name": "ann", "display_name": "Juno", "owners": ["ann"], "soul": "souls/general/soul.md",
       "digest": {"enabled": True, "day": 0, "time": "18:00"}, "model": {"name": "secret-model"}, "image": "img",
       "policy": "p.yaml", "budget": {"daily": 5}, "person": {"username": "ann", "matrix_id": "@ann:home.test"},
       "matrix": {"enabled": True, "allowed_users": ["@ann:home.test"], "home_room": "!r:home.test"},
       "calendar": {"enabled": True, "person": "ann"}, "mail": {"enabled": True, "person": "ann"}}
HOUSE = {"name": "household", "owners": ["ann", "bob"], "role": "household"}


@pytest.fixture
def world(tmp_path):
    git = lambda *a: subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.org", *a],   # noqa: E731
                                    cwd=tmp_path / "brain", check=True, capture_output=True)
    put(tmp_path / "brain", {"about-me.md": "Ann likes tea.", "people/ann.md": "Ann"})
    git("init", "-q")
    git("add", ".")
    git("commit", "-q", "-m", "first")
    home = tmp_path / "home-vol"
    put(home, {"memories/MEMORY.md": "tea", "cron/jobs.json": "[]", "cron/.last_runs.json": "{}",
               "skills/tea/SKILL.md": "brew", "skills/tea/scripts/brew.sh": "echo",
               "vault/files/ab/photo.jpg": b"\xff\xd8photo", "vault/meta/ab.json": "{}",
               "vault/index.db": "index", "vault/thumbs/ab.jpg": "thumb", "vault/graveyard/old.jpg": "gone",
               # what never travels
               ".env": "API_SERVER_KEY=SECRET-ENV", "config.yaml": "token: SECRET-CONFIG",
               "matrix-recovery-key": "SECRET-RECOVERY", "platforms/matrix/store/crypto.db": "SECRET-CRYPTO",
               "plugins/p.py": "SECRET-PLUGIN", "scripts/s.sh": "SECRET-SCRIPT", "logos-name.json": "{}"})
    db = sqlite3.connect(home / "state.db")
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("CREATE TABLE messages (text TEXT)")
    db.execute("INSERT INTO messages VALUES ('good morning Ann')")
    db.commit()
    cal = tmp_path / "cal"
    put(cal, {"collections/collection-root/ann/personal/e1.ics": "BEGIN:VCALENDAR ann dentist",
              "collections/collection-root/ann/personal/.Radicale.props": "{}",
              "collections/collection-root/ann/personal/.Radicale.cache/x": "cache",
              "collections/collection-root/household/calendar/h1.ics": "BEGIN:VCALENDAR household SECRET-SHARED",
              "collections/collection-root/bob/personal/b1.ics": "BEGIN:VCALENDAR bob SECRET-BOB",
              "etc/service-password": "SECRET-SERVICE", "etc/users": "ann:$2b$hash"})
    os.symlink("../household/calendar", cal / "collections/collection-root/ann/household")
    lists = tmp_path / "lists"
    put(lists, {"ann.json": '{"lists": ["ann shopping"]}', "bob.json": '{"lists": ["SECRET-BOB-LIST"]}'})
    env = {"HOME": str(tmp_path / "h"), "XDG_CONFIG_HOME": str(tmp_path / "config"), "LOGOS_PEOPLE_DIR": str(tmp_path / "people")}
    put(tmp_path / "config" / "logos" / "mail", {"ann/0123abcd.json": '{"kind": "gmail", "app_password": "MAIL-LOGIN"}',
                                                    "bob/89abcdef.json": '{"app_password": "SECRET-BOB-MAIL"}',
                                                    "outlook-app.json": '{"client_id": "SECRET-APP"}'})
    repo = tmp_path / "repo"
    put(repo, {"pyproject.toml": 'name = "logos"\nversion = "1.0.20"\n',
               "infra/agent-image/Dockerfile": "FROM nousresearch/hermes-agent:v0.23.1@sha256:abc\n"})
    vols = {"logos-home-ann": home, "logos-brain-ann": tmp_path / "brain", "logos-calendar": cal, "logos-lists": lists}
    defs = {"ann": ANN, "household": HOUSE}
    rt = SimpleNamespace(env=env, runner=Runner(vols), repo=repo, defined=lambda: list(defs), load=lambda n: dict(defs[n]))
    clock = {"now": 1_800_000_000.0}
    ex = ax.Exporter(rt, Db(), now=lambda: clock["now"], scrypt_n=N)
    return SimpleNamespace(ex=ex, rt=rt, env=env, vols=vols, defs=defs, clock=clock, tmp=tmp_path)


def unpack(path: Path, passphrase: str = PASS) -> dict:
    """Every part of an export: {name: bytes}, and for a tar part {name: {member: bytes}}."""
    out = {}
    for entry, src in ax.Reader(path, passphrase).parts():
        data = b""
        while True:
            piece = src.read(1 << 16)
            if not piece:
                break
            data += piece
        if entry["kind"] in ("tar", "tar.gz"):
            with tarfile.open(fileobj=io.BytesIO(data)) as t:
                out[entry["name"]] = {m.name: (t.extractfile(m).read() if m.isfile() else None) for m in t}
        else:
            out[entry["name"]] = data
    return out


def test_an_export_holds_what_travels(world):
    steps = []
    meta = world.ex.build("ann", PASS, by="gary", progress=steps.append)
    path = ax.file_of(world.env, "ann", meta["id"])
    assert path and oct(path.stat().st_mode & 0o777) == "0o600" and oct(path.parent.stat().st_mode & 0o777) == "0o700"
    assert steps[0].startswith("Copying") and steps[-1] == "Reading the file back"
    m = ax.Reader(path, PASS).verify()
    assert m["format"] == 1 and m["logos"] == "1.0.20" and m["agent_image"] == "nousresearch/hermes-agent:v0.23.1"
    assert (m["username"], m["display_name"], m["agent_display_name"], m["exported_by"], m["created"]) == ("ann", "Ann", "Juno", "gary", 1_800_000_000)
    names = [p["name"] for p in m["parts"]]
    assert names == ["definition", "brain", "memories", "conversations", "skills", "vault", "calendar", "lists", "voice", "mail"]
    assert [p["name"] for p in m["parts"] if p.get("credential")] == ["mail"]
    assert all(p["bytes"] > 0 and len(p["sha256"]) == 64 for p in m["parts"])
    got = unpack(path)
    assert json.loads(got["definition"]) == {"display_name": "Juno", "soul": "souls/general/soul.md",
                                              "digest": {"enabled": True, "day": 0, "time": "18:00"},
                                              "had": {"matrix": True, "calendar": True, "mail": True}}
    assert set(n for n, v in got["memories"].items() if v is not None) == {"memories/MEMORY.md", "cron/jobs.json"}
    assert set(n for n, v in got["vault"].items() if v is not None) == {"vault/files/ab/photo.jpg", "vault/meta/ab.json"}
    assert got["skills"]["skills/tea/scripts/brew.sh"] == b"echo"              # a skill's own scripts are the skill
    assert {n.lstrip("./") for n, v in got["calendar"].items() if v is not None} == {"personal/e1.ics", "personal/.Radicale.props"}
    assert json.loads(got["lists"]) == {"lists": ["ann shopping"]} and json.loads(got["voice"])["samples"] == [[0.1, 0.2]]
    assert list(got["mail"]) == ["0123abcd.json"] and b"MAIL-LOGIN" in got["mail"]["0123abcd.json"]
    # The brain is a git bundle with its history; the conversations a database that opens.
    (world.tmp / "b.bundle").write_bytes(got["brain"])
    assert "first" in subprocess.run(["git", "clone", "-q", str(world.tmp / "b.bundle"), str(world.tmp / "clone")], capture_output=True, text=True).stderr + \
        subprocess.run(["git", "-C", str(world.tmp / "clone"), "log", "--format=%s"], capture_output=True, text=True).stdout
    import gzip
    (world.tmp / "s.db").write_bytes(gzip.decompress(got["conversations"]))
    assert sqlite3.connect(world.tmp / "s.db").execute("SELECT text FROM messages").fetchall() == [("good morning Ann",)]
    assert not list(path.parent.glob(".work-*")) and not list(path.parent.glob("*.part"))


def test_nothing_that_never_travels_is_in_it(world):
    meta = world.ex.build("ann", PASS)
    path = ax.file_of(world.env, "ann", meta["id"])
    got = unpack(path)
    everything = b""
    for name, value in got.items():
        if isinstance(value, dict):
            everything += b"".join(n.encode() + b"\n" + (v or b"") for n, v in value.items())
        else:
            everything += value if name != "conversations" else b""
    (world.tmp / "clone").mkdir()
    (world.tmp / "b.bundle").write_bytes(got["brain"])
    for secret in (b"SECRET-ENV", b"SECRET-CONFIG", b"SECRET-RECOVERY", b"SECRET-CRYPTO", b"SECRET-PLUGIN", b"SECRET-SCRIPT",
                   b"SECRET-SHARED", b"SECRET-BOB", b"SECRET-SERVICE", b"SECRET-APP", b"index", b"thumb", b"cache"):
        assert secret not in everything, secret
    members = [n for v in got.values() if isinstance(v, dict) for n in v]
    assert not any(b in ax.FORBIDDEN_NAMES for n in members for b in n.split("/"))
    assert not any(n.startswith(("plugins", "scripts", "platforms", "vault/index", "vault/thumbs", "vault/graveyard")) for n in members)
    assert PASS.encode() not in path.read_bytes() and b"Ann likes tea" not in path.read_bytes()      # and it is encrypted
    assert PASS not in (path.parent / f"{meta['id']}.json").read_text()


@pytest.mark.parametrize("part,kind,name,why", [
    ("memories", "tar.gz", ".env", "never travels"), ("memories", "tar.gz", "memories/matrix-recovery-key", "never travels"),
    ("memories", "tar.gz", "platforms/matrix/store/x", "not part of it"), ("vault", "tar", "vault/index.db", "not part of it"),
    ("skills", "tar.gz", "../outside", "leaves its folder"), ("calendar", "tar.gz", "/etc/passwd", "leaves its folder"),
    ("mail", "tar", "a/crypto.db", "never travels"), ("skills", "tar.gz", "skills/x/secrets.env", "never travels")])
def test_a_part_holding_what_it_should_not_is_refused(part, kind, name, why):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz" if kind == "tar.gz" else "w") as t:
        info = tarfile.TarInfo(name)
        info.size = 1
        t.addfile(info, io.BytesIO(b"x"))
    buf.seek(0)
    with pytest.raises(ax.Damaged) as e:
        ax.check_tar(part, kind, buf)
    assert why in str(e.value)


def test_a_link_in_a_part_is_refused():
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as t:
        info = tarfile.TarInfo("vault/files/x")
        info.type, info.linkname = tarfile.SYMTYPE, "/etc/passwd"
        t.addfile(info)
    buf.seek(0)
    with pytest.raises(ax.Damaged):
        ax.check_tar("vault", "tar", buf)


def test_the_copy_is_refused_if_the_helper_brought_back_more(world, monkeypatch):
    # Whatever the helper's script did, what it brought back is read before it is packed.
    monkeypatch.setattr(ax, "_script", lambda person, c, l: "cd /x-home && tar -czf /x-out/agent.tar.gz .env memories "
                                                            "&& git -C /x-brain bundle create /x-out/brain.bundle --all")
    with pytest.raises(ax.Damaged):
        world.ex.build("ann", PASS)
    assert not list((ax.folder(world.env) / "ann").glob("*"))                   # nothing left behind


def test_reading_it_back_part_by_part(world):
    meta = world.ex.build("ann", PASS)
    path = ax.file_of(world.env, "ann", meta["id"])
    r = ax.Reader(path, PASS)
    entry = r.extract("lists", world.tmp / "lists.out")
    assert entry["kind"] == "json" and json.loads((world.tmp / "lists.out").read_text()) == {"lists": ["ann shopping"]}
    assert oct((world.tmp / "lists.out").stat().st_mode & 0o777) == "0o600"
    with pytest.raises(ax.ExportError):
        r.extract("nothing", world.tmp / "n.out")
    with pytest.raises(ax.WrongPassphrase):
        ax.Reader(path, "not the passphrase").manifest()
    blob = bytearray(path.read_bytes())
    blob[len(blob) // 2] ^= 1
    bad = world.tmp / "bad.logos-agent"
    bad.write_bytes(bytes(blob))
    with pytest.raises(ax.Damaged):
        ax.Reader(bad, PASS).verify()
    with pytest.raises(ax.Damaged):
        ax.Reader(bad, PASS).extract("lists", world.tmp / "l2.out")
    assert not (world.tmp / "l2.out").exists()                                  # a file that fails leaves nothing
    bad.write_bytes(path.read_bytes()[:-100])
    with pytest.raises(ax.Damaged):
        ax.Reader(bad, PASS).verify()


def test_a_file_whose_contents_are_not_its_list_is_refused(world, tmp_path):
    def make(manifest, members):
        p = tmp_path / "made.logos-agent"
        with p.open("wb") as raw:
            s = ax.Sealer(raw, PASS, n=N)
            with tarfile.open(fileobj=s, mode="w|") as t:
                for name, data in [("manifest.json", json.dumps(manifest).encode())] + members:
                    info = tarfile.TarInfo(name)
                    info.size = len(data)
                    t.addfile(info, io.BytesIO(data))
            s.close()
        return ax.Reader(p, PASS)
    import hashlib
    part = lambda data, **k: {"name": "lists", "file": "lists.json", "kind": "json", "bytes": len(data),   # noqa: E731
                              "sha256": hashlib.sha256(data).hexdigest(), **k}
    assert make({"format": 1, "parts": [part(b"{}")]}, [("parts/lists.json", b"{}")]).verify()["format"] == 1
    with pytest.raises(ax.UnknownFormat):
        make({"format": 2, "parts": []}, []).verify()
    with pytest.raises(ax.Damaged):                                             # a member the list does not name
        make({"format": 1, "parts": [part(b"{}")]}, [("parts/lists.json", b"{}"), ("parts/extra", b"x")]).verify()
    with pytest.raises(ax.Damaged):                                             # outside parts/
        make({"format": 1, "parts": [part(b"{}")]}, [("../lists.json", b"{}")]).verify()
    with pytest.raises(ax.Damaged):                                             # not what the list says it is
        make({"format": 1, "parts": [part(b"{}", sha256="0" * 64)]}, [("parts/lists.json", b"{}")]).verify()
    with pytest.raises(ax.Damaged):                                             # a part that is not there
        make({"format": 1, "parts": [part(b"{}")]}, []).verify()
    with pytest.raises(ax.Damaged):                                             # no list first
        make({"format": 1, "parts": []}, [])._open if False else ax.Reader(_no_manifest(tmp_path), PASS).verify()


def _no_manifest(tmp_path):
    p = tmp_path / "nolist.logos-agent"
    with p.open("wb") as raw:
        s = ax.Sealer(raw, PASS, n=N)
        with tarfile.open(fileobj=s, mode="w|") as t:
            info = tarfile.TarInfo("parts/lists.json")
            info.size = 2
            t.addfile(info, io.BytesIO(b"{}"))
        s.close()
    return p


def test_who_has_an_agent_to_export(world):
    assert world.ex.agent_of("ann") == "ann" and world.ex.agent_of("Ann") == "ann"
    assert world.ex.agent_of("bob") is None and "no agent of their own" in world.ex.why_not("bob")
    world.defs["bob-helper"] = {"name": "bob-helper", "owners": ["bob"]}        # set up by hand, under another name
    assert world.ex.agent_of("bob") == "bob-helper" and "never been started" in world.ex.why_not("bob")
    with pytest.raises(ax.ExportError):
        world.ex.build("bob", PASS)


def test_a_person_without_the_extras_has_an_export_without_them(world):
    for v in ("logos-calendar", "logos-lists"):
        world.vols.pop(v)
    world.ex.db.prints = {}
    import shutil
    shutil.rmtree(world.tmp / "config")
    for gone in ("vault", "skills", "state.db", "state.db-wal", "state.db-shm"):
        p = world.vols["logos-home-ann"] / gone
        shutil.rmtree(p) if p.is_dir() else p.unlink(missing_ok=True)
    meta = world.ex.build("ann", PASS)
    assert [p["name"] for p in meta["parts"]] == ["definition", "brain", "memories"]


def test_finished_exports_are_listed_deleted_and_swept_after_a_week(world):
    first = world.ex.build("ann", PASS, by="gary")
    world.clock["now"] += 3 * 86400
    second = world.ex.build("ann", PASS, by="ann")
    rows = ax.exports(world.env, "ann")
    assert [r["id"] for r in rows] == [second["id"], first["id"]] and rows[1]["by"] == "gary"
    assert rows[0]["expires"] == rows[0]["created"] + 7 * 86400 and rows[0]["bytes"] > 0
    assert [p["name"] for p in rows[0]["parts"] if p.get("credential")] == ["mail"]
    assert ax.sweep(world.env, world.clock["now"]) == 0
    assert ax.sweep(world.env, first["created"] + 7 * 86400 + 1) == 1
    assert [r["id"] for r in ax.exports(world.env, "ann")] == [second["id"]] and ax.file_of(world.env, "ann", first["id"]) is None
    d = ax.folder(world.env) / "ann"
    (d / ".work-0123456789abcdef").mkdir()
    (d / "0123456789abcdef.logos-agent.part").write_text("half")
    old = world.clock["now"] - 2 * 86400
    for p in (d / ".work-0123456789abcdef", d / "0123456789abcdef.logos-agent.part"):
        os.utime(p, (old, old))
    ax.sweep(world.env, world.clock["now"])
    assert sorted(p.name for p in d.iterdir()) == sorted([f"{second['id']}.json", f"{second['id']}.logos-agent"])
    assert ax.delete(world.env, "ann", second["id"]) and not ax.delete(world.env, "ann", second["id"])
    assert ax.file_of(world.env, "ann", "../../etc/passwd") is None and not ax.delete(world.env, "ann", "../x")
    with pytest.raises(ax.ExportError):
        ax.exports(world.env, "../ann")
    ax.sweep(world.env, time.time())                                    # emptied just now: kept a while
    assert d.is_dir()
    ax.sweep(world.env, time.time() + ax.FOLDER_GRACE_S + 1)            # empty and unused past the grace: goes
    assert not d.exists()


def test_the_sweep_leaves_a_folder_an_export_is_about_to_be_made_in(world, monkeypatch):
    """The same race as the import's (13 Dec): the start-up or hourly sweep ran between an export making Ann's
    (new, still empty) folder and making its work folder in it, took the folder, and the export failed. Here the
    sweep runs at exactly that moment: just after the folder is made and given its mode."""
    d = ax.folder(world.env) / "ann"
    chmod, swept = os.chmod, []

    def chmod_then_sweep(path, mode, *a, **kw):
        chmod(path, mode, *a, **kw)
        if Path(path) == d and not swept:
            swept.append(ax.sweep(world.env))                           # as the sweep does: now = the real time
    monkeypatch.setattr(os, "chmod", chmod_then_sweep)
    meta = world.ex.build("ann", PASS)
    assert swept == [0] and ax.file_of(world.env, "ann", meta["id"]) is not None
