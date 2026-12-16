# The node of one merged chain, from that coin's official Linux release. One build for every coin built from
# Dogecoin Core 1.14 (same archive layout, same commands): the compose file says which coin, version and hash.
# The defaults are Dogecoin's, the kit's example. The archive must match AUX_SHA256, which is to be taken from the
# coin's own signed SHA256SUMS.asc (check that signature yourself: the kit does not carry other coins' keys).
# Any scrypt chain whose node has createauxblock and submitauxblock can be merged: see docs/merged-mining.md.
FROM debian:bookworm-slim@sha256:e67eeead736ff7bbe258ef088bff683635c561b1fcfefad0806c1df4ab49ce0e

ARG AUX_COIN=dogecoin
ARG AUX_VERSION=1.14.9
ARG AUX_SHA256=4f227117b411a7c98622c970986e27bcfc3f547a72bef65e7d9e82989175d4f8
ARG AUX_RELEASES=https://github.com/dogecoin/dogecoin/releases/download

RUN apt-get update \
 && apt-get install -y --no-install-recommends ca-certificates curl openssl \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /tmp/aux
RUN set -eux; \
    archive="${AUX_COIN}-${AUX_VERSION}-x86_64-linux-gnu.tar.gz"; \
    curl -fsSLO "${AUX_RELEASES}/v${AUX_VERSION}/${archive}"; \
    echo "${AUX_SHA256}  ${archive}" | sha256sum -c -; \
    tar xzf "${archive}"; \
    install -m 0755 "${AUX_COIN}-${AUX_VERSION}/bin/${AUX_COIN}d" "${AUX_COIN}-${AUX_VERSION}/bin/${AUX_COIN}-cli" /usr/local/bin/; \
    rm -rf /tmp/aux; \
    "${AUX_COIN}d" -version | head -1

RUN useradd --system --home-dir /data --shell /usr/sbin/nologin auxnode \
 && mkdir -p /data /shared && chown auxnode:auxnode /data /shared
COPY --chmod=0755 entrypoint.sh /usr/local/bin/entrypoint.sh
ENV AUX_COIN=${AUX_COIN}

USER auxnode
VOLUME ["/data"]
# The RPC port is never published; the compose file publishes the P2P port.
ENTRYPOINT ["/usr/local/bin/entrypoint.sh"]
