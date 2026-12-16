# Other pool software

**Untested on Blazecoin.** These follow from the same facts as the Miningcore setup, but nobody has yet confirmed a
block found with them. If you try one, please open an issue with what worked and what you had to change.

## NOMP family (NOMP, MPOS stratum, z-nomp style forks)

`coins/blazecoin.json`:

```json
{
  "name": "Blazecoin",
  "symbol": "BLZ",
  "algorithm": "scrypt",
  "peerMagic": "fbc0b6db",
  "peerMagicTestnet": "edb2a8cd"
}
```

In the pool config: `address` = a legacy `B…` address, daemon port **55413** with your RPC user and password, and, if
you enable the P2P block notifier, port **55414** (the magic bytes are Litecoin's, so the port is what keeps it on
the Blazecoin node). No SegWit settings.

## YIIMP

Add the coin in the admin panel with:

| Setting | Value |
|---|---|
| Algorithm | scrypt |
| Symbol | BLZ |
| RPC host / port | your node, 55413 |
| RPC user / password | from your `rpcauth` line |
| Pool address | legacy `B…` |
| Block time | 30 s |
| Block reward | 25.8125 (read from the template) |
| Maturity | 30 |
| SegWit / masternodes / PoS | none |

## Anything else

Any pool software that mines Litecoin through `getblocktemplate` should work with these values: scrypt N=1024 r=1,
share multiplier 65536, RPC 55413, legacy `B…` coinbase address, no witness data in the coinbase. See
[what is different](blazecoin-specifics.md).
