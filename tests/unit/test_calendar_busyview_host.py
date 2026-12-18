"""The calendar server's side of private events (gateway/calendar_host.py): the others' phones read a copy with private
events stripped, read only; set-up moves old links over without a command, and hands over only what it could make.
The last test runs a real Radicale on a temporary folder, when Docker and the server's image are here."""
import base64
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("logos_calendar_host_bv_test", REPO / "gateway" / "calendar_host.py")
ch = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = ch
spec.loader.exec_module(ch)
from tests.unit.test_calendar_busyview import event, ics, bv   # noqa: E402


def lay_out(tmp_path, people=("gary", "bela", "sam")):
    etc = tmp_path / "etc"
    etc.mkdir()
    (etc / "service-password").write_text("pw\n")
    (etc / "users").write_text("logos-service:$2b$04$x\n" + "".join(f"{p}:$2b$12$x\n" for p in people))
    top = tmp_path / "collections" / "collection-root"
    for p in people:
        (top / p / "personal").mkdir(parents=True)
    return top


def run_setup(tmp_path, **extra):
    req = {"config": "cfg", "rights": ch.RIGHTS, "gitignore": ch.GITIGNORE, "service": "logos-service", "busyview": ch.BUSYVIEW_FILE.read_text(),
           "shared_props": ch.calendar_props("Household", "#2e7d32"), "other_props": ch.calendar_props("Other", "#eab308"),
           "birthdays_props": ch.calendar_props("Birthdays", ch.BIRTHDAYS_COLOUR), "add": None, "members": ["bela", "gary"], **extra}
    out = subprocess.run([sys.executable, "-c", ch.SETUP, str(tmp_path)], input=json.dumps(req), capture_output=True, text=True)
    assert out.returncode == 0, out.stderr
    return out


def test_the_rights_give_the_others_calendars_read_only_and_their_own_read_and_change():
    import configparser
    cp = configparser.RawConfigParser()
    cp.read_string(ch.RIGHTS)
    assert cp["others"]["permissions"] == "r" and cp["others"]["collection"] == "{user}/view-[^/]+"
    assert cp["calendars"]["permissions"] == "rw" and cp["calendars"]["collection"] == "{user}/[^/]+"
    assert cp["service"]["permissions"] == "Rrw"
    # nobody but the service reaches the copies by their real path
    assert not any(cp[s].get("collection", "").startswith(("busyviews", ".*")) for s in cp.sections() if s != "service")


def test_the_server_runs_the_copy_after_every_change_before_the_history():
    hook = ch.HOOK
    assert hook.index("busyview.py") < hook.index("git add -A") and "%(path)s" in hook and "%(to_path)s" in hook
    assert "-mindepth 1 -delete" in hook                  # a hook that fails takes the copies away (see the shell tests below)
    assert "busyviews/" in ch.GITIGNORE                   # and the copies are not part of the history
    assert "view-" not in ch.GITIGNORE


def test_set_up_makes_the_copies_and_points_the_view_links_at_them(tmp_path):
    top = lay_out(tmp_path)
    (top / "gary" / "personal" / "p.ics").write_text(ics(event()))
    run_setup(tmp_path)
    assert os.readlink(top / "bela" / "view-gary") == "../busyviews/gary" and os.readlink(top / "gary" / "view-bela") == "../busyviews/bela"
    assert not os.path.lexists(top / "sam" / "view-gary")                            # outside the household: none
    seen = sorted(p.read_bytes() for p in (top / "bela" / "view-gary").iterdir() if not p.name.startswith("."))
    assert len(seen) == 1 and b"Surprise" not in seen[0] and b"SUMMARY:Busy" in seen[0]
    assert (tmp_path / "etc" / "busyview.py").read_text() == ch.BUSYVIEW_FILE.read_text() and (tmp_path / "etc" / "busyview.key").stat().st_mode & 0o077 == 0
    assert (top.parent / ".gitignore").read_text() == ch.GITIGNORE


def test_an_install_with_the_old_links_is_moved_over_by_the_next_set_up(tmp_path):
    top = lay_out(tmp_path)
    (top / "gary" / "personal" / "p.ics").write_text(ics(event()))
    (top / "bela" / "view-gary").symlink_to("../gary/personal")                      # as set up before: the real calendar, writable
    (top / "gary" / "view-bela").symlink_to("../bela/personal")
    assert "Surprise" in (top / "bela" / "view-gary" / "p.ics").read_text()
    run_setup(tmp_path)
    assert os.readlink(top / "bela" / "view-gary") == "../busyviews/gary"
    assert not any("Surprise" in p.read_text(errors="replace") for p in (top / "bela" / "view-gary").iterdir() if p.is_file())
    assert (top / "gary" / "personal" / "p.ics").exists()                            # the real one stays
    before = os.readlink(top / "bela" / "view-gary")
    run_setup(tmp_path)                                                               # and again changes nothing
    assert os.readlink(top / "bela" / "view-gary") == before


