# Blazecoin pool kit

Everything a pool operator needs to add **Blazecoin (BLZ)** to a scrypt pool: the node, the pool-software settings,
the points that are different from Litecoin, a first-block checklist, and how to get listed.

Blazecoin is a 2014 scrypt coin running on Bitcoin Core 28, with 30-second blocks, difficulty that retargets every
block, and post-quantum (ML-DSA-44) addresses on mainnet. If your pool mines Litecoin, it can mine Blazecoin with the
settings below.

> **Upcoming soft fork at block 4,750,000 (expected early March 2027).** Pools must upgrade to Blazecoin Core
> **2.2.0 or later** before that block. Nothing else changes for a pool: no coinbase, address or block-template
> change. The current release is 2.2.2: [releases](https://github.com/AMA-CSharp-Code/blazecoin-core/releases). What it is:
> [the fork](docs/blazecoin-specifics.md#soft-fork-at-block-4750000).

> Third-party pools are run by their operators, not by the Blazecoin project. We support **Blazecoin itself** (the
> node, the chain, these settings); we can't support your pool software or your servers, and a pool listed by us is
> never "official".

## The short version

| | |
|---|---|
| Algorithm | scrypt (N=1024, r=1, p=1), same as Litecoin |
| Node | Blazecoin Core **2.2.2** (`blazecoind`, `blazecoin-cli`); 2.2.0 or later is required before block 4,750,000 |
| RPC port / P2P port | **55413** / **55414** (testnet 55423 / 55424) |
| Block time | 30 s target, difficulty retargets every block (Phoenix-413, per-block ASERT) |
| Coinbase maturity | **30** blocks |
| Block reward | **25.8125 BLZ** (halves every 1,051,200 blocks; next at block 5,256,000) |
| Pool address | a legacy **`B…`** address (P2PKH) |
| SegWit | never active: a witness commitment is not needed, and no witness data is allowed in a block |
| Share multiplier | 65536 (as Litecoin) |

## Read in this order

1. [Node setup](docs/node-setup.md): download, verify (hashes and their signature), configure, sync.
2. [Miningcore](docs/miningcore.md): the coin entry and a pool config (**used in production** by a public BLZ pool
   since November 2026).
3. [Other pool software](docs/other-pool-software.md): NOMP-family and YIIMP settings (**untested**: tell us how it
   goes).
4. [What is different about Blazecoin](docs/blazecoin-specifics.md): the points operators trip on.
5. [First-block checklist](docs/first-block-checklist.md): before you open to the public. The
   [node check](docs/check-node.md) goes through its node half for you in one command.
6. [Getting listed](docs/getting-listed.md): explorer links, logo, MiningPoolStats, our Mining page.

**Or in one command:** [Docker](docs/docker.md) runs the node, Miningcore and its database together, built from
pinned and checked sources, with a test that mines a block on a private chain first.

**Merged mining:** [Blazecoin as the parent chain](docs/merged-mining.md). A small proxy between Miningcore and the
node lets the pool's Blazecoin work also win blocks on other scrypt chains (Dogecoin and Pepecoin are the worked examples), with
Miningcore unchanged. Read what it does and does not do before you use it: it does not share the merged coins
among miners.

`tools/check_node.py` is the node check. `config/` holds the files to copy: `blazecoin.conf.example`, `miningcore-coin.json`, `miningcore-pool.example.json`.

## Contact

Telegram https://t.me/blazecoin_official · Discord (link on https://blazecoin.co.uk) · issues on this repository.

Licence: MIT (see `LICENSE`).
