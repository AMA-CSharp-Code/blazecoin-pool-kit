#!/bin/bash
# The merged-mining test: the whole stack on private regtest chains with the merged-mining proxy between
# Miningcore and the Blazecoin node, and two merged chains, Dogecoin and Pepecoin. A CPU miner mines Blazecoin
# through the stratum port. It passes when ONE Blazecoin block has won a block on every merged chain, each of those
# blocks is in its chain with a proof that names that Blazecoin block, and each pays the address the proxy was
# given. With two chains it then takes one chain's node away and checks the other chain and Blazecoin carry on, and
# that the missing chain is merged again when its node is back. Last it kills the proxy, checks its journal
# survives, and takes everything down, volumes included.
#   bash test-merged.sh          both chains
#   bash test-merged.sh one      Dogecoin alone (docker-compose.merged.yml by itself)
# Run it from the docker/ folder.
set -euo pipefail
py=$(command -v python3 || command -v python)
export MSYS_NO_PATHCONV=1
cd "$(dirname "$0")"

declare -A service=([DOGE]=auxnode-dogecoin [PEP]=auxnode-pepecoin)
declare -A coin=([DOGE]=dogecoin [PEP]=pepecoin)
declare -A rpcport=([DOGE]=22555 [PEP]=33873)
files=(-f docker-compose.yml -f docker-compose.merged.yml)
case "${1:-two}" in
  one) chains=(DOGE); list=./aux-chains.regtest.json ;;
  two) chains=(DOGE PEP); list=./aux-chains.two.regtest.json; files+=(-f docker-compose.merged-pepecoin.yml) ;;
  *) echo "usage: bash test-merged.sh [one|two]"; exit 2 ;;
esac

project=blazecoin-pool-merged-test
compose=(docker compose -p "$project" --env-file .env.merged-test "${files[@]}" --profile regtest)
cleanup() { "${compose[@]}" down -v --remove-orphans >/dev/null 2>&1 || true; rm -f .env.merged-test; }
trap cleanup EXIT
rand() { head -c 24 /dev/urandom | od -An -tx1 | tr -d ' \n'; }

wait_files=""
for c in "${chains[@]}"; do wait_files+="/shared/aux-${coin[$c]}-address "; done
cat > .env.merged-test <<END
NETWORK=regtest
RPC_USER=testrpc
RPC_PASSWORD=$(rand)
DB_PASSWORD=$(rand)
AUX_RPC_PASSWORD=$(rand)
PEP_RPC_PASSWORD=$(rand)
AUX_CHAINS_FILE=${list}
MM_WAIT_FOR_FILES="${wait_files% }"
POOL_ADDRESS=
POOL_NAME=pool-kit-merged
PAYMENTS=false
SMALL_DIFF=0.001
SMALL_MIN_DIFF=0.0001
P2P_PUBLISH=127.0.0.1:
DOGE_P2P_PUBLISH=127.0.0.1:
PEP_P2P_PUBLISH=127.0.0.1:
END

echo "== building and starting (regtest, Blazecoin with ${chains[*]})"
"${compose[@]}" up -d --build

blz=("${compose[@]}" exec -T node blazecoin-cli -regtest -datadir=/data -rpcport=55413)
aux() { local c=$1; shift; "${compose[@]}" exec -T "${service[$c]}" "${coin[$c]}-cli" -regtest -datadir=/data -rpcport="${rpcport[$c]}" "$@"; }
journal() { "${compose[@]}" exec -T mmproxy cat /data/merged-blocks.jsonl 2>/dev/null || true; }
status() { "${compose[@]}" exec -T mmproxy python -c 'import urllib.request; print(urllib.request.urlopen("http://127.0.0.1:55413/mm/status", timeout=10).read().decode())'; }
fail() { echo "FAIL: $*"; "${compose[@]}" logs --tail 40 mmproxy miningcore $(for c in "${chains[@]}"; do echo "${service[$c]}"; done) 2>/dev/null | tail -160; exit 1; }

