# logos-gpu-watch.py: runs the local model (llama-swap) on this Linux computer for Logos.
#
# The Linux counterpart of logos-gpu-watch.ps1: the same calls to Logos, the same fields, the same rules.
# Python 3 with its standard library only (nothing to pip install). Every 10 seconds it:
#   1. asks Logos which models llama-swap should serve and with which settings (when this computer is
#      linked, below), writes config.yaml from the answer and restarts llama-swap when the settings changed
#      or someone pressed "Restart the model server" in Logos. A model Logos asks for is downloaded from
#      huggingface.co into ~/llama/models, in the background, going on where it stopped.
#   2. looks for a running program the model should make way for:
#      - one starts         -> llama-swap and llama-server are stopped (the graphics memory is freed at once);
#      - none for 2 min     -> llama-swap is started again; the model loads on the next request.
#      Such a program is one whose process name Logos lists (Models > Model PC > "Pauses for"), or a game
#      Steam started (below); a name Logos lists under "Never pauses for" is not one. Downloads pause while
#      one runs (the part fetched stays) and go on after the same 2 minutes.
# It also starts llama-swap when it starts, so it doubles as the launcher.
# To help fill the list it tells Logos, every 5 minutes or when asked (Look now), the process names of the
# 8 largest programs of this account that have a window, and of those it counts as games: names only, never
# paths, command lines or user names.
# So Logos can say which models fit this computer it also tells, when it starts and once an hour, what the
# machine has (version linux.2): the graphics cards' names and memory, the system memory, the free space where
# models are kept and the number of processor threads. Read from nvidia-smi or /sys and /proc; nothing is
# measured and no model is loaded for it.
# Notices (version linux.3): when the model stops for a program, and when it comes back, this computer shows a
# short notice through notify-send (on the desktop session's bus), where there is one. Only when the model was
# running, only when it came back after such a stop, and not when Logos' switch (Models > Pause the model) is
# off. A notice that could not be shown is told to Logos (notice_error) and appears on its page.
#
# What Logos can and cannot do here. Logos sends settings (a model file, a window, a thinking level...),
# never a command. This script builds llama-server's command line itself, only from those fields, only for
# .gguf files that exist on this computer, and always for the llama-server in ~/llama/llama.cpp. Until Logos
# holds at least one model, config.yaml is left as it is (the first one written keeps a copy,
# config.yaml.before-logos).
#
# Where things are (all in ~/llama; LOGOS_LLAMA_DIR names another folder):
#   llama-swap, llama.cpp/llama-server   the programs, put there by logos-linux-setup.sh
#   models/                              the model files Logos asked for
#   config.yaml                          llama-swap's settings, written from Logos
#   logos-link.json                      Logos's address and this computer's token (mode 600). Delete to unlink.
#   logos-gpu-watch.log                  this script's log;  llama-swap.log: the model server's, since it last started
# It runs as a systemd user service, logos-gpu-watch.service:
#   systemctl --user status logos-gpu-watch      is it running
#   systemctl --user stop logos-gpu-watch        stop it, and the model with it
#   systemctl --user start logos-gpu-watch       start it again
#
# Programs by name. A name is compared, without regard to case, with the name of the program's file, the
# first word of its command line and the kernel's short name for it; ".exe" is left off, so a Windows game
# run by Wine or Proton is found by the name it has on Windows. There are no "games folders" as on Windows.
# Games started by Steam: Steam runs every game under a small program called "reaper" (reaper SteamLaunch
# AppId=...); while one is there, the largest program under it that is not a known helper is counted as a
# game, by its name. Written from how Steam for Linux starts games, and not tried on a computer with Steam.
#
# Models in several files (version linux.5, 14 Dec): Logos may name a file in a folder of its project
# ("UD-IQ3_XXS/x-00001-of-00002.gguf"); it is kept in models/ under its own name without the folder, so a split
# model's parts are side by side and llama-server, given the first, finds the rest. A file is done only when it has
# the size Logos gave; another size is 'wrong size'. The free space is counted for all the downloads at once.
#
# Keeping this file current. Logos's answer names the version of the watcher it serves and that file's
# sha256. When the version is not this one, this script fetches the file from the same Logos, checks it
# against the hash, that it is the watcher, that it says the version named and that Python can run it, keeps
# this file as logos-gpu-watch.py.previous, puts the new one in its place and starts again as it (the model
# server is left running). Logos never sends script text in its answer. A try that failed, or one for the same
# file, is not made again for an hour. To go back by hand:
#   systemctl --user stop logos-gpu-watch
#   cp ~/llama/logos-gpu-watch.py.previous ~/llama/logos-gpu-watch.py
#   systemctl --user start logos-gpu-watch
import fcntl
import fnmatch
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import traceback
import time
import urllib.error
import urllib.request

VERSION = 'linux.5'                    # told to Logos, so the Models page can say the script is old
LISTEN = '0.0.0.0:8080'
QUIET_FOR = 120                        # seconds with nothing to pause for before the model comes back
EVERY = 10                             # seconds between two looks
HF = 'https://huggingface.co'          # the only place a model file is fetched from
RESERVE = 2 * 2 ** 30                  # disk space left free after a download
RETRY_AFTER = 60                       # seconds before a download that failed is tried again

# For the tests only (tests/unit/test_linux_watcher.py): shorter waits, and a stand-in for huggingface.co.
_test = {}
try:
    _test = json.loads(os.environ.get('LOGOS_WATCH_TEST') or '{}')
except ValueError:
    pass
