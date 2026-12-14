# Dogecoin Core from the official Linux release, as an EXAMPLE of a chain to merge with Blazecoin and as the
# merged chain of the kit's own test. The archive must match the hash below, which is the one in Dogecoin's own
# signed SHA256SUMS.asc for v1.14.9 (check it yourself: the kit does not carry Dogecoin's signing keys).
# Any scrypt chain whose node has createauxblock and submitauxblock can take its place: see docs/merged-mining.md.
FROM debian:bookworm-slim@sha256:e67eeead736ff7bbe258ef088bff683635c561b1fcfefad0806c1df4ab49ce0e

ARG DOGE_VERSION=1.14.9
ARG DOGE_SHA256=4f227117b411a7c98622c970986e27bcfc3f547a72bef65e7d9e82989175d4f8
ARG DOGE_RELEASES=https://github.com/dogecoin/dogecoin/releases/download

RUN apt-get update \
 && apt-get install -y --no-install-recommends ca-certificates curl openssl \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /tmp/doge
RUN set -eux; \
    archive="dogecoin-${DOGE_VERSION}-x86_64-linux-gnu.tar.gz"; \
    curl -fsSLO "${DOGE_RELEASES}/v${DOGE_VERSION}/${archive}"; \
    echo "${DOGE_SHA256}  ${archive}" | sha256sum -c -; \
    tar xzf "${archive}"; \
    install -m 0755 "dogecoin-${DOGE_VERSION}/bin/dogecoind" "dogecoin-${DOGE_VERSION}/bin/dogecoin-cli" /usr/local/bin/; \
    rm -rf /tmp/doge; \
    dogecoind -version | head -1

RUN useradd --system --home-dir /data --shell /usr/sbin/nologin dogecoin \
 && mkdir -p /data /shared && chown dogecoin:dogecoin /data /shared
COPY --chmod=0755 entrypoint.sh /usr/local/bin/entrypoint.sh

USER dogecoin
VOLUME ["/data"]
# 22556 = P2P. 22555 = RPC: never publish it.
EXPOSE 22556
ENTRYPOINT ["/usr/local/bin/entrypoint.sh"]
