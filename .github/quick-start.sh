#!/usr/bin/env bash
# Follow the README's quick start, so it can't stop working without anyone noticing.
# It runs the commands as the README has them, from "Install" to a working demo.
set -euo pipefail
cd "$(dirname "$0")/.."

block() {  # the nth group of commands under "Quick start"
  awk -v n="$1" '/^## /{q = /^## Quick start/} q && /^```sh/{i++; b = 1; next} /^```/{b = 0} q && b && i == n' README.md
}
fail() { echo "FAILED: $1" >&2; exit 1; }

install=$(block 1 | grep -vE '^(git clone .*|cd observatory)$')  # we already have a copy
demo=$(block 2)
page=http://127.0.0.1:8765
[ -n "$install" ] || fail "found no install commands under Quick start in the README"
[[ "$demo" == *OBSERVATORY_DEMO=1* ]] || fail "the second group of commands in the README doesn't start the demo"
! curl -s -o /dev/null "$page" || fail "something is already running at $page"

echo "--- Install"; echo "$install"
bash -euc "$install"

echo "--- Start the demo"; echo "$demo"
OBSERVATORY_NO_BROWSER=1 bash -c "exec env $demo" &
app=$!
trap 'kill $app 2>/dev/null; wait $app 2>/dev/null || true' EXIT
for _ in $(seq 30); do curl -sf -o /dev/null "$page" && break; sleep 1; done

echo "--- Check it"
html=$(curl -sf "$page") || fail "the first page didn't load"
script=$(grep -oE '/assets/[^"]+\.js' <<< "$html" | head -1) || fail "the first page has no app in it"
curl -sf -o /dev/null "$page$script" || fail "the app didn't load"
curl -sf "$page/api/mode" | grep -q true || fail "it isn't in demo mode"
curl -sf "$page/api/start" | grep -q receipts || fail "the example projects are missing"
echo "The quick start works."
