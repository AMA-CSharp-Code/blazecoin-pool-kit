# Merged mining with Blazecoin as the parent chain

Merged mining lets the work your miners do on Blazecoin also win blocks on other scrypt chains, at no extra cost to
them. Blazecoin is the **parent**: its block carries a 44-byte commitment to the other chains' blocks, and a
Blazecoin block header that is good enough for one of those chains is handed to that chain as proof (AuxPoW).

This kit adds it to the Docker set-up with one small service, the **merged-mining proxy**, and no change to
Miningcore.

## How it works

```
miners ── stratum ──> Miningcore ── RPC ──> mmproxy ── RPC ──> blazecoind
                                               │
                                               └── createauxblock / submitauxblock ──> each merged chain's node
```

- Every call Miningcore makes goes through the proxy to the Blazecoin node unchanged, with Miningcore's own
  credentials. The proxy holds no password for the Blazecoin node.
- **`getblocktemplate`**: the proxy adds the merged chains' commitment to the template's `coinbaseaux` flags.
  Miningcore copies those flags into the coinbase of the block it builds, as it does for any node.
- **`submitblock`**: the node's answer goes back to Miningcore first. Then the proxy checks the block's scrypt hash
  against each merged chain's target and hands a proof to every chain it meets.
- Each proof is written to a journal on disk before it is handed in, and the answer after. A proxy that dies in
  between hands the proof in again when it starts (within ten minutes; after that the block is stale anyway).

The proxy is about 1,000 lines of Python using only the standard library. Its unit tests run when the image is
built: there is no image unless they pass.

## What it does and does not do

**It does:** win blocks on the merged chains with the pool's Blazecoin work, paid to **one address per chain that
you choose**.