def test_a_person_the_copy_cannot_be_made_for_gets_no_link_at_all(tmp_path):
    top = lay_out(tmp_path)
    (top / "bela" / "view-gary").symlink_to("../gary/personal")
    run_setup(tmp_path, busyview="")                                                  # no copy maker: nothing is shared, never the real calendar
    assert not os.path.lexists(top / "bela" / "view-gary")
    broken = ch.BUSYVIEW_FILE.read_text().replace("def rebuild_owner(", "def rebuild_owner(*a):\n    raise RuntimeError('x')\n\ndef _unused(", 1)
    (top / "bela" / "view-gary").unlink(missing_ok=True)
    (top / "bela" / "view-gary").symlink_to("../gary/personal")
    run_setup(tmp_path, busyview=broken)
    assert not os.path.lexists(top / "bela" / "view-gary") and not os.path.lexists(top / "gary" / "view-bela")


def test_busyviews_is_not_a_name_a_person_can_have():
    host = ch.CalendarHost(object())
    with pytest.raises(ch.CalendarError):
        host.add_person("busyviews")


# ── what set-up tells a person ────────────────────────────────────────────────────────────────────────────

def test_set_up_counts_what_a_phone_already_marked_and_tells_each_person_once(tmp_path):
    top = lay_out(tmp_path)
    for i, cls in enumerate(["CLASS:PRIVATE", "CLASS:CONFIDENTIAL", "CLASS:X-ODD", "", "CLASS:PUBLIC"]):
        (top / "gary" / "personal" / f"{i}.ics").write_text(ics(event(uid=f"u{i}", cls=cls)))
    out = json.loads(run_setup(tmp_path, count_private=True).stdout.strip().splitlines()[-1])
    assert out["private"] == {"gary": 3} and out["odd_class"] == 1
    again = json.loads(run_setup(tmp_path).stdout.strip().splitlines()[-1])         # not the first time: nothing is read to count
    assert again["private"] == {} and again["odd_class"] == 0
    # the host tells them, once, on their Notifications (account_notices), and keeps that it did
    from gateway import account_notices
    home = tmp_path / "home"
    home.mkdir()

    class RT:
        env = {"LOGOS_HOME": str(home)}
    host = ch.CalendarHost(RT())
    host._tell_private(out["private"], out["odd_class"], ["gary", "bela", "sam"])
    host._tell_private(out["private"], out["odd_class"], ["gary", "bela", "sam"])                      # the next `up` says nothing more
    assert sorted(json.loads((home / "calendar-private-told.json").read_text())) == ["bela", "gary", "sam"]    # everyone is marked told
    got = account_notices.notifications_for("gary", env=RT.env)
    assert len(got) == 1 and got[0]["title"] == "3 events are marked Private by a calendar app: others see only Busy"
    assert got[0]["link"] == "#/calendar" and got[0]["text"] == "" and account_notices.notifications_for("bela", env=RT.env) == []
    host._tell_private({"gary": 5, "bela": 1}, 0, ["gary", "bela"])
    assert len(account_notices.notifications_for("gary", env=RT.env)) == 1     # the first run was the only one
    assert account_notices.notifications_for("bela", env=RT.env) == []
    assert "Surprise" not in json.dumps(got)


def test_the_hook_text_takes_no_lock_and_names_the_exit_code_the_script_handles_itself():
    assert "--locked" in ch.BUSYVIEW and f"-eq {ch.BUSYVIEW_HANDLED}" in ch.BUSYVIEW and "rc=$?" in ch.BUSYVIEW
    assert ch.BUSYVIEW_HANDLED == bv_handled()
    placeholders = set(re.findall(r"%\((\w+)\)s", ch.HOOK))
    assert placeholders == {"path", "to_path", "user"}                         # all three are ones Radicale 3.9 fills in


