"""Settings › Health (gateway/health.py): logos doctor's checks as plain-word rows, with nothing of the doctor's own text."""
import asyncio
import json

import pytest

from gateway import health

DOCTOR = [
    {"section": "Host", "status": "PASS", "label": "Python", "detail": "3.12.3", "fix": ""},
    {"section": "Host", "status": "PASS", "label": "Docker", "detail": "daemon reachable (server 27.1)", "fix": ""},
    {"section": "Host", "status": "PASS", "label": "LOGOS_HOME", "detail": "/home/someone/.logos is writable", "fix": ""},
    {"section": "OpenShell (F17)", "status": "PASS", "label": "openshell-prover", "detail": "/usr/local/bin/openshell-prover", "fix": ""},
    {"section": "OpenShell (F17)", "status": "PASS", "label": "Sandbox alex", "detail": "Ready; live policy proven", "fix": ""},
    {"section": "OpenShell (F17)", "status": "FAIL", "label": "Sandbox household", "detail": "sandbox is Provisioning",
     "fix": "scripts/logos-agent up household --no-model-load"},
    {"section": "Secrets (S7.3)", "status": "WARN", "label": "Secrets alex",
     "detail": "still real (switched off): MATRIX_ACCESS_TOKEN=syt_secretvalue", "fix": "rotate"},
    {"section": "Secrets (S7.3)", "status": "PASS", "label": "Host secret files", "detail": "3 file(s), all owner-only", "fix": ""},
    {"section": "Fresh start (F16)", "status": "PASS", "label": "Fresh start alex", "detail": "ok", "fix": ""},
    {"section": "Services", "status": "PASS", "label": "Model guard", "detail": "up; model server answering at 192.0.2.7:8080", "fix": ""},
    {"section": "Services", "status": "PASS", "label": "Embedder (logos-embed)", "detail": "up", "fix": ""},
    {"section": "Services", "status": "PASS", "label": "Voice notes (logos-voice)", "detail": "up", "fix": ""},
    {"section": "Services", "status": "SKIP", "label": "Speaker voices (logos-tts)", "detail": "no house speaker on this machine", "fix": ""},
    {"section": "Deploy and backups", "status": "PASS", "label": "Last deploy", "detail": "done 2026-12-04 at abc12345", "fix": ""},
    {"section": "Deploy and backups", "status": "PASS", "label": "Disk /", "detail": "38.0 GB free of 100 GB (38%)", "fix": ""},
    {"section": "Deploy and backups", "status": "WARN", "label": "Disk docker", "detail": "9.0 GB free of 100 GB (9% free)", "fix": ""},
    {"section": "Deploy and backups", "status": "PASS", "label": "Backup export",
     "detail": "last success 2026-12-04 09:00 (3 h ago) in /mnt/nas.example.org/backup", "fix": ""},
]


def by_id(rows):
    return {r["id"]: r for r in rows}


def test_plain_rows_from_the_doctor():
    rows = by_id(health.rows_of(DOCTOR))
    assert rows["backups"] == {"id": "backups", "title": "Backups", "status": "ok", "text": "Last one 3 h ago"}
    assert rows["model"]["text"] == "Answering" and rows["model"]["status"] == "ok"
    assert rows["disk"]["status"] == "warn" and rows["disk"]["text"] == "91% used: getting full"
    assert rows["agents"]["status"] == "fail" and rows["agents"]["text"] == "household: not running or not within its limits"
    assert rows["secrets"]["status"] == "warn" and rows["secrets"]["text"] == "Something to tidy for alex"
    assert rows["speaker"]["status"] == "skip" and rows["speaker"]["text"] == "Not used on this machine"
    assert rows["voicenotes"] == {"id": "voicenotes", "title": "Voice notes", "status": "ok", "text": "Answering"}
    assert rows["deploy"]["text"] == "Finished" and rows["host"]["status"] == "ok"
    assert rows["agents"]["hint"] == health.HINT and "hint" not in rows["backups"]
    # The page's order
    assert [r["id"] for r in health.rows_of(DOCTOR)][:4] == ["backups", "model", "disk", "agents"]


def test_nothing_of_the_doctors_own_text_reaches_the_page():
    text = json.dumps(health.rows_of(DOCTOR))
    for secret in ("192.0.2.7", "8080", "nas.example.org", "/mnt", "/home", "syt_", "MATRIX", "abc12345", "logos-agent up",
                   "Provisioning", "/usr/local"):
        assert secret not in text, secret


def test_an_unknown_line_and_a_name_that_is_not_a_plain_name():
    rows = by_id(health.rows_of([{"status": "FAIL", "label": "Something new at 10.0.0.1", "detail": "x"},
                                 {"status": "FAIL", "label": "Sandbox ../etc/passwd", "detail": ""}]))
    assert rows["other"] == {"id": "other", "title": "Other checks", "status": "fail", "text": "Something to fix",
                             "hint": health.HINT}
    assert "passwd" not in json.dumps(rows) and "10.0.0.1" not in json.dumps(rows)


