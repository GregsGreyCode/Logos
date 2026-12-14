"""The Linux watcher (infra/gpu-pc/logos-gpu-watch.py), run for real against a small Logos (11 Dec).

A copy of the watcher is started as its own process in a folder of the test's, with a stand-in llama-swap and
llama-server (two shell scripts), and talks over HTTP to a server here that answers the sync call with the real
``gateway.model_pc.sync``. So both sides of the call are exercised together: linking, a model's settings applied
to config.yaml, a download that stops for a named program and goes on where it stopped, a game Steam started,
Look now, a restart, and the watcher updating itself. No network beyond 127.0.0.1, no graphics card."""
import fcntl
import hashlib
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from gateway import model_pc

REPO = Path(__file__).resolve().parents[2]
WATCH = REPO / "infra" / "gpu-pc" / "logos-gpu-watch.py"
VERSION = model_pc.watcher_version(WATCH.read_text())
MID = "example/model-d"
REPO_NAME, FILE = "example/Model-D-GGUF", "Model-D-Q4_K_M.gguf"

pytestmark = pytest.mark.skipif(not sys.platform.startswith("linux") or not os.path.isdir("/proc/self"),
                                reason="the Linux watcher reads /proc")


def until(what, seconds=30.0, every=0.05):
    end = time.time() + seconds
    while time.time() < end:
        got = what()
        if got:
            return got
        time.sleep(every)
    return what()


class Logos:
    """A Logos for one watcher: the sync call answered by gateway.model_pc itself, the watcher file, and a stand-in
    for huggingface.co that sends a file slowly, from where a Range header says, and can be held half way."""

    def __init__(self, tmp_path):
        self.conf = tmp_path / "logos" / "model-pc.json"
        self.token = model_pc.new_token(self.conf, "linux")
        self.lock = threading.Lock()                    # the test changes the settings while the watcher calls
        self.calls, self.fetched, self.ranges = [], 0, []
        self.watcher_bytes = WATCH.read_bytes()
        self.file = os.urandom(600_000)
        self.hold = threading.Event()                   # set: the file stops flowing after its first part
        self.held = threading.Event()
        me = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.0"

            def log_message(self, *a):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
                with me.lock:
                    if self.path != model_pc.SYNC_PATH or not model_pc.token_ok(model_pc.load(me.conf), self.headers.get("Authorization", "")):
                        self.send_response(404); self.end_headers(); return
                    out = json.dumps(model_pc.sync(body, me.conf)).encode()
                    me.calls.append(body)
                self.send_response(200); self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(out))); self.end_headers(); self.wfile.write(out)

            def do_GET(self):
                if self.path == "/api/v2/model-pc/watch.py":
                    me.fetched += 1
                    assert "Authorization" not in self.headers          # a public path: the token is never sent to it
                    self.send_response(200); self.end_headers(); self.wfile.write(me.watcher_bytes); return
                if self.path != f"/{REPO_NAME}/resolve/main/{FILE}":
                    self.send_response(404); self.end_headers(); return
                start = 0
                asked = self.headers.get("Range")
                me.ranges.append(asked)
                if asked:
                    start = int(asked.split("=")[1].rstrip("-"))
                    self.send_response(206)
                    self.send_header("Content-Range", f"bytes {start}-{len(me.file) - 1}/{len(me.file)}")
                else:
                    self.send_response(200)
                self.end_headers()
                try:
                    for at in range(start, len(me.file), 50_000):
                        self.wfile.write(me.file[at:at + 50_000]); self.wfile.flush()
                        if me.hold.is_set() and at >= start + 100_000:
                            me.held.set()
                            while me.hold.is_set():
                                time.sleep(0.05)
                        time.sleep(0.01)
                except OSError:
                    pass                                # the watcher stopped the download

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def change(self, what, *args, **kw):
        with self.lock:
            return what(*args, **kw)

    def view(self):
        with self.lock:
            return model_pc.view(self.conf)

    def last(self):
        return self.calls[-1] if self.calls else {}

    def close(self):
        self.hold.clear()
        self.server.shutdown(); self.server.server_close()