def run_hook_line(tmp_path, script_body, interpreter=None):
    """The real BUSYVIEW shell line, run by a shell with the copies in a folder of ours and a stand-in for the script."""
    root = tmp_path / "var"
    top = root / "collections" / "collection-root"
    views = top / "busyviews"
    for who in ("gary", "bela"):
        (views / who).mkdir(parents=True)
        (views / who / "item.ics").write_text("BEGIN:VCALENDAR\r\nEND:VCALENDAR\r\n")
        (views / who / ".Radicale.cache" / "item").mkdir(parents=True)
        (views / who / ".Radicale.cache" / "item" / "item.ics").write_text("cache")
        (views / f".state.{who}.json").write_text("{}")
    (views / f".dirty.gary").write_text("")
    (root / "etc").mkdir()
    (root / "etc" / "busyview.py").write_text(script_body)
    (root / "etc" / "busyview.key").write_text("k")
    py = tmp_path / "py"
    py.write_text("#!/bin/sh\nexec " + sys.executable + ' "$@"\n')
    py.chmod(0o755)
    line = ch.BUSYVIEW.replace(ch.ROOT, str(root)).replace(ch.PYTHON, interpreter or str(py)) % {"path": "'x'", "to_path": "''"}
    done = subprocess.run(["/bin/sh", "-c", line + " true"], capture_output=True, text=True, timeout=30)
    return done, views


@pytest.mark.parametrize("name, body, interpreter, removed", [
    ("exit 1", "import sys\nsys.exit(1)\n", None, True),
    ("uncaught error", "raise RuntimeError('x')\n", None, True),
    ("syntax error", "def (:\n", None, True),
    ("killed", "import os, signal\nos.kill(os.getpid(), signal.SIGKILL)\n", None, True),
    ("no interpreter", "pass\n", "/nonexistent/python", True),
    ("done", "import sys\nsys.exit(0)\n", None, False),
    ("handled failure", "import sys\nsys.exit(10)\n", None, False),
])
def test_the_real_hook_line_takes_every_copy_away_unless_the_script_ended_well_or_dealt_with_it(tmp_path, name, body, interpreter, removed):
    done, views = run_hook_line(tmp_path, body, interpreter)
    assert done.returncode == 0, done.stderr
    left = sorted(p.name for p in views.rglob("*"))
    if removed:
        assert left == [], (name, left)                            # folders, the items in them, caches, state and marks
        assert views.is_dir()
    else:
        assert "item.ics" in left and ".state.gary.json" in left


def bv_handled():
    from tests.unit.test_calendar_busyview import bv
    return bv.HANDLED


# ── a real server ──────────────────────────────────────────────────────────────────────────────────────────

def _docker_ready():
    try:
        return subprocess.run(["docker", "image", "inspect", ch.IMAGE], capture_output=True, timeout=20).returncode == 0
    except Exception:
        return False


def long_test(seconds=280):
    """tests/conftest.py ends any test after 30 s; a real server (and a 2 s delay on each refused request) needs longer."""
    import signal
    signal.alarm(seconds)


#: LOGOS_REQUIRE_DOCKER_TESTS=1 (the CI job that pulls the server's image) turns the skip into a failure: a real-server test
#: that did not run is not a pass.
REQUIRED = os.environ.get("LOGOS_REQUIRE_DOCKER_TESTS") == "1"
NEEDS_DOCKER = pytest.mark.skipif(not REQUIRED and not _docker_ready(), reason="Docker and the calendar server's image are needed")
PROPFIND = '<?xml version="1.0"?><D:propfind xmlns:D="DAV:"><D:prop><D:displayname/></D:prop></D:propfind>'
QUERY = ('<?xml version="1.0"?><C:calendar-query xmlns:D="DAV:" xmlns:C="urn:ietf:params:xml:ns:caldav"><D:prop><D:getetag/><C:calendar-data/></D:prop>'
         '<C:filter><C:comp-filter name="VCALENDAR"><C:comp-filter name="VEVENT"/></C:comp-filter></C:filter></C:calendar-query>')
WIRE = ("BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//x//EN\r\nBEGIN:VEVENT\r\nUID:{uid}\r\nDTSTAMP:20261101T000000Z\r\n"
        "DTSTART:{start}\r\nDTEND:{end}\r\nSUMMARY:{title}\r\n{more}END:VEVENT\r\n{extra}END:VCALENDAR\r\n")


def wire(uid="pub", title="Dentist", start="20261110T100000Z", end="20261110T110000Z", more="", extra=""):
    return WIRE.format(uid=uid, title=title, start=start, end=end, more=more, extra=extra)


