#!/bin/bash
# Renders Miningcore's config from the template and the values in .env, then starts it.
# On regtest the pool address is the one the node container made (/shared/pool-address).
set -euo pipefail

: "${NETWORK:=main}"
: "${RPC_USER:?set RPC_USER in .env}"
: "${RPC_PASSWORD:?set RPC_PASSWORD in .env}"
: "${DB_PASSWORD:?set DB_PASSWORD in .env}"
: "${POOL_NAME:=Blazecoin pool}"
: "${FEE_PERCENT:=1.0}"
: "${PAYMENTS:=true}"
: "${MINIMUM_PAYMENT:=10}"
: "${SMALL_DIFF:=256}"
: "${SMALL_MIN_DIFF:=64}"
: "${POOL_ADDRESS:=}"
# The Blazecoin node, or the merged-mining proxy in front of it (docker-compose.merged.yml sets this).
: "${NODE_RPC_HOST:=node}"

if [ -z "$POOL_ADDRESS" ] && [ "$NETWORK" = regtest ]; then
  echo "waiting for the node's regtest pool address"
  until [ -s /shared/pool-address ]; do sleep 2; done
  POOL_ADDRESS=$(cat /shared/pool-address)
fi
[ -n "$POOL_ADDRESS" ] || { echo "set POOL_ADDRESS in .env to a legacy B... address from the pool wallet"; exit 1; }
: "${FEE_ADDRESS:=$POOL_ADDRESS}"

case "$POOL_ADDRESS" in
  BQ*) echo "POOL_ADDRESS must be a legacy B... address: Miningcore cannot pay a coinbase to a BQ... post-quantum address"; exit 1 ;;
esac

# Merged mining puts 45 more bytes into every coinbase script, which a node refuses past 100 bytes. With the
# height, the time and Miningcore's own bytes that leaves 34 for the pool name; 32 is the limit kept here.
if [ "${MERGED_MINING:-0}" = 1 ] && [ "$(printf '%s' "$POOL_NAME" | wc -c)" -gt 32 ]; then
  echo "POOL_NAME is $(printf '%s' "$POOL_NAME" | wc -c) bytes: with merged mining it must be 32 bytes or fewer, or every block the pool finds would be refused"
  exit 1
fi

export NODE_RPC_HOST POOL_ADDRESS FEE_ADDRESS POOL_NAME FEE_PERCENT PAYMENTS MINIMUM_PAYMENT SMALL_DIFF SMALL_MIN_DIFF RPC_USER RPC_PASSWORD DB_PASSWORD
mkdir -p /app/data
envsubst < /app/config.template.json > /app/data/config.json
echo "pool address ${POOL_ADDRESS}, payments ${PAYMENTS}"
exec /app/Miningcore -c /app/data/config.json
