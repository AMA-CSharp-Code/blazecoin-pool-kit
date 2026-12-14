#!/bin/sh
# Starts the merged-mining proxy. MM_WAIT_FOR_FILE (the regtest test only): wait until that file exists and is
# not empty, because the test's merged-chain node writes its payout address there after it starts.
set -eu
if [ -n "${MM_WAIT_FOR_FILE:-}" ]; then
  echo "waiting for ${MM_WAIT_FOR_FILE}"
  until [ -s "$MM_WAIT_FOR_FILE" ]; do sleep 2; done
fi
exec python -m mmproxy
