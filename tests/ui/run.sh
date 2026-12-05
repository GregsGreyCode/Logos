#!/usr/bin/env bash
# Screen checks (23 Nov): the dashboard in a real browser at phone, foldable and desktop sizes,
# against a fake server (serve.py: the API answers shaped like prod on 22 Nov, with later screens added; fake-mx.js: a Matrix client
# with a DM, a group and an invitation). Each checks/*.mjs prints PASS/FAIL lines; any FAIL or error
# fails the run. Screenshots go to $OUT (default tests/ui/out) to look at.
#   tests/ui/run.sh                 all checks
#   tests/ui/run.sh foldables cache only those
# Needs Node with playwright-core (npm install --prefix tests/ui playwright-core@1.58.0) and a Chrome:
# $CHROME, else Playwright's own Chromium, else google-chrome.
set -u
HERE="$(cd "$(dirname "$0")" && pwd)"; REPO="$(cd "$HERE/../.." && pwd)"
OUT="${OUT:-$HERE/out}"; PORT="${PORT:-8779}"
mkdir -p "$OUT/desk" "$OUT/wide"
if [ -z "${CHROME:-}" ]; then
  CHROME="$(ls -d "$HOME"/.cache/ms-playwright/chromium-*/chrome-linux64/chrome 2>/dev/null | tail -1)"
  [ -n "$CHROME" ] || CHROME="$(command -v google-chrome || command -v chromium || true)"
fi
[ -n "$CHROME" ] || { echo "No Chrome found: set CHROME"; exit 2; }
export CHROME OUT
# Several check files at a time (5 Dec: one after another, the 226 files took most of an hour). Each worker has a
# fake server of its own on its own port, since the checks change what the server holds; a check file still
# runs from start to end against one server, as before.
#   JOBS=1 tests/ui/run.sh          one at a time, as it used to be
cores="$(nproc 2>/dev/null || echo 2)"
JOBS="${JOBS:-$(( cores > 7 ? 6 : cores > 2 ? cores - 1 : 1 ))}"
checks=("$@"); [ ${#checks[@]} -gt 0 ] || checks=($(cd "$HERE/checks" && ls *.mjs | sed 's/\.mjs$//'))
[ "$JOBS" -le "${#checks[@]}" ] || JOBS=${#checks[@]}
RES="$(mktemp -d)"; pids=()
trap 'kill "${pids[@]}" $(cat "$RES"/server.* 2>/dev/null) 2>/dev/null; rm -rf "$RES"' EXIT
# The checks talk to 127.0.0.1:$PORT and up; another server already there would answer instead of this one.
for w in $(seq 0 $((JOBS - 1))); do
  if curl -s -o /dev/null "http://127.0.0.1:$((PORT + w))/"; then echo "Port $((PORT + w)) is already in use: stop what is listening there first (or set PORT)."; exit 2; fi
done
worker() {
  local w=$1 port=$((PORT + $1)) i c out p f
  python3 "$HERE/serve.py" "$REPO" "$port" > "$OUT/serve.$w.log" 2>&1 &
  echo $! > "$RES/server.$w"
  for _ in $(seq 1 50); do curl -sf "http://127.0.0.1:$port/" >/dev/null && break; sleep 0.1; done
  for i in "${!checks[@]}"; do
    [ $((i % JOBS)) -eq "$w" ] || continue
    c="${checks[$i]}"
    out="$(PORT=$port node "$HERE/checks/$c.mjs" "$OUT" 2>&1)"
    p=$(grep -c '^PASS' <<<"$out"); f=$(grep -cE '^FAIL|Error' <<<"$out")
    if [ "$f" -gt 0 ] || [ "$p" -eq 0 ]; then
      { echo "✗ $c ($p passed)"; grep -E '^FAIL|Error' <<<"$out" | head -5 | sed 's/^/    /'; } | tee "$RES/failed.$i"
      echo "$c" > "$RES/again.$i"
    else echo "✓ $c ($p)"; fi
    echo "$p" > "$RES/passed.$i"
  done
  kill "$(cat "$RES/server.$w")" 2>/dev/null
}
for w in $(seq 0 $((JOBS - 1))); do worker "$w" & pids+=($!); done
wait "${pids[@]}"
total=0; for f in "$RES"/passed.*; do [ -e "$f" ] && total=$((total + $(cat "$f"))); done
failed=$(ls "$RES"/failed.* 2>/dev/null | wc -l)
echo "$total checks passed; $failed of ${#checks[@]} files failed ($JOBS at a time)"
[ "$failed" -gt 0 ] || exit 0
if [ "$JOBS" -gt 1 ]; then
  # With the machine busy a check's fixed waits can run out (5 Dec: 4 of 226 failed six at a time, and all four
  # passed alone). What failed is run once more, one file at a time; only what fails then has failed.
  echo; echo "Again, one at a time:"
  JOBS=1 "$0" $(cat "$RES"/again.*); exit $?
fi
echo; echo "Failed:"; cat "$RES"/failed.*
exit 1