@pytest.fixture(scope="module")
def radicale(tmp_path_factory):
    """A real Radicale (the pinned image) on a temporary folder and its own port, with the real set-up and hook, debug-logged."""
    if not _docker_ready():
        if REQUIRED:
            pytest.fail("LOGOS_REQUIRE_DOCKER_TESTS is set but Docker or the calendar server's image is missing")
        pytest.skip("Docker and the calendar server's image are needed")
    long_test()
    vol = tmp_path_factory.mktemp("vol")
    vol.chmod(0o777)                                      # the image's own user writes here, whoever owns the folder (a CI runner)
    worker = os.environ.get("PYTEST_XDIST_WORKER", "gw0")                    # one port per parallel worker
    port = int(os.environ.get("PORT", "9531")) + (int(worker[2:]) if worker[2:].isdigit() else 0)
    name = f"logos-test-radicale-{os.getpid()}"
    pw = {"gary": "pw-gary", "bela": "pw-bela"}

    class RT:
        env = {}

        def __init__(self):
            self.runner = type("R", (), {"run": lambda self, cmd: subprocess.CompletedProcess(cmd, 0)})()

        def run(self, cmd, input=None, check=True):
            p = subprocess.run(cmd, input=input, capture_output=True, text=True)
            if check and p.returncode:
                raise RuntimeError(p.stderr)
            return p.stdout

    old = ch.VOLUME
    ch.VOLUME = str(vol)                                  # a folder, not the dev machine's calendar volume
    try:
        host = ch.CalendarHost(RT())
        host.walls_request = lambda: {}
        for person in pw:
            hashed = host._in_image(ch.HASH, pw[person]).strip()
            host._setup(add={"name": person, "hash": hashed, "props": ch.calendar_props(person.title(), "#123456")})
        subprocess.run(["docker", "run", "-d", "--name", name, "-p", f"127.0.0.1:{port}:{ch.PORT}", "-v", f"{vol}:{ch.ROOT}", ch.IMAGE,
                        "--config", f"{ch.ROOT}/etc/config", "--logging-level", "debug"], check=True, capture_output=True)

        def call(user, method, path, body=None, raw=False, **h):
            req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=body.encode() if body else None, method=method,
                                         headers={"Authorization": "Basic " + base64.b64encode(f"{user}:{pw[user]}".encode()).decode(),
                                                  **{k.replace("_", "-"): v for k, v in h.items()}})
            try:
                with urllib.request.urlopen(req, timeout=60) as r:
                    return r.status, r.read().decode()
            except urllib.error.HTTPError as e:
                return e.code, e.read().decode()
            except OSError as e:
                return 0, repr(e)
        for _ in range(40):
            if call("gary", "PROPFIND", "/gary/", PROPFIND, Depth="0")[0] == 207:
                break
            time.sleep(1)
        put = lambda user, path, text: call(user, "PUT", path, text, Content_Type="text/calendar")[0]
        yield type("S", (), {"call": staticmethod(call), "put": staticmethod(put), "vol": vol, "name": name,
                             "logs": staticmethod(lambda: subprocess.run(["docker", "logs", name], capture_output=True, text=True))})
    finally:
        ch.VOLUME = old
        if os.environ.get("BUSYVIEW_LOGS"):
            print(subprocess.run(["docker", "logs", "--tail", "60", name], capture_output=True, text=True).stdout[-6000:])
        subprocess.run(["docker", "rm", "-f", name], capture_output=True)


def report(srv, user, owner):
    return srv.call(user, "REPORT", f"/{user}/view-{owner}/", QUERY, Depth="1", Content_Type="application/xml")


