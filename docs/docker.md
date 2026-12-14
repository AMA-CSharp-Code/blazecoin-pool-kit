# Docker: a Blazecoin pool in one command

The `docker/` folder runs a complete Blazecoin pool on one machine: the Blazecoin node, Miningcore and its
database. It is the same Miningcore set-up as [Miningcore](miningcore.md), packaged. It is for a pool that mines
Blazecoin alone; it does not do merged mining.

The kit publishes build files, not images: everything is built on your machine from pinned, checked sources.

| Container | What it is | Built from |
|---|---|---|
| `node` | Blazecoin Core 2.2.0 | the official Linux release; its `SHA256SUMS` must carry a good signature from the Blazecoin release key, and the archive must match it |
| `miningcore` | Miningcore v74 with the Blazecoin coin entry | `oliverw/miningcore` at commit `171a262a3f7861bbb54178d385806b9afebcb0af` (its last release; the project is archived) |
| `db` | Postgres 16 with Miningcore's tables | the official image, pinned by digest, plus Miningcore's own `createdb.sql` from the same commit |
| `peer` | a second Blazecoin node, for the regtest test only (Miningcore will not open a pool until its node has a peer) | the same node image |
| `miner` | a CPU miner, for the regtest test only | `pooler/cpuminer` v2.5.1, pinned by commit |

What is reachable from outside: the stratum ports **3032** (small rigs) and **3033** (ASICs), and the node's P2P port
**55414**. The node's RPC is reachable only inside the Docker network. Miningcore's API is published on this machine
only, at `http://127.0.0.1:4000`.

## 1. Try it first on a private chain

From the `docker/` folder:

```bash
bash test-regtest.sh
```

It builds everything, starts the stack on a private regtest chain, lets the CPU miner mine through port 3032, and
passes when Miningcore has recorded a block that the node has in its chain, paying the pool address and carrying the
pool name. Then it removes everything it made, including its volumes. The first run builds Miningcore and takes a
while; later runs take a few minutes. It needs `bash`, `curl` and Python 3 on the machine running it, and ports
3032, 3033 and 4000 free. Last passed: 2026-12-10, Docker 29.5 on Windows (Docker Desktop).

## 2. Run it on mainnet

```bash
cp .env.example .env
```

Edit `.env`: two long random passwords (`RPC_PASSWORD`, `DB_PASSWORD`), your `POOL_NAME`, and leave
`POOL_ADDRESS` empty for now. `.env` holds passwords: never commit or share it.

Start the node on its own and let it sync. This takes some hours:

```bash
docker compose up -d --build node
docker compose exec node blazecoin-cli -datadir=/data getblockchaininfo
```

`blazecoin-cli` logs in with the node's cookie file, so no password goes on the command line (where other users of
the machine could see it in a process list, and where it would land in your shell history).

Wait for `"initialblockdownload": false`. Then get the pool address from the node's pool wallet. It must be a legacy
`B…` address:

```bash
docker compose exec node blazecoin-cli -datadir=/data getnewaddress pool legacy
```

Put it in `.env` as `POOL_ADDRESS` (and `FEE_ADDRESS` if the fee goes elsewhere), then start the rest:

```bash
docker compose up -d --build
docker compose logs -f miningcore
```

Point a miner at `stratum+tcp://YOUR_SERVER:3032` (or 3033 for large ASICs), with a Blazecoin address as the user
name. Then go through the [first-block checklist](first-block-checklist.md).

## 3. Back up the wallet

The pool's coins are in the node's wallet, on the `node-data` volume. Back it up after creating the address, and
regularly after that:

```bash
docker compose exec node blazecoin-cli -datadir=/data backupwallet /data/pool-wallet-backup.dat
docker compose cp node:/data/pool-wallet-backup.dat ./pool-wallet-backup.dat
```

Keep the copy off the server. `docker compose down -v` deletes the volumes, wallet included: never use `-v` on a
pool you run.

## 4. Upgrading the node (and the soft fork at block 4,750,000)

A new Blazecoin Core release means new values for `BLZ_VERSION` and `BLZ_SHA256` in `docker/node/Dockerfile` (and
the image tag in `docker-compose.yml`). This kit is updated at each release. Then:

```bash
docker compose build node
docker compose up -d node
```

The node stops cleanly (it is given three minutes) and starts on the same data. Every pool must run **2.2.0 before
block 4,750,000**, which this kit builds from now on: see [the soft fork](blazecoin-specifics.md#soft-fork-at-block-4750000).

## What this does not do

- Merged mining. Standard Miningcore cannot be a merged-mining parent.
- TLS, a web front end, or a firewall in front of the stratum ports: put those in front as you would for any pool.
  If a web front end makes Miningcore's API public, pass on only `/api/pools` and keep `/api/admin` and `/metrics`
  private, in any spelling (the kit's Miningcore refuses them from outside, and `test-regtest.sh` checks that).
- Payment safety beyond Miningcore's own: read Miningcore's documentation on payments before turning
  `PAYMENTS` on for real miners.
