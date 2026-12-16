# First-block checklist

Before you announce the pool.

**Node** (the [node check](check-node.md) goes through all of these but the third in one command)
- [ ] `blazecoin-cli getblockchaininfo`: `initialblockdownload` is `false` and `blocks` equals `headers`.
- [ ] `blazecoin-cli getnetworkinfo`: version **2.2.0 or later**, more than a few connections. Block 4,750,000
      needs it (see [the soft fork](blazecoin-specifics.md#soft-fork-at-block-4750000)).
- [ ] RPC is not reachable from the internet (try the port from outside: it must not answer).
- [ ] `blazecoin-cli getblocktemplate '{"rules":["segwit"]}'` returns a template with a `coinbasevalue` near 25.8125 BLZ
      (2,581,250,000 satoshis plus fees).

**Pool**
- [ ] The pool address is a legacy `B…` address, and `validateaddress` reports it as valid.
- [ ] The pool software starts without address or RPC errors and logs new jobs every block (~30 s).
- [ ] A miner connects to each port and gets accepted shares at a sensible rate (~one per 15 s); no flood of shares
      on the low port when an ASIC connects.

**The first block**
- [ ] When the pool finds a block, check it on the explorer (`https://blazecoin.co.uk/block/<height>`): the coinbase
      pays your pool address and carries your coinbase string.
- [ ] After 30 confirmations the coinbase is spendable; your pool software marks the block confirmed when its own
      wait is over.
- [ ] A first payout reaches a miner's legacy `B…` address. If you allow post-quantum `BQ…` payout addresses, test one
      too (see [what is different](blazecoin-specifics.md)).

**Operations**
- [ ] The pool wallet is backed up offline (`backupwallet`), and only one server sends payouts.
- [ ] You follow the Blazecoin Core releases page, so you can upgrade before any consensus change. The next one is
      the soft fork at block 4,750,000, which needs 2.2.0.

Found a block? Tell us (see [getting listed](getting-listed.md)): it's how we know the setup works on your software.
