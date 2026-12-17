#!/usr/bin/env bash
# Time how the app opens on a phone (tests/ui/measure/open.mjs), with the dashboard's real file serving in front
# of the screen checks' stand-in server.
#   tests/ui/measure/run.sh          as served now
#   tests/ui/measure/run.sh plain    as served before 5 Dec (nothing compressed, no list of scripts in the page)
#   WORKER=1 tests/ui/measure/run.sh with the service worker (as an installed app has it)
#   tests/ui/measure/run.sh versions a check (PASS/FAIL): kept between openings, all new after a change, never mixed
# Needs what tests/ui/run.sh needs (Node with playwright-core, a Chrome), and Python with aiohttp ($PY).
set -u
HERE="$(cd "$(dirname "$0")" && pwd)"; REPO="$(cd "$HERE/../../.." && pwd)"
PORT="${PORT:-8781}"; BACK=$((PORT + 1)); PY="${PY:-python3}"
if [ -z "${CHROME:-}" ]; then
  CHROME="$(ls -d "$HOME"/.cache/ms-playwright/chromium-*/chrome-linux64/chrome 2>/dev/null | tail -1)"
  [ -n "$CHROME" ] || CHROME="$(command -v google-chrome || command -v chromium || true)"
fi
[ -n "$CHROME" ] || { echo "No Chrome found: set CHROME"; exit 2; }
export CHROME PORT
OUT="$(mktemp -d)"; export OUT
if [ "${1:-}" = versions ]; then cp -r "$REPO/gateway/ui" "$OUT/ui"; export UI_DIR="$OUT/ui"; fi
python3 "$HERE/../serve.py" "$REPO" "$BACK" > "$OUT/serve.log" 2>&1 & S1=$!
"$PY" "$HERE/front.py" "$REPO" "$PORT" "$BACK" $([ "${1:-}" = plain ] && echo plain) > "$OUT/front.log" 2>&1 & S2=$!
trap 'kill $S1 $S2 2>/dev/null; rm -rf "$OUT"' EXIT
for _ in $(seq 1 80); do curl -sf "http://127.0.0.1:$PORT/" >/dev/null && break; sleep 0.1; done
if [ "${1:-}" = versions ]; then node "$HERE/versions.mjs"; exit $?; fi
echo "Opening Logos on a phone (${1:-as served now}${WORKER:+, with the service worker}); the middle of ${RUNS:-3} runs:"
node "$HERE/${SCRIPT:-open.mjs}"          # SCRIPT=start.mjs or mx_start.mjs: the others here
