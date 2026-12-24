# What is different about Blazecoin

If you know Litecoin, most of Blazecoin is familiar. These are the points that are not.

| Point | Detail | What to do |
|---|---|---|
| **Pool address** | Wallet addresses are post-quantum (`BQ…`, ML-DSA-44) by default; standard pool software builds a P2PKH coinbase from a Base58 address | Use a legacy **`B…`** address for the pool and every fee recipient: `getnewaddress "pool" legacy` |
| **30-second blocks** | Target spacing 30 s; work goes stale twice as fast as on Litecoin (150 s) | Poll `getblocktemplate` every ~500 ms (`blockRefreshInterval: 500`); keep job rebroadcast short |
| **Per-block difficulty** | Phoenix-413 (per-block ASERT, since block 4,194,000) retargets every block, so difficulty follows the network hash rate closely, up and down | Nothing to configure; expect difficulty to move with large miners arriving and leaving |
| **Coinbase maturity** | **30** blocks (Litecoin: 100) | Pool software that waits for 100+ confirmations is fine; it just pays later than it could |
| **SegWit** | Never active on Blazecoin. Two things still look like SegWit: the `getblocktemplate` call must include the rule, `{"rules":["segwit"]}`, or it is refused (as in Bitcoin Core 28); and the answer always carries a `default_witness_commitment`, which Blazecoin blocks do not need | Pool software already sends the rule; nothing to disable. Adding the commitment output to the coinbase or leaving it out are both accepted (pools do both today). What a block must **not** have is witness data in its coinbase input: the node refuses it as `unexpected-witness` |
| **Block reward** | **25.8125 BLZ**; halves every 1,051,200 blocks (about a year at 30 s); next halving at block 5,256,000 | Read it from `coinbasevalue` in the template, as usual; never hard-code it |
| **Network magic** | `fbc0b6db` on mainnet: **the same bytes as Litecoin** (testnet `edb2a8cd`) | Software that connects to the node over P2P must use port **55414**, not Litecoin's 9333, or it may talk to a Litecoin node |
| **Ports** | RPC 55413, P2P 55414 (testnet 55423 / 55424) | Firewall RPC; open P2P inbound |
| **Miners' payout addresses** | Miners may give a legacy `B…` or a post-quantum `BQ…` address. The node accepts both (`validateaddress`) and can pay both | **Test `BQ…` payouts on your pool software before allowing them**: some pool software checks addresses itself and may refuse a 52-character address; if it does, ask miners for a `B…` address |
| **Payout change** | Change from payout transactions goes to a post-quantum address in the pool wallet | Normal; the wallet spends it like any other coin |
| **No token** | Blazecoin is a coin with its own chain; it has **no token** on any other chain. Fake "Blazecoin" tokens exist | Never list a token contract for BLZ |

## Soft fork at block 4,750,000

Blazecoin has a soft fork at **block 4,750,000**, expected in early March 2027 at the current block rate. From that
block, three rules every Blazecoin node already applies when relaying transactions become rules of the chain:
CHECKLOCKTIMEVERIFY (BIP65), strict DER signatures (BIP66) and CHECKSEQUENCEVERIFY with relative lock times
(BIP68, BIP112, BIP113). One small tightening for post-quantum spends comes with it. It is the groundwork for
atomic swaps. The full plan: [`ATOMIC_SWAPS.md`](https://github.com/AMA-CSharp-Code/blazecoin-core/blob/main/ATOMIC_SWAPS.md).

What it asks of a pool:

- **Run Blazecoin Core 2.2.0 or later before block 4,750,000.** Miners are the ones who must upgrade: a block that broke one
  of these rules after the fork would be rejected by upgraded nodes. The current release is 2.2.2
  (24 December 2026; the same chain rules as 2.2.0, with fixes from an outside review and from bug-bounty reports), on the
  [releases page](https://github.com/AMA-CSharp-Code/blazecoin-core/releases). Upgrading is a binary swap and a
  restart: see [node setup](node-setup.md).
- **Check it took.** `blazecoin-cli getdeploymentinfo` lists `bip65`, `bip66`, `csv` and `pqminimal` with
  `"height": 4750000`.
- **The pid file has a new name.** From 2.2.0 the node writes `blazecoind.pid` (it was `bitcoind.pid`). If a script
  or service file of yours watches the pid file, change the name.
- **Nothing else.** BIP34 (height in the coinbase) is not part of it, so the coinbase does not change; addresses and
  `getblocktemplate` do not change.
- **Block version.** With these rules active a block must have version 4 or above. Pool software that takes the
  version from `getblocktemplate` (all common software does) already sends `0x20000000`.

## Merged mining

Blazecoin can be the **parent** chain in merged mining: the Blazecoin pool merge-mines 27 scrypt coins on the same
hash. Standard Miningcore does not do merged mining by itself; this kit adds it with a proxy between Miningcore and
the node: see [merged mining](merged-mining.md). A pool that mines BLZ alone needs none of it.