class Pc:
    """The folder a set-up would leave (~/llama), with stand-ins for the two programs, and the watcher running in it."""

    def __init__(self, tmp_path, logos):
        self.home, self.dir = tmp_path / "home", tmp_path / "home" / "llama"
        (self.dir / "llama.cpp").mkdir(parents=True)
        (self.dir / "models").mkdir()
        self.bin = tmp_path / "bin"; self.bin.mkdir()
        self.script("llama-swap", '#!/bin/sh\necho "$@" > "$(dirname "$0")/swap-args.txt"\nwhile :; do sleep 1; done\n')
        self.script("llama.cpp/llama-server", '#!/bin/sh\necho "version: 4242 (abc1234)"\necho "built with cc for x86_64-linux-gnu"\n')
        (self.dir / "llama.cpp" / "logos-build.txt").write_text("vulkan\n")
        self.watch = self.dir / "logos-gpu-watch.py"
        shutil.copy(WATCH, self.watch)                   # a copy: updating itself must never touch the repo's file
        # A stand-in for notify-send: it writes down what it was asked to show.
        self.notices = tmp_path / "notices.txt"
        self.script_at(self.bin / "notify-send", f'#!/bin/sh\necho "$@" >> "{self.notices}"\n')
        self.hand = self.dir / "models" / "Hand-Q4_K_M.gguf"
        self.hand.write_bytes(b"GGUF" + b"\0" * 100)
        (self.dir / "logos-link.json").write_text(json.dumps({"url": logos.url, "token": logos.token}))
        self.env = {**os.environ, "HOME": str(self.home), "LOGOS_LLAMA_DIR": str(self.dir),
                    "LOGOS_WATCH_TEST": json.dumps({"hf": logos.url, "every": 0.2, "quiet": 1.0, "reserve": 1, "retry": 0.3,
                                                      "notify": str(self.bin / "notify-send")}),
                    "DBUS_SESSION_BUS_ADDRESS": "unix:path=/nonexistent/bus"}
        self.proc = subprocess.Popen([sys.executable, str(self.watch)], env=self.env, start_new_session=True)
        self.others = []

    def script(self, name, text):
        f = self.dir / name
        f.write_text(text); f.chmod(0o755)

    def script_at(self, f, text):
        f.write_text(text); f.chmod(0o755)

    def shown(self):
        return self.notices.read_text() if self.notices.exists() else ""

    def program(self, name, *args, via=None):
        """A program of that name, running: a script of that name that only waits. The kernel names the process after
        the script's file. (It was a copy of sleep: where sleep is one program of many names, as on CI, the copy
        refuses to run under a name it does not know.)"""
        exe = self.bin / name
        if not exe.exists():
            exe.write_text(f"#!{sys.executable}\nimport time\ntime.sleep(300)\n"); exe.chmod(0o755)
        p = subprocess.Popen(via or [str(exe), "300"], start_new_session=True)
        self.others.append(p)
        return p

    def swap_pid(self):
        for pid in filter(str.isdigit, os.listdir("/proc")):
            try:
                argv = Path(f"/proc/{pid}/cmdline").read_bytes().split(b"\0")
            except OSError:
                continue
            if str(self.dir / "llama-swap").encode() in argv[:2]:
                return int(pid)
        return 0

    def log(self):
        f = self.dir / "logos-gpu-watch.log"
        return f.read_text() if f.exists() else ""

    def close(self):
        for p in [self.proc] + self.others:
            try:
                os.killpg(p.pid, signal.SIGKILL)
            except OSError:
                pass
            p.wait(5)


def stop(p):
    os.killpg(p.pid, signal.SIGKILL)
    p.wait(5)