**It does not share the merged coins among your miners.** Miningcore knows nothing about them. They arrive at your
address, and what you do with them (keep them as the pool's income, pay them out by your own means, say so on your
pool's page) is yours to decide and to tell your miners plainly. A pool that shares merged rewards per miner needs
pool software built for it, which this kit is not.

**One limit you should understand.** The proxy sees a miner's work only when it is a Blazecoin block, because that
is all Miningcore passes on. So:

- A merged chain that is **harder** than Blazecoin (Dogecoin, for one) loses nothing: any hash good enough for it is
  also a Blazecoin block.
- A merged chain that is **easier** than Blazecoin wins a block each time the pool finds a Blazecoin block, and
  misses the hashes that fell between the two targets. You still win those chains' blocks, only less often than
  pool software that checks every share against every chain would.

## What a chain needs to be merged

- scrypt proof of work (N=1024, r=1, p=1), the same as Blazecoin.
- AuxPoW, with a node that has the `createauxblock` and `submitauxblock` RPC calls (Dogecoin Core 1.14 and the
  coins built from it do).
- A chain id of its own. Two chains with the same chain id cannot be merged together; the proxy refuses to commit
  to either and says so in its log.
- A fully synced node of that chain, reachable from the proxy, that you keep running and upgraded.

## Try it first

From the `docker/` folder:

```bash
./test-merged.sh
```

It builds everything, starts Blazecoin, Dogecoin and Pepecoin on private regtest chains with the proxy in between,
and mines through the stratum port. It passes when **one** Blazecoin block has won a block on both merged chains, each
of those blocks is in its chain with a proof that names that Blazecoin block, and each pays the address the proxy was
given. Then it takes each merged chain's node away in turn and checks that the other chain and Blazecoin carry on, and
that the missing chain is merged again when its node is back. Last it kills the proxy, checks that its journal is
whole and that merged mining carries on, and removes everything it made. `./test-merged.sh one` does the same with
Dogecoin alone.

Last passed: 2026-12-16 with both chains (and with one on 2.2.0 the same day), Docker 29.5 on Windows (Docker Desktop), Blazecoin Core 2.2.1,
Dogecoin Core 1.14.9, Pepecoin Core 1.1.0, Miningcore v74. It has been tested on private chains only, not on mainnet.

## Run it

1. Follow [Docker](docker.md) first: `.env`, the pool address, a synced Blazecoin node. With merged mining
   `POOL_NAME` must be **32 bytes or fewer**: the commitment takes 45 bytes of the 100 a coinbase script may
   have, and Miningcore refuses to start with a longer name rather than find blocks the node would refuse.
2. In `.env`, set `AUX_RPC_PASSWORD` to another long random password.
3. `cp aux-chains.example.json aux-chains.json` and edit it. For each chain: a name, the node's RPC address inside
   the Docker network, its RPC user, the name of the environment variable that holds its password, and the address
   its rewards are paid to. **Use an address whose key is not on this server** if you can: nothing here needs to
   spend those coins.
4. Start it:

   ```bash
   docker compose -f docker-compose.yml -f docker-compose.merged.yml up -d --build
   ```

   The Dogecoin node downloads its whole chain before merged mining can start (many hours, and a lot of disk).
   Until a merged chain's node is synced the proxy passes templates through untouched and the pool mines Blazecoin
   as before.
5. See what the proxy is doing:

   ```bash
   docker compose -f docker-compose.yml -f docker-compose.merged.yml logs -f mmproxy
   docker compose -f docker-compose.yml -f docker-compose.merged.yml exec mmproxy cat /data/merged-blocks.jsonl
   ```

   Each merged block is two lines in that file: `found` (with the proof) and then `accepted`, `rejected` or
   `unknown`. `rejected` with "stale" is ordinary: the chain moved on between the work being handed out and the
   block being found.

## Two numbers worth knowing

- **How fresh the merged work is.** Miningcore takes a new template when Blazecoin has a new block, and otherwise
  every `jobRebroadcastTimeout` seconds (10 in this kit's `config.template.json`). A merged chain that found a
  block in between is mined on stale work until then, and a block won on stale work is refused by that chain
  ("rejected ... stale" in the journal). With 30-second Blazecoin blocks this is a small loss; lower the timeout
  if you merge a chain with very fast blocks, at the cost of more work sent to your miners.
- **The journal's size.** Each merged block is about two kilobytes. Past 64 MB the file is put aside as
  `merged-blocks.jsonl.1` at the next start and a new one begun; one older file is kept.

## Adding another chain

`docker-compose.merged.yml` starts one merged chain's node, Dogecoin. `docker-compose.merged-pepecoin.yml` adds a
second, Pepecoin, and is the pattern to copy:

```bash
cp aux-chains.two.example.json aux-chains.json        # then put your two addresses in it, and PEP_RPC_PASSWORD in .env
docker compose -f docker-compose.yml -f docker-compose.merged.yml -f docker-compose.merged-pepecoin.yml up -d --build
```

Both nodes come from one build, `docker/auxnode`. A coin built from Dogecoin Core 1.14 with the usual Linux archive
needs only other settings (its name, version, hash and release address), not another Dockerfile. For any other chain:

- run its node however you run nodes (a container on the same Docker network is simplest), with RPC reachable
  from `mmproxy` and from nothing outside;
- add an entry to `aux-chains.json` and its password to `.env` under the name you gave in `rpcPasswordEnv`, and
  pass that variable to the `mmproxy` service in a compose override;
- restart `mmproxy`.

Check each chain's own rules before you merge it. The proxy checks the chain id; it cannot check what a chain's
project considers fair, and some chains restrict who may merge-mine them.

## If something goes wrong

- **The proxy is down.** Miningcore cannot reach its node and stops handing out work, as it would if the node
  itself were down. Start the proxy, or point Miningcore back at the node by starting without
  `docker-compose.merged.yml`.
- **A merged chain's node is down.** The proxy logs it once and leaves that chain out of the commitment. Blazecoin
  mining and the other chains carry on.
- **The Blazecoin node refuses a block** (stale, for instance). The proxy still offers it to the merged chains:
  the work in it is done either way.

## Security

- The proxy listens only inside the Docker network; no port is published. It has no login of its own: every call
  is checked by the Blazecoin node against the credentials the caller sent.
- It acts on a submitted block only after checking the block's proof of work and that the block commits to work
  the proxy itself handed out.
- It runs as an unprivileged user with every Linux capability dropped and a read-only file system; the journal is
  the one thing it writes.
- The merged chains' RPC passwords come from the environment, are never logged, and are never written to the
  journal.
- A caller the Blazecoin node turns away for its credentials gets nothing done on its behalf: its block is not
  tried against any merged chain.
- The merged chains' nodes the kit starts run **without a wallet** on mainnet. Merged mining pays the address you give and needs no
  key on the server.
- What a merged chain's node answers is checked before it is used (the hash, the chain id, the target), so a
  node that misbehaves costs its own chain and no other.
- One thing it cannot protect: a proof is written down a few milliseconds after the pool has its answer. If the
  proxy is killed outright in that moment (not stopped: killed), that one merged block is lost. A normal stop
  waits for proofs in flight.
