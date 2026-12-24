# Node setup

## 1. Download and verify

Blazecoin Core **2.2.2**, from the official releases:
https://github.com/AMA-CSharp-Code/blazecoin-core/releases

- Linux: `Blazecoin-Core-V2.2.2-linux-x86_64.tar.gz` (`blazecoind`, `blazecoin-cli`). Needs glibc 2.35 or later
  (Ubuntu 22.04+, Debian 12+).
- Windows: `Blazecoin-Core-V2.2.2-windows-x64.zip`.
- macOS: `Blazecoin-Core-V2.2.2-macos-universal.tar.gz` (Apple Silicon and Intel).

**Before block 4,750,000 every pool must run 2.2.0 or later** (see [the soft fork](blazecoin-specifics.md#soft-fork-at-block-4750000)).
2.2.2 follows the same chain rules as 2.2.0 and carries fixes from an outside review and from bug-bounty reports. Upgrading from 2.2.1, 2.2.0 or 2.1.6
is a binary swap and a restart, on the same data. From 2.2.0 the node's pid file is called
`blazecoind.pid` (it was `bitcoind.pid`).

Each release carries `SHA256SUMS` and its signature, `SHA256SUMS.asc`, made with the Blazecoin release key. Check
both before running anything. The key and its fingerprint are in the node repository, under
[`contrib/release-key/`](https://github.com/AMA-CSharp-Code/blazecoin-core/tree/main/contrib/release-key):

```bash
curl -LO https://raw.githubusercontent.com/AMA-CSharp-Code/blazecoin-core/main/contrib/release-key/blazecoin-release-signing-public.asc
gpg --import blazecoin-release-signing-public.asc
gpg --verify SHA256SUMS.asc SHA256SUMS      # "Good signature", fingerprint D917 DA4A D9EA 8B1A C026  CA44 6915 9512 7A77 ACDD
sha256sum -c SHA256SUMS --ignore-missing    # "OK" for the archive you downloaded
tar xzf Blazecoin-Core-V2.2.2-linux-x86_64.tar.gz
sudo install -m 0755 blazecoin-2.2.2/blazecoind blazecoin-2.2.2/blazecoin-cli /usr/local/bin/
```

`gpg` will say the key is not certified with a trusted signature: that only means you have not told your own `gpg`
to trust it. What matters is that the fingerprint it prints is the one above.

Only download from that releases page. Ignore "Blazecoin" tokens on other chains: Blazecoin has no token.

## 2. Configure

Data directory: `~/.blazecoinv2.0/` (Linux), `%LOCALAPPDATA%\BlazecoinV2.0\` (Windows). Copy
[`config/blazecoin.conf.example`](../config/blazecoin.conf.example) to `blazecoin.conf` there and set the RPC
credentials.

Pool software logs in with a user and password, so use `rpcauth` (a salted hash in the config, the password only in
the pool's config):

```bash
# from the Bitcoin Core sources (share/rpcauth/rpcauth.py) or any rpcauth generator; Blazecoin uses the same format
python3 rpcauth.py poolrpc
```

Keep RPC on localhost (`rpcbind=127.0.0.1`). If the pool software runs on another machine, allow only that address
with `rpcallowip` and firewall the port; never expose 55413 to the internet. P2P port 55414 should be open inbound so
your node relays blocks quickly.

## 3. Start and sync

```bash
blazecoind -daemon
blazecoin-cli getblockchaininfo     # "blocks" climbs to "headers"; "initialblockdownload": false when done
blazecoin-cli getnetworkinfo        # "subversion" shows 2.2.2, and "connections" is above zero
```

The node finds peers through its built-in seeds. Wait for `initialblockdownload: false` before pointing a pool at it.

## 4. The pool wallet

Every new address in a Blazecoin wallet is post-quantum (`BQ…`) by default. Standard pool software builds the coinbase
from a Base58 P2PKH address, so the **pool address must be a legacy `B…` address**:

```bash
blazecoin-cli createwallet pool
blazecoin-cli -rpcwallet=pool getnewaddress "pool" legacy      # -> B...
```

- **One wallet, on one node only:** the node whose pool instance sends payouts. Other regions run `blazecoind` with no
  wallet and the same pool address in their pool config, with payment processing off. Never copy `wallet.dat` to other
  servers: several live copies track coins separately and can try to spend the same coins.
- **Back it up** while the daemon runs with `blazecoin-cli -rpcwallet=pool backupwallet /path/pool-backup.dat`, and
  keep the copy offline. Never copy the wallet file itself while the daemon is running.
- Change from payouts goes to a post-quantum address in the same wallet. That is normal; the wallet can spend it.

Then run the [node check](check-node.md): it goes through everything on this page and says what, if anything, is left
to fix.

## 5. Upgrades

Watch the releases page. A normal upgrade: `blazecoin-cli stop`, replace the two binaries, start again (no reindex
unless the release notes say so). Releases that change consensus say so in their title and give the activation
height: upgrade before it.