# The watcher reads every program on the computer (as it must: a game is any program of that name), so two running
# at once, on two test workers or two test runs, saw each other's "ExampleGame" and Steam game and paused for them
# (13 Dec: the model was not back after the test's own game closed). One watcher test runs at a time on a computer.
ONE_AT_A_TIME = Path(tempfile.gettempdir()) / "logos-test-linux-watcher.lock"


@pytest.fixture
def pair(tmp_path):
    with open(ONE_AT_A_TIME, "a") as lock:
        signal.alarm(0)                     # conftest's 30 s per test: counted from its turn, not from the wait for it
        end = time.time() + 300
        while True:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                assert time.time() < end, f"another watcher test held {ONE_AT_A_TIME} for 5 minutes"
                time.sleep(0.1)
        signal.alarm(30)
        logos = Logos(tmp_path)
        pc = Pc(tmp_path, logos)
        try:
            yield logos, pc
        finally:
            pc.close(); logos.close()
            if os.environ.get("SHOW_WATCH_LOG"):
                print(pc.log())


def test_the_file_says_its_version_when_asked_and_starts_nothing():
    r = subprocess.run([sys.executable, str(WATCH), "--check"], capture_output=True, text=True, timeout=30,
                       env={**os.environ, "LOGOS_LLAMA_DIR": "/nonexistent/llama"})
    assert r.returncode == 0 and r.stdout.strip() == VERSION and VERSION.startswith("linux.")