if isinstance(_test, dict) and _test:
    HF = str(_test.get('hf') or HF)
    EVERY = float(_test.get('every') or EVERY)
    QUIET_FOR = float(_test.get('quiet') or QUIET_FOR)
    RESERVE = int(_test.get('reserve') or RESERVE)
    RETRY_AFTER = float(_test.get('retry') or RETRY_AFTER)
# The program that shows a notice. In test mode there is none unless a test names a stand-in, so the suite never
# shows a real notice on a desktop.
NOTIFY_SEND = (str(_test.get('notify') or '') if isinstance(_test, dict) and _test else (shutil.which('notify-send') or ''))
NOTICE_WHERE = 'Change what pauses it in Logos: Models > Pause the model.'

HOME = os.path.expanduser('~')
DIR = os.path.realpath(os.environ.get('LOGOS_LLAMA_DIR') or os.path.join(HOME, 'llama'))
SELF = os.path.abspath(__file__)
SWAP = os.path.join(DIR, 'llama-swap')
LLAMA = os.path.join(DIR, 'llama.cpp')             # llama.cpp's programs and libraries
SERVER = os.path.join(LLAMA, 'llama-server')
CONFIG = os.path.join(DIR, 'config.yaml')
MODELS_DIR = os.path.join(DIR, 'models')
LINK_FILE = os.path.join(DIR, 'logos-link.json')       # {"url": "http://<logos>:8091", "token": "..."}
STATE_FILE = os.path.join(DIR, 'logos-applied.json')   # what was last applied: {"revision": "...", "restart": 0}
UPDATE_FILE = os.path.join(DIR, 'logos-update.json')   # the last try: {"at": <seconds>, "sha256": "...", "ok": true, "error": ""}
BUILD_FILE = os.path.join(LLAMA, 'logos-build.txt')    # which build the set-up installed: cuda-12.8, vulkan, cpu
LOCK_FILE = os.path.join(DIR, 'logos-gpu-watch.lock')
LOG = os.path.join(DIR, 'logos-gpu-watch.log')
SWAP_LOG = os.path.join(DIR, 'llama-swap.log')
# Where model files are looked for, to offer them in Logos (a model anywhere else still works by its path).
MODEL_DIRS = [DIR, os.path.join(HOME, '.lmstudio', 'models'), os.path.join(HOME, '.cache', 'lm-studio', 'models'),
              os.path.join(HOME, 'models')]
THINKING = ('default', 'off', 'low', 'high', 'xhigh')
KV_CACHE = ('f16', 'q8_0', 'q4_0')

NAME_RULE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9 ._\-]{0,59}$')
# Never counted, whatever starts them: what Steam, Proton and Wine run around a game, launchers and shells.
NOT_GAMES = ('reaper', 'steam', 'steamwebhelper', 'steam-launch-wrapper', 'steam-runtime-launcher-service',
             'steam-runtime-launcher-interface-0', 'pressure-vessel-wrap', 'pressure-vessel-adverb', 'pv-bwrap',
             'pv-adverb', 'srt-bwrap', 'bwrap', 'proton', 'python', 'python3', 'wineserver', 'wine', 'wine64',
             'wine-preloader', 'wine64-preloader', 'wineboot', 'winedevice', 'services', 'plugplay', 'explorer',
             'rpcss', 'svchost', 'conhost', 'tabtip', 'start', 'xalia', 'iscriptevaluator', 'gameoverlayui',
             'gamemoderun', 'gamemoded', 'gamescope', 'mangohud', 'sh', 'bash', 'dash', 'env', 'sleep',
             'EasyAntiCheat', 'EasyAntiCheat_EOS', 'start_protected_game', 'UnrealCEFSubProcess', 'QtWebEngineProcess')
# ...and anything whose name looks like a crash reporter or a helper (they can outlive the game).
NOT_GAME_LIKE = ('*crash*', '*helper*', '*updater*', '*report*', '*cefsub*', '*webview*')
NOT_GAMES_LOW = frozenset(n.lower() for n in NOT_GAMES)

games, never_games = [], []            # from Logos: process names to pause for, and never to pause for
downloads = []                         # what is told to Logos: [{"file", "got", "state"}]
fetches = {}                           # the downloads running now: .part path -> Fetch
paused_for = ''                        # the program downloads wait for ('' when they may run)
sync_error = update_error = ''
unreached = False
served, logos_url = None, ''
looked, look_next, looked_at = -1, False, 0.0
update_tried = 0.0
files_found, files_at = [], 0.0
build_seen = ('', None)                # the build string, and the llama-server file it was read from
notify, notice_error, told = True, '', False   # notices on this computer (Logos' switch; why one failed; one was shown for a stop)
notice_missing = False                 # notify-send was found missing (said once in the log)
hardware_sent = 0.0                    # when Logos last took what this computer has (told at start and hourly)
HARDWARE_EVERY = 3600


def say(text):
    try:
        with open(LOG, 'a', encoding='utf-8') as f:
            f.write('%s  %s\n' % (time.strftime('%Y-%m-%d %H:%M:%S'), text))
    except OSError:
        pass


def read_json(path):
    try:
        with open(path, encoding='utf-8') as f:
            data = json.load(f)
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


def write_text(path, text):
    tmp = path + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        f.write(text)
    os.replace(tmp, path)


# ── what runs on this computer (/proc) ──────────────────────────────────────

def _base(path):
    return re.split(r'[\\/]', path)[-1]