@NEEDS_DOCKER
def test_a_second_person_reads_busy_on_a_real_server_and_cannot_write(radicale):
    long_test()
    srv = radicale
    assert srv.put("gary", "/gary/personal/dentist.ics", wire()) == 201
    assert srv.put("gary", "/gary/personal/party.ics", ics(event())) == 201
    status, body = report(srv, "bela", "gary")
    assert status == 207 and "Dentist" in body and "SUMMARY:Busy" in body        # the public one as it is, the private one as busy
    for secret in ("Surprise party", "Example Clinic", "hide the cake", "secret@example.invalid", "uid-private", "party.ics", "CLASS"):
        assert secret not in body, secret
    assert srv.call("bela", "PROPFIND", "/bela/view-gary/", PROPFIND, Depth="1")[0] == 207
    # read only
    assert srv.put("bela", "/bela/view-gary/x.ics", ics(event(uid="x", cls=""))) == 403
    assert srv.call("bela", "DELETE", "/bela/view-gary/dentist.ics")[0] == 403
    assert srv.call("bela", "PROPPATCH", "/bela/view-gary/", '<?xml version="1.0"?><D:propertyupdate xmlns:D="DAV:"><D:set><D:prop><D:displayname>x</D:displayname></D:prop></D:set></D:propertyupdate>')[0] in (403, 404, 405)
    # a change made from the owner's phone is in the copy at once: an event made confidential there, then one deleted
    assert srv.put("gary", "/gary/personal/dentist.ics", wire(more="CLASS:CONFIDENTIAL\r\n")) == 204
    body = report(srv, "bela", "gary")[1]
    assert "Dentist" not in body and body.count("SUMMARY:Busy") == 2
    assert srv.call("gary", "DELETE", "/gary/personal/party.ics")[0] in (200, 204)
    assert report(srv, "bela", "gary")[1].count("SUMMARY:Busy") == 1
    # the history of the volume has the real calendar's changes and none of the copies
    tracked = subprocess.run(["git", "ls-files"], cwd=srv.vol / "collections", capture_output=True, text=True).stdout
    assert "busy-" not in tracked and ".gen" not in tracked and ".state" not in tracked


@NEEDS_DOCKER
def test_a_private_change_to_one_date_of_a_public_series_is_served_as_busy_in_its_place(radicale):
    long_test()
    srv = radicale
    master = wire(uid="choir", title="Choir", start="20261201T180000Z", end="20261201T190000Z", more="RRULE:FREQ=WEEKLY;COUNT=3\r\n",
                  extra=("BEGIN:VEVENT\r\nUID:choir\r\nDTSTAMP:20261101T000000Z\r\nRECURRENCE-ID:20261208T180000Z\r\nDTSTART:20261208T200000Z\r\n"
                         "DTEND:20261208T210000Z\r\nSUMMARY:Therapy instead\r\nLOCATION:Example Clinic\r\nCLASS:PRIVATE\r\nEND:VEVENT\r\n"))
    assert srv.put("gary", "/gary/personal/choir.ics", master) == 201
    status, body = report(srv, "bela", "gary")
    assert status == 207 and "Choir" in body and "Therapy" not in body and "Example Clinic" not in body
    item = [x for x in body.split("<response>") if "RECURRENCE-ID" in x]
    assert len(item) == 1 and item[0].count("UID:choir") == 2                      # one UID in the item: the series'
    assert "SUMMARY:Busy" in item[0] and "RECURRENCE-ID:20261208T180000Z" in item[0] and "DTSTART:20261208T200000Z" in item[0]
    # an all-day private event is not served at all; a free one neither
    assert srv.put("gary", "/gary/personal/allday.ics", wire(uid="ad", start="20261215", end="20261216", more="CLASS:PRIVATE\r\n").replace("DTSTART:20261215", "DTSTART;VALUE=DATE:20261215").replace("DTEND:20261216", "DTEND;VALUE=DATE:20261216")) == 201
    assert srv.put("gary", "/gary/personal/free.ics", wire(uid="fr", more="CLASS:PRIVATE\r\nTRANSP:TRANSPARENT\r\n")) == 201
    body = report(srv, "bela", "gary")[1]
    assert "20261215" not in body and body.count("busy-") <= body.count("SUMMARY:Busy") + 5
    assert "UID:ad" not in body and "UID:fr" not in body and "SUMMARY:Busy" in body


@NEEDS_DOCKER
def test_the_server_runs_the_hook_with_the_paths_the_script_expects(radicale):
    long_test()
    srv = radicale
    from tests.unit.test_calendar_busyview import bv
    assert srv.put("gary", "/gary/personal/hookprobe.ics", wire(uid="hp")) == 201
    assert srv.call("gary", "DELETE", "/gary/personal/hookprobe.ics")[0] in (200, 204)
    logs = srv.logs()
    text = logs.stdout + logs.stderr
    assert "not supported placeholder" not in text and "Execution of storage hook not successful" not in text
    ran = [l for l in text.splitlines() if "Executing storage hook" in l and "busyview.py" in l]
    assert len(ran) >= 2                                                         # the hook ran for the put and for the delete
    paths = [re.search(r"--path (\S+) --to=(\S*);", l) for l in ran]
    assert all(paths)
    top = f"{ch.ROOT}/collections/collection-root"
    seen = [m.group(1).strip("'") for m in paths]
    assert f"{top}/gary/personal/hookprobe.ics" in seen
    probe = [x for x in seen if x.endswith("hookprobe.ics")][0]
    assert bv.owner_in(top, probe) == "gary"                                       # what the script makes of it: that owner, no other
    assert bv.owner_in(top, f"{top}/household/calendar/x.ics") is None             # so a full rebuild, never nothing
    assert re.search(r"--root \S+/collection-root --key \S+ --path", ran[0]) and "--locked" in ran[0]