def test_the_watcher_links_applies_downloads_pauses_and_updates_itself(pair, monkeypatch):
    logos, pc = pair
    # Ten steps of a real watcher, each several of its passes and each waited for with until(): 14 s on a quiet
    # machine, 27 s on one at load 29 (13 Dec), so conftest's 30 s for any test ran out on the last step. 90 s here.
    signal.alarm(90)
    models = str(pc.dir / "models")

    # Linked: its first call says what it is, where its models go, which llama.cpp build it runs and the files it has.
    first = until(lambda: logos.calls and logos.calls[0])
    assert first, pc.log()
    assert first["watcher"] == VERSION and first["models_dir"] == models and first["build"] == "4242 abc1234 vulkan"
    assert first["files"] == [{"path": str(pc.hand), "size": 104}] and first["running"] is False and first["applied"] == ""
    assert isinstance(first["running_now"], list) and first["running_games"] == [] and first["game"] == ""
    v = logos.view()
    assert v["os"] == "linux" and v["heard"] and v["watcher_state"] == "" and v["watcher"] == v["watcher_served"] == VERSION
    # ...and what the machine has (linux.2): in the first call, kept by Logos, and not said again on every call.
    hw = first["hardware"]
    assert set(hw) <= {"gpus", "memory", "disk_free", "threads"} and isinstance(hw["gpus"], list) and hw["memory"] > 2 ** 26 and hw["threads"] >= 1
    assert v["hardware"]["memory"] == hw["memory"] and v["hardware"]["threads"] == hw["threads"] and v["hardware"]["disk_free"] is not None
    assert until(lambda: len(logos.calls) >= 3) and all("hardware" not in c for c in logos.calls[1:3])
    assert not (pc.dir / "config.yaml").exists() and pc.swap_pid() == 0              # no model in Logos: nothing written, nothing started

    # A model's settings: config.yaml is written from them, by the watcher, and llama-swap is started with it.
    logos.change(model_pc.set_models, [
        {"id": "example/hand", "model": str(pc.hand), "thinking": "low", "n_cpu_moe": 3, "window": 8192},
        {"id": "example/missing", "model": models + "/Not-Here.gguf"}], logos.conf)
    assert until(lambda: logos.view()["applied"] and logos.view()["running"]), pc.log()
    config = (pc.dir / "config.yaml").read_text()
    server = str(pc.dir / "llama.cpp" / "llama-server")
    assert '  "example/hand":\n    cmd: >\n      "%s" --port ${PORT}\n      -m "%s"\n' % (server, pc.hand) in config
    assert "-c 8192 --parallel 1 --kv-unified" in config and "-ngl 99 --n-cpu-moe 3 " in config and "-ctk q8_0 -ctv q8_0" in config
    assert '--chat-template-kwargs "{\\"reasoning_effort\\":\\"low\\"}"' in config and "ttl: 0" in config
    assert "example/missing" not in config and "Not-Here.gguf: " not in config
    assert logos.view()["error"] == f"example/missing: the model file is not on this PC: {models}/Not-Here.gguf"
    assert (pc.dir / "swap-args.txt").read_text().split() == ["--config", str(pc.dir / "config.yaml"), "--listen", "0.0.0.0:8080", "-watch-config"]
    swap = pc.swap_pid()
    assert swap

    # A download: asked of the PC as a project, a file and its size. Held half way, as on a slow line.
    def ask():
        conf = model_pc.load(logos.conf)
        conf["found"] = {MID: {"name": "Model D", "note": "Q4_K_M, from example.", "repo": REPO_NAME,
                               "model": {"file": FILE, "size": len(logos.file)},
                               "settings": {"window": 4096, "parallel": 1, "gpu_layers": 99, "kv_cache": "q8_0", "thinking": "default"}}}
        conf["downloads"] = [MID]
        model_pc.save(conf, logos.conf)
    logos.hold.set()
    logos.change(ask)
    part = pc.dir / "models" / (FILE + ".part")
    assert until(lambda: logos.held.is_set() and part.exists() and part.stat().st_size >= 100_000), pc.log()
    assert until(lambda: [d for d in logos.view()["downloads"] if d["state"] == "downloading" and 0 < d["got"] < d["size"]]), logos.view()["downloads"]
    assert logos.ranges == [None]

    # A program on the "Pauses for" list starts: the model stops, the download waits for it and keeps its part.
    logos.change(model_pc.add_game, "examplegame.exe", "games", logos.conf)             # any case, with or without .exe
    game = pc.program("ExampleGame")
    assert until(lambda: logos.last().get("game") == "examplegame" and logos.last().get("paused_for") == "examplegame"), pc.log()
    assert until(lambda: logos.last().get("running") is False and pc.swap_pid() == 0), pc.log()
    d = until(lambda: [d for d in logos.view()["downloads"] if d["state"] == "paused"])
    assert d and d[0]["game"] == "examplegame" and 0 < d[0]["got"] < d[0]["size"]
    assert logos.view()["game"] == "examplegame" and part.exists() and not (pc.dir / "models" / FILE).exists()
    assert until(lambda: "The model is paused" in pc.shown()), pc.log()                 # one notice, naming the program
    assert "examplegame" in pc.shown() and "Models > Pause the model" in pc.shown() and pc.shown().count("The model is paused") == 1
    # Look now, while it runs: what runs is told by name only, and the games it counts.
    looks = sum("running_now" in c for c in logos.calls)
    logos.change(model_pc.ask_look, logos.conf)
    assert until(lambda: sum("running_now" in c for c in logos.calls) > looks), pc.log()
    look = [c for c in logos.calls if "running_now" in c][-1]
    assert look["running_games"] == ["examplegame"] and all("/" not in n for n in look["running_now"]) and len(look["running_now"]) <= 8
    assert logos.view()["seen_games"][0]["name"] == "examplegame" and logos.view()["seen_games"][0]["how"] == "name"
    logos.hold.clear()                                   # the line is back: the stopped download takes nothing more
    time.sleep(0.5)
    got_while_paused = part.stat().st_size
    assert got_while_paused < len(logos.file) and len(logos.ranges) == 1                 # and none is started during the pause

    # It closes: after the quiet time the model is back and the download goes on from where it stopped.
    stop(game)
    assert until(lambda: "The model is back" in pc.shown()), pc.log()
    assert until(lambda: (pc.dir / "models" / FILE).exists()), pc.log()
    assert hashlib.sha256((pc.dir / "models" / FILE).read_bytes()).digest() == hashlib.sha256(logos.file).digest()
    assert len(logos.ranges) == 2 and logos.ranges[1] == f"bytes={got_while_paused}-" and not part.exists()
    # Every file there: Logos adds the model with a path in the folder the PC named, and the PC serves it.
    assert until(lambda: [m for m in logos.view()["models"] if m["id"] == MID] and logos.view()["applied"] and logos.view()["running"]), pc.log()
    v = logos.view()
    assert v["downloads"] == [] and [m["model"] for m in v["models"] if m["id"] == MID] == [f"{models}/{FILE}"]
    assert f'-m "{models}/{FILE}"' in (pc.dir / "config.yaml").read_text() and v["game"] == ""
    swap2 = pc.swap_pid()
    assert swap2 and swap2 != swap                       # started again with the new settings
    log = pc.log()
    for line in ("downloads wait while examplegame runs", "model off: examplegame is running", "downloads go on", f"downloaded {FILE}",
                 "config.yaml written from Logos: 2 model(s)"):
        assert line in log, line

    # Restart the model server, asked for in Logos.
    logos.change(model_pc.ask_restart, logos.conf)
    assert until(lambda: pc.swap_pid() not in (0, swap2) and logos.view()["applied"]), pc.log()
    assert "restart asked for in Logos" in pc.log()

    # A game Steam started (under "reaper SteamLaunch ..."), on no list: counted by itself, and told to Logos as found
    # by the PC. Named under "Never pauses for", it no longer counts.
    reaper = pc.bin / "reaper"
    # The game: the Python program itself under the game's name (its file, and so its process, has the name whatever
    # the system's sleep is), told to wait.
    shutil.copy(os.path.realpath(sys.executable), pc.bin / "ExampleSteamGame")
    import sysconfig
    reaper.write_text('#!/bin/sh\nPYTHONHOME="%s" LD_LIBRARY_PATH="%s" "%s" -S -c "import time; time.sleep(300)" &\nwait\n'
                      % (sys.base_prefix, sysconfig.get_config_var("LIBDIR") or "", pc.bin / "ExampleSteamGame")); reaper.chmod(0o755)
    steam = pc.program("reaper", via=["/bin/sh", str(reaper), "SteamLaunch", "AppId=480", "--", "ExampleSteamGame"])
    assert until(lambda: logos.last().get("game") == "ExampleSteamGame" and pc.swap_pid() == 0), pc.log()
    assert {"name": "ExampleSteamGame", "how": "folder"}.items() <= logos.view()["seen_games"][0].items()
    logos.change(model_pc.add_game, "ExampleSteamGame", "not_games", logos.conf)
    assert until(lambda: logos.last().get("game") == "" and logos.last().get("paused_for") == "" and pc.swap_pid()), pc.log()
    stop(steam)
    swap3 = pc.swap_pid()

    # Logos serves another version: the watcher fetches it, checks it against the hash named, and goes on as it.
    new = WATCH.read_text().replace(f"VERSION = '{VERSION}'", "VERSION = 'linux.test2'").encode()
    logos.watcher_bytes = new
    named = {"version": "linux.test2", "sha256": hashlib.sha256(new).hexdigest()}
    real = model_pc.served_for
    monkeypatch.setattr(model_pc, "served_for", lambda os_name: named if os_name == "linux" else real(os_name))
    assert until(lambda: logos.last().get("watcher") == "linux.test2"), pc.log()
    assert pc.watch.read_bytes() == new and Path(str(pc.watch) + ".previous").read_bytes() == WATCH.read_bytes()
    assert logos.fetched == 1 and pc.proc.poll() is None and not Path(str(pc.watch) + ".new").exists()
    assert json.loads((pc.dir / "logos-update.json").read_text())["ok"] is True
    assert pc.swap_pid() == swap3                          # the model server was left running
    assert f"watcher updated from version {VERSION} to linux.test2" in pc.log() and "watch started (version linux.test2)" in pc.log()
    v = logos.view()
    assert v["watcher_state"] == "" and v["watcher"] == "linux.test2" and v["applied"] and v["running"]
    assert WATCH.read_bytes() != new                       # the repo's own file was never the one replaced
    # The token never left for anywhere but the sync call, and the link file is as it was.
    assert json.loads((pc.dir / "logos-link.json").read_text()) == {"url": logos.url, "token": logos.token}