def processes():
    """Every program running now: pid -> its parent, names, command line, memory in use and owner. A program
    that cannot be read (it ended meanwhile, or the system hides it) is left out."""
    out = {}
    for entry in os.listdir('/proc'):
        if not entry.isdigit():
            continue
        try:
            with open('/proc/%s/stat' % entry, encoding='utf-8', errors='replace') as f:
                stat = f.read()
            comm = stat[stat.index('(') + 1:stat.rindex(')')]
            rest = stat[stat.rindex(')') + 2:].split()
            if rest[0] == 'Z':
                continue                                # ended, not yet collected by its parent
            with open('/proc/%s/cmdline' % entry, 'rb') as f:
                raw = f.read()
            if not raw:
                continue                                # part of the kernel
            argv = [a.decode('utf-8', 'replace') for a in raw.rstrip(b'\0').split(b'\0')]
            uid = os.stat('/proc/%s' % entry).st_uid
        except (OSError, ValueError, IndexError):
            continue
        try:
            exe = os.readlink('/proc/%s/exe' % entry)
        except OSError:
            exe = ''                                    # another account's program
        if exe.endswith(' (deleted)'):
            exe = exe[:-10]
        # A Windows program under Wine or Proton names itself by its .exe: that name, without ".exe".
        win = re.search(r'([^\\/]+?)\.exe\b', argv[0], re.I)
        first = win.group(1) if win else _base(argv[0])
        shown = first if win else (_base(exe) or first or comm)
        out[int(entry)] = {'ppid': int(rest[1]), 'argv': argv, 'exe': exe, 'uid': uid, 'rss': int(rest[21]),
                           'name': shown, 'names': {n.lower() for n in (comm, _base(exe), first) if n}}
    return out


def _helper(p):
    return bool(p['names'] & NOT_GAMES_LOW) or any(fnmatch.fnmatch(n, pat) for n in p['names'] for pat in NOT_GAME_LIKE)


def steam_games(procs):
    """The games Steam runs now: under each "reaper SteamLaunch ..." the largest program that is not a helper."""
    roots = [pid for pid, p in procs.items()
             if any(_base(a) == 'reaper' and p['argv'][i + 1:i + 2] == ['SteamLaunch'] for i, a in enumerate(p['argv'][:3]))]
    if not roots:
        return []
    kids = {}
    for pid, p in procs.items():
        kids.setdefault(p['ppid'], []).append(pid)
    out = []
    for root in roots:
        under, todo = [], list(kids.get(root, []))
        while todo:
            pid = todo.pop()
            under.append(procs[pid])
            todo.extend(kids.get(pid, []))
        real = [p for p in under if not _helper(p) and NAME_RULE.match(p['name'])]
        if real:
            out.append(max(real, key=lambda p: p['rss'])['name'])
    return out


def find_games(procs):
    """The names of everything counted as a game now, those listed in Logos first. A name given in Logos is a
    game even when it looks like a helper; a never-a-game name never is."""
    never = {n.lower() for n in never_games}
    out = []
    for listed in games:
        low = listed.lower()
        if low not in never and any(low in p['names'] for p in procs.values()):
            out.append(listed)
    for name in steam_games(procs):
        if name.lower() not in never and name.lower() not in [n.lower() for n in out]:
            out.append(name)
    return out


def get_names(raw):                    # names from Logos's answer, checked; at most 50
    return [n for n in (raw if isinstance(raw, list) else []) if isinstance(n, str) and NAME_RULE.match(n)][:50]


def _has_window(pid):
    try:
        with open('/proc/%d/environ' % pid, 'rb') as f:
            env = f.read()
    except OSError:
        return False
    return b'\0DISPLAY=' in b'\0' + env or b'\0WAYLAND_DISPLAY=' in b'\0' + env


def running_now(procs):
    """The names of the largest programs of this account that have a window, at most 8: what Logos offers to
    add. Names only: no path, command line or user name leaves this computer. On a computer with no screen
    session, the largest programs of this account."""
    me = os.getuid()
    mine = [(pid, p) for pid, p in procs.items()
            if p['uid'] == me and pid != os.getpid() and not ours(p) and NAME_RULE.match(p['name'])]
    shown = [(pid, p) for pid, p in mine if _has_window(pid)] or mine
    names = []
    for _, p in sorted(shown, key=lambda x: -x[1]['rss']):
        if p['name'].lower() not in [n.lower() for n in names]:
            names.append(p['name'])
        if len(names) >= 8:
            break
    return names


# ── the model server ────────────────────────────────────────────────────────

def ours(p, which=(SWAP, SERVER)):
    """Is this program the llama-swap or llama-server of this folder (never another one on this computer)."""
    return p['exe'] in which or any(a in which for a in p['argv'][:2])


def model_pids(procs, which=(SWAP, SERVER)):
    return [pid for pid, p in procs.items() if ours(p, which)]


def collect():                         # programs this script started that have ended
    try:
        while os.waitpid(-1, os.WNOHANG)[0]:
            pass
    except OSError:
        pass


def notice(title, text):
    """A short notice on this computer's desktop. Never raises, never waits more than a few seconds."""
    global notice_error, notice_missing
    try:
        if not notify:
            return
        if not NOTIFY_SEND and _test:
            return                                      # tests: no stand-in named, nothing is shown
        program = NOTIFY_SEND if (NOTIFY_SEND and os.path.isfile(NOTIFY_SEND)) else ''
        if not program:
            notice_error = 'notify-send is not installed'
            if not notice_missing:
                notice_missing = True
                say('notice: notify-send is not installed')
            return
        notice_missing = False
        env = dict(os.environ)
        bus = '/run/user/%d/bus' % os.getuid()
        if not env.get('DBUS_SESSION_BUS_ADDRESS') and os.path.exists(bus):
            env['DBUS_SESSION_BUS_ADDRESS'] = 'unix:path=' + bus
        if not env.get('DBUS_SESSION_BUS_ADDRESS'):
            notice_error = 'no desktop session to show notices on'
            return
        said = '%s %s' % (text, NOTICE_WHERE)
        ok = False
        for cmd in ([program, '--app-name=Logos', title, said], [program, title, said]):
            done = subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                  timeout=5, env=env)
            if done.returncode == 0:
                ok = True
                break
        if ok:
            notice_error = ''
        else:
            notice_error = 'notify-send did not show the notice'
            say('notice: %s' % notice_error)
    except (OSError, subprocess.SubprocessError, ValueError) as e:
        notice_error = ('notify-send: %s' % e)[:150]


