# logos-linux-setup.sh: sets up a Linux computer to run the local model for Logos, in one go.
#
# Not run by hand: Logos gives one line to paste into a terminal on the computer (Models > Model PC > Set up
# the PC, with Linux chosen; or scripts/logos-models pc link <address> linux). That line fetches this file from
# your own Logos and runs it with Logos's address and this computer's token. For Ubuntu, Debian, Fedora and
# Arch with systemd, on a 64-bit Intel/AMD or ARM processor. Run it as yourself, not as root. It:
#   1. makes ~/llama and downloads llama.cpp (the build for this computer's graphics card) into ~/llama/llama.cpp
#      and llama-swap into ~/llama, from their GitHub releases, each checked against the sha256 GitHub gives.
#      Skipped when they are there already; --update at the end of the line downloads them again.
#   2. fetches the watcher (logos-gpu-watch.py) from Logos and makes it a systemd service of your own account
#      (logos-gpu-watch.service), started now and whenever the computer starts.
#   3. writes ~/llama/logos-link.json: Logos's address and this computer's token, readable by you only.
#   4. where a firewall is on (ufw or firewalld), lets the local network reach the model server on port 8080.
#      This is the only step that uses sudo, and it says so first. No firewall on: nothing is changed.
# Safe to run again: an existing config.yaml and the model files are never touched.
# After it: Logos offers the model that fits this computer once the watcher has said what it has, and the watcher
# downloads what Logos asks for. Model files (.gguf) are not downloaded here.
#
# Which llama.cpp build:
#   an NVIDIA card with a working driver (nvidia-smi answers)   CUDA 13 for driver 580 or newer, CUDA 12 for
#                                                               driver 525 or newer, with the CUDA libraries
#                                                               llama.cpp publishes beside it (no CUDA install)
#   any other card, or an NVIDIA card with an older driver      Vulkan, when the Vulkan library is installed
#   no card, or no Vulkan library                               CPU only (slow), and it says how to do better
# When the releases hold no build of the kind chosen, the next one down is taken and the summary says so.
set -euo pipefail

DIR="$HOME/llama"
LLAMA="$DIR/llama.cpp"
UNIT="logos-gpu-watch.service"
PORT=8080
URL=""
TOKEN=""
UPDATE=0
NOTES=()                                    # what the person should know at the end

say()  { printf '  %s\n' "$*"; }
note() { NOTES+=("$*"); }
die()  { printf '\nStopped: %s\n' "$*" >&2; exit 1; }

# Everything is in one function, run on the last line: a line cut short on its way here runs nothing.
main() {
while [ $# -gt 0 ]; do
    case "$1" in
        --url)    URL="${2:-}"; shift 2 ;;
        --token)  TOKEN="${2:-}"; shift 2 ;;
        --update) UPDATE=1; shift ;;
        *) die "not understood: $1 (copy the whole line from Logos again)" ;;
    esac
done
URL="${URL%/}"

printf 'Setting up this computer to run the local model for Logos (%s)\n' "$URL"

# ── what must be so before anything is changed ──────────────────────────────
address='^https?://[][A-Za-z0-9.:-]+(/[A-Za-z0-9._~/-]*)?$'
[[ "$URL" =~ $address ]] || die "not an address: $URL"
[[ "$TOKEN" =~ ^[A-Za-z0-9_-]{20,200}$ ]] || die "the token does not look right: copy the whole line from Logos again."
[ "$(uname -s)" = "Linux" ] || die "this is for Linux."
[ "$(id -u)" -ne 0 ] || die "run this as yourself, not as root or with sudo: the model runs under your own account."
case "$(uname -m)" in
    x86_64)        ARCH=x64;   SWAP_ARCH=amd64 ;;
    aarch64|arm64) ARCH=arm64; SWAP_ARCH=arm64 ;;
    *) die "llama.cpp publishes no build for this processor ($(uname -m))." ;;
esac
missing=()
for tool in curl tar python3 systemctl sha256sum; do
    command -v "$tool" >/dev/null 2>&1 || missing+=("$tool")