def test_notices_follow_logos_switch_and_a_missing_program_is_reported_not_fatal(pair):
    logos, pc = pair
    logos.change(model_pc.set_models, [{"id": "example/hand", "model": str(pc.hand), "window": 8192}], logos.conf)
    assert until(lambda: logos.view()["applied"] and logos.view()["running"]), pc.log()
    logos.change(model_pc.add_game, "examplegame", "games", logos.conf)
    # The switch off: the model still stops and comes back, and nothing is shown.
    logos.change(model_pc.set_notify, False, logos.conf)
    assert until(lambda: logos.calls and logos.last().get("running") is True)
    time.sleep(0.5)
    game = pc.program("ExampleGame")
    assert until(lambda: logos.last().get("running") is False and pc.swap_pid() == 0), pc.log()
    stop(game)
    assert until(lambda: logos.view()["running"] and pc.swap_pid()), pc.log()
    assert pc.shown() == ""
    # On again, with no notify-send: the watcher goes on, and says why on the page.
    (pc.bin / "notify-send").unlink()
    logos.change(model_pc.set_notify, True, logos.conf)
    time.sleep(0.6)
    game = pc.program("ExampleGame")
    assert until(lambda: logos.last().get("running") is False and pc.swap_pid() == 0), pc.log()
    assert until(lambda: logos.last().get("notice_error") == "notify-send is not installed"), pc.log()
    assert until(lambda: logos.view()["notice_error"] == "notify-send is not installed")
    stop(game)
    assert until(lambda: logos.view()["running"] and pc.swap_pid()), pc.log()      # the model came back all the same


