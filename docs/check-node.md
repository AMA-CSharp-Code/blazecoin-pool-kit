# Node check

One command that asks your Blazecoin node whether it is ready for a pool, and says in plain words what to fix if it
is not. It only reads: the script holds a short list of RPC calls that change nothing and refuses to make any other.

It needs Python 3.9 or later and nothing else. Run it on the machine the pool runs on.

## Run it

**On the node's own machine, as the node's user.** It logs in with the node's cookie file:

```bash
python3 tools/check_node.py --address YOUR_B_ADDRESS          # add --datadir /path if the node's data is elsewhere
```

**With your pool's own settings.** Best for Miningcore: it uses the login, the node address and the pool address from
the pool's config, so it tests what the pool will really do:

```bash
python3 tools/check_node.py --miningcore-config /path/to/config.json
```

**With a user and password**, from the environment (never as an argument, where other users of the machine could read
it):

```bash
read -rs BLZ_RPC_PASSWORD && export BLZ_RPC_PASSWORD
BLZ_RPC_USER=poolrpc python3 tools/check_node.py --url http://10.0.0.5:55413 --address YOUR_B_ADDRESS
```

**With the kit's Docker set-up**, from the `docker/` folder:

```bash
docker compose run --rm check-node
```

## What a good report looks like

```
OK    Blazecoin mainnet
OK    version /Blazecoin:2.2.0/
OK    12 connections to other nodes
OK    synced to block 4,519,846
OK    ready for the soft fork at block 4,750,000 (about 80 days away)
OK    the pool address B... is a legacy address, as pool software needs
INFO  its key is in this node's wallet "pool": this node can send payouts
OK    gives work: block 4,519,847, worth 25.8125 BLZ
INFO  a block reward can be spent after 30 confirmations; pool software that waits for more is fine

READY
```

`FAIL` must be fixed before you mine, `WARN` is worth a look, `INFO` is for you to judge.

| It checks | Because |
|---|---|
| the first block is Blazecoin's | a config copied from another coin can point the pool at that coin's node |
| the version is 2.2.0 or later | every pool needs it before block 4,750,000 |
| connections to other nodes, and that some come from outside | a block you find has to reach the network quickly |
| the node is synced, and its newest block is recent | work on an old block is wasted |
| the four soft-fork rules are set for block 4,750,000 | it is the node itself saying it is ready: see [the soft fork](blazecoin-specifics.md#soft-fork-at-block-4750000) |
| the pool address is valid and a legacy `B…` address | pool software builds its block reward for those only |
| whether a wallet on this node holds the address's key | the node that sends payouts needs it; nodes in other regions must not have it |
| `getblocktemplate` answers, quickly, with the right reward | it is what the pool mines on |
| RPC was not reached over a public address | RPC must never face the internet |

The exit code is 0 when the node is ready (with or without warnings), 1 when there is something to fix and 2 when the
checks could not be run, so you can run it from your monitoring.

**What it cannot tell you:** whether your RPC port can be reached from the internet by some other address (try it from
outside), whether your wallet is backed up, and anything about the pool software itself. The
[first-block checklist](first-block-checklist.md) covers those.