done
if [ ${#missing[@]} -gt 0 ]; then
    hint=""
    if command -v apt-get >/dev/null 2>&1; then hint="sudo apt-get install curl tar python3 coreutils"
    elif command -v dnf >/dev/null 2>&1; then hint="sudo dnf install curl tar python3 coreutils"
    elif command -v pacman >/dev/null 2>&1; then hint="sudo pacman -S curl tar python coreutils"; fi
    die "this needs ${missing[*]}, not found here.${hint:+ Install with: $hint} Then paste the line again."
fi
PYTHON="$(command -v python3)"
"$PYTHON" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 8) else 1)' || die "Python 3.8 or newer is needed."
# A terminal over ssh may not know where this account's systemd is.
if [ -z "${XDG_RUNTIME_DIR:-}" ] && [ -d "/run/user/$(id -u)" ]; then export XDG_RUNTIME_DIR="/run/user/$(id -u)"; fi
systemctl --user show-environment >/dev/null 2>&1 || die "systemd is not running for this account (systemctl --user does not answer). Sign in on the computer itself, or over ssh as this account (not with su), and paste the line again."

mkdir -p "$DIR" "$DIR/models"
TMP="$(mktemp -d "$DIR/.setup.XXXXXX")"
trap 'rm -rf "$TMP"' EXIT

# ── llama.cpp and llama-swap ────────────────────────────────────────────────
find_asset() {
    # The newest release of a GitHub project that has a file matching a pattern: prints "name address sha256"
    # (the sha256 is empty when GitHub names none). $1: owner/project, $2: a regular expression for the name.
    local json="$TMP/releases-${1//\//-}.json"
    [ -s "$json" ] || curl -fsSL -H 'Accept: application/vnd.github+json' -o "$json" "https://api.github.com/repos/$1/releases?per_page=10" || return 1
    "$PYTHON" - "$json" "$2" <<'PY'
import json, re, sys
for release in json.load(open(sys.argv[1])):
    for a in release.get("assets") or []:
        if re.fullmatch(sys.argv[2], a.get("name") or ""):
            digest = a.get("digest") or ""
            print(a["name"], a["browser_download_url"], digest[7:] if digest.startswith("sha256:") else "")
            sys.exit(0)
sys.exit(1)
PY
}

fetch_asset() {
    # Downloads what find_asset printed into $TMP and checks its sha256. Prints the file's path.
    local name="$1" address="$2" sha="${3:-}" file="$TMP/$1"
    say "Downloading $name..." >&2
    curl -fL --retry 3 --progress-bar -o "$file" "$address" >&2
    if [ -n "$sha" ]; then
        echo "$sha  $file" | sha256sum -c --status - || die "$name does not have the sha256 GitHub names for it: nothing was installed from it."
    fi
    printf '%s\n' "$file"
}

choose_build() {
    # Which llama.cpp build suits this computer: sets WANT to cuda-13, cuda-12, vulkan or cpu (see the top of
    # this file). Not called in $( ), so what it notes for the summary is kept.
    local driver="" major=0
    if command -v nvidia-smi >/dev/null 2>&1; then
        driver="$(nvidia-smi --query-gpu=driver_version --format=csv,noheader 2>/dev/null | head -n 1 || true)"
        major="${driver%%.*}"; [[ "$major" =~ ^[0-9]+$ ]] || major=0
    fi
    if [ "$major" -ge 580 ]; then WANT=cuda-13; return; fi
    if [ "$major" -ge 525 ] && [ "$ARCH" = x64 ]; then WANT=cuda-12; return; fi
    if [ "$major" -gt 0 ]; then note "The NVIDIA driver here ($driver) is too old for llama.cpp's CUDA builds (525 or newer is needed): Vulkan is used instead. After updating the driver, paste the line again with --update at its end."; fi
    if compgen -G "/dev/dri/renderD*" >/dev/null || [ "$major" -gt 0 ]; then
        if ldconfig -p 2>/dev/null | grep -q 'libvulkan\.so\.1'; then WANT=vulkan; return; fi
        note "A graphics card is here but the Vulkan library is not, so the model runs on the processor only (slow). Install it (Ubuntu/Debian: sudo apt-get install libvulkan1 and the card's Vulkan driver, such as mesa-vulkan-drivers; Fedora: sudo dnf install vulkan-loader; Arch: sudo pacman -S vulkan-icd-loader), then paste the line again with --update at its end."
    elif lspci 2>/dev/null | grep -qi nvidia; then
        note "An NVIDIA card is here but its driver is not working (nvidia-smi does not answer), so the model runs on the processor only (slow). Install the NVIDIA driver, restart, then paste the line again with --update at its end."
    else
        note "No graphics card was found, so the model runs on the processor only (slow)."
    fi
    WANT=cpu
}