@NEEDS_DOCKER
def test_what_another_user_can_and_cannot_reach_on_a_live_server(radicale):
    long_test()
    srv = radicale
    assert srv.put("gary", "/gary/personal/live.ics", ics(event(uid="lv"))) in (201, 204)
    listing = srv.call("bela", "PROPFIND", "/", PROPFIND, Depth="1")
    print("busyview live: PROPFIND / depth 1 as another user:", listing[0], len(listing[1]), "bytes")
    assert listing[0] in (207, 403, 404) and "busyviews" not in listing[1]            # not on anyone's list of calendars
    assert "busyviews" not in srv.call("bela", "PROPFIND", "/bela/", PROPFIND, Depth="1")[1]
    assert "Surprise" not in srv.call("bela", "PROPFIND", "/bela/", PROPFIND, Depth="1")[1]
    paths = ("/busyviews/gary/", "/busyviews/", "/busyviews/.state.gary.json", "/gary/personal/", "/gary/personal/live.ics",
             "/gary/", "/bela/view-gary/../../gary/personal/", "/bela/view-gary/..%2F..%2Fgary%2Fpersonal%2Flive.ics",
             "/bela/view-gary/%2e%2e/%2e%2e/gary/personal/live.ics", "/bela%2Fview-gary/../../gary/personal/",
             "/bela/view-gary/../../busyviews/gary/", "/%62usyviews/gary/", "/bela/../gary/personal/live.ics")
    from concurrent.futures import ThreadPoolExecutor
    jobs = [(m, p, b) for p in paths for m, b in (("GET", None), ("PROPFIND", PROPFIND), ("REPORT", QUERY))]
    with ThreadPoolExecutor(6) as pool:
        results = list(pool.map(lambda j: (j, srv.call("bela", j[0], j[1], j[2], Depth="1")), jobs))
    table = {}
    for (method, path, _), (status, text) in results:
        table.setdefault(path, []).append(f"{method} {status}")
        assert status in (400, 403, 404, 405, 207) and "Surprise" not in text and "uid-private" not in text, (method, path, status, text[:300])
        if status == 207:
            assert "Surprise" not in text and "live.ics" not in text and "calendar-data>BEGIN" not in text, (method, path)
    print("busyview live paths:", json.dumps(table))
    assert srv.call("gary", "GET", "/busyviews/gary/")[0] in (403, 404)                # not even the owner reads the copy by its path


SYNC = ('<?xml version="1.0"?><D:sync-collection xmlns:D="DAV:"><D:sync-token>{token}</D:sync-token><D:sync-level>1</D:sync-level>'
        '<D:prop><D:getetag/></D:prop></D:sync-collection>')