def test_backups_that_never_ran_or_are_late():
    late = health.rows_of([{"status": "WARN", "label": "Backup export", "detail": "last success x (30 h ago)"}])[0]
    assert late["text"] == "Last one 30 h ago: later than it should be" and late["status"] == "warn"
    never = health.rows_of([{"status": "WARN", "label": "Backup export", "detail": "never succeeded here (no x in /y)"}])[0]
    assert never["text"] == "No backup has finished on this machine yet"
    old = health.rows_of([{"status": "FAIL", "label": "Backup export", "detail": "last success x (100 h ago)"}])[0]
    assert old["text"] == "Last one 4 days ago: later than it should be"


def test_the_model_server_off_and_unreachable():
    assert health.rows_of([{"status": "WARN", "label": "Model guard", "detail": ""}])[0]["text"] == "The AI computer is off"
    assert health.rows_of([{"status": "FAIL", "label": "Model guard", "detail": ""}])[0]["text"] == "Logos cannot reach it"


def test_a_doctor_that_cannot_run(monkeypatch):
    import subprocess

    def boom(*a, **k):
        raise subprocess.TimeoutExpired("x", 1)
    monkeypatch.setattr(health.subprocess, "run", boom)
    assert health.run_doctor()[0]["text"] == "Could not run (it took too long)"

    class P:
        stdout = "Traceback: secret at /home/x"
    monkeypatch.setattr(health.subprocess, "run", lambda *a, **k: P())
    rows = health.run_doctor()
    assert rows[0]["status"] == "fail" and "/home" not in json.dumps(rows)


def test_newly_failing_only_once():
    before = [{"id": "backups", "status": "fail"}, {"id": "disk", "status": "ok"}]
    after = [{"id": "backups", "status": "fail"}, {"id": "disk", "status": "fail", "title": "Disk"}]
    assert [r["id"] for r in health.newly_failing(before, after)] == ["disk"]
    assert health.newly_failing(after, after) == []
    assert "Disk: failing" in health.alert_text(health.newly_failing(before, after))["body"]


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def test_check_now_is_rate_limited_and_kept(tmp_path):
    clock = Clock()
    calls = []

    def runner():
        calls.append(1)
        return health.rows_of(DOCTOR)
    h = health.Health(tmp_path / "health.json", runner=runner, clock=clock)
    assert h.view()["rows"] == [] and h.may_ask() == (True, 0)
    data = asyncio.run(h.run("app"))
    assert data["by"] == "app" and len(calls) == 1
    assert json.loads((tmp_path / "health.json").read_text())["rows"] == data["rows"]
    assert (tmp_path / "health.json").stat().st_mode & 0o777 == 0o600
    ok, wait = h.may_ask()
    assert not ok and wait == health.MIN_GAP_S
    clock.t += health.MIN_GAP_S
    assert h.may_ask()[0]
    v = h.view()
    assert v["ran_at"] == 1000.0 and v["counts"]["fail"] == 1 and not v["running"]


def test_one_run_at_a_time(tmp_path):
    import threading
    gate = threading.Event()

    def slow():
        gate.wait(5)
        return []
    h = health.Health(tmp_path / "health.json", runner=slow)

    async def both():
        first = asyncio.ensure_future(h.run("app"))
        await asyncio.sleep(0.05)
        assert h.running and h.may_ask() == (False, 0)
        second = await h.run("schedule")
        gate.set()
        return await first, second
    first, second = asyncio.run(both())
    assert first is not None and second is None


def test_a_red_row_alerts_the_admins(tmp_path, monkeypatch):
    sent = []

    async def send_to(app, username, group, message):
        sent.append((username, group, message["body"]))
        return 1
    from gateway import push
    monkeypatch.setattr(push, "send_to", send_to)
    monkeypatch.setattr(health, "admin_usernames", lambda: ["admin1"])
    h = health.Health(tmp_path / "health.json", runner=lambda: health.rows_of(DOCTOR))
    asyncio.run(h.run("schedule", app=object()))
    assert sent == [("admin1", "health", "Agents: failing. Open Settings › Health.")]
    asyncio.run(h.run("schedule", app=object()))          # still red: no second alert
    assert len(sent) == 1


def test_the_health_kind_is_quiet_until_switched_on():
    from gateway import notify_prefs as np
    assert np.level({}, "health") == "quiet" and not np.should_push({}, "health")
    assert np.should_push({"notify_levels": {"health": "alert"}}, "health")
    assert np.GROUP["health"].get("admin")