def start_model(procs):
    """True when it started llama-swap."""
    if model_pids(procs, (SWAP,)) or not os.path.isfile(CONFIG) or not os.path.isfile(SWAP):
        return False
    env = dict(os.environ)
    env['LD_LIBRARY_PATH'] = LLAMA + (':' + env['LD_LIBRARY_PATH'] if env.get('LD_LIBRARY_PATH') else '')
    try:
        with open(SWAP_LOG, 'wb') as log:
            subprocess.Popen([SWAP, '--config', CONFIG, '--listen', LISTEN, '-watch-config'], cwd=DIR, env=env,
                             stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT)
        say('model on (llama-swap started)')
        return True
    except OSError as e:
        say('llama-swap could not be started: %s' % e)
        return False


def stop_model(why):
    pids = model_pids(processes())
    for sig, wait in ((signal.SIGTERM, 5), (signal.SIGKILL, 2)):
        for pid in pids:
            try:
                os.kill(pid, sig)
            except OSError:
                pass
        until = time.time() + wait
        while pids and time.time() < until:
            time.sleep(0.2)
            collect()
            pids = model_pids(processes())
        if not pids:
            break
    say('model off: %s' % why)


def build():
    """The llama.cpp build this computer runs, from "llama-server --version" and what the set-up installed:
    such as "13146 1a2b3c4 cuda-12.8". Asked once per llama-server file."""
    global build_seen
    try:
        key = os.stat(SERVER).st_mtime_ns
    except OSError:
        return ''
    if build_seen[1] == key:
        return build_seen[0]
    text = ''
    try:
        r = subprocess.run([SERVER, '--version'], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           timeout=20, env=dict(os.environ, LD_LIBRARY_PATH=LLAMA))
        m = re.search(r'version:\s*(.+)', r.stdout.decode('utf-8', 'replace'))
        text = re.sub(r'[^A-Za-z0-9._ +-]', '', m.group(1)).strip() if m else ''
    except (OSError, subprocess.SubprocessError):
        pass
    try:
        with open(BUILD_FILE, encoding='utf-8') as f:
            text = (text + ' ' + re.sub(r'[^A-Za-z0-9._+-]', '', f.read(40))).strip()
    except OSError:
        pass
    build_seen = (text[:60], key)
    return build_seen[0]


# ── what this computer has ──────────────────────────────────────────────────

def _smi():
    """nvidia-smi's own list: one line a card, "name, memory in MiB, free MiB". '' when there is no such program
    or it does not answer."""
    try:
        r = subprocess.run(['nvidia-smi', '--query-gpu=name,memory.total,memory.free', '--format=csv,noheader,nounits'],
                           stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=15)
        return r.stdout.decode('utf-8', 'replace') if r.returncode == 0 else ''
    except (OSError, subprocess.SubprocessError):
        return ''


def _read(path):
    try:
        with open(path, encoding='utf-8', errors='replace') as f:
            return f.read(4096).strip()
    except OSError:
        return ''


CARD_MAKERS = {'0x10de': 'NVIDIA', '0x1002': 'AMD', '0x8086': 'Intel'}


def graphics_cards(smi=_smi, sys_root='/sys'):
    """The graphics cards and their memory in bytes: from nvidia-smi when it answers, else the cards whose driver
    says how much memory they have (/sys/class/drm/card*/device/mem_info_vram_total: AMD, and Intel's own cards).
    A card whose memory cannot be read is not listed. At most 4."""
    cards = []
    for line in smi().splitlines():
        parts = [x.strip() for x in line.split(',')]
        if len(parts) >= 2 and parts[1].isdigit():
            card = {'name': parts[0][:60], 'memory': int(parts[1]) * 2 ** 20}
            if len(parts) >= 3 and parts[2].isdigit():
                card['free'] = int(parts[2]) * 2 ** 20
            cards.append(card)
    if not cards:
        drm = os.path.join(sys_root, 'class', 'drm')
        try:
            names = sorted(n for n in os.listdir(drm) if re.match(r'^card\d+$', n))
        except OSError:
            names = []
        for n in names:
            dev = os.path.join(drm, n, 'device')
            total, used = _read(os.path.join(dev, 'mem_info_vram_total')), _read(os.path.join(dev, 'mem_info_vram_used'))
            if not total.isdigit() or int(total) <= 0:
                continue
            maker = CARD_MAKERS.get(_read(os.path.join(dev, 'vendor')).lower(), '')
            card = {'name': (maker + ' graphics card').strip(), 'memory': int(total)}
            if used.isdigit() and int(used) <= int(total):
                card['free'] = int(total) - int(used)
            cards.append(card)
    return cards[:4]