@NEEDS_DOCKER
@pytest.mark.skipif(not os.environ.get("BUSYVIEW_BIG"), reason="BUSYVIEW_BIG=1 runs the 3000-event measurement (about 100 s)")
def test_a_viewer_reads_a_large_calendar_after_one_change_and_syncs_only_the_change(radicale):
    long_test()
    srv = radicale
    base = srv.vol / "collections" / "collection-root" / "gary" / "personal"
    for i in range(3000):
        (base / f"bulk{i}.ics").write_text(ics(event(uid=f"bulk{i}", cls="CLASS:PRIVATE" if i % 4 == 0 else "", start=f"DTSTART:2027{i % 12 + 1:02d}{i % 27 + 1:02d}T100000Z",
                                                  end=f"DTEND:2027{i % 12 + 1:02d}{i % 27 + 1:02d}T110000Z"))
                                           .replace("Surprise party for Bela", "Surprise party for Bela" if i % 4 == 0 else f"Public {i}")
                                           .replace("Example Clinic", "Example Clinic" if i % 4 == 0 else "Town Hall").replace("hide the cake", "hide the cake" if i % 4 == 0 else "bring a plate"))
    t0 = time.time()
    assert srv.put("gary", "/gary/personal/trigger.ics", wire(uid="trig")) in (201, 204)     # one change: the hook builds the copy
    first = time.time() - t0
    t0 = time.time()
    status, body = report(srv, "bela", "gary")
    cold = time.time() - t0
    assert status == 207 and body.count("SUMMARY:Busy") >= 750 and "Surprise party" not in body and "Example Clinic" not in body and "Public 1" in body
    t0 = time.time()
    assert report(srv, "bela", "gary")[0] == 207
    warm = time.time() - t0
    status, text = srv.call("bela", "PROPFIND", "/bela/view-gary/", '<?xml version="1.0"?><D:propfind xmlns:D="DAV:"><D:prop><D:sync-token/></D:prop></D:propfind>', Depth="0")
    token = re.search(r"<sync-token[^>]*>([^<]+)<", text.replace("D:", "")).group(1)
    t0 = time.time()
    assert srv.put("gary", "/gary/personal/trigger.ics", wire(uid="trig", title="Dentist 2")) == 204
    change = time.time() - t0
    t0 = time.time()
    status, delta = srv.call("bela", "REPORT", "/bela/view-gary/", SYNC.format(token=token), Content_Type="application/xml")
    sync = time.time() - t0
    owner_t0 = time.time()
    srv.call("gary", "REPORT", "/gary/personal/", QUERY, Depth="1", Content_Type="application/xml")
    owner = time.time() - owner_t0
    print(f"busyview live: 3000 events: first change (copy built) {first:.2f}s, a viewer's first full REPORT {cold:.2f}s, "
          f"again {warm:.2f}s, one more change {change:.2f}s, the viewer's sync after it {sync:.2f}s ({delta.count('<response>')} items), "
          f"the owner's own full REPORT {owner:.2f}s")
    assert status == 207 and delta.count("<response>") <= 3 and "trigger.ics" in delta, delta[:500]
    assert change < 8 and sync < 10 and warm < cold


@NEEDS_DOCKER
def test_the_real_server_takes_the_very_lock_a_rebuild_from_outside_takes(radicale):
    """Radicale 3.9.2 (storage/multifilesystem/lock.py:58, pathutils.py:142): ``flock`` on ``<storage>/.Radicale.lock``. A
    rebuild from outside (the command line, set-up) holds it through the script's own ``storage_lock``; a real request made
    meanwhile must wait for it, and a request made when it is free must not."""
    import threading
    long_test()
    srv = radicale
    top = str(srv.vol / "collections" / "collection-root")
    assert srv.put("gary", "/gary/personal/lockprobe.ics", wire(uid="lp")) in (201, 204)
    t0 = time.time()
    assert srv.call("gary", "PROPFIND", "/gary/", PROPFIND, Depth="0")[0] == 207
    free = time.time() - t0
    assert free < 5
    # The server made the lock file as its own user: this test's user (a CI runner's) must be let open it too.
    subprocess.run(["docker", "exec", srv.name, ch.PYTHON, "-c", "import os, sys; os.chmod(sys.argv[1], 0o666)",
                    f"{ch.ROOT}/collections/.Radicale.lock"], check=True, capture_output=True)
    held, release, answered = threading.Event(), threading.Event(), {}

    def hold():
        with bv.storage_lock(top):
            held.set()
            release.wait(60)
    holder = threading.Thread(target=hold)
    holder.start()
    assert held.wait(10)

    def ask():
        t = time.time()
        answered["status"] = srv.call("gary", "PROPFIND", "/gary/", PROPFIND, Depth="0")[0]
        answered["took"] = time.time() - t
    asker = threading.Thread(target=ask)
    asker.start()
    time.sleep(4)
    assert "status" not in answered, "the server answered while the lock was held"          # it is waiting for the lock
    release.set()
    holder.join(10)
    asker.join(60)
    assert answered["status"] == 207 and answered["took"] >= 4


def test_a_person_who_had_nothing_a_phone_marked_is_never_told_later_about_what_they_made_private_here(tmp_path):
    from gateway import account_notices
    home = tmp_path / "home"
    home.mkdir()

    class RT:
        env = {"LOGOS_HOME": str(home)}
    host = ch.CalendarHost(RT())
    assert not host._told_file().exists()
    host._tell_private({}, 0, ["gary", "bela"])                                   # the first set-up: no one had any
    assert sorted(json.loads(host._told_file().read_text())) == ["bela", "gary"]
    host._tell_private({"gary": 2}, 0, ["gary", "bela"])                          # a later count (it would be of Logos's own ticks)
    assert account_notices.notifications_for("gary", env=RT.env) == []