def test_a_watcher_file_that_does_not_have_the_hash_named_is_refused_and_not_fetched_again(pair, monkeypatch):
    logos, pc = pair
    assert until(lambda: logos.calls), pc.log()
    new = WATCH.read_text().replace(f"VERSION = '{VERSION}'", "VERSION = 'linux.test2'").encode()
    logos.watcher_bytes = new + b"\n# altered on its way\n"
    real = model_pc.served_for
    monkeypatch.setattr(model_pc, "served_for", lambda os_name: {"version": "linux.test2", "sha256": hashlib.sha256(new).hexdigest()}
                        if os_name == "linux" else real(os_name))
    assert until(lambda: "sha256" in logos.last().get("update_error", "")), pc.log()
    assert logos.last()["update_error"] == "the watcher could not update itself to version linux.test2: the file fetched does not have the sha256 Logos named"
    calls = len(logos.calls)
    assert until(lambda: len(logos.calls) >= calls + 5)
    assert logos.fetched == 1 and logos.last()["watcher"] == VERSION                       # one try an hour, and still the old one
    assert pc.watch.read_bytes() == WATCH.read_bytes() and not Path(str(pc.watch) + ".new").exists() and not Path(str(pc.watch) + ".previous").exists()
    v = logos.view()
    assert v["watcher_state"] == "old" and "sha256" in v["watcher_error"]
    assert json.loads((pc.dir / "logos-update.json").read_text())["ok"] is False


def test_a_wrong_token_gets_nothing_and_the_watcher_goes_on_with_what_it_has(tmp_path):
    logos = Logos(tmp_path)
    try:
        logos.token = "x" * 43                            # the link file then holds a token Logos never made
        pc = Pc(tmp_path, logos)
        try:
            assert until(lambda: "Logos not reached: HTTP Error 404" in pc.log()), pc.log()
            assert logos.calls == [] and pc.proc.poll() is None and not (pc.dir / "config.yaml").exists()
        finally:
            pc.close()
    finally:
        logos.close()