install_llama() {
    # $1: cuda-13, cuda-12, vulkan or cpu. Falls back (cuda -> vulkan -> cpu) when the releases hold no such build.
    local build="$1" found="" runtime="" file new="$TMP/llama.cpp" v
    case "$build" in
        cuda-*)
            v="${build#cuda-}"
            found="$(find_asset ggml-org/llama.cpp "llama-b[0-9]+-bin-ubuntu-cuda-$v\\.[0-9]+-$ARCH\\.tar\\.gz")" || found=""
            [ -n "$found" ] && { runtime="$(find_asset ggml-org/llama.cpp "cudart-llama-(b[0-9]+-)?bin-ubuntu-cuda-$v\\.[0-9]+-$ARCH\\.tar\\.gz")" || runtime=""; }
            if [ -z "$found" ] || [ -z "$runtime" ]; then
                note "llama.cpp's releases hold no CUDA $v build for Linux on this processor just now, so the Vulkan build was installed instead: it uses the NVIDIA card too, somewhat slower."
                install_llama vulkan; return
            fi ;;
        vulkan)
            found="$(find_asset ggml-org/llama.cpp "llama-b[0-9]+-bin-ubuntu-vulkan-$ARCH\\.tar\\.gz")" || found=""
            if [ -z "$found" ] || ! ldconfig -p 2>/dev/null | grep -q 'libvulkan\.so\.1'; then
                note "No Vulkan build could be used (none in llama.cpp's releases for this processor, or the Vulkan library is not installed), so the model runs on the processor only (slow)."
                install_llama cpu; return
            fi ;;
        *)
            found="$(find_asset ggml-org/llama.cpp "llama-b[0-9]+-bin-ubuntu-$ARCH\\.tar\\.gz")" || die "llama.cpp's releases hold no build for Linux on this processor, or GitHub did not answer." ;;
    esac
    # shellcheck disable=SC2086
    file="$(fetch_asset $found)"
    rm -rf "$new"; mkdir -p "$new"
    tar -xzf "$file" -C "$new" --strip-components=1
    rm -f "$file"
    if [ -n "$runtime" ]; then
        say "The CUDA libraries are large (about half a gigabyte)."
        # shellcheck disable=SC2086
        file="$(fetch_asset $runtime)"
        tar -xzf "$file" -C "$new" --strip-components=1
        rm -f "$file"
    fi
    [ -x "$new/llama-server" ] || die "llama-server is not in the download."
    # Does it start here? It needs a system no older than Ubuntu 22.04, Debian 12 or Fedora 36.
    if ! LD_LIBRARY_PATH="$new" "$new/llama-server" --version >"$TMP/version.txt" 2>&1 && ! grep -q 'version:' "$TMP/version.txt"; then
        if [ "$build" != cpu ]; then
            note "The ${build} build of llama.cpp does not start on this computer ($(tail -n 1 "$TMP/version.txt")), so the CPU build was installed instead (slow)."
            install_llama cpu; return
        fi
        die "llama.cpp does not start on this computer: $(tail -n 1 "$TMP/version.txt"). Its builds need Ubuntu 22.04, Debian 12, Fedora 36 or newer."
    fi
    local name="${found%% *}"; name="${name%.tar.gz}"; name="${name#llama-b*-bin-ubuntu-}"; name="${name%-"$ARCH"}"
    [ "$name" = "$ARCH" ] && name=cpu
    printf '%s\n' "$name" > "$new/logos-build.txt"          # the watcher tells Logos which build runs
    rm -rf "$LLAMA.old"
    [ -d "$LLAMA" ] && mv "$LLAMA" "$LLAMA.old"
    mv "$new" "$LLAMA"
    rm -rf "$LLAMA.old"
    BUILD="$name"
}

install_swap() {
    local found file
    found="$(find_asset mostlygeek/llama-swap "llama-swap_[0-9]+_linux_$SWAP_ARCH\\.tar\\.gz")" || die "llama-swap's releases hold no build for Linux on this processor, or GitHub did not answer."
    # shellcheck disable=SC2086
    file="$(fetch_asset $found)"
    tar -xzf "$file" -C "$TMP" llama-swap
    chmod +x "$TMP/llama-swap"
    mv -f "$TMP/llama-swap" "$DIR/llama-swap"
    rm -f "$file"
}

# An older watcher, and the programs it runs, are stopped first so their files can be replaced.
systemctl --user stop "$UNIT" >/dev/null 2>&1 || true

BUILD=""
if [ "$UPDATE" -eq 1 ] || [ ! -x "$LLAMA/llama-server" ] || [ ! -x "$DIR/llama-swap" ]; then
    WANT=cpu
    choose_build
    say "Graphics: the $WANT build of llama.cpp"
    install_llama "$WANT"
    install_swap
    INSTALLED="downloaded now"