def hardware(smi=_smi, sys_root='/sys', proc_root='/proc', models_dir=None):
    """What this computer has, for Logos to say which models fit: graphics cards, system memory (bytes), free
    space where the models are kept, and processor threads. What cannot be read is left out."""
    out = {'gpus': graphics_cards(smi, sys_root)}
    m = re.search(r'^MemTotal:\s+(\d+)\s*kB', _read(os.path.join(proc_root, 'meminfo')), re.M)
    if m:
        out['memory'] = int(m.group(1)) * 1024
    folder = models_dir or MODELS_DIR
    while folder and not os.path.isdir(folder) and os.path.dirname(folder) != folder:
        folder = os.path.dirname(folder)                # the models folder is made by the first download
    try:
        st = os.statvfs(folder)
        out['disk_free'] = st.f_bavail * st.f_frsize
    except (OSError, AttributeError):
        pass
    if os.cpu_count():
        out['threads'] = os.cpu_count()
    return out


# ── Logos's settings ────────────────────────────────────────────────────────

def find_files():                      # the .gguf files on this computer, looked up every 5 minutes
    global files_found, files_at
    if time.time() - files_at < 300:
        return files_found
    found, seen = [], set()
    for d in MODEL_DIRS:
        for root, _, names in os.walk(d):
            for n in names:
                path = os.path.join(root, n)
                if n.lower().endswith('.gguf') and path not in seen and len(found) < 400:
                    try:
                        if os.path.isfile(path):
                            found.append({'path': path, 'size': os.path.getsize(path)})
                            seen.add(path)
                    except OSError:
                        pass
    files_found, files_at = found, time.time()
    return files_found


def test_gguf(path):                   # a plain, whole path to a .gguf file that exists here
    return (isinstance(path, str) and re.match(r'^/[^"\'`%$<>|&^*?\\\x00-\x1f\x7f]+\.gguf$', path) is not None
            and '/../' not in path and os.path.isfile(path))


def get_int(value, low, high, name):
    try:
        if isinstance(value, bool):
            raise ValueError
        n = int(str(value))
    except ValueError:
        n = low - 1
    if not low <= n <= high:
        raise ValueError('%s: not a number from %d to %d' % (name, low, high))
    return n


def build_entry(m):                    # one model's lines of config.yaml, or an error (ValueError)
    mid = str(m.get('id') or '')
    if not re.match(r'^[A-Za-z0-9][A-Za-z0-9._/-]{0,79}$', mid):
        raise ValueError('a model id with other than letters, digits and . _ / -')
    if not test_gguf(m.get('model')):
        raise ValueError('%s: the model file is not on this PC: %s' % (mid, m.get('model')))
    window = get_int(m.get('window'), 2048, 1048576, mid + ' window')
    parallel = get_int(m.get('parallel'), 1, 8, mid + ' parallel')
    layers = get_int(m.get('gpu_layers'), 0, 999, mid + ' gpu_layers')
    kv, th = str(m.get('kv_cache')), str(m.get('thinking'))
    if kv not in KV_CACHE:
        raise ValueError('%s: unknown kv_cache' % mid)
    if th not in THINKING:
        raise ValueError('%s: unknown thinking level' % mid)
    gpu = '-ngl %d' % layers
    if m.get('n_cpu_moe') not in (None, ''):
        gpu += ' --n-cpu-moe %d' % get_int(m.get('n_cpu_moe'), 0, 999, mid + ' n_cpu_moe')
    last = '--jinja --metrics'
    if th == 'off':
        last += ' --reasoning-budget 0'
    elif th != 'default':
        last += ' --chat-template-kwargs "{\\"reasoning_effort\\":\\"%s\\"}"' % th
    lines = ['  "%s":' % mid, '    cmd: >', '      "%s" --port ${PORT}' % SERVER, '      -m "%s"' % m['model']]
    if str(m.get('mmproj') or '') != '':
        if not test_gguf(m.get('mmproj')):
            raise ValueError('%s: the mmproj file is not on this PC: %s' % (mid, m.get('mmproj')))
        lines.append('      --mmproj "%s"' % m['mmproj'])
    lines += ['      -c %d --parallel %d --kv-unified' % (window, parallel),
              '      %s -b 2048 -ub 2048 --load-mode none' % gpu,
              '      -fa on -ctk %s -ctv %s' % (kv, kv),
              '      %s' % last, '    ttl: 0', '']
    return lines


# ── downloads Logos asked for ───────────────────────────────────────────────

class Fetch(threading.Thread):
    """One file from huggingface.co into <file>.part, going on where the part ends. Stopped by stop.set()."""

    def __init__(self, url, part, size):
        threading.Thread.__init__(self, daemon=True)
        self.url, self.part, self.size = url, part, size
        self.stop, self.error = threading.Event(), ''

    def run(self):
        try:
            got = os.path.getsize(self.part) if os.path.exists(self.part) else 0
            req = urllib.request.Request(self.url, headers={'User-Agent': 'logos-gpu-watch'})
            if got:
                req.add_header('Range', 'bytes=%d-' % got)
            with urllib.request.urlopen(req, timeout=60) as r:
                if got and r.status != 206:
                    got = 0                             # the whole file is sent again: start over
                with open(self.part, 'ab' if got else 'wb') as f:
                    while not self.stop.is_set() and got <= self.size:
                        chunk = r.read1(1 << 18)        # what has arrived, so a stop is noticed soon
                        if not chunk:
                            break
                        f.write(chunk)
                        got += len(chunk)
        except (OSError, ValueError) as e:              # urllib's errors are OSErrors
            self.error = str(e) or e.__class__.__name__


def stop_downloads(why):
    """While a program the model makes way for runs, and for QUIET_FOR after it, no download runs. The .part
    files stay, so each goes on from there afterwards."""
    running = [f for f in fetches.values() if f.is_alive() and not f.stop.is_set()]
    for f in running:
        f.stop.set()
    until = time.time() + 2                             # one waiting on a stalled connection ends when that does
    for f in running:
        f.join(max(0.0, until - time.time()))
    if running:
        say('downloads paused: %s' % why)