def test_a_doctor_that_could_not_run_once_does_not_alert_again(tmp_path, monkeypatch):
    sent = []

    async def alert_admins(app, rows):
        sent.append([r["id"] for r in rows])
        return 1
    monkeypatch.setattr(health, "alert_admins", alert_admins)
    results = [health.rows_of(DOCTOR), health.broken("it took too long"), health.broken("it took too long"),
               health.rows_of(DOCTOR)]
    h = health.Health(tmp_path / "health.json", runner=lambda: results.pop(0))
    for _ in range(4):
        asyncio.run(h.run("schedule", app=object()))
    assert sent == [["agents"], ["doctor"]]                # agents still red after the hiccup: not again
    assert "kept" not in h.read() and h.view()["rows"] == health.rows_of(DOCTOR)


def test_a_scheduled_run_waits_for_an_update_in_progress(tmp_path):
    status = tmp_path / "deploy-status.json"
    assert not health.deploy_running(status)
    status.write_text(json.dumps({"state": "running", "started": "2026-12-07T10:00:00Z"}))
    at = 1796637600.0                                     # 2026-12-07T10:00:00Z
    assert health.deploy_running(status, now=at + 300)
    assert not health.deploy_running(status, now=at + health.DEPLOY_WAIT_S)   # a killed deploy is not waited for
    status.write_text(json.dumps({"state": "done", "started": "2026-12-07T10:00:00Z"}))
    assert not health.deploy_running(status, now=at + 300)
    looks, slept = [True, True, False], []

    async def sleep(s):
        slept.append(s)
    asyncio.run(health.after_deploy(running=lambda: looks.pop(0), sleep=sleep))
    assert slept == [health.DEPLOY_LOOK_S] * 2 and looks == []


def test_a_new_install_has_had_no_update_and_that_is_fine():
    rows = by_id(health.rows_of([{"status": "PASS", "label": "Last deploy", "detail": "none yet: running the version installed"}]))
    assert rows["deploy"] == {"id": "deploy", "title": "Last update", "status": "ok", "text": "None yet"}


def test_a_failing_backup_does_not_alert_from_health_too(tmp_path, monkeypatch):
    """One alert for backups: the Backups widget's (it opens Settings › Backups); Health's alert leaves the row out."""
    sent = []

    async def alert_admins(app, rows):
        sent.append([r["id"] for r in rows])
        return 1
    monkeypatch.setattr(health, "alert_admins", alert_admins)
    late = [dict(c) for c in DOCTOR]
    late[-1].update(status="FAIL", detail="last success 2026-12-01 09:00 (80 h ago)")
    h = health.Health(tmp_path / "health.json", runner=lambda: health.rows_of(late))
    asyncio.run(h.run("schedule", app=object()))
    assert sent == [["agents"]] and h.view()["rows"][0]["status"] == "fail"


def _web(status, detail):
    return by_id(health.rows_of([{"section": "Services", "status": status, "label": "Web search", "detail": detail, "fix": ""}]))["web"]


def test_web_search_has_a_row_in_plain_words():
    assert _web("PASS", "up; 9 of 9 searches answered") == {"id": "web", "title": "Web search", "status": "ok", "text": "Answering"}
    assert _web("WARN", "the last search found nothing, with engines not answering; not answering: brave")["text"] == "The last search found nothing useful"
    bad = _web("FAIL", "the last 3 searches came back with nothing about the search")
    assert bad["status"] == "fail" and bad["text"] == "Not working: searches find nothing useful"
    assert _web("FAIL", "the web reader does not answer")["text"] == "Not answering"
    assert "brave" not in json.dumps(_web("WARN", "x; not answering: brave"))          # the doctor's own text stays off the page


def test_three_searches_in_a_row_gone_wrong_make_a_run_now_and_one_more_when_it_works_again(tmp_path, monkeypatch):
    ok, red = [{"id": "web", "status": "ok"}], [{"id": "web", "status": "fail"}]
    assert health.web_needs_a_run(3, ok) and not health.web_needs_a_run(2, ok) and not health.web_needs_a_run(0, ok)
    assert not health.web_needs_a_run(5, red) and health.web_needs_a_run(0, red)       # said once; and again when it is over
    assert not health.web_needs_a_run(1, red)                                          # still not answering well: nothing new
    assert health.searches_failing(lambda: {"search": {"run": 4}}) == 4
    assert health.searches_failing(lambda: {"status": "ok"}) == 0 and health.searches_failing(lambda: 1 / 0) is None
    assert not health.web_needs_a_run(None, red) and not health.web_needs_a_run(None, ok)      # a reader that does not answer
    assert not health.web_needs_a_run(5, [{"id": "doctor", "status": "fail"}])                # a doctor that could not run

    looks, runs = iter([3, 3]), []

    class Stop(Exception):
        pass

    async def sleep(_s):
        if len(runs) >= 1:
            raise Stop

    class H:
        def read(self):
            return {"rows": ok}

        async def run(self, by, app):
            runs.append(by)
    monkeypatch.setattr(health, "deploy_running", lambda: False)
    with pytest.raises(Stop):
        asyncio.run(health._web_loop({"health": H()}, look=lambda: next(looks), sleep=sleep))
    assert runs == ["schedule"]