else
    say "llama.cpp and llama-swap are here already (paste the line with --update at its end for the newest)."
    INSTALLED="already here, left as they were"
fi
[ -n "$BUILD" ] || BUILD="$(cat "$LLAMA/logos-build.txt" 2>/dev/null || echo unknown)"

# ── the watcher, the link and the service ───────────────────────────────────
say "Fetching the watcher from Logos..."
WATCH="$DIR/logos-gpu-watch.py"
curl -fsSL -o "$TMP/watch.py" "$URL/api/v2/model-pc/watch.py" || die "Logos did not answer at $URL: is the address right, and reachable from this computer?"
head -n 1 "$TMP/watch.py" | grep -q '^# logos-gpu-watch\.py:' || die "Logos did not send the watcher: is the address right?"
"$PYTHON" "$TMP/watch.py" --check >/dev/null || die "the watcher does not start with this Python ($("$PYTHON" --version 2>&1))."
mv -f "$TMP/watch.py" "$WATCH"

# The link: Logos's address and this computer's token, for this account only.
( umask 077; "$PYTHON" -c 'import json, sys; print(json.dumps({"url": sys.argv[1], "token": sys.argv[2]}))' "$URL" "$TOKEN" > "$TMP/link.json" )
chmod 600 "$TMP/link.json"
mv -f "$TMP/link.json" "$DIR/logos-link.json"

UNIT_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
mkdir -p "$UNIT_DIR"
cat > "$UNIT_DIR/$UNIT" <<UNITFILE
# Written by logos-linux-setup.sh. Runs the local model for Logos: see $WATCH.
[Unit]
Description=Logos model watcher (runs the local model for Logos)
After=network-online.target

[Service]
ExecStart="$PYTHON" "$WATCH"
Restart=on-failure
RestartSec=10

[Install]
WantedBy=default.target
UNITFILE
systemctl --user daemon-reload
systemctl --user enable "$UNIT" >/dev/null 2>&1 || die "the service could not be enabled (systemctl --user enable $UNIT)."
systemctl --user restart "$UNIT" || die "the service did not start: journalctl --user -u $UNIT shows why."
sleep 2
systemctl --user is-active --quiet "$UNIT" || die "the watcher stopped right after starting: see $DIR/logos-gpu-watch.log and journalctl --user -u $UNIT."
say "The watcher is running."

# Without this the service runs only while you are signed in. It asks for no password; where the system
# wants one, the summary gives the line to run.
LINGER="yes"
if [ "$(loginctl show-user "$(id -un)" --property=Linger --value 2>/dev/null || true)" != "yes" ]; then
    loginctl enable-linger --no-ask-password "$(id -un)" >/dev/null 2>&1 || LINGER="no"
fi

# ── the firewall, only where one is on ──────────────────────────────────────
local_network() {
    # The network this computer is on, such as 192.0.2.0/24: that of the connection its traffic leaves by.
    local dev addr
    dev="$(ip -o -4 route show default 2>/dev/null | awk '{for (i = 1; i < NF; i++) if ($i == "dev") { print $(i + 1); exit }}')"
    [ -n "$dev" ] || return 1
    addr="$(ip -o -4 addr show dev "$dev" scope global 2>/dev/null | awk '{print $4; exit}')"
    [ -n "$addr" ] || return 1
    "$PYTHON" -c 'import ipaddress, sys; print(ipaddress.ip_interface(sys.argv[1]).network)' "$addr"
}

FIREWALL="none is on: nothing was changed"
fw=""
if [ -r /etc/ufw/ufw.conf ] && grep -q '^ENABLED=yes' /etc/ufw/ufw.conf; then fw=ufw
elif systemctl is-active --quiet firewalld 2>/dev/null; then fw=firewalld; fi
if [ -n "$fw" ]; then
    net="$(local_network || true)"
    if [ -z "$net" ]; then
        FIREWALL="$fw is on and was NOT changed (the local network could not be worked out): Logos cannot reach the model until port $PORT is opened to it"
    else
        if [ "$fw" = ufw ]; then
            rule=(ufw allow proto tcp from "$net" to any port "$PORT" comment "Logos model server")
        else
            rule=(sh -c "firewall-cmd --permanent --add-rich-rule='rule family=ipv4 source address=$net port port=$PORT protocol=tcp accept' && firewall-cmd --reload")
        fi
        if [ "$(cat "$DIR/.firewall-opened" 2>/dev/null || true)" = "$fw $net $PORT" ]; then
            FIREWALL="$fw already lets the local network ($net) reach the model server on port $PORT"
        else
            say "A firewall ($fw) is on. Letting the local network ($net), and only it, reach the model server on"
            say "port $PORT needs sudo: it may ask for your password now."
            if sudo "${rule[@]}" >/dev/null; then
                printf '%s\n' "$fw $net $PORT" > "$DIR/.firewall-opened"
                FIREWALL="$fw now lets the local network ($net) reach the model server on port $PORT"
            else
                FIREWALL="$fw is on and was NOT changed: Logos cannot reach the model until you run:  sudo $(printf '%q ' "${rule[@]}")"
            fi
        fi
    fi