# ── what the computer has, and a file kept under another name (linux.2) ─────

def _module(monkeypatch, tmp_path):
    """The watcher file as a module (nothing runs on import), with its folder in tmp_path."""
    import importlib.util
    monkeypatch.setenv("LOGOS_LLAMA_DIR", str(tmp_path / "llama"))
    spec = importlib.util.spec_from_file_location("logos_gpu_watch_under_test", WATCH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_the_hardware_is_read_from_nvidia_smi_or_the_drivers_own_files(tmp_path, monkeypatch):
    w = _module(monkeypatch, tmp_path)
    proc = tmp_path / "proc"; proc.mkdir()
    (proc / "meminfo").write_text("MemTotal:       65741236 kB\nMemFree:         1000000 kB\n")
    sys_root = tmp_path / "sys"
    # An NVIDIA card: nvidia-smi's own line, in MiB.
    got = w.hardware(smi=lambda: "NVIDIA GeForce RTX 4060 Ti, 16303, 15000\nNVIDIA Example, [N/A], 5\n", sys_root=str(sys_root), proc_root=str(proc),
                     models_dir=str(tmp_path / "llama" / "models"))
    assert got["gpus"] == [{"name": "NVIDIA GeForce RTX 4060 Ti", "memory": 16303 * 2 ** 20, "free": 15000 * 2 ** 20}]
    assert got["memory"] == 65741236 * 1024 and got["threads"] == os.cpu_count()
    assert abs(got["disk_free"] - shutil.disk_usage(tmp_path).free) < 2 ** 30          # the folder is not made yet: its nearest parent's disk
    # No nvidia-smi: the cards whose driver says their memory (AMD), by maker; one that does not is not listed.
    for name, vendor, total, used in (("card0", "0x1002", "17163091968", "1163091968"), ("card1", "0x8086", None, None), ("card1-DP-1", "0x1002", "1", "0")):
        dev = sys_root / "class" / "drm" / name / "device"
        dev.mkdir(parents=True)
        (dev / "vendor").write_text(vendor + "\n")
        if total:
            (dev / "mem_info_vram_total").write_text(total + "\n"); (dev / "mem_info_vram_used").write_text(used + "\n")
    got = w.hardware(smi=lambda: "", sys_root=str(sys_root), proc_root=str(proc))
    assert got["gpus"] == [{"name": "AMD graphics card", "memory": 17163091968, "free": 16000000000}]
    # Nothing to read: no card, and what cannot be read is left out, never guessed.
    bare = w.hardware(smi=lambda: "", sys_root=str(tmp_path / "none"), proc_root=str(tmp_path / "none"))
    assert bare["gpus"] == [] and "memory" not in bare
    # What Logos keeps of it is the same figures.
    from gateway import model_fit
    kept = model_fit.hardware(got)
    assert kept["gpus"][0]["memory"] == 17163091968 and kept["memory"] == got["memory"]
    assert w._smi() == "" or isinstance(w._smi(), str)                                  # no such program here: nothing, no error


def test_a_file_is_kept_under_the_name_logos_gives_and_never_under_a_path(tmp_path, monkeypatch):
    w = _module(monkeypatch, tmp_path)
    models = tmp_path / "llama" / "models"; models.mkdir(parents=True)
    (models / "mmproj-Example-9B-BF16.gguf.part").write_bytes(b"x" * 1000)             # fetched whole, not yet named
    w.sync_downloads([{"repo": "example/Example-9B-GGUF", "file": "mmproj-BF16.gguf", "size": 1000, "as": "mmproj-Example-9B-BF16.gguf"},
                      {"repo": "example/Example-9B-GGUF", "file": "mmproj-F16.gguf", "size": 1000, "as": "../outside.gguf"},
                      {"repo": "example/Example-9B-GGUF", "file": "mmproj-F32.gguf", "size": 1000, "as": "notes.txt"}], "ExampleGame")
    assert w.downloads == [{"file": "mmproj-Example-9B-BF16.gguf", "got": 1000, "state": "done"},
                           {"file": "mmproj-F16.gguf", "got": 0, "state": "refused"}, {"file": "mmproj-F32.gguf", "got": 0, "state": "refused"}]
    assert sorted(p.name for p in models.iterdir()) == ["mmproj-Example-9B-BF16.gguf"] and not (tmp_path / "llama" / "outside.gguf").exists()
    assert w.hardware_sent == 0.0                                                       # the free space is told again


# ── a model in several files (linux.5, 14 Dec) ──────────────────────────────

def test_a_split_models_parts_are_fetched_from_their_folder_kept_side_by_side_and_done_only_at_their_size(tmp_path, monkeypatch):
    """Unsloth keeps each of a model's parts in a folder of its project ("UD-IQ3_XXS/x-00001-of-00002.gguf"). Every part
    is fetched from there and kept in models/ under its own name, so llama-server finds the second beside the first.
    The free space is counted for the parts together, and a file of another size is never 'done'."""
    import threading as th
    w = _module(monkeypatch, tmp_path)
    models = tmp_path / "llama" / "models"; models.mkdir(parents=True)
    urls = []

    class Fetch:                                         # stands in for the download: the whole file at once
        def __init__(self, url, part, size):
            self.url, self.part, self.size, self.error, self.stop = url, part, size, None, th.Event()

        def start(self):
            urls.append(self.url)
            Path(self.part).write_bytes(b"x" * self.size)

        def is_alive(self):
            return False

    monkeypatch.setattr(w, "Fetch", Fetch)
    want = [{"repo": "example/Model-E-GGUF", "file": "UD-Q3/Model-E-UD-Q3-00001-of-00002.gguf", "size": 3000},
            {"repo": "example/Model-E-GGUF", "file": "UD-Q3/Model-E-UD-Q3-00002-of-00002.gguf", "size": 2000},
            {"repo": "example/Model-E-GGUF", "file": "../Model-E-UD-Q3-00002-of-00002.gguf", "size": 2000},
            {"repo": "example/Model-E-GGUF", "file": "a/b/c/Model-E.gguf", "size": 10}]
    # Room for each part alone, not for both: the second waits.
    free = 3000 + w.RESERVE + 1000
    monkeypatch.setattr(w.shutil, "disk_usage", lambda p: shutil._ntuple_diskusage(10 ** 12, 10 ** 12 - free, free))
    w.sync_downloads(want, "")
    assert urls == [f"{w.HF}/example/Model-E-GGUF/resolve/main/UD-Q3/Model-E-UD-Q3-00001-of-00002.gguf"]
    assert [d["state"] for d in w.downloads] == ["downloading", "no room", "refused", "refused"]
    free = 10 ** 11
    w.sync_downloads(want, "")                           # the first is whole now: named; the second starts
    assert urls[-1].endswith("/resolve/main/UD-Q3/Model-E-UD-Q3-00002-of-00002.gguf") and len(urls) == 2
    w.sync_downloads(want, "")
    assert w.downloads[:2] == [{"file": "Model-E-UD-Q3-00001-of-00002.gguf", "got": 3000, "state": "done"},
                               {"file": "Model-E-UD-Q3-00002-of-00002.gguf", "got": 2000, "state": "done"}]
    assert sorted(p.name for p in models.iterdir()) == ["Model-E-UD-Q3-00001-of-00002.gguf", "Model-E-UD-Q3-00002-of-00002.gguf"]
    # A file there under that name with another size is not the one asked for.
    (models / "Model-E-UD-Q3-00002-of-00002.gguf").write_bytes(b"x" * 1999)
    w.sync_downloads(want[:2], "")
    assert w.downloads[1] == {"file": "Model-E-UD-Q3-00002-of-00002.gguf", "got": 1999, "state": "wrong size"}