@NEEDS_DOCKER
def test_a_public_series_with_a_200_character_uid_and_a_private_date_stays_one_series_on_a_real_server(radicale):
    long_test()
    srv = radicale
    uid = "040000008200E00074C5B7101A82E008" + "0123456789abcdef" * 11 + "@exchange.example"
    assert len(uid) > 200
    master = wire(uid=uid, title="Choir", start="20261201T180000Z", end="20261201T190000Z", more="RRULE:FREQ=WEEKLY;COUNT=3\r\n",
                  extra=(f"BEGIN:VEVENT\r\nUID:{uid}\r\nDTSTAMP:20261101T000000Z\r\nRECURRENCE-ID:20261208T180000Z\r\nDTSTART:20261208T200000Z\r\n"
                         "DTEND:20261208T210000Z\r\nSUMMARY:Therapy instead\r\nLOCATION:Example Clinic\r\nCLASS:PRIVATE\r\nEND:VEVENT\r\n"))
    assert srv.put("gary", "/gary/personal/exchange.ics", master) == 201
    status, body = report(srv, "bela", "gary")
    assert status == 207 and "Choir" in body and "Therapy" not in body and "Example Clinic" not in body
    item = [x for x in body.split("<response>") if "RECURRENCE-ID" in x and uid[:40] in re.sub(r"\r?\n[ \t]|&#13;\n ", "", x)]
    assert len(item) == 1
    text = re.sub(r"\r?\n[ \t]", "", item[0].replace("&#13;", "\r"))
    assert re.findall(r"UID:(\S+)", text) == [uid, uid], re.findall(r"UID:(\S+)", text)      # the series' own, twice: one series
    assert "SUMMARY:Busy" in text and "DTSTART:20261208T200000Z" in text


def _failing_hook_line():
    """The hook's own shell line (BUSYVIEW) with an interpreter that is not there: the fallback is what runs."""
    return ch.BUSYVIEW.replace(ch.PYTHON, "/nonexistent/python") % {"path": "'x'", "to_path": "''"} + " true"


@NEEDS_DOCKER
def test_the_fallback_line_empties_the_copies_in_the_servers_own_image(tmp_path):
    """The image's ``find`` is busybox: ``-mindepth 1 -delete`` must take non-empty folders, dot files and all."""
    long_test()
    name = f"privev-find-{os.getpid()}"
    views = tmp_path / "collections" / "collection-root" / "busyviews"
    (views / "gary" / ".Radicale.cache" / "item").mkdir(parents=True)
    (views / "bela").mkdir()
    for f in (views / "gary" / "a.ics", views / "gary" / ".Radicale.cache" / "item" / "a.ics", views / ".state.gary.json", views / ".dirty.gary"):
        f.write_text("x")
    subprocess.run(["chmod", "-R", "a+rwX", str(tmp_path)], check=True)
    try:
        done = subprocess.run(["docker", "run", "--rm", "--name", name, "--entrypoint", "sh", "-v", f"{tmp_path}:{ch.ROOT}", ch.IMAGE,
                               "-c", _failing_hook_line()], capture_output=True, text=True, timeout=60)
    finally:
        subprocess.run(["docker", "rm", "-f", name], capture_output=True)
    assert done.returncode == 0, done.stderr
    assert views.is_dir() and list(views.iterdir()) == []


@NEEDS_DOCKER
def test_with_the_copies_taken_away_the_link_is_simply_absent_and_the_next_change_brings_it_back(radicale):
    long_test()
    srv = radicale
    assert srv.put("gary", "/gary/personal/gone.ics", ics(event(uid="g1"))) in (201, 204)
    assert "SUMMARY:Busy" in report(srv, "bela", "gary")[1]
    ran = subprocess.run(["docker", "exec", srv.name, "sh", "-c", _failing_hook_line()], capture_output=True, text=True)
    assert ran.returncode == 0, ran.stderr
    status, home = srv.call("bela", "PROPFIND", "/bela/", PROPFIND, Depth="1")
    assert status == 207 and "view-gary" not in home                                  # absent, not an error
    assert srv.call("bela", "PROPFIND", "/bela/view-gary/", PROPFIND, Depth="1")[0] in (404, 207)
    status, body = report(srv, "bela", "gary")
    assert status != 500 and "Surprise" not in body and "SUMMARY:Busy" not in body
    assert srv.put("gary", "/gary/personal/back.ics", wire(uid="bk")) in (201, 204)    # the next change of the owner
    status, home = srv.call("bela", "PROPFIND", "/bela/", PROPFIND, Depth="1")
    assert status == 207 and "view-gary" in home
    status, body = report(srv, "bela", "gary")
    assert status == 207 and "SUMMARY:Busy" in body and "Surprise" not in body
