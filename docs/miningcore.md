# Miningcore

[Miningcore](https://github.com/oliverw/miningcore) supports Blazecoin with a coin entry and a pool config, no code
changes. This setup has been **in production on a public Blazecoin pool since November 2026** (The Kollektiv Mining
Co, a community pool we don't run): it finds and pays real blocks.

## 1. The coin entry

Add [`config/miningcore-coin.json`](../config/miningcore-coin.json) to Miningcore's `coins.json` (inside the top-level
object, next to `litecoin`). Why each value:

| Field | Value | Why |
|---|---|---|
| `family` | `bitcoin` | Blazecoin runs on Bitcoin Core 28 |
| `headerHasher` | scrypt, N=1024, r=1 | the proof of work, as Litecoin |
| `coinbaseHasher`, `blockHasher` | sha256d / reversed sha256d | block ids and the merkle tree, as Bitcoin and Litecoin |
| `shareMultiplier` | 65536 | a difficulty-1 scrypt share = 2^16 hashes, as Litecoin |
| explorer links | `/block/$height$`, `/tx/{0}`, `/address/{0}` | the public explorer's routes |
| `market` | empty | Miningcore's market field expects a CoinMarketCap slug; leave it empty |

## 2. The pool

Start from [`config/miningcore-pool.example.json`](../config/miningcore-pool.example.json) and put it in your cluster
config with Miningcore's usual `logging`, `persistence` (Postgres) and `api` sections.

- **`address` and every fee address: legacy `B…`.** Miningcore builds a P2PKH coinbase from a Base58 address. Get one
  with `getnewaddress "pool" legacy` (see [node setup](node-setup.md)).
- **The text in your blocks.** Miningcore v74 takes it from the top-level `paymentProcessing.coinbaseString`, not
  from the pool; a `coinbaseString` set only on the pool is ignored there, and your blocks say "Miningcore". Some
  Miningcore forks read it per pool, so the example sets both.
- **`blockRefreshInterval: 500`.** Blocks come every 30 s on average and difficulty changes every block, so poll
  `getblocktemplate` often. (ZMQ block notifications are untested on Blazecoin; polling is what the production pool
  uses.)
- **`daemons`:** RPC port **55413**, the user and password from your `rpcauth` line.
- **Payments:** Miningcore's default confirmation wait is longer than Blazecoin's coinbase maturity (30 blocks), so the
  default is safe. Leave it.

### Choosing difficulty

Aim for a share every ~15 s per worker: `difficulty ≈ hashrate (H/s) × 15 / 65536`.

| Miner | Hash rate | Difficulty at 15 s |
|---|---|---|
| a GPU | ~1 MH/s | ~230 |
| a small scrypt ASIC | ~500 MH/s | ~115,000 |
| a large scrypt ASIC | ~9 GH/s | ~2,000,000 |
| a 20 GH/s rig | 20 GH/s | ~4,600,000 |

That is why the example has two ports: a small-rig port that tops out at 65,536 and an ASIC port that starts at 65,536
and can reach 8,388,608. A single low port with a low `maxDiff` floods your pool with shares the moment one ASIC
connects.

## 3. More than one region

Run `blazecoind` in each region, with the **same pool address** in every region's pool config, so a block found
anywhere pays into one wallet:

- **One wallet, on one node only** (the node whose Miningcore does payouts). The other nodes run without a wallet.
- `paymentProcessing.enabled: false` on every server except that one.
- Miningcore checks that the daemon owns the pool address, but only as a warning and only when payment processing is
  on; a node with no wallet starts fine. What it does require: `validateaddress` must report the pool address as
  valid, which a legacy `B…` address is on any node.

## 4. Before you open

Go through the [first-block checklist](first-block-checklist.md).
