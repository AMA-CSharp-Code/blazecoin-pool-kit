#!/bin/bash
# The merged-mining test: the whole stack on private regtest chains with the merged-mining proxy between
# Miningcore and the Blazecoin node, and a Dogecoin regtest node as the merged chain. A CPU miner mines Blazecoin
# through the stratum port. It passes when a Blazecoin block carries the merged-mining commitment AND the Dogecoin
# node has, in its chain, a block proven by that same Blazecoin block, paying the address the proxy was given.
# It then kills the proxy, checks its journal survives, and takes everything down, volumes included.
# Run it from the docker/ folder.
set -euo pipefail
py=$(command -v python3 || command -v python)
export MSYS_NO_PATHCONV=1
cd "$(dirname "$0")"

project=blazecoin-pool-merged-test
compose=(docker compose -p "$project" --env-file .env.merged-test -f docker-compose.yml -f docker-compose.merged.yml --profile regtest)
cleanup() { "${compose[@]}" down -v --remove-orphans >/dev/null 2>&1 || true; rm -f .env.merged-test; }
trap cleanup EXIT
rand() { head -c 24 /dev/urandom | od -An -tx1 | tr -d ' \n'; }

cat > .env.merged-test <<EOF
NETWORK=regtest
RPC_USER=testrpc
RPC_PASSWORD=$(rand)
DB_PASSWORD=$(rand)
AUX_RPC_PASSWORD=$(rand)
AUX_CHAINS_FILE=./aux-chains.regtest.json
MM_WAIT_FOR_FILE=/shared/aux-dogecoin-address
POOL_ADDRESS=
POOL_NAME=pool-kit-merged
PAYMENTS=false
SMALL_DIFF=0.001
SMALL_MIN_DIFF=0.0001
P2P_PUBLISH=127.0.0.1:
DOGE_P2P_PUBLISH=127.0.0.1:
EOF

echo "== building and starting (regtest, merged)"
"${compose[@]}" up -d --build

blz=("${compose[@]}" exec -T node blazecoin-cli -regtest -datadir=/data -rpcport=55413)
doge=("${compose[@]}" exec -T auxnode-dogecoin dogecoin-cli -regtest -datadir=/data -rpcport=22555)
journal() { "${compose[@]}" exec -T mmproxy cat /data/merged-blocks.jsonl 2>/dev/null || true; }
fail() { echo "FAIL: $*"; "${compose[@]}" logs --tail 40 mmproxy auxnode-dogecoin miningcore 2>/dev/null | tail -120; exit 1; }

