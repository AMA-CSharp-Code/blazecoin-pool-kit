#!/bin/bash
# Starts dogecoind as a merged chain's node (without a wallet, except on regtest). Writes dogecoin.conf on the first start (rpcauth from AUX_RPC_USER
# and AUX_RPC_PASSWORD, never the password itself) and stops the node cleanly when the container stops.
# NETWORK=regtest: a private chain for the kit's test. Thirty blocks are mined (merged mining is allowed on
# Dogecoin's regtest from block 20) and an address of the node's wallet is written to /shared/aux-dogecoin-address.
set -euo pipefail

: "${NETWORK:=main}"
: "${AUX_RPC_USER:?set AUX_RPC_USER in .env}"
: "${AUX_RPC_PASSWORD:?set AUX_RPC_PASSWORD in .env}"
: "${RPC_ALLOW:=172.29.53.0/24}"

conf=/data/dogecoin.conf
if [ ! -f "$conf" ]; then
  salt=$(openssl rand -hex 16)
  hash=$(printf '%s' "$AUX_RPC_PASSWORD" | openssl dgst -sha256 -hmac "$salt" | sed 's/^.*= //')
  cat > "$conf.tmp" <<CONF
# Written by the pool kit's Dogecoin container on its first start. Edit it here; it is not rewritten.
server=1
rpcbind=0.0.0.0
rpcallowip=${RPC_ALLOW}
rpcport=22555
rpcauth=${AUX_RPC_USER}:${salt}\$${hash}
CONF
  mv "$conf.tmp" "$conf"
fi

args=(-datadir=/data -printtoconsole=1)
cli=(dogecoin-cli -datadir=/data -rpcport=22555)
if [ "$NETWORK" = regtest ]; then
  args+=(-regtest -listen=0 -connect=0)
  cli+=(-regtest)
else
  # Merged mining pays the address in aux-chains.json and needs no wallet on this node, so it runs without one:
  # no key is ever on this server. (The regtest test keeps the wallet, to have an address to pay.)
  args+=(-disablewallet)
fi

stop_node() { "${cli[@]}" stop >/dev/null 2>&1 || true; }
trap stop_node TERM INT
wait_for_exit() { while kill -0 "$1" 2>/dev/null; do wait "$1" || true; done; }

dogecoind "${args[@]}" &
pid=$!
until "${cli[@]}" getblockcount >/dev/null 2>&1; do
  kill -0 "$pid" 2>/dev/null || exit 1
  sleep 1
done

if [ "$NETWORK" = regtest ] && [ ! -s /shared/aux-dogecoin-address ]; then
  address=$("${cli[@]}" getnewaddress)
  "${cli[@]}" generate 30 >/dev/null
  printf '%s' "$address" > /shared/aux-dogecoin-address.tmp
  mv /shared/aux-dogecoin-address.tmp /shared/aux-dogecoin-address
  echo "regtest Dogecoin address ${address}, 30 blocks mined"
fi
echo "dogecoin node ready"

wait_for_exit "$pid"
echo "dogecoin node stopped"