def sync_downloads(wanted, paused):
    """Logos names files on huggingface.co: a project, a file name and the file's exact size, each checked
    here. Each is fetched into MODELS_DIR as <file>.part, going on where it stopped, and gets its name when it
    has its full size. While `paused` names a program, none is started and each not yet whole is 'paused'."""
    global downloads, files_at, hardware_sent
    report, keep = [], set()
    ahead = 0                                            # what the downloads before this one still need (linux.5)
    file_rule = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._\-]{0,150}\.gguf$')
    # A file may be in one or two folders of the project (linux.5): each a plain name, never . or ..
    path_rule = re.compile(r'^(?:[A-Za-z0-9][A-Za-z0-9._\-]{0,95}/){0,2}[A-Za-z0-9][A-Za-z0-9._\-]{0,150}\.gguf$')
    for w in wanted if isinstance(wanted, list) else []:
        if not isinstance(w, dict):
            continue
        repo, name = str(w.get('repo') or ''), str(w.get('file') or '')
        leaf = name.rsplit('/', 1)[-1]
        try:
            size = int(w.get('size') or 0)
        except (TypeError, ValueError):
            size = 0
        if not re.match(r'^[A-Za-z0-9][A-Za-z0-9._\-]{0,95}/[A-Za-z0-9][A-Za-z0-9._\-]{0,95}$', repo) \
                or not path_rule.match(name) or size <= 0:
            if file_rule.match(leaf):
                report.append({'file': leaf, 'got': 0, 'state': 'refused'})
            continue
        # Kept under another name when Logos gives one ("as", version linux.2): many projects call their
        # picture part just "mmproj-BF16.gguf". The address is still made from the project's own file name.
        kept = str(w.get('as') or leaf)
        if not file_rule.match(kept):
            report.append({'file': leaf, 'got': 0, 'state': 'refused'})
            continue
        dest = os.path.join(MODELS_DIR, kept)
        part = dest + '.part'
        keep.add(part)
        if os.path.exists(dest):
            have = os.path.getsize(dest)                 # another size: not the file Logos asked for (linux.5)
            report.append({'file': kept, 'got': have, 'state': 'done' if have == size else 'wrong size'})
            continue
        os.makedirs(MODELS_DIR, exist_ok=True)
        got = os.path.getsize(part) if os.path.exists(part) else 0
        fetch = fetches.get(part)
        busy = bool(fetch and fetch.is_alive())
        state = 'paused' if paused else 'downloading'    # one stopped a moment ago may still be ending
        if not busy:
            if fetch and fetch.error and not fetch.stop.is_set() and not getattr(fetch, 'said', False):
                say('download of %s stopped: %s (tried again in a while)' % (name, fetch.error))
                fetch.said, fetch.failed_at = True, time.time()
            got = os.path.getsize(part) if os.path.exists(part) else 0
            if got == size:
                os.replace(part, dest)
                files_at = 0.0                           # the files are looked up again at once
                hardware_sent = 0.0                      # and the free space is told again
                say('downloaded %s' % kept)
                state = 'done'
            elif got > size:
                state = 'wrong size'                     # not the file Logos expected: left for a person to look at
            elif paused:
                state = 'paused'
            elif shutil.disk_usage(DIR).free < ahead + size - got + RESERVE:
                state = 'no room'
            elif not (fetch and getattr(fetch, 'failed_at', 0) and time.time() - fetch.failed_at < RETRY_AFTER):
                fetches[part] = Fetch('%s/%s/resolve/main/%s' % (HF, repo, name), part, size)
                fetches[part].start()
                say('downloading %s (%.1f of %.1f GB here)' % (name, got / 2 ** 30, size / 2 ** 30))
                ahead += size - got
        elif got < size:
            ahead += size - got                          # one fetching now takes its room as it goes
        report.append({'file': kept, 'got': got, 'state': state})
    # A download Logos no longer asks for is stopped; what it fetched stays, so asking again goes on from there.
    for part, fetch in list(fetches.items()):
        if part not in keep:
            if fetch.is_alive():
                fetch.stop.set()
                say('a download no longer asked for was stopped')
            del fetches[part]
    downloads = report


# ── keeping this file current ───────────────────────────────────────────────

def write_update(sha, ok, why):
    write_text(UPDATE_FILE, json.dumps({'at': int(time.time()), 'sha256': str(sha), 'ok': bool(ok), 'error': str(why)}))


def sha256_of(path):
    with open(path, 'rb') as f:
        return hashlib.sha256(f.read()).hexdigest()


def restart_as_new():                  # this process becomes the new file; llama-swap is left as it is
    for f in fetches.values():
        f.stop.set()
    until = time.time() + 3
    for f in fetches.values():
        f.join(max(0.0, until - time.time()))
    os.execv(sys.executable, [sys.executable, SELF])


