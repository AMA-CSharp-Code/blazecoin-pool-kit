# A CPU miner for the regtest test only: pooler's cpuminer (minerd), pinned to its last release (v2.5.1) by
# full commit id. It speaks stratum and scrypt (N=1024, r=1), so it can find a block on a regtest chain.
# Never needed on mainnet.
FROM debian:bookworm-slim@sha256:e67eeead736ff7bbe258ef088bff683635c561b1fcfefad0806c1df4ab49ce0e AS build
ARG CPUMINER_COMMIT=8da0556cec32819d967734527a8e0f1d8efb0671
RUN apt-get update \
 && apt-get install -y --no-install-recommends ca-certificates git build-essential automake autoconf pkg-config \
      libcurl4-openssl-dev libjansson-dev \
 && rm -rf /var/lib/apt/lists/*
WORKDIR /src
RUN git init -q . \
 && git remote add origin https://github.com/pooler/cpuminer.git \
 && git fetch -q --depth 1 origin "${CPUMINER_COMMIT}" \
 && git checkout -q FETCH_HEAD \
 && test "$(git rev-parse HEAD)" = "${CPUMINER_COMMIT}" \
 && ./autogen.sh && ./configure CFLAGS="-O2" && make -j"$(nproc)"

FROM debian:bookworm-slim@sha256:e67eeead736ff7bbe258ef088bff683635c561b1fcfefad0806c1df4ab49ce0e
RUN apt-get update \
 && apt-get install -y --no-install-recommends libcurl4 libjansson4 \
 && rm -rf /var/lib/apt/lists/* \
 && useradd --system --shell /usr/sbin/nologin miner
COPY --from=build /src/minerd /usr/local/bin/minerd
USER miner
ENTRYPOINT ["/usr/local/bin/minerd"]
