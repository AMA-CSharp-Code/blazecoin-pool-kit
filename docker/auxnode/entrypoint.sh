#!/bin/bash
# Starts a merged chain's node: AUX_COIN (set by the image) names the coin, AUX_RPC_PORT its RPC port. It runs
# without a wallet, except on regtest. Writes <coin>.conf on the first start (rpcauth from AUX_RPC_USER and
# AUX_RPC_PASSWORD, never the password itself) and stops the node cleanly when the container stops.
# NETWORK=regtest: a private chain for the kit's test. Thirty blocks are mined (these coins allow merged mining on
# regtest from block 20) and an address of the node's wallet is written to /shared/aux-<coin>-address.
set -euo pipefail

: "${NETWORK:=main}"
: "${AUX_COIN:?the image sets this: build it with the AUX_COIN argument}"
: "${AUX_RPC_PORT:?set AUX_RPC_PORT in the compose file}"
: "${AUX_RPC_USER:?set AUX_RPC_USER in .env}"
: "${AUX_RPC_PASSWORD:?set AUX_RPC_PASSWORD in .env}"
: "${RPC_ALLOW:=172.29.53.0/24}"

conf=/data/${AUX_COIN}.conf
address_file=/shared/aux-${AUX_COIN}-address
if [ ! -f "$conf" ]; then
  salt=$(openssl rand -hex 16)
  hash=$(printf '%s' "$AUX_RPC_PASSWORD" | openssl dgst -sha256 -hmac "$salt" | sed 's/^.*= //')
  cat > "$conf.tmp" <<CONF
# Written by the pool kit's ${AUX_COIN} container on its first start. Edit it here; it is not rewritten.
server=1
rpcbind=0.0.0.0
rpcallowip=${RPC_ALLOW}
rpcport=${AUX_RPC_PORT}
rpcauth=${AUX_RPC_USER}:${salt}\$${hash}
CONF
  mv "$conf.tmp" "$conf"
fi

args=(-datadir=/data -printtoconsole=1)
cli=("${AUX_COIN}-cli" -datadir=/data -rpcport=${AUX_RPC_PORT})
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

"${AUX_COIN}d" "${args[@]}" &
pid=$!
until "${cli[@]}" getblockcount >/dev/null 2>&1; do
  kill -0 "$pid" 2>/dev/null || exit 1
  sleep 1
done

if [ "$NETWORK" = regtest ] && [ ! -s "$address_file" ]; then
  address=$("${cli[@]}" getnewaddress)
  "${cli[@]}" generate 30 >/dev/null
  printf '%s' "$address" > "${address_file}.tmp"
  mv "${address_file}.tmp" "$address_file"
  echo "regtest ${AUX_COIN} address ${address}, 30 blocks mined"
fi
echo "${AUX_COIN} node ready"

wait_for_exit "$pid"
echo "${AUX_COIN} node stopped"
