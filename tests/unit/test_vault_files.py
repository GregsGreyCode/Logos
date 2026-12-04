"""F47 phase 3: the Files screen (gateway/vault_files.py), pinning, 90 days then a 30-day graveyard (vault_digest.tidy),
thumbnails, and a file sent again coming back from the graveyard."""
import asyncio
import importlib.util
import io
import json
import shutil
import sqlite3
import tarfile
import types
from pathlib import Path

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from gateway import dashboard_api, vault_files as vf
from tests.unit.test_vault import fake_helper

ROOT = Path(__file__).resolve().parents[2]
NOW = 1_795_400_000
DAY = 86400


def load(path, name, monkeypatch, home):
    monkeypatch.setenv("HERMES_HOME", str(home))
    monkeypatch.delenv("LOGOS_EMBED_URL", raising=False)
    spec = importlib.util.spec_from_file_location(name, ROOT / path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def home(tmp_path):
    (tmp_path / "cache").mkdir()
    return tmp_path


@pytest.fixture
def vault(home, monkeypatch):
    return load("infra/agent-plugins/logos-vault/__init__.py", "logos_vault_files_test", monkeypatch, home)


@pytest.fixture
def digest(home, monkeypatch, vault):
    return load("infra/agent-jobs/vault_digest.py", "vault_digest_files_test", monkeypatch, home)


def keep(vault, home, name, data, mime="application/pdf", at=NOW, mid=None):
    p = home / "cache" / name
    p.write_bytes(data)
    return vault.keep_file(str(p), mime=mime, who="Robin", room="!r", caption="", message_id=mid or "$" + name, now=at, home=str(home))


def meta_of(home, fid):
    return json.loads((home / "vault" / "meta" / f"{fid}.json").read_text())


def with_note(home, m):
    note = home / "brain" / "files" / f"2026-11-01-{m['id'][:8]}.md"
    note.parent.mkdir(parents=True, exist_ok=True)
    note.write_text("# Rota\n")
    meta = meta_of(home, m["id"])
    meta.update(state="done", note=f"brain/files/{note.name}")
    (home / "vault" / "meta" / f"{m['id']}.json").write_text(json.dumps(meta))
    return note


# ── retention in the agent (vault_digest.tidy) ───────────────────────────────────────────────

def test_the_numbers_are_the_same_in_the_agent_and_on_the_screen(digest):
    assert (digest.KEEP_DAYS, digest.GRAVE_DAYS, digest.GONE) == (vf.KEEP_DAYS, vf.GRAVE_DAYS, vf.GONE) == (90, 30, ("deleted", "expired"))


def test_after_90_days_a_file_goes_to_the_graveyard_with_its_note_and_30_days_later_it_is_gone(digest, vault, home):
    m = keep(vault, home, "rota.pdf", b"%PDF rota", at=NOW)
    note = with_note(home, m)
    assert digest.tidy(NOW + 89 * DAY) == {"expired": 0, "removed": 0}
    assert (home / "vault" / m["path"]).exists() and note.exists()
    assert digest.tidy(NOW + 90 * DAY) == {"expired": 1, "removed": 0}
    meta = meta_of(home, m["id"])
    assert meta["state"] == "expired" and meta["state_before"] == "done" and meta["expired_at"] == NOW + 90 * DAY
    assert not (home / "vault" / m["path"]).exists() and (home / "vault" / "graveyard" / Path(m["path"]).name).read_bytes() == b"%PDF rota"
    assert not note.exists() and (home / "vault" / "graveyard" / "notes" / note.name).exists()      # the agent no longer finds it
    assert digest.tidy(NOW + 119 * DAY)["removed"] == 0
    assert digest.tidy(NOW + 120 * DAY)["removed"] == 1
    assert not (home / "vault" / "meta" / f"{m['id']}.json").exists()
    assert not list((home / "vault" / "graveyard").rglob("*.*"))


def test_a_pinned_file_never_expires(digest, vault, home):
    a = keep(vault, home, "a.pdf", b"%PDF a", at=NOW)
    b = keep(vault, home, "b.pdf", b"%PDF b", at=NOW)
    meta = meta_of(home, a["id"]); meta["pinned"] = True
    (home / "vault" / "meta" / f"{a['id']}.json").write_text(json.dumps(meta))
    assert digest.tidy(NOW + 400 * DAY)["expired"] == 1                  # b, at last; a is pinned
    assert meta_of(home, a["id"])["state"] == "new" and meta_of(home, b["id"])["state"] == "expired"


def test_a_file_resent_counts_from_its_last_sending(digest, vault, home):
    b = keep(vault, home, "b.pdf", b"%PDF b", at=NOW)
    keep(vault, home, "b.pdf", b"%PDF b", at=NOW + 60 * DAY, mid="$again")
    assert digest.tidy(NOW + 149 * DAY)["expired"] == 0
    assert digest.tidy(NOW + 150 * DAY)["expired"] == 1
    assert meta_of(home, b["id"])["state"] == "expired"


def test_a_restored_file_gets_its_note_back_and_its_90_days_again(digest, vault, home):
    m = keep(vault, home, "rota.pdf", b"%PDF rota", at=NOW)
    note = with_note(home, m)
    digest.tidy(NOW + 91 * DAY)
    meta = meta_of(home, m["id"])
    new, move = vf.changed_meta(meta, "restore", "robin", NOW + 95 * DAY)      # what the Files screen does
    assert move == "raise" and new["state"] == "done" and new["restored_at"] == NOW + 95 * DAY
    shutil.move(home / "vault" / "graveyard" / Path(m["path"]).name, home / "vault" / m["path"])
    (home / "vault" / "meta" / f"{m['id']}.json").write_text(json.dumps(new))
    assert digest.tidy(NOW + 96 * DAY) == {"expired": 0, "removed": 0}
    assert note.exists()
    assert digest.tidy(NOW + 185 * DAY)["expired"] == 1


def test_a_file_deleted_on_the_screen_leaves_the_brain_and_the_index(digest, vault, home, monkeypatch):
    m = keep(vault, home, "rota.pdf", b"%PDF rota", at=NOW)
    note = with_note(home, m)
    vi = load("infra/agent-plugins/logos-vault/vault_index.py", "vault_index_files_test", monkeypatch, home)
    assert vi.sync(str(home))["added"] == 1
    new, _ = vf.changed_meta(meta_of(home, m["id"]), "delete", "robin", NOW + DAY)
    (home / "vault" / "meta" / f"{m['id']}.json").write_text(json.dumps(new))
    digest.tidy(NOW + 2 * DAY)
    assert not note.exists()
    assert vi.sync(str(home))["removed"] == 1
    assert digest.tidy(NOW + 31 * DAY)["removed"] == 1                   # 30 days after it was deleted


def test_a_pin_or_delete_made_while_a_photo_was_being_read_is_kept(digest, vault, home):
    m = keep(vault, home, "rota.pdf", b"%PDF rota", at=NOW)
    reading = meta_of(home, m["id"])                                       # the digest's copy, minutes long
    on_disk = dict(reading, pinned=True)
    (home / "vault" / "meta" / f"{m['id']}.json").write_text(json.dumps(on_disk))
    reading.update(state="done", note="brain/files/x.md", title="Rota")
    digest.save_progress(reading)
    got = meta_of(home, m["id"])
    assert got["pinned"] is True and got["state"] == "done" and got["title"] == "Rota"
    gone, _ = vf.changed_meta(got, "delete", "robin", NOW)
    (home / "vault" / "meta" / f"{m['id']}.json").write_text(json.dumps(gone))
    reading.update(state="done", digested_at=NOW + 5)
    digest.save_progress(reading)
    got = meta_of(home, m["id"])
    assert got["state"] == "deleted" and got["state_before"] == "done" and got["digested_at"] == NOW + 5


def test_photos_get_a_thumbnail_for_the_screen(digest, vault, home, tmp_path):
    digest.VENV_PYTHON = fake_helper(tmp_path)
    img = keep(vault, home, "photo.png", b"\x89PNG big", "image/png")
    keep(vault, home, "rota.pdf", b"%PDF rota")
    assert digest.thumbs() == 1 and digest.thumbs() == 0
    assert (home / "vault" / "thumbs" / f"{img['id']}.jpg").read_bytes() == b"JPEGDATA"
    digest.VENV_PYTHON = str(tmp_path / "absent")                          # no helper: no thumbnails, no fuss
    keep(vault, home, "photo2.png", b"\x89PNG two", "image/png")
    assert digest.thumbs() == 0
    digest.VENV_PYTHON = fake_helper(tmp_path, fail=True)                  # a picture it cannot open: not tried again
    p2 = keep(vault, home, "photo3.png", b"\x89PNG three", "image/png")
    digest.thumbs()
    assert meta_of(home, p2["id"])["thumb"] == "failed"


def test_a_deleted_file_sent_again_is_kept_again(vault, home):
    m = keep(vault, home, "rota.pdf", b"%PDF rota")
    grave = home / "vault" / "graveyard"
    grave.mkdir()
    shutil.move(home / "vault" / m["path"], grave / Path(m["path"]).name)
    gone, _ = vf.changed_meta(meta_of(home, m["id"]), "delete", "robin", NOW)
    (home / "vault" / "meta" / f"{m['id']}.json").write_text(json.dumps(gone))
    again = keep(vault, home, "rota.pdf", b"%PDF rota", mid="$again")
    assert again["state"] == "new" and "deleted_at" not in again
    assert (home / "vault" / m["path"]).read_bytes() == b"%PDF rota" and not (grave / Path(m["path"]).name).exists()
    assert meta_of(home, m["id"])["state"] == "new"


# ── the screen's view of a file ──────────────────────────────────────────────────────────────

def M(fid="a1b2c3d4e5f6", **kw):
    base = {"id": fid, "name": "Rota.pdf", "mime": "application/pdf", "size": 2048, "kept_at": NOW, "path": f"files/2026/11/{fid}.pdf",
            "from": "Robin", "caption": "the bin rota", "seen": [{"at": NOW, "from": "Robin"}, {"at": NOW + 10, "from": "Alex"}],
            "state": "done", "note": "brain/files/2026-11-01-rota.md", "title": "Bin rota"}
    return {**base, **kw}


def listing_text(*metas, thumbs=()):
    return "".join(f"M\t{json.dumps(m)}\n" for m in metas) + "".join(f"T\t{t}.jpg\n" for t in thumbs)


def test_a_file_on_the_screen_says_who_when_and_when_it_expires():
    got = vf.parse_listing(listing_text(M(), M("bbbbbbbbbbbb", pinned=True, name="p.jpg", mime="image/jpeg",
                                              path="files/2026/11/bbbbbbbbbbbb.jpg")), now=NOW + 10 + 80 * DAY)
    rows = {r["id"]: r for r in got["rows"]}
    r = rows["a1b2c3d4e5f6"]
    assert r["title"] == "Bin rota" and r["from"] == ["Alex", "Robin"] and r["times"] == 2 and r["kind"] == "pdf"
    assert r["sent_at"] == NOW + 10 and r["expires_in_days"] == 10 and not r["deleted"] and r["read"]
    p = rows["bbbbbbbbbbbb"]
    assert p["kind"] == "photo" and p["pinned"] and "expires_in_days" not in p and "expires_at" not in p
    early = vf.parse_listing(listing_text(M()), now=NOW + 10 * DAY)["rows"][0]
    assert "expires_in_days" not in early and early["expires_at"] == NOW + 10 + 90 * DAY      # only within 14 days


def test_a_deleted_file_says_when_it_is_removed_for_good():
    r = vf.parse_listing(listing_text(M(state="deleted", deleted_at=NOW, state_before="done")), now=NOW + 5 * DAY)["rows"][0]
    assert r["deleted"] and r["why"] == "deleted" and r["gone_in_days"] == 25 and "expires_at" not in r
    e = vf.parse_listing(listing_text(M(state="expired", expired_at=NOW)), now=NOW + 29.5 * DAY)["rows"][0]
    assert e["why"] == "expired" and e["gone_in_days"] == 1


def test_only_files_the_vault_plugin_wrote_are_listed():
    bad = [M("cccccccccccc", path="../.env"), M("dddddddddddd", path="files/2026/11/eeeeeeeeeeee.pdf"),
           M("ffffffffffff", path="files/2026/11/ffffffffffff/../../x"), M("not-an-id", path="files/2026/11/not-an-id.pdf")]
    got = vf.parse_listing(listing_text(M(), *bad) + "M\t{broken\nT\t../x.jpg\nT\ta1b2c3d4e5f6.jpg\n", now=NOW)
    assert [r["id"] for r in got["rows"]] == ["a1b2c3d4e5f6"] and got["rows"][0]["thumb"]


def test_pin_unpin_delete_and_restore_change_only_what_they_should():
    pinned, move = vf.changed_meta(M(), "pin", "robin", NOW)
    assert pinned["pinned"] and pinned["pinned_by"] == "robin" and move == ""
    assert "pinned" not in vf.changed_meta(pinned, "unpin", "robin", NOW)[0]
    gone, move = vf.changed_meta(pinned, "delete", "robin", NOW)
    assert move == "bury" and gone["state"] == "deleted" and gone["state_before"] == "done" and "pinned" not in gone
    with pytest.raises(vf.VaultError):
        vf.changed_meta(gone, "pin", "robin", NOW)
    with pytest.raises(vf.VaultError):
        vf.changed_meta(gone, "delete", "robin", NOW)
    back, move = vf.changed_meta(gone, "restore", "robin", NOW + 3)
    assert move == "raise" and back["state"] == "done" and "deleted_at" not in back and back["restored_at"] == NOW + 3
    with pytest.raises(vf.VaultError):
        vf.changed_meta(back, "restore", "robin", NOW)


def test_only_pictures_pdfs_and_plain_text_open_in_the_browser():
    assert vf.content_type("Rota.PDF") == ("application/pdf", True)
    assert vf.content_type("photo.jpg") == ("image/jpeg", True)
    for name in ("page.html", "logo.svg", "x.htm", "notes.docx", "noext"):
        assert vf.content_type(name) == ("application/octet-stream", False)


# ── the helper containers ────────────────────────────────────────────────────────────────────

class Runner:
    def __init__(self, out="", rc=0):
        self.calls, self.out, self.rc, self.write_only = [], out, rc, False

    def run(self, argv, *, input=None, text=True):
        self.calls.append((list(argv), input))
        if argv[:3] == ["docker", "volume", "inspect"]:
            return types.SimpleNamespace(returncode=0, stdout="", stderr="")
        out = self.out(argv) if callable(self.out) else self.out
        rc = self.rc if input is not None or not self.write_only else 0
        return types.SimpleNamespace(returncode=rc, stdout=out, stderr="")


@pytest.fixture(autouse=True)
def fresh_caches():
    vf._lists.clear(); vf._thumb_cache.clear(); vf._indexes.clear()


def test_listing_and_opening_mount_the_home_read_only_with_no_network_and_no_path_from_outside():
    rt = types.SimpleNamespace(runner=Runner(lambda argv: b"PDFDATA" if "P=files/2026/11/a1b2c3d4e5f6.pdf" in argv else listing_text(M())))
    assert [f["id"] for f in vf.list_files(rt, "robin")["files"]] == ["a1b2c3d4e5f6"]
    f = vf.read_file(rt, "robin", "a1b2c3d4e5f6")
    assert f["data"] == b"PDFDATA" and f["type"] == "application/pdf"
    for argv, _ in rt.runner.calls[1:]:
        if argv[1] == "run":
            assert "logos-home-robin:/v:ro" in argv and argv[argv.index("--network") + 1] == "none"
            assert "a1b2c3d4e5f6" not in argv[-1]                      # ids and paths go as variables, never in the script
    with pytest.raises(vf.VaultError):
        vf.read_file(rt, "robin", "../../etc")
    with pytest.raises(vf.VaultError):
        vf.read_file(rt, "robin", "bbbbbbbbbbbb")                     # not in the vault's own meta


def test_a_change_checks_the_meta_did_not_move_and_writes_as_the_agent():
    rt = types.SimpleNamespace(runner=Runner(lambda argv: "0123456789abcdef0123456789abcdef\n" + json.dumps(M())))
    row = vf.change(rt, "robin", "a1b2c3d4e5f6", "delete", "robin", now=NOW)
    assert row["deleted"] and row["gone_in_days"] == 30
    argv, sent = rt.runner.calls[-1]
    assert "logos-home-robin:/v" in argv and "SUM=0123456789abcdef0123456789abcdef" in argv and "MOVE=bury" in argv
    assert "OWNER=10000:10000" in argv and json.loads(sent)["state"] == "deleted"
    rt.runner.rc, rt.runner.write_only = 3, True
    with pytest.raises(vf.Changed):
        vf.change(rt, "robin", "a1b2c3d4e5f6", "pin", "robin", now=NOW)
    with pytest.raises(vf.VaultError):
        vf.change(rt, "robin", "a1b2c3d4e5f6", "chmod", "robin")


def test_thumbnails_come_in_one_container_and_are_kept_for_next_time():
    rt = types.SimpleNamespace(runner=Runner("a1b2c3d4e5f6\tSlBFRw==\nbbbbbbbbbbbb\t<script>\n"))
    assert vf.thumbnails(rt, "robin", ["a1b2c3d4e5f6", "bbbbbbbbbbbb", "x;rm -rf /"]) == {"a1b2c3d4e5f6": "SlBFRw=="}
    argv = rt.runner.calls[-1][0]
    assert "IDS=a1b2c3d4e5f6 bbbbbbbbbbbb" in argv
    n = len(rt.runner.calls)
    assert vf.thumbnails(rt, "robin", ["a1b2c3d4e5f6"]) == {"a1b2c3d4e5f6": "SlBFRw=="} and len(rt.runner.calls) == n


def test_search_uses_the_agents_own_index_then_names_and_senders(home, vault, monkeypatch):
    m = keep(vault, home, "Bin rota.pdf", b"%PDF rota")
    note = with_note(home, m)
    note.write_text("# Bin rota\n\n*Sent by Robin on 2026-11-01.*\n\nFlat 5 puts the bins out on Tuesday.\n")
    vi = load("infra/agent-plugins/logos-vault/vault_index.py", "vault_index_files_test2", monkeypatch, home)
    vi.sync(str(home))
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as t:
        for f in ("index.db", "index.db-wal"):
            if (home / "vault" / f).exists():
                t.add(home / "vault" / f, arcname=f)
    other = M("bbbbbbbbbbbb", name="Tuesday plan.txt", title="Tuesday plan.txt", path="files/2026/11/bbbbbbbbbbbb.txt", caption="", seen=[])
    meta = meta_of(home, m["id"])

    def out(argv):
        if any(a.startswith("IDS=") for a in argv):
            return ""
        return buf.getvalue() if "index.db" in argv[-1] else listing_text(meta, other)
    rt = types.SimpleNamespace(runner=Runner(out))
    got = vf.search(rt, "robin", "tuesday")
    assert [r["id"] for r in got["results"]] == [m["id"], "bbbbbbbbbbbb"]
    assert "Tuesday" in got["results"][0]["snippet"] and got["search"].startswith("words")
    # why each was found (4 Dec): the note's words for the first, the name for the one the index does not have yet
    assert got["results"][0]["why"] == [{"where": "note", "text": got["results"][0]["snippet"]}]
    assert got["results"][1]["why"] == [{"where": "name", "text": "Tuesday plan.txt"}] and got["words"] == ["tuesday"]
    assert vf.search(rt, "robin", "x")["results"] == []


def test_why_a_file_was_found_says_where_and_never_more_than_the_screen_has():
    row = {"title": "Boiler service receipt", "name": "Boiler.pdf", "caption": "warranty " + "x" * 300, "from": ["Sam", "Alex"]}
    got = vf.why_matched(row, "…warranty expires 2027…", "words", ["warranty"])
    assert [w["where"] for w in got] == ["sent_with", "note"]
    assert len(got[0]["text"]) <= 121 and got[1]["text"] == "…warranty expires 2027…"
    assert vf.why_matched(row, "", "words", ["sam"]) == [{"where": "from", "text": "Sam"}]
    assert vf.why_matched(row, "", "words", ["boiler"]) == [{"where": "name", "text": "Boiler service receipt"}]
    meaning = vf.why_matched(row, "The heating was checked", "meaning", ["radiator"])
    assert meaning == [{"where": "meaning", "text": "The heating was checked"}]
    assert vf.why_matched(row, "", "meaning", ["radiator"]) == [{"where": "meaning", "text": ""}]


# ── the endpoints: only the agent's own person(s), as for the brain ──────────────────────────

USERS = {"u-greg": {"username": "greg", "display_name": "Greg"}, "u-bere": {"username": "bere", "display_name": "Béré"}}
DEFS = {"greg": {"display_name": "Greg's agent", "owners": ["greg"]}, "household": {"display_name": "Household", "owners": ["greg", "bere"]}}


class Db:
    def __init__(self):
        self.audit = []

    def get_user_by_id(self, uid):
        return USERS.get(uid)

    def write_audit_log(self, *a, **k):
        self.audit.append((a, k))


@pytest.fixture
def call(monkeypatch):
    db = Db()
    monkeypatch.setattr(dashboard_api, "auth_db", db)
    monkeypatch.setattr(dashboard_api.agent_chat, "sync_definitions",
                        lambda rt, d: {n: dashboard_api.agent_chat.owners_of(x) for n, x in DEFS.items()})
    rt = types.SimpleNamespace(runner=Runner(lambda argv: b"<html>hi</html>" if any(a.startswith("P=") for a in argv)
                                             else "0123456789abcdef0123456789abcdef\n" + json.dumps(M()) if any(a.startswith("ID=") for a in argv)
                                             else listing_text(M(name="page.html", path="files/2026/11/a1b2c3d4e5f6.html"))),
                               defined=lambda: sorted(DEFS), load=lambda n: DEFS[n])

    def go(user_id, method, path, csrf=True, extra=None):
        @web.middleware
        async def as_user(request, handler):
            request["current_user"] = {"sub": user_id, "role": "admin" if user_id == "u-greg" else "user"}
            return await handler(request)

        async def flow():
            app = web.Application(middlewares=[as_user])
            app["sandbox_backend"] = types.SimpleNamespace(runtime=rt)
            vf.register(app)
            async with TestClient(TestServer(app)) as client:
                headers = {"X-CSRF-Token": "t", "Cookie": "csrf_token=t"} if csrf else {}
                headers.update(extra or {})
                r = await client.request(method, path, headers=headers)
                body = (None if r.status == 304 else await r.json() if r.content_type == "application/json"
                        else await r.read())
                return r.status, body, r.headers
        return asyncio.run(flow())
    go.db = db
    return go


def test_someone_elses_files_are_a_404_even_for_whoever_manages_logos(call):
    assert call("u-bere", "GET", "/api/v2/agents/greg/files")[0] == 404
    assert call("u-bere", "GET", "/api/v2/agents/greg/files/a1b2c3d4e5f6/content")[0] == 404
    assert call("u-bere", "POST", "/api/v2/agents/greg/files/a1b2c3d4e5f6/delete")[0] == 404
    DEFS["bere"] = {"display_name": "Béré's agent", "owners": ["bere"]}
    try:
        assert call("u-greg", "GET", "/api/v2/agents/bere/files")[0] == 404        # the admin: no exception
    finally:
        del DEFS["bere"]
    s, body, _ = call("u-bere", "GET", "/api/v2/agents/household/files")             # the household's: its household
    assert s == 200 and body["files"][0]["id"] == "a1b2c3d4e5f6" and body["keep_days"] == 90


def test_a_file_that_could_run_script_is_only_ever_downloaded(call):
    s, body, headers = call("u-greg", "GET", "/api/v2/agents/greg/files/a1b2c3d4e5f6/content")
    assert s == 200 and body == b"<html>hi</html>"
    assert headers["Content-Type"].startswith("application/octet-stream") and headers["Content-Disposition"].startswith("attachment")
    assert headers["X-Content-Type-Options"] == "nosniff" and headers["Content-Security-Policy"].startswith("sandbox")
    assert call("u-greg", "GET", "/api/v2/agents/greg/files/zz/content")[0] == 404


def test_changes_need_the_csrf_token_and_are_in_the_audit_log(call):
    assert call("u-greg", "POST", "/api/v2/agents/greg/files/a1b2c3d4e5f6/pin", csrf=False)[0] == 403
    s, body, _ = call("u-greg", "POST", "/api/v2/agents/greg/files/a1b2c3d4e5f6/pin")
    assert s == 200 and body["file"]["pinned"]
    assert call.db.audit[-1][0][1] == "vault_file_pin" and call.db.audit[-1][1]["target_id"] == "greg:a1b2c3d4e5f6"
    assert call("u-greg", "POST", "/api/v2/agents/greg/files/a1b2c3d4e5f6/chmod")[0] in (404, 405)


# ── the Vault's overview by type (4 Dec) ────────────────────────────────────────────────────

@pytest.mark.parametrize("ext,mime,want", [
    ("pdf", "", "documents"), ("DOCX", "", "documents"), ("md", "", "documents"), ("txt", "", "documents"),
    ("xlsx", "", "spreadsheets"), ("csv", "", "spreadsheets"), ("ods", "", "spreadsheets"),
    ("pptx", "", "presentations"), ("key", "", "presentations"),
    ("jpg", "", "images"), ("jpeg", "", "images"), ("heic", "", "images"), ("svg", "", "images"),
    ("mp3", "", "audio"), ("m4a", "", "audio"), ("mp4", "", "video"), ("mov", "", "video"),
    ("zip", "", "archives"), ("7z", "", "archives"), ("gz", "", "archives"),
    ("json", "", "code"), ("yaml", "", "code"), ("xml", "", "code"), ("html", "", "code"),
    ("", "image/png", "images"), ("", "audio/ogg", "audio"), ("", "text/plain", "documents"), ("", "text/csv", "spreadsheets"),
    ("", "", "other"), ("bin", "application/octet-stream", "other"), ("weird", "", "other"),
])
def test_each_file_has_a_type_from_its_extension_else_its_mime(ext, mime, want):
    assert vf.type_of(ext, mime) == want


def test_every_extension_is_in_one_group_only_and_other_is_last():
    seen = [e for _k, _l, exts in vf.TYPES for e in exts]
    assert len(seen) == len(set(seen)) and vf.TYPES[-1][0] == "other" and not vf.TYPES[-1][2]


def test_a_listed_file_carries_its_type():
    rows = vf.parse_listing(listing_text(M(), M("bbbbbbbbbbbb", name="Budget.xlsx", path="files/2026/11/bbbbbbbbbbbb.xlsx",
                                                mime="application/vnd.ms-excel"),
                                         M("cccccccccccc", name="noext", path="files/2026/11/cccccccccccc", mime="image/jpeg")),
                            now=NOW)["rows"]
    assert {r["id"]: r["type"] for r in rows} == {"a1b2c3d4e5f6": "documents", "bbbbbbbbbbbb": "spreadsheets", "cccccccccccc": "images"}


def test_the_overview_counts_kept_files_and_bytes_per_type_and_extension():
    rows = [{"type": "documents", "ext": "pdf", "size": 100}, {"type": "documents", "ext": "pdf", "size": 50},
            {"type": "documents", "ext": "docx", "size": 10}, {"type": "images", "ext": "jpg", "size": 1000},
            {"type": "other", "ext": "", "size": 1}]
    got = vf.type_counts(rows)
    assert [g["type"] for g in got] == ["documents", "images", "other"]                  # TYPES order, empty ones left out
    assert got[0] == {"type": "documents", "label": "Documents", "count": 3, "bytes": 160, "exts": {"pdf": 2, "docx": 1}}
    assert list(got[0]["exts"]) == ["pdf", "docx"] and got[2]["exts"] == {"": 1}
    body = vf.answer([*({**r, "deleted": False} for r in rows), {"type": "audio", "ext": "mp3", "size": 5, "deleted": True}])
    assert sum(g["count"] for g in body["types"]) == 5 and "audio" not in [g["type"] for g in body["types"]]   # deleted not counted
    assert body["type_names"][0] == ["documents", "Documents"] and body["type_names"][-1] == ["other", "Other"]
    assert len(body["files"]) == 6 and body["keep_days"] == 90


def test_the_listing_has_types_and_an_etag_and_answers_304_when_nothing_changed(call):
    s, body, headers = call("u-greg", "GET", "/api/v2/agents/greg/files")
    assert s == 200 and body["files"][0]["type"] == "code" and body["types"][0]["type"] == "code"     # page.html
    tag = headers["ETag"]
    assert tag.startswith('W/"') and headers["Cache-Control"] == "private, no-cache"
    s, body, _ = call("u-greg", "GET", "/api/v2/agents/greg/files", extra={"If-None-Match": tag})
    assert s == 304 and body is None
    assert call("u-greg", "GET", "/api/v2/agents/greg/files", extra={"If-None-Match": 'W/"old"'})[0] == 200
    assert call("u-bere", "GET", "/api/v2/agents/greg/files", extra={"If-None-Match": tag})[0] == 404   # the tag opens nothing
