#!/bin/bash
# The kit's own test: brings the whole stack up on a private regtest chain, lets a CPU miner mine through the
# stratum port, and passes when Miningcore has recorded a block that the node has in its chain, paying the pool
# address. Then takes everything down again, volumes included. Run it from the docker/ folder.
set -euo pipefail
py=$(command -v python3 || command -v python)
# Git Bash on Windows would turn container paths such as /shared into Windows paths.
export MSYS_NO_PATHCONV=1
cd "$(dirname "$0")"

project=blazecoin-pool-test
compose=(docker compose -p "$project" --env-file .env.regtest-test --profile regtest)
cleanup() { "${compose[@]}" down -v --remove-orphans >/dev/null 2>&1 || true; rm -f .env.regtest-test; }
trap cleanup EXIT

cat > .env.regtest-test <<EOF
NETWORK=regtest
RPC_USER=testrpc
RPC_PASSWORD=$(head -c 24 /dev/urandom | od -An -tx1 | tr -d ' \n')
DB_PASSWORD=$(head -c 24 /dev/urandom | od -An -tx1 | tr -d ' \n')
POOL_ADDRESS=
POOL_NAME=pool-kit-regtest
PAYMENTS=false
SMALL_DIFF=0.001
SMALL_MIN_DIFF=0.0001
P2P_PUBLISH=127.0.0.1:
EOF

echo "== building and starting (regtest)"
"${compose[@]}" up -d --build

echo "== waiting for Miningcore to record a block (up to 10 minutes)"
api=http://127.0.0.1:4000/api/pools/blz/blocks
for i in $(seq 1 120); do
  blocks=$(curl -fsS "$api" 2>/dev/null || echo '[]')
  height=$(printf '%s' "$blocks" | "$py" -c 'import sys,json; b=json.load(sys.stdin); print(b[0]["blockHeight"] if b else "")' 2>/dev/null || true)
  [ -n "$height" ] && break
  sleep 5
done
[ -n "${height:-}" ] || { echo "FAIL: no block recorded"; "${compose[@]}" logs --tail 60 miningcore node miner; exit 1; }
echo "Miningcore recorded block ${height}"

cli=("${compose[@]}" exec -T node blazecoin-cli -regtest -datadir=/data -rpcport=55413)
address=$("${compose[@]}" exec -T node cat /shared/pool-address)
hash=$("${cli[@]}" getblockhash "$height")
paid=$("${cli[@]}" getblock "$hash" 2 | "$py" -c '
import sys, json
b = json.load(sys.stdin)
cb = b["tx"][0]
print(" ".join(o["scriptPubKey"].get("address", "") for o in cb["vout"]))')
coinbase_text=$("${cli[@]}" getblock "$hash" 2 | "$py" -c '
import sys, json
raw = bytes.fromhex(json.load(sys.stdin)["tx"][0]["vin"][0]["coinbase"])
print("".join(chr(c) if 32 <= c < 127 else "." for c in raw))')

case " $paid " in *" $address "*) ;; *) echo "FAIL: block ${height} does not pay the pool address ${address} (pays: ${paid})"; exit 1 ;; esac
case "$coinbase_text" in *pool-kit-regtest*) ;; *) echo "FAIL: block ${height} does not carry the pool name"; exit 1 ;; esac

# The API's rate limit is the kit's (30 a second), not Miningcore's default of 5: twelve requests at once must all be
# answered. Behind Docker they all arrive from one address, so 5 would turn some of them away with 429.
burst=$(for i in $(seq 1 12); do curl -s -o /dev/null -w '%{http_code} ' "http://127.0.0.1:4000/api/pools" & done; wait)
case "$burst" in *429*) echo "FAIL: the API turned away part of a burst of 12 requests (${burst}): the rate limit in config.template.json is not in force"; exit 1 ;; esac
sleep 1.2

# Miningcore's admin API and metrics must refuse a caller from outside its container in any spelling of the path.
# (The API is published on 127.0.0.1, but Docker hands the request on from the network's gateway, not loopback.)
for path in /api/admin/stats/gc /API/ADMIN/stats/gc /Api/Admin/stats/gc //api/admin/stats/gc /api//admin/stats/gc \
            /api/%61dmin/stats/gc /metrics /METRICS; do
  sleep 1.2   # one request a second: well inside the API's rate limit, so the answer is never 429
  code=$(curl -s -w '
%{http_code}' --path-as-is "http://127.0.0.1:4000${path}" | tail -n 1)
  case "$code" in 403|404) ;; *) echo "FAIL: ${path} answered ${code}; the admin API must refuse it"; exit 1 ;; esac
done
sleep 1.2
code=$(curl -s -w '
%{http_code}' -X POST -H 'Content-Type: application/json' -d '{"paymentThreshold":5}' \
  "http://127.0.0.1:4000/API/ADMIN/pools/blz/miners/${address}/settings" | tail -n 1)
[ "$code" = 403 ] || { echo "FAIL: a miner's settings could be changed through the admin API (${code})"; exit 1; }

# The node check runs against this node and finds nothing to fix (on a test chain it leaves the mainnet checks out).
check=$("${compose[@]}" run --rm -T -e POOL_ADDRESS="$address" check-node 2>/dev/null) || { echo "FAIL: the node check found something to fix: ${check}"; exit 1; }
case "$check" in *"is a legacy address"*"can send payouts"*"gives work"*READY*) ;; *) echo "FAIL: the node check did not report as expected: ${check}"; exit 1 ;; esac

# The node must finish its own shutdown (database and wallet flushed) before its container ends.
"${compose[@]}" stop node >/dev/null 2>&1
"${compose[@]}" logs --no-log-prefix node 2>/dev/null | grep "Shutdown:" | tail -1 | grep -q "Shutdown: done" || { echo "FAIL: the node container ended before the node finished shutting down"; exit 1; }

echo "PASS: block ${height} found through the stratum port, recorded by Miningcore, in the node's chain, paying ${address}; the admin API refused outside callers; the node check found the node ready; the node shut down cleanly"
