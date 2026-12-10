#!/bin/bash
# Starts blazecoind for the pool. Writes blazecoin.conf on the first start (rpcauth from RPC_USER and RPC_PASSWORD,
# never the password itself), loads or creates the pool wallet, and stops the node cleanly when the container stops.
# NETWORK=regtest: a private chain for testing the stack. A pool address is made in the wallet and written to
# /shared/pool-address, and 101 blocks are mined so the chain is out of initial block download.
set -euo pipefail

: "${NETWORK:=main}"

# regtest-peer: a second regtest node that only connects to the pool's node. Miningcore will not start a pool on a
# node with no peers, so the regtest test needs one. No wallet, no RPC.
if [ "$NETWORK" = regtest-peer ]; then
  exec blazecoind -regtest -datadir=/data -printtoconsole=1 -server=0 -disablewallet -listen=0 -connect=172.29.53.10:55414
fi

: "${RPC_USER:?set RPC_USER in .env}"
: "${RPC_PASSWORD:?set RPC_PASSWORD in .env}"
: "${RPC_ALLOW:=172.29.53.0/24}"
: "${WALLET:=pool}"

conf=/data/blazecoin.conf
if [ ! -f "$conf" ]; then
  salt=$(openssl rand -hex 16)
  hash=$(printf '%s' "$RPC_PASSWORD" | openssl dgst -sha256 -hmac "$salt" | sed 's/^.*= //')
  section=""
  [ "$NETWORK" = regtest ] && section="[regtest]"
  # Written to a temporary file and moved into place, so a container stopped half-way never leaves a partial
  # config (which would never be rewritten, because the file would exist).
  cat > "$conf.tmp" <<EOF
# Written by the pool kit's node container on its first start. Edit it here; it is not rewritten.
server=1
${section}
rpcbind=0.0.0.0
rpcallowip=${RPC_ALLOW}
rpcport=55413
port=55414
rpcauth=${RPC_USER}:${salt}\$${hash}
rpcthreads=8
rpcworkqueue=64
wallet=${WALLET}
EOF
  mv "$conf.tmp" "$conf"
fi

args=(-datadir=/data -printtoconsole=1)
# blazecoin-cli logs in with the node's cookie file (/data/.cookie, readable only by the node's user), so the RPC
# password never appears on a command line where other users of the machine could see it in a process list.
cli=(blazecoin-cli -datadir=/data -rpcport=55413)
if [ "$NETWORK" = regtest ]; then
  # Listens inside the Docker network for the regtest peer; makes no outgoing connections of its own.
  args+=(-regtest -listen=1 -connect=0 -fallbackfee=0.0001)
  cli+=(-regtest)
fi

# Docker stops a container with SIGTERM to this script. The node must be asked to stop over RPC and then be
# WAITED for: it flushes its block database and the wallet on the way out, and the container must not end first.
stop_node() { "${cli[@]}" stop >/dev/null 2>&1 || true; }
trap stop_node TERM INT
wait_for_exit() {   # wait returns early when a signal arrives; keep waiting until the node has really gone
  while kill -0 "$1" 2>/dev/null; do wait "$1" || true; done
}

# The wallet named in the config must exist before the node is told to load it, so the first start
# creates it with the config's wallet line ignored.
if [ ! -d "/data/$( [ "$NETWORK" = regtest ] && echo regtest/ )wallets/${WALLET}" ]; then
  blazecoind "${args[@]}" -nowallet &
  pid=$!
  until "${cli[@]}" getblockcount >/dev/null 2>&1; do sleep 1; done
  "${cli[@]}" createwallet "$WALLET" >/dev/null
  echo "created wallet ${WALLET}"
  "${cli[@]}" stop >/dev/null
  wait_for_exit "$pid"
fi

blazecoind "${args[@]}" &
pid=$!
until "${cli[@]}" getblockcount >/dev/null 2>&1; do
  kill -0 "$pid" 2>/dev/null || exit 1
  sleep 1
done

if [ "$NETWORK" = regtest ] && [ ! -s /shared/pool-address ]; then
  address=$("${cli[@]}" getnewaddress pool legacy)
  "${cli[@]}" generatetoaddress 101 "$address" >/dev/null
  # Moved into place whole, so Miningcore (which waits for this file) never reads half an address.
  printf '%s' "$address" > /shared/pool-address.tmp
  mv /shared/pool-address.tmp /shared/pool-address
  echo "regtest pool address ${address}, 101 blocks mined"
fi
echo "node ready"

wait_for_exit "$pid"
echo "node stopped"
