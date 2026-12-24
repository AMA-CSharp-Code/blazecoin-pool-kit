# Blazecoin Core from the official Linux release. The archive is checked twice before anything from it runs:
# its SHA256SUMS must carry a good signature from the Blazecoin release key (bundled here, fingerprint
# D917 DA4A D9EA 8B1A C026  CA44 6915 9512 7A77 ACDD), and the archive must match that file and the hash below.
FROM debian:bookworm-slim@sha256:e67eeead736ff7bbe258ef088bff683635c561b1fcfefad0806c1df4ab49ce0e

ARG BLZ_VERSION=2.2.2
ARG BLZ_SHA256=1829ff5fed5f8e7589fbc8ca933fee3c641b02df8e9220b3bb5d2c2d20157058
ARG BLZ_RELEASES=https://github.com/AMA-CSharp-Code/blazecoin-core/releases/download

RUN apt-get update \
 && apt-get install -y --no-install-recommends ca-certificates curl gnupg openssl \
 && rm -rf /var/lib/apt/lists/*

COPY blazecoin-release-signing-public.asc /tmp/release-key.asc
WORKDIR /tmp/blz
RUN set -eux; \
    base="${BLZ_RELEASES}/v${BLZ_VERSION}-linux"; \
    archive="Blazecoin-Core-V${BLZ_VERSION}-linux-x86_64.tar.gz"; \
    curl -fsSLO "${base}/${archive}"; \
    curl -fsSLO "${base}/SHA256SUMS"; \
    curl -fsSLO "${base}/SHA256SUMS.asc"; \
    export GNUPGHOME="$(mktemp -d)"; \
    gpg --batch --import /tmp/release-key.asc; \
    gpg --batch --status-fd 1 --verify SHA256SUMS.asc SHA256SUMS \
      | grep -q '^\[GNUPG:\] VALIDSIG D917DA4AD9EA8B1AC026CA44691595127A77ACDD '; \
    sha256sum --ignore-missing -c SHA256SUMS; \
    echo "${BLZ_SHA256}  ${archive}" | sha256sum -c -; \
    tar xzf "${archive}"; \
    install -m 0755 "blazecoin-${BLZ_VERSION}/blazecoind" "blazecoin-${BLZ_VERSION}/blazecoin-cli" /usr/local/bin/; \
    rm -rf /tmp/blz "$GNUPGHOME" /tmp/release-key.asc; \
    blazecoind -version | head -1

RUN useradd --system --home-dir /data --shell /usr/sbin/nologin blazecoin \
 && mkdir -p /data /shared && chown blazecoin:blazecoin /data /shared
COPY --chmod=0755 entrypoint.sh /usr/local/bin/entrypoint.sh

USER blazecoin
VOLUME ["/data"]
# 55414 = P2P (publish it so the node relays blocks quickly). 55413 = RPC: never publish it.
EXPOSE 55414
ENTRYPOINT ["/usr/local/bin/entrypoint.sh"]