# accepted_count CHAIN: how many blocks of that chain the journal says were accepted.
accepted_count() { journal | "$py" -c '
import sys, json
n = 0
for line in sys.stdin:
    r = json.loads(line)
    n += r["state"] == "accepted" and r["id"].startswith(sys.argv[1] + ":")
print(n)' "$1"; }

# wait_for_more CHAIN COUNT: until the chain has more accepted blocks than COUNT (up to 5 minutes).
wait_for_more() {
  for _ in $(seq 1 60); do
    [ "$(accepted_count "$1")" -gt "$2" ] && return 0
    sleep 5
  done
  return 1
}

# wait_for_state CHAIN true|false: until the proxy reports that chain as giving work, or not.
wait_for_state() {
  for _ in $(seq 1 60); do
    status | "$py" -c 'import sys, json; s = json.load(sys.stdin); sys.exit(str(s["chains"][sys.argv[1]]["ok"]).lower() != sys.argv[2])' "$1" "$2" 2>/dev/null && return 0
    sleep 2
  done
  return 1
}

echo "== waiting for one Blazecoin block that wins a block on every merged chain (up to 10 minutes)"
won=""
for _ in $(seq 1 120); do
  won=$(journal | "$py" -c '
import sys, json
found, by_parent = {}, {}
for line in sys.stdin:
    try: r = json.loads(line)
    except ValueError: continue
    if r["state"] == "found": found[r["id"]] = r
    elif r["state"] == "accepted" and r["id"] in found:
        f = found[r["id"]]
        by_parent.setdefault(f["parent"], {})[f["chain"]] = f
for parent, wins in by_parent.items():
    if set(wins) == set(sys.argv[1:]):
        print(parent, *(x for c in sys.argv[1:] for x in (wins[c]["hash"], wins[c]["height"])))
        break' "${chains[@]}" 2>/dev/null || true)
  [ -n "$won" ] && break
  sleep 5
done
[ -n "$won" ] || fail "no Blazecoin block won a block on every merged chain"
read -r -a won <<< "$won"
parent_hash=${won[0]}
echo "Blazecoin block ${parent_hash} won a block on: ${chains[*]}"

# 1. The proxy says what it is doing.
status | "$py" -c '
import sys, json
s = json.load(sys.stdin)
assert s["committing"] and set(s["chains"]) == set(sys.argv[1:]) and all(c["ok"] for c in s["chains"].values()), s' "${chains[@]}" \
  || fail "the proxy does not report work from every chain"

# 2. Each merged chain has its block in its chain, with a proof whose parent is that one Blazecoin block, and the
#    block pays the address given. With two chains the proof must also show where the chain sits in the shared tree.
report=""
for i in "${!chains[@]}"; do
  c=${chains[$i]}; aux_hash=${won[$((1 + 2 * i))]}; aux_height=${won[$((2 + 2 * i))]}
  coinbase_txid=$(aux "$c" getblock "$aux_hash" true | "$py" -c '
import sys, json, hashlib
b = json.load(sys.stdin)
assert b["confirmations"] >= 1, "the block is not in the chain"
proof = b["auxpow"]
header = bytes.fromhex(proof["parentblock"])[:80]
parent = hashlib.sha256(hashlib.sha256(header).digest()).digest()[::-1].hex()
assert parent == sys.argv[1], f"proven by {parent}, not {sys.argv[1]}"
assert (len(proof["chainmerklebranch"]) > 0) == (int(sys.argv[2]) > 1), proof["chainmerklebranch"]
print(b["tx"][0])' "$parent_hash" "${#chains[@]}") || fail "${c} block ${aux_hash} is not in the chain, or not proven by ${parent_hash}"
  coinbase_txid=${coinbase_txid//$'\r'/}
  aux_address=$("${compose[@]}" exec -T "${service[$c]}" cat "/shared/aux-${coin[$c]}-address")
  aux "$c" gettxout "$coinbase_txid" 0 | "$py" -c '
import sys, json
out = json.load(sys.stdin)
assert sys.argv[1] in out["scriptPubKey"].get("addresses", []), out' "$aux_address" || fail "${c} block ${aux_hash} does not pay ${aux_address}"
  echo "${c} block ${aux_height} (${aux_hash}) is in its chain, paying ${aux_address}"
  report+="${c} block ${aux_height}, "
done

# 3. The Blazecoin block carries ONE commitment, whatever the number of chains, in a coinbase script of a legal length.
"${blz[@]}" getblock "$parent_hash" 2 | "$py" -c '
import sys, json
script = bytes.fromhex(json.load(sys.stdin)["tx"][0]["vin"][0]["coinbase"])
magic = bytes.fromhex("fabe6d6d")
assert script.count(magic) == 1, "no single commitment in the coinbase"
size = int.from_bytes(script[script.index(magic) + 36:][:4], "little")
assert size >= int(sys.argv[1]), f"a tree of {size} for {sys.argv[1]} chains"
assert len(script) <= 100, f"coinbase script is {len(script)} bytes"' "${#chains[@]}" || fail "Blazecoin block ${parent_hash} does not carry one good merged-mining commitment"

# 4. Miningcore still does its own job through the proxy: it has recorded a block.
recorded=""
for _ in $(seq 1 60); do   # Miningcore writes a block to its database a little after it has submitted it
  blocks=$(curl -fsS http://127.0.0.1:4000/api/pools/blz/blocks 2>/dev/null || echo '[]')
  recorded=$(printf '%s' "$blocks" | "$py" -c 'import sys, json; b = json.load(sys.stdin); print(b[0]["blockHeight"] if b else "")' 2>/dev/null || true)
  [ -n "$recorded" ] && break
  sleep 5
done
[ -n "$recorded" ] || fail "Miningcore has recorded no block"

# 5. Two chains: one chain's node goes away. The other chain and Blazecoin carry on; the missing chain wins nothing;
#    and it is merged again when its node is back. Each chain takes its turn.
if [ "${#chains[@]}" -gt 1 ]; then
  for away in "${chains[@]}"; do
    echo "== ${away}'s node is taken away"
    "${compose[@]}" stop "${service[$away]}" >/dev/null 2>&1
    wait_for_state "$away" false || fail "the proxy did not notice that ${away}'s node is gone"
    sleep 15   # work handed out before the node went away is used up (jobRebroadcastTimeout is 10 seconds)
    away_before=$(accepted_count "$away")
    height_before=$("${blz[@]}" getblockcount)
    for c in "${chains[@]}"; do
      [ "$c" = "$away" ] && continue
      wait_for_more "$c" "$(accepted_count "$c")" || fail "${c} won nothing while ${away}'s node was away"
    done
    [ "$("${blz[@]}" getblockcount)" -gt "$height_before" ] || fail "no Blazecoin block was found while ${away}'s node was away"
    [ "$(accepted_count "$away")" -eq "$away_before" ] || fail "${away} was credited with a block while its node was away"
    "${compose[@]}" start "${service[$away]}" >/dev/null 2>&1
    wait_for_state "$away" true || fail "${away} was not merged again after its node came back"
    wait_for_more "$away" "$away_before" || fail "${away} won nothing after its node came back"
    echo "the others carried on without ${away}, and it is merged again"
  done
  report+="each chain carried on without the other, "
fi

# 6. The proxy is killed outright. Its journal is on a volume and whole; it starts again and goes on.
declare -A before
for c in "${chains[@]}"; do before[$c]=$(accepted_count "$c"); done
"${compose[@]}" kill mmproxy >/dev/null 2>&1
"${compose[@]}" up -d mmproxy >/dev/null 2>&1
for c in "${chains[@]}"; do
  for _ in $(seq 1 30); do status >/dev/null 2>&1 && break; sleep 2; done
  wait_for_more "$c" "${before[$c]}" || fail "no ${c} block was accepted after the proxy was killed and restarted"
done
journal | "$py" -c '
import sys, json
for n, line in enumerate(sys.stdin, 1):
    json.loads(line)  # every line whole' || fail "the journal has a damaged line after the kill"

# 7. Every block the journal calls accepted is one the chain really has, and none is counted twice.
for c in "${chains[@]}"; do
  hashes=$(journal | "$py" -c '
import sys, json
ids = [r["id"] for r in map(json.loads, sys.stdin) if r["state"] == "accepted" and r["id"].startswith(sys.argv[1] + ":")]
hashes = [i.split(":")[1] for i in ids]
assert len(hashes) == len(set(hashes)), "a merged block is counted twice"
print(*hashes[-20:])' "$c") || fail "the journal counts a ${c} block twice"
  for h in ${hashes//$'\r'/}; do
    aux "$c" getblock "$h" true >/dev/null 2>&1 || fail "the journal says ${c} accepted ${h}, and its node does not have it"
  done
done

# 8. Every node finishes its own shutdown before its container ends.
nodes=(node); for c in "${chains[@]}"; do nodes+=("${service[$c]}"); done
"${compose[@]}" stop "${nodes[@]}" >/dev/null 2>&1
for n in "${nodes[@]}"; do
  "${compose[@]}" logs --no-log-prefix "$n" 2>/dev/null | grep "Shutdown:" | tail -1 | grep -q "Shutdown: done" || fail "the container ${n} ended before its node finished shutting down"
done

echo "PASS (${chains[*]}): Blazecoin block ${parent_hash}, mined through the stratum port, won ${report}each paying the address given; Miningcore recorded its blocks; the journal survived the proxy being killed; every node shut down cleanly"