fi

# ── what Logos knows by now (a moment's wait; every failure is ignored) ────────
ST_PC="" ST_WATCHER="" ST_MODEL=""
( umask 077; printf 'Authorization: Bearer %s\n' "$TOKEN" > "$TMP/auth" )     # the token never goes on a command line
say "Waiting a moment for Logos to hear from the watcher..."
for _ in $(seq 1 15); do
    curl -fsS --max-time 5 -H @"$TMP/auth" -o "$TMP/status.json" "$URL/api/v2/model-pc/status" >/dev/null 2>&1 || true
    if "$PYTHON" -c 'import json,sys; sys.exit(0 if json.load(open(sys.argv[1])).get("done") else 1)' "$TMP/status.json" 2>/dev/null; then
        break
    fi
    sleep 3
done
status_word() {                     # one field of the answer, with control characters taken out; empty when absent
    "$PYTHON" -c 'import json,re,sys
try:
    v = json.load(open(sys.argv[1])).get(sys.argv[2])
    print(re.sub(r"[\x00-\x1f\x7f]", "", v)[:200] if isinstance(v, str) else "")
except Exception:
    print("")' "$TMP/status.json" "$1" 2>/dev/null || true
}
ST_PC="$(status_word pc)"; ST_WATCHER="$(status_word watcher)"; ST_MODEL="$(status_word model)"
: "${ST_WATCHER:=started, but Logos has not heard from it yet.}"
: "${ST_MODEL:=Logos did not say yet: the Logos page shows it}"

# ── what was done, for the person ───────────────────────────────────────────
cat <<SUMMARY

Done. This computer now runs the local model for Logos.

What was installed, all in $DIR:
  llama.cpp ($BUILD build)   $LLAMA   ($INSTALLED)
  llama-swap                 $DIR/llama-swap
  the watcher                $WATCH   (asks Logos every 10 seconds what to run)
  the link to Logos          $DIR/logos-link.json   (Logos's address and this computer's token; only you can read it)
  model files go in          $DIR/models
  the service                $UNIT_DIR/$UNIT
Nothing was installed outside your home folder.

This computer has:  ${ST_PC:-what it has is shown on the Logos page}
The watcher:        ${ST_WATCHER}
The model:          ${ST_MODEL}

It starts by itself: the watcher is a service of your account ($UNIT) and starts the model server.
SUMMARY
if [ "$LINGER" = yes ]; then
    echo "It also runs when nobody is signed in, from the moment the computer starts."
else
    echo "For now it runs only while you are signed in. To have it run from the moment the computer starts:"
    echo "  sudo loginctl enable-linger $(id -un)"
fi
cat <<SUMMARY

Firewall: $FIREWALL.

The log:   $DIR/logos-gpu-watch.log    (the model server's own: $DIR/llama-swap.log)
Is it on:  systemctl --user status logos-gpu-watch
Stop it:   systemctl --user stop logos-gpu-watch       (the model stops with it)
Start it:  systemctl --user start logos-gpu-watch
Remove it: systemctl --user disable --now logos-gpu-watch, then delete $DIR

Programs that should pause the model (a game, a video editor: anything that needs the graphics card) are
added in Logos under Models > Model PC > "Pauses for", by the program's name. Games started by Steam pause
it without being listed.
SUMMARY
if [ ${#NOTES[@]} -gt 0 ]; then
    printf '\nTo know:\n'
    for n in "${NOTES[@]}"; do printf '  - %s\n' "$n"; done
fi
cat <<SUMMARY

Next: go back to the Logos page (Models > Model PC). It says when the model is ready.
Or put a .gguf file in $DIR/models and Add a model there.
SUMMARY
}

main "$@"