def update_watcher():
    """When Logos serves another version of this file than the one running: fetch it, check it, put it in place
    and go on as it (this process then becomes it). Otherwise, or when anything is not as it should be, nothing
    changes."""
    global update_error, update_tried
    if not isinstance(served, dict) or not logos_url:
        return
    v, sha = str(served.get('version') or ''), str(served.get('sha256') or '').lower()
    if not re.match(r'^[0-9A-Za-z.]{1,20}$', v) or not re.match(r'^[0-9a-f]{64}$', sha):
        return
    if v == VERSION:
        update_error = ''
        return
    # Never a loop: at most one try an hour for the same file or after a failed try, also across restarts.
    if time.time() - update_tried < 3600:
        return
    last = read_json(UPDATE_FILE)
    if last:
        try:
            age = time.time() - int(last.get('at') or 0)
        except (TypeError, ValueError):
            age = -1
        if 0 <= age < 3600 and (not last.get('ok') or str(last.get('sha256')) == sha):
            if not last.get('ok'):
                update_error = str(last.get('error') or '')
            return
    update_tried = time.time()
    new, previous = SELF + '.new', SELF + '.previous'
    try:
        write_update(sha, False, 'the update to version %s was started and did not finish' % v)
    except OSError:                                     # no note of the try, no try: the note is what stops a loop
        update_error = 'the watcher did not update itself: %s cannot be written' % UPDATE_FILE
        say(update_error)
        return
    try:
        if sha256_of(SELF) == sha:
            # The file here is the one Logos serves already (a restart that did not happen): only the restart
            # is left, and the .previous file stays the version before.
            write_update(sha, True, '')
            say('the watcher file is version %s already: restarting as it' % v)
            restart_as_new()
        # The file is served without sign-in, so the token is not sent. What makes it trusted is the hash below.
        req = urllib.request.Request(logos_url + '/api/v2/model-pc/watch.py', headers={'User-Agent': 'logos-gpu-watch'})
        with urllib.request.urlopen(req, timeout=60) as r:
            data = r.read(2 ** 20 + 1)
        if len(data) > 2 ** 20:
            raise ValueError('the file fetched is too large to be the watcher')
        if hashlib.sha256(data).hexdigest() != sha:
            raise ValueError('the file fetched does not have the sha256 Logos named')
        text = data.decode('utf-8')
        if not text.startswith('# logos-gpu-watch.py:'):
            raise ValueError('the file fetched is not the watcher')
        m = re.search(r"^VERSION\s*=\s*'([0-9A-Za-z.]{1,20})'", text, re.M)
        says = m.group(1) if m else ''
        if says == VERSION:
            raise ValueError('the file fetched is version %s, the one already running' % says)
        if says != v:
            raise ValueError("the file fetched says version '%s', not %s" % (says, v))
        try:
            compile(text, new, 'exec')
        except (SyntaxError, ValueError) as e:
            raise ValueError('the file fetched does not read as Python: %s' % e)
        with open(new, 'wb') as f:
            f.write(data)
        # It is started once by itself, only to say its version: a file that cannot start is not put in place.
        r = subprocess.run([sys.executable, new, '--check'], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                           stderr=subprocess.STDOUT, timeout=30)
        if r.returncode != 0 or r.stdout.decode('utf-8', 'replace').strip() != v:
            raise ValueError('the file fetched does not start with this Python')
        shutil.copyfile(SELF, previous)                 # the way back
        os.replace(new, SELF)
        write_update(sha, True, '')
        say('watcher updated from version %s to %s (the one before is kept as %s): restarting as it' % (VERSION, v, previous))
        try:
            restart_as_new()
        except OSError as e:
            shutil.copyfile(previous, SELF)
            raise ValueError('the new watcher could not be started, so the one before was put back: %s' % e)
    except (OSError, ValueError, subprocess.SubprocessError) as e:
        try:
            os.remove(new)
        except OSError:
            pass
        update_error = 'the watcher could not update itself to version %s: %s' % (v, e)
        say(update_error + ' (tried again in an hour)')
        try:
            write_update(sha, False, update_error)
        except OSError:
            pass


# ── the call to Logos ───────────────────────────────────────────────────────