echo "== waiting for a merged Dogecoin block to be accepted (up to 10 minutes)"
accepted=""
for i in $(seq 1 120); do
  accepted=$(journal | "$py" -c '
import sys, json
found, done = {}, None
for line in sys.stdin:
    try: r = json.loads(line)
    except ValueError: continue
    if r["state"] == "found": found[r["id"]] = r
    elif r["state"] == "accepted" and r["id"] in found: done = found[r["id"]]
if done: print(done["hash"], done["parent"], done["height"])' 2>/dev/null || true)
  [ -n "$accepted" ] && break
  sleep 5
done
[ -n "$accepted" ] || fail "no merged block was accepted"
read -r aux_hash parent_hash aux_height <<< "$accepted"
echo "Dogecoin block ${aux_height} (${aux_hash}) accepted, proven by Blazecoin block ${parent_hash}"

# 1. The proxy says what it is doing.
status=$("${compose[@]}" exec -T mmproxy python -c 'import urllib.request; print(urllib.request.urlopen("http://127.0.0.1:55413/mm/status", timeout=10).read().decode())')
printf '%s' "$status" | "$py" -c '
import sys, json
s = json.load(sys.stdin)
assert s["committing"] and s["chains"]["DOGE"]["ok"], s' || fail "the proxy does not report Dogecoin work: ${status}"

# 2. The Dogecoin node has that block in its chain, with a proof whose parent is the Blazecoin block, paying the address given.
aux_address=$("${compose[@]}" exec -T auxnode-dogecoin cat /shared/aux-dogecoin-address)
"${doge[@]}" getblock "$aux_hash" true | "$py" -c '
import sys, json, hashlib
b = json.load(sys.stdin)
assert b["confirmations"] >= 1, "the block is not in the chain"
parent_header = bytes.fromhex(b["auxpow"]["parentblock"])[:80]
parent = hashlib.sha256(hashlib.sha256(parent_header).digest()).digest()[::-1].hex()
assert parent == sys.argv[1], f"proven by {parent}, not {sys.argv[1]}"
print(b["tx"][0])' "$parent_hash" > .merged-test-coinbase || fail "Dogecoin block ${aux_hash} is not in the chain or not proven by ${parent_hash}"
coinbase_txid=$(cat .merged-test-coinbase); rm -f .merged-test-coinbase
"${doge[@]}" getrawtransaction "$coinbase_txid" 1 | "$py" -c '
import sys, json
tx = json.load(sys.stdin)
paid = [a for o in tx["vout"] for a in o["scriptPubKey"].get("addresses", [])]
assert sys.argv[1] in paid, f"pays {paid}"' "$aux_address" 2>/dev/null \
  || "${doge[@]}" gettxout "$coinbase_txid" 0 | "$py" -c '
import sys, json
out = json.load(sys.stdin)
assert sys.argv[1] in out["scriptPubKey"].get("addresses", []), out' "$aux_address" \
  || fail "the merged block does not pay ${aux_address}"

# 3. The Blazecoin block that proved it carries the commitment, in a coinbase script of a legal length.
"${blz[@]}" getblock "$parent_hash" 2 | "$py" -c '
import sys, json
script = bytes.fromhex(json.load(sys.stdin)["tx"][0]["vin"][0]["coinbase"])
assert script.count(bytes.fromhex("fabe6d6d")) == 1, "no single commitment in the coinbase"
assert len(script) <= 100, f"coinbase script is {len(script)} bytes"' || fail "Blazecoin block ${parent_hash} does not carry one merged-mining commitment"

# 4. Miningcore still does its own job through the proxy: it has recorded a block.
recorded=""
for i in $(seq 1 60); do   # Miningcore writes a block to its database a little after it has submitted it
  blocks=$(curl -fsS http://127.0.0.1:4000/api/pools/blz/blocks 2>/dev/null || echo '[]')
  recorded=$(printf '%s' "$blocks" | "$py" -c 'import sys, json; b = json.load(sys.stdin); print(b[0]["blockHeight"] if b else "")' 2>/dev/null || true)
  [ -n "$recorded" ] && break
  sleep 5
done
[ -n "$recorded" ] || fail "Miningcore has recorded no block"

# 5. The proxy is killed outright. Its journal is on a volume and whole; it starts again and goes on.
before=$(journal | wc -l)
"${compose[@]}" kill mmproxy >/dev/null 2>&1
"${compose[@]}" up -d mmproxy >/dev/null 2>&1
for i in $(seq 1 60); do
  after=$(journal | wc -l)
  [ "$after" -gt "$before" ] && break
  sleep 5
done
[ "$after" -gt "$before" ] || fail "no merged block was recorded after the proxy was killed and restarted"
journal | "$py" -c '
import sys, json
for n, line in enumerate(sys.stdin, 1):
    json.loads(line)  # every line whole' || fail "the journal has a damaged line after the kill"

# 6. Both nodes finish their own shutdown before their containers end.
"${compose[@]}" stop auxnode-dogecoin node >/dev/null 2>&1
"${compose[@]}" logs --no-log-prefix node 2>/dev/null | grep "Shutdown:" | tail -1 | grep -q "Shutdown: done" || fail "the Blazecoin node container ended before the node finished shutting down"
"${compose[@]}" logs --no-log-prefix auxnode-dogecoin 2>/dev/null | grep -q "Shutdown: done" || fail "the Dogecoin node container ended before the node finished shutting down"

echo "PASS: Dogecoin block ${aux_height} was won by Blazecoin block ${parent_hash} through the stratum port and the proxy, is in Dogecoin's chain paying ${aux_address}; Miningcore recorded its blocks; the journal survived the proxy being killed (${before} -> ${after} lines); both nodes shut down cleanly"
