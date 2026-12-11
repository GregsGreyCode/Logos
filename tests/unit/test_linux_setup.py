"""The Linux set-up script (infra/gpu-pc/logos-linux-setup.sh), run in a home folder of the test's (11 Dec).

Nothing of this machine is touched: HOME is a temporary folder, and systemctl, loginctl, sudo, nvidia-smi, ip,
ldconfig and curl are stand-ins that note what they were asked. curl answers from files here: GitHub's list of
releases (shaped like the real one, read 11 Dec 2026: llama-b<N>-bin-ubuntu-cuda-12.8-x64.tar.gz and so on, each
with its sha256 "digest"), small archives laid out like the real ones, and the watcher from this repo. So the choice
of build, the checks and what is written are exercised without a network or a graphics card."""
import hashlib
import io
import json
import os
import platform
import shutil
import stat
import subprocess
import sys
import tarfile
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "infra" / "gpu-pc" / "logos-linux-setup.sh"
WATCH = REPO / "infra" / "gpu-pc" / "logos-gpu-watch.py"
ARCH = {"x86_64": ("x64", "amd64"), "aarch64": ("arm64", "arm64")}.get(platform.machine())
STATUS = "/api/v2/model-pc/status"
URL, TOKEN = "http://logos.example.org:8091", "t" * 43

pytestmark = pytest.mark.skipif(not sys.platform.startswith("linux") or ARCH is None or os.geteuid() == 0 or not shutil.which("bash"),
                                reason="the set-up is for Linux on x64 or arm64, as an ordinary user")


def test_the_script_reads_as_bash():
    assert subprocess.run(["bash", "-n", str(SCRIPT)], capture_output=True, text=True).stderr == ""
    text = SCRIPT.read_text()
    assert text.startswith("# logos-linux-setup.sh:") and text.rstrip().endswith('main "$@"')      # nothing runs from a line cut short
    assert "sudo " not in text.split("# ── the firewall")[0].split("main() {")[1].replace("sudo apt-get", "").replace("sudo dnf", "").replace("sudo pacman", "")


