"""The calendar server's side of private events (gateway/calendar_host.py): the others' phones read a copy with private
events stripped, read only; set-up moves old links over without a command, and hands over only what it could make.
The last test runs a real Radicale on a temporary folder, when Docker and the server's image are here."""
import base64
import importlib.util
import json
import os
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
    assert "-type l -delete" in hook                      # a hook that fails takes the copies away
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


# ── a real server ──────────────────────────────────────────────────────────────────────────────────────────

def _docker_ready():
    try:
        return subprocess.run(["docker", "image", "inspect", ch.IMAGE], capture_output=True, timeout=20).returncode == 0
    except Exception:
        return False


@pytest.mark.skipif(not _docker_ready(), reason="Docker and the calendar server's image are needed")
def test_a_second_person_reads_busy_on_a_real_server_and_cannot_write(tmp_path):
    vol = tmp_path / "vol"
    vol.mkdir()
    port = int(os.environ.get("PORT", "9531"))
    name = f"logos-test-radicale-{os.getpid()}"
    pw = {"gary": "pw-gary", "bela": "pw-bela"}

    class RT:
        env = {}

        def __init__(self):
            self.runner = self

        def run(self, cmd, input=None, check=True):
            p = subprocess.run(cmd, input=input, capture_output=True, text=True)
            if check and p.returncode:
                raise RuntimeError(p.stderr)
            return p.stdout

    old = ch.VOLUME
    ch.VOLUME = str(vol)                                  # a folder, not the dev machine's calendar volume
    try:
        host = ch.CalendarHost(RT())
        host.rt.runner = type("R", (), {"run": lambda self, cmd: subprocess.CompletedProcess(cmd, 0)})()
        host.walls_request = lambda: {}
        for person in pw:
            hashed = host._in_image(ch.HASH, pw[person]).strip()
            host._setup(add={"name": person, "hash": hashed, "props": ch.calendar_props(person.title(), "#123456")})
        subprocess.run(["docker", "run", "-d", "--name", name, "-p", f"127.0.0.1:{port}:{ch.PORT}", "-v", f"{vol}:{ch.ROOT}", ch.IMAGE,
                        "--config", f"{ch.ROOT}/etc/config"], check=True, capture_output=True)

        def call(user, method, path, body=None, **h):
            req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=body.encode() if body else None, method=method,
                                         headers={"Authorization": "Basic " + base64.b64encode(f"{user}:{pw[user]}".encode()).decode(),
                                                  **{k.replace("_", "-"): v for k, v in h.items()}})
            try:
                with urllib.request.urlopen(req, timeout=10) as r:
                    return r.status, r.read().decode()
            except urllib.error.HTTPError as e:
                return e.code, e.read().decode()
            except OSError:
                return 0, ""
        for _ in range(30):
            if call("gary", "PROPFIND", "/gary/", '<?xml version="1.0"?><D:propfind xmlns:D="DAV:"><D:prop><D:displayname/></D:prop></D:propfind>', Depth="0")[0] == 207:
                break
            time.sleep(1)
        dentist = lambda cls="": ("BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//x//EN\r\nBEGIN:VEVENT\r\nUID:pub\r\nDTSTAMP:20261101T000000Z\r\n"
                                  "DTSTART:20261110T100000Z\r\nDTEND:20261110T110000Z\r\nSUMMARY:Dentist\r\n" + cls + "END:VEVENT\r\nEND:VCALENDAR\r\n")
        put = lambda user, path, text: call(user, "PUT", path, text, Content_Type="text/calendar")[0]
        assert put("gary", "/gary/personal/dentist.ics", dentist()) == 201
        assert put("gary", "/gary/personal/party.ics", ics(event())) == 201
        query = ('<?xml version="1.0"?><C:calendar-query xmlns:D="DAV:" xmlns:C="urn:ietf:params:xml:ns:caldav"><D:prop><D:getetag/><C:calendar-data/></D:prop>'
                 '<C:filter><C:comp-filter name="VCALENDAR"><C:comp-filter name="VEVENT"/></C:comp-filter></C:filter></C:calendar-query>')
        status, body = call("bela", "REPORT", "/bela/view-gary/", query, Depth="1", Content_Type="application/xml")
        assert status == 207 and "Dentist" in body and "SUMMARY:Busy" in body        # the public one as it is, the private one as busy
        for secret in ("Surprise party", "Hillside Hall", "hide the cake", "secret@example.invalid", "uid-private", "party.ics", "CLASS"):
            assert secret not in body, secret
        propfind = '<?xml version="1.0"?><D:propfind xmlns:D="DAV:"><D:prop><D:displayname/></D:prop></D:propfind>'
        assert call("bela", "PROPFIND", "/bela/view-gary/", propfind, Depth="1")[0] == 207
        # read only
        assert put("bela", "/bela/view-gary/x.ics", ics(event(uid="x", cls=""))) == 403
        assert call("bela", "DELETE", "/bela/view-gary/dentist.ics")[0] == 403
        assert call("bela", "PROPPATCH", "/bela/view-gary/", '<?xml version="1.0"?><D:propertyupdate xmlns:D="DAV:"><D:set><D:prop><D:displayname>x</D:displayname></D:prop></D:set></D:propertyupdate>')[0] in (403, 404, 405)
        # the real calendar and the copies are not reachable by their real paths
        assert call("bela", "GET", "/gary/personal/party.ics")[0] in (403, 404)
        assert call("bela", "PROPFIND", "/busyviews/gary/", propfind, Depth="0")[0] in (403, 404)
        # a change made from the owner's phone is in the copy at once: an event made confidential there, then one deleted
        assert put("gary", "/gary/personal/dentist.ics", dentist("CLASS:CONFIDENTIAL\r\n")) == 204
        body = call("bela", "REPORT", "/bela/view-gary/", query, Depth="1", Content_Type="application/xml")[1]
        assert "Dentist" not in body and body.count("SUMMARY:Busy") == 2
        assert call("gary", "DELETE", "/gary/personal/party.ics")[0] in (200, 204)
        assert call("bela", "REPORT", "/bela/view-gary/", query, Depth="1", Content_Type="application/xml")[1].count("SUMMARY:Busy") == 1
        # the history of the volume has the real calendar's changes and none of the copies
        tracked = subprocess.run(["git", "ls-files"], cwd=vol / "collections", capture_output=True, text=True).stdout
        assert "busy-" not in tracked and ".gen-" not in tracked
    finally:
        ch.VOLUME = old
        subprocess.run(["docker", "rm", "-f", name], capture_output=True)