def sync_logos(game, procs):
    """Asks Logos; writes config.yaml when its settings changed. Returns True when llama-swap must restart."""
    global served, logos_url, games, never_games, looked, look_next, looked_at, sync_error, unreached, hardware_sent, notify
    served = None                                       # only an answer from Logos, this round, can ask for an update
    link = read_json(LINK_FILE)
    if not link or not link.get('url') or not link.get('token'):
        return False
    url = str(link['url']).rstrip('/')
    state = read_json(STATE_FILE)
    applied, restart = '', -1
    if state:
        try:
            applied, restart = str(state.get('revision') or ''), int(state.get('restart') or 0)
        except (TypeError, ValueError):
            pass
    fields = {'watcher': VERSION, 'applied': applied, 'restart': max(restart, 0), 'game': game,
              'running': bool(model_pids(procs, (SWAP,))), 'files': find_files(), 'downloads': downloads,
              'error': sync_error, 'update_error': update_error, 'paused_for': paused_for, 'notice_error': notice_error,
              # Only a Linux watcher says these: the folder downloads go to (Logos cannot know this account's
              # home), and the llama.cpp build.
              'models_dir': MODELS_DIR, 'build': build()}
    # What runs now (names only), every 5 minutes or on the call after Logos asked (Look now).
    if look_next or time.time() - looked_at >= 300:
        fields['running_now'] = running_now(procs)
        fields['running_games'] = [n for n in find_games(procs) if NAME_RULE.match(n)][:8]
        looked_at, look_next = time.time(), False
    # What this computer has: at start, hourly, and when Logos says it does not know (below).
    tell_hardware = time.time() - hardware_sent >= HARDWARE_EVERY
    if tell_hardware:
        try:
            fields['hardware'] = hardware()
        except Exception as e:                          # never in the model's way
            say('hardware: %s' % e)
            tell_hardware = False
    try:
        req = urllib.request.Request(url + '/api/v2/model-pc/sync', data=json.dumps(fields).encode('utf-8'), method='POST',
                                     headers={'Authorization': 'Bearer %s' % link['token'], 'Content-Type': 'application/json',
                                              'User-Agent': 'logos-gpu-watch'})
        with urllib.request.urlopen(req, timeout=5) as r:
            want = json.loads(r.read(8 * 2 ** 20).decode('utf-8'))
        if not isinstance(want, dict):
            raise ValueError('not an answer from Logos')
    except (OSError, ValueError) as e:
        if not unreached:
            say('Logos not reached: %s' % e)
            unreached = True
        return False
    if unreached:
        say('Logos reached again')
        unreached = False
    served, logos_url = want.get('watcher'), url
    notify = want.get('notify') is not False            # a missing field means on; kept while Logos cannot be reached
    if tell_hardware:
        hardware_sent = time.time()                     # Logos took it: not again for an hour...
    elif want.get('need_hardware') is True:
        hardware_sent = 0.0                             # ...unless Logos says it does not know (a new link)
    # Names from Logos (an answer without them, from an older Logos, leaves the lists empty).
    games, never_games = get_names(want.get('games')), get_names(want.get('not_games'))
    try:
        look = int(want.get('look') or 0)
    except (TypeError, ValueError):
        look = 0
    if 0 <= looked < look:
        look_next = True                                # first contact: not replayed
    looked = look
    try:
        sync_downloads(want.get('downloads'), paused_for)
    except (OSError, ValueError) as e:                  # never in the model's way
        say('downloads: %s' % e)
    changed = False
    try:
        new_restart = int(want.get('restart') or 0)
    except (TypeError, ValueError):
        new_restart = 0
    if restart < 0:
        restart = new_restart                           # first contact: an old request is not replayed
    elif new_restart > restart:
        changed, restart = True, new_restart
        say('restart asked for in Logos')
    models = want.get('models') if isinstance(want.get('models'), list) else []
    if models and str(want.get('revision')) != applied:
        errors, good = [], 0
        text = ['# Written by logos-gpu-watch.py from the settings kept in Logos (Models page).',
                '# Changes made here are overwritten: change the settings in Logos.', 'models:']
        for m in models:
            try:
                text += build_entry(m if isinstance(m, dict) else {})
                good += 1
            except ValueError as e:
                errors.append(str(e))
        sync_error = '; '.join(errors)
        for e in errors:
            say('left out: %s' % e)
        if good:
            backup = CONFIG + '.before-logos'
            if os.path.exists(CONFIG) and not os.path.exists(backup):
                shutil.copyfile(CONFIG, backup)
            write_text(CONFIG, '\n'.join(text))
            say('config.yaml written from Logos: %d model(s)' % good)
            changed = True
        applied = str(want.get('revision'))             # also when nothing was usable: not retried every 10 s
    if not state or state.get('revision') != applied or state.get('restart') != restart:
        write_text(STATE_FILE, json.dumps({'revision': applied, 'restart': restart}))
    return changed


def main():
    global paused_for, told
    os.makedirs(DIR, exist_ok=True)
    try:
        if os.path.getsize(LOG) > 5 * 2 ** 20:
            os.replace(LOG, LOG + '.1')
    except OSError:
        pass
    # One watcher at a time: a second one (started by hand beside the service) waits a moment for the first to
    # go, and stops if it does not. The lock is let go by the system when this process ends, however it ends.
    lock = open(LOCK_FILE, 'w')
    for i in range(15):
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            break
        except OSError:
            if i == 14:
                say('another watcher is running: this one stops')
                return
            time.sleep(1)
    say('watch started (version %s)' % VERSION)
    last_game, last_name, off = 0.0, '', False
    last_err = ('', 0.0)
    while True:
        try:
            collect()
            procs = processes()
            found = find_games(procs)
            game = found[0] if found else ''
            if game:
                last_game, last_name = time.time(), game
            # Downloads wait for the program, and for the same quiet time as the model after it; stopped before
            # Logos is asked, so they stay stopped when Logos cannot be reached too.
            if time.time() - last_game < QUIET_FOR:
                if not paused_for:
                    say('downloads wait while %s runs' % last_name)
                paused_for = last_name
                stop_downloads('%s is running' % last_name)
            elif paused_for:
                say('downloads go on (nothing to pause for, for a while)')
                paused_for = ''
            restart = False
            try:
                restart = sync_logos(game, procs)
            except Exception as e:                          # one bad round never ends the watcher
                say('sync failed: %s' % e)
            if game:
                if not off:
                    was = bool(model_pids(procs, (SWAP,)))
                    stop_model('%s is running' % game)
                    off = True
                    if was:
                        notice('The model is paused', '%s is running, so the model stopped to free the graphics card. '
                               'It comes back %d minutes after it closes.' % (game, int(QUIET_FOR / 60)))
                        told = True
            elif time.time() - last_game >= QUIET_FOR:
                if restart:
                    stop_model('restarting with the settings from Logos')
                    time.sleep(1)
                    procs = processes()
                started = start_model(procs)                # after a pause, at start, after a restart, or if it was closed
                if off and told and started:
                    notice('The model is back', 'Nothing has needed the graphics card for %d minutes.' % int(QUIET_FOR / 60))
                if off:
                    told = False
                off = False
            try:
                update_watcher()                            # becomes the new watcher when it updated
            except Exception as e:
                say('update: %s' % e)
        except Exception as e:                          # one bad round never ends the watcher (a loop that ends is not restarted by systemd on exit 0)
            msg = "%s (line %s)" % (e, traceback.extract_tb(e.__traceback__)[-1].lineno if e.__traceback__ else "?")
            if msg != last_err[0] or time.time() - last_err[1] >= 60:        # the same fault at most once a minute
                say('pass failed: %s' % msg)
                last_err = (msg, time.time())
        time.sleep(EVERY)


if __name__ == '__main__':
    if '--check' in sys.argv[1:]:                       # asked by a watcher about to update itself to this file
        print(VERSION)
        sys.exit(0)
    main()