@pytest.mark.skipif(not shutil.which("shellcheck"), reason="shellcheck is not installed here")
def test_shellcheck_finds_no_error():
    r = subprocess.run(["shellcheck", "-s", "bash", "-S", "error", str(SCRIPT)], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout


def _tar(members):
    data = io.BytesIO()
    with tarfile.open(fileobj=data, mode="w:gz") as t:
        for name, text, mode in members:
            raw = text.encode()
            info = tarfile.TarInfo(name); info.size = len(raw); info.mode = mode
            t.addfile(info, io.BytesIO(raw))
    return data.getvalue()


class Box:
    """A computer for the script: a home, stand-in tools first on the PATH, and what "GitHub" and "Logos" hold."""

    def __init__(self, tmp_path, driver="581.42", kinds=("cuda-12.8", "cuda-13.5", "vulkan", ""), linger="yes", break_sha="", firewalld=False, status=True):
        self.home, self.bin, self.web = tmp_path / "home", tmp_path / "bin", tmp_path / "web"
        for d in (self.home, self.bin, self.web):
            d.mkdir()
        self.asked = tmp_path / "asked.txt"
        a, swap_a = ARCH
        server = '#!/bin/sh\necho "version: 13146 (abc1234)"\n'
        assets, self.urls = [], {}

        def asset(name, data):
            (self.web / name).write_bytes(data)
            url = f"https://github.com/example/releases/download/x/{name}"
            self.urls[url] = str(self.web / name)
            sha = hashlib.sha256(data).hexdigest()
            assets.append({"name": name, "browser_download_url": url, "digest": "sha256:" + ("0" * 64 if name == break_sha else sha)})
        for kind in kinds:
            name = f"llama-b13146-bin-ubuntu-{kind + '-' if kind else ''}{a}.tar.gz"
            asset(name, _tar([("llama-b13146/llama-server", server, 0o755), ("llama-b13146/libllama.so.1", kind or "cpu", 0o644)]))
            if kind.startswith("cuda"):
                folder = f"cudart-llama-b13146-bin-ubuntu-{kind}-{a}"
                asset(folder + ".tar.gz", _tar([(f"{folder}/libcublas.so.{kind[5:7]}", "cuda", 0o644)]))
        # What a release also holds, which must never be picked: Windows, macOS, other processors.
        for other in ("llama-b13146-bin-win-cuda-12.4-x64.zip", "llama-b13146-bin-macos-arm64.tar.gz", "llama-b13146-bin-ubuntu-s390x.tar.gz",
                      "llama-b13146-bin-ubuntu-rocm-10.0-x64.tar.gz", "llama-b13146-bin-ubuntu-26.04-s390x.tar.gz"):
            asset(other, b"not for this computer")
        llama = [{"tag_name": "b13147", "assets": []}, {"tag_name": "b13146", "assets": assets}]       # the newest has no files yet
        assets = []
        asset(f"llama-swap_280_linux_{swap_a}.tar.gz", _tar([("README.md", "x", 0o644), ("llama-swap", "#!/bin/sh\nsleep 1\n", 0o755)]))
        asset("llama-swap_280_windows_amd64.zip", b"no")
        for repo, releases in (("ggml-org/llama.cpp", llama), ("mostlygeek/llama-swap", [{"tag_name": "v280", "assets": assets}])):
            f = self.web / (repo.replace("/", "-") + ".json")
            f.write_text(json.dumps(releases))
            self.urls[f"https://api.github.com/repos/{repo}/releases?per_page=10"] = str(f)
        self.urls[f"{URL}/api/v2/model-pc/watch.py"] = str(WATCH)
        if status:                                       # what Logos says of this computer at the end (the status call)
            (self.web / "status.json").write_text(json.dumps({
                "heard": True, "done": True, "pc": "Example Graphics with 16 GB, 32 GB of memory", "watcher": "running: Logos has heard from it.",
                "model": "Logos chose Example Model (9.8 GB) for this PC. It is downloading now: 1.0 of 9.8 GB."}))
            self.urls[f"{URL}{STATUS}"] = str(self.web / "status.json")
        (tmp_path / "urls.json").write_text(json.dumps(self.urls))
        note = f'echo "$(basename "$0") $*" >> "{self.asked}"\n'
        tools = {
            "curl": f"""#!{sys.executable}
import json, shutil, sys
args, out, url = sys.argv[1:], None, None
for i, a in enumerate(args):
    if a == "-o": out = args[i + 1]
    if a.startswith("http"): url = a
open({str(self.asked)!r}, "a").write("curl " + url + "\\n")
found = json.load(open({str(tmp_path / 'urls.json')!r})).get(url)
if not found or not out: sys.exit(22)
shutil.copyfile(found, out)
""",
            "systemctl": "#!/bin/sh\n" + note + 'case "$*" in *firewalld*) exit %d;; esac\nexit 0\n' % (0 if firewalld else 3),
            "loginctl": "#!/bin/sh\n" + note + f'case "$1" in show-user) echo {linger};; enable-linger) {"exit 0" if linger == "yes" else "exit 1"};; esac\n',
            "sudo": "#!/bin/sh\n" + note + "exit 0\n",
            "sleep": "#!/bin/sh\nexit 0\n",
            "ldconfig": "#!/bin/sh\necho '	libvulkan.so.1 (libc6,x86-64) => /usr/lib/libvulkan.so.1'\n",
            "ip": '#!/bin/sh\ncase "$*" in *route*) echo "default via 192.0.2.1 dev eth0 proto dhcp metric 100";; '
                  '*addr*) echo "2: eth0    inet 192.0.2.57/24 brd 192.0.2.255 scope global dynamic eth0";; esac\n',
        }
        if driver:
            tools["nvidia-smi"] = f"#!/bin/sh\necho {driver}\n"
        for name, text in tools.items():
            (self.bin / name).write_text(text); (self.bin / name).chmod(0o755)
        self.env = {"HOME": str(self.home), "PATH": f"{self.bin}:{os.environ['PATH']}", "XDG_RUNTIME_DIR": str(tmp_path), "LANG": "C"}
        self.dir = self.home / "llama"

    def run(self, *args, url=URL, token=TOKEN, stdin=False):
        if self.asked.exists():
            self.asked.unlink()
        cmd = ["bash", "-s", "--"] if stdin else ["bash", str(SCRIPT)]
        r = subprocess.run(cmd + ["--url", url, "--token", token, *args], env=self.env, capture_output=True, text=True, timeout=120,
                           input=SCRIPT.read_text() if stdin else None)
        r.asked = self.asked.read_text().splitlines() if self.asked.exists() else []
        return r


def test_one_go_installs_the_build_for_the_card_the_watcher_the_link_and_the_service(tmp_path):
    box = Box(tmp_path)                                  # an NVIDIA card, driver 581: CUDA 13
    r = box.run(stdin=True)                              # as pasted: curl ... | bash -s -- --url ... --token ...
    assert r.returncode == 0, r.stdout + r.stderr
    a = ARCH[0]
    llama = box.dir / "llama.cpp"
    assert (llama / "llama-server").stat().st_mode & 0o111 and (llama / "libllama.so.1").read_text() == "cuda-13.5"
    assert (llama / "libcublas.so.13").exists() and (llama / "logos-build.txt").read_text() == "cuda-13.5\n"
    assert (box.dir / "llama-swap").stat().st_mode & 0o111 and (box.dir / "models").is_dir()
    assert (box.dir / "logos-gpu-watch.py").read_bytes() == WATCH.read_bytes()
    link = box.dir / "logos-link.json"
    assert json.loads(link.read_text()) == {"url": URL, "token": TOKEN} and stat.S_IMODE(link.stat().st_mode) == 0o600
    unit = (box.home / ".config/systemd/user/logos-gpu-watch.service").read_text()
    assert f'ExecStart="{shutil.which("python3")}" "{box.dir}/logos-gpu-watch.py"' in unit and "WantedBy=default.target" in unit and "Restart=on-failure" in unit
    fetched = [x.split(" ", 1)[1].rsplit("/", 1)[-1] for x in r.asked if x.startswith("curl ") and not x.endswith(STATUS)]
    assert fetched == ["releases?per_page=10", f"llama-b13146-bin-ubuntu-cuda-13.5-{a}.tar.gz", f"cudart-llama-b13146-bin-ubuntu-cuda-13.5-{a}.tar.gz",
                       "releases?per_page=10", f"llama-swap_280_linux_{ARCH[1]}.tar.gz", "watch.py"]
    systemd = [x for x in r.asked if x.startswith("systemctl --user")]
    assert systemd[0] == "systemctl --user show-environment" and "systemctl --user stop logos-gpu-watch.service" in systemd
    assert systemd[-4:] == ["systemctl --user daemon-reload", "systemctl --user enable logos-gpu-watch.service",
                            "systemctl --user restart logos-gpu-watch.service", "systemctl --user is-active --quiet logos-gpu-watch.service"]
    assert TOKEN not in unit and TOKEN not in r.stdout + r.stderr                  # the token is in the link file only
    assert not list(box.dir.glob(".setup.*"))                                      # its working folder is gone
    # The summary the person reads at the end: what and where, that it starts by itself, the log, stop and start, and
    # where programs that pause the model are added.
    out = r.stdout
    for words in ("Done. This computer now runs the local model for Logos.", "What was installed, all in " + str(box.dir),
                  "llama.cpp (cuda-13.5 build)", "Nothing was installed outside your home folder.", "It starts by itself",
                  "It also runs when nobody is signed in", f"The log:   {box.dir}/logos-gpu-watch.log",
                  "Stop it:   systemctl --user stop logos-gpu-watch", "Start it:  systemctl --user start logos-gpu-watch",
                  'added in Logos under Models > Model PC > "Pauses for"', "Firewall: ",
                  "This computer has:  Example Graphics with 16 GB, 32 GB of memory", "The watcher:        running: Logos has heard from it.",
                  "The model:          Logos chose Example Model (9.8 GB) for this PC. It is downloading now: 1.0 of 9.8 GB.",
                  "Next: go back to the Logos page (Models > Model PC). It says when the model is ready."):
        assert words in out, words
    assert [x for x in r.asked if x.endswith(STATUS)] == [f"curl {URL}{STATUS}"]       # asked once: it said it was done
    assert "Bearer" not in " ".join(r.asked)                                           # the token never goes on a command line
    sudo = [x for x in r.asked if x.startswith("sudo ")]
    if "none is on" in out:
        assert not sudo                                  # no firewall on: sudo is never used
    else:                                                # this machine has one on: opened to the local network only
        assert len(sudo) == 1 and "192.0.2.0/24" in sudo[0] and "8080" in sudo[0] and "needs sudo" in out

    # Again: nothing is downloaded again, and what a person or Logos put there is left alone.
    (box.dir / "config.yaml").write_text("models: {mine: 1}\n")
    (box.dir / "models" / "Mine.gguf").write_bytes(b"GGUF mine")
    r = box.run()
    assert r.returncode == 0, r.stdout + r.stderr
    assert [x for x in r.asked if x.startswith("curl ") and not x.endswith(STATUS)] == [f"curl {URL}/api/v2/model-pc/watch.py"] and "already here" in r.stdout
    assert (box.dir / "config.yaml").read_text() == "models: {mine: 1}\n" and (box.dir / "models" / "Mine.gguf").read_bytes() == b"GGUF mine"
    # --update fetches the newest again, and still leaves those alone.
    r = box.run("--update")
    assert r.returncode == 0 and len([x for x in r.asked if x.startswith("curl https://github.com/")]) == 3
    assert (box.dir / "config.yaml").read_text() == "models: {mine: 1}\n" and (box.dir / "models" / "Mine.gguf").exists()


@pytest.mark.parametrize("driver,kinds,build,said", [
    ("551.10", ("cuda-12.8", "cuda-13.5", "vulkan", ""), "cuda-12.8", ""),                         # an older driver: CUDA 12
    ("470.82", ("cuda-12.8", "cuda-13.5", "vulkan", ""), "vulkan", "too old for llama.cpp's CUDA builds"),
    ("581.42", ("vulkan", ""), "vulkan", "hold no CUDA 13 build for Linux"),                       # no CUDA build published: said, Vulkan
    ("581.42", ("",), "cpu", "runs on the processor only"),                                        # nor a Vulkan one: said, CPU
])
def test_the_build_follows_the_card_and_what_the_releases_hold_and_says_when_it_is_second_best(tmp_path, driver, kinds, build, said):
    if ARCH[0] == "arm64" and build == "cuda-12.8":
        pytest.skip("llama.cpp publishes no CUDA 12 build for arm64")
    box = Box(tmp_path, driver=driver, kinds=kinds, linger="no")
    r = box.run()
    assert r.returncode == 0, r.stdout + r.stderr
    assert (box.dir / "llama.cpp" / "logos-build.txt").read_text() == build + "\n" and f"llama.cpp ({build} build)" in r.stdout
    assert (box.dir / "llama.cpp" / "libllama.so.1").read_text() == (build if build != "cpu" else "cpu")
    assert (said in r.stdout and "To know:" in r.stdout) if said else "To know:" not in r.stdout
    # Lingering could not be switched on without a password: the summary gives the one line, with sudo, to run.
    assert "For now it runs only while you are signed in" in r.stdout and "sudo loginctl enable-linger" in r.stdout


def test_a_logos_that_does_not_answer_the_status_call_still_ends_the_set_up_with_its_summary(tmp_path):
    box = Box(tmp_path, status=False)
    r = box.run()
    assert r.returncode == 0, r.stdout + r.stderr
    assert "Done. This computer now runs the local model for Logos." in r.stdout
    assert "The model:          Logos did not say yet: the Logos page shows it" in r.stdout
    assert "The watcher:        started, but Logos has not heard from it yet." in r.stdout
    assert "what it has is shown on the Logos page" in r.stdout
    assert len([x for x in r.asked if x.endswith(STATUS)]) == 15                       # it tried for a while, then went on
    assert TOKEN not in r.stdout + r.stderr


def test_a_download_that_is_not_the_file_github_names_is_not_installed(tmp_path):
    box = Box(tmp_path, break_sha=f"llama-b13146-bin-ubuntu-cuda-13.5-{ARCH[0]}.tar.gz")
    r = box.run()
    assert r.returncode != 0 and "does not have the sha256 GitHub names" in r.stderr
    assert not (box.dir / "llama.cpp").exists() and not (box.dir / "logos-link.json").exists()
    assert not any("enable" in x or "restart" in x for x in r.asked)


@pytest.mark.parametrize("url,token", [(URL, "short"), (URL, "a" * 30 + "'"), ("ftp://logos.example.org", TOKEN),
                                       (URL + "/$(id)", TOKEN), (URL + "';id;'", TOKEN), ("", TOKEN)])
def test_an_address_or_token_that_is_not_one_stops_it_before_anything_is_changed(tmp_path, url, token):
    box = Box(tmp_path)
    r = box.run(url=url, token=token)
    assert r.returncode != 0 and "Stopped:" in r.stderr and not box.dir.exists() and r.asked == []


def test_logos_not_sending_the_watcher_stops_it_with_the_reason(tmp_path):
    box = Box(tmp_path)
    r = box.run(url="http://other.example.org:8091")       # nothing answers there
    assert r.returncode != 0 and "Logos did not answer at http://other.example.org:8091" in r.stderr
    assert not (box.dir / "logos-link.json").exists() and not (box.home / ".config/systemd/user/logos-gpu-watch.service").exists()


def _ufw_is_on():
    try:
        return "ENABLED=yes" in Path("/etc/ufw/ufw.conf").read_text()
    except OSError:
        return False


@pytest.mark.skipif(_ufw_is_on(), reason="this machine's own ufw is on, which the script would find first")
def test_a_firewall_that_is_on_is_opened_to_the_local_network_only_with_sudo_and_once(tmp_path):
    box = Box(tmp_path, firewalld=True)
    r = box.run()
    assert r.returncode == 0, r.stdout + r.stderr
    sudo = [x for x in r.asked if x.startswith("sudo ")]
    assert sudo == ["sudo sh -c firewall-cmd --permanent --add-rich-rule='rule family=ipv4 source address=192.0.2.0/24 port port=8080 "
                    "protocol=tcp accept' && firewall-cmd --reload"]
    assert "needs sudo: it may ask for your password now." in r.stdout                  # said before it is used
    assert "Firewall: firewalld now lets the local network (192.0.2.0/24) reach the model server on port 8080." in r.stdout
    assert r.stdout.index("needs sudo") < r.stdout.index("Done.")
    r = box.run()                                        # again: the password is not asked for twice
    assert not [x for x in r.asked if x.startswith("sudo ")] and "firewalld already lets the local network (192.0.2.0/24)" in r.stdout
    # sudo refused (no password given): nothing is opened, and the summary gives the line to run by hand.
    (box.dir / ".firewall-opened").unlink()
    (box.bin / "sudo").write_text("#!/bin/sh\nexit 1\n")
    r = box.run()
    assert r.returncode == 0 and "firewalld is on and was NOT changed: Logos cannot reach the model until you run:  sudo sh -c" in r.stdout
    assert not (box.dir / ".firewall-opened").exists()
