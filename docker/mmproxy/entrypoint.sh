#!/bin/sh
# Starts the merged-mining proxy. MM_WAIT_FOR_FILES (the regtest test only): paths, separated by spaces.
# Wait until each exists and is not empty, because the test's merged-chain nodes write their payout addresses there
# after they start.
set -eu
for file in ${MM_WAIT_FOR_FILES:-}; do
  echo "waiting for ${file}"
  until [ -s "$file" ]; do sleep 2; done
done
exec python -m mmproxy
