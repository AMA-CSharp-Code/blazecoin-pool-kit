# Getting listed

## Explorer links

The public explorer at https://blazecoin.co.uk:

- block: `https://blazecoin.co.uk/block/<height or hash>`
- transaction: `https://blazecoin.co.uk/tx/<txid>`
- address: `https://blazecoin.co.uk/address/<address>`

(UK visitors see an HTTP 451 page: the site is geo-blocked in the United Kingdom by design.)

## On the Blazecoin Mining page

The Mining page names the pool that found each block. Send us your pool's name, website, stratum hosts and ports,
the coinbase string you use and your pool address, and we'll label your blocks and list your pool among the
**independent pools**. Listed pools are run by their operators: we never describe a third-party pool as official, and
we don't vouch for it.

## MiningPoolStats and other trackers

Pool trackers such as MiningPoolStats read your hash rate and blocks from a public API endpoint; submit your pool to
them with it. Miningcore's API (`/api/pools`) is the usual source: put it behind your web server rather than
exposing Miningcore's port directly.

## Logo

Use the Blazecoin logo from the website's share image (`https://blazecoin.co.uk/Images/blazecoin-share-512.png`);
don't recolour or redraw it.

## Contact

Telegram https://t.me/blazecoin_official, the Discord linked from the website, or an issue on this repository.
