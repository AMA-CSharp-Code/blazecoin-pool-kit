# Miningcore, pinned to its last release (v74) by full commit id. The upstream project (oliverw/miningcore) is
# archived; this is the version the Blazecoin settings in this kit were written against. The kit's coin entry
# (config/miningcore-coin.json) is added to Miningcore's coins.json at build time.
# Build context: the repository root (see docker-compose.yml).
#
# .NET: Miningcore v74 targets .NET 6, which has had no security fixes since November 2024, and its stratum port
# faces the internet. It is built here with the .NET 8 SDK and RUN on the .NET 8 runtime (DOTNET_ROLL_FORWARD=Major
# lets an application built for 6 start on 8). The kit's regtest test is what proves that it works: it mines a
# block through the stratum port on this image. Base images are pinned by digest, as Postgres is; a newer digest
# is a deliberate edit followed by that test.
ARG MININGCORE_COMMIT=171a262a3f7861bbb54178d385806b9afebcb0af

FROM mcr.microsoft.com/dotnet/sdk:8.0-jammy@sha256:5ed7382e3590cc1d320860f6230961b9c4d654eb7b9392f5b82038b3fd8aa780 AS source
ARG MININGCORE_COMMIT
RUN apt-get update && apt-get install -y --no-install-recommends git ca-certificates && rm -rf /var/lib/apt/lists/*
WORKDIR /src
RUN git init -q . \
 && git remote add origin https://github.com/oliverw/miningcore.git \
 && git fetch -q --depth 1 origin "${MININGCORE_COMMIT}" \
 && git checkout -q FETCH_HEAD \
 && test "$(git rev-parse HEAD)" = "${MININGCORE_COMMIT}"

FROM source AS build
RUN apt-get update \
 && apt-get install -y --no-install-recommends cmake build-essential libssl-dev pkg-config libboost-all-dev \
      libsodium-dev libzmq5 libzmq3-dev golang-go jq \
 && rm -rf /var/lib/apt/lists/*
COPY config/miningcore-coin.json /tmp/blazecoin-coin.json
RUN jq -s '.[0] * .[1]' src/Miningcore/coins.json /tmp/blazecoin-coin.json > /tmp/coins.json \
 && mv /tmp/coins.json src/Miningcore/coins.json \
 && jq -e '.blazecoin.symbol == "BLZ"' src/Miningcore/coins.json
# Miningcore v74 keeps /api/admin and /metrics to this machine with a path check that is case-sensitive, while its
# routes match any case: /API/ADMIN/... got past the check (a miner's balance and payout settings, from anywhere the
# API is reachable). The upstream project is archived, so the check is made case-insensitive here, and the build
# stops if the line is not found.
RUN f=src/Miningcore/Api/Middlewares/IPAccessWhitelistMiddleware.cs \
 && sed -i 's/context\.Request\.Path\.Value\.StartsWith(x)/context.Request.Path.Value.StartsWith(x, System.StringComparison.OrdinalIgnoreCase)/' "$f" \
 && grep -q 'StartsWith(x, System.StringComparison.OrdinalIgnoreCase)' "$f"
WORKDIR /src/src/Miningcore
# Miningcore's build asks GitVersion for its version, which needs the project's whole git history; this build
# fetches one commit, so GitVersion is switched off and the release's version is stamped instead (Miningcore
# runs without GitVersion's output).
RUN dotnet publish -c Release --framework net6.0 -o /app -p:DisableGitVersionTask=true -p:Version=74.0.0

# The database: Postgres with Miningcore's own schema, loaded on the first start of an empty volume.
FROM postgres:16-bookworm@sha256:cd0e9518bda5f2ea667ff84d22795d089720c883f288e215d97ce57437e8ef37 AS db
COPY --from=source /src/src/Miningcore/Persistence/Postgres/Scripts/createdb.sql /docker-entrypoint-initdb.d/10-miningcore.sql

FROM mcr.microsoft.com/dotnet/aspnet:8.0-jammy@sha256:5cd87b27e31ced7711a98c90d2f445ef594b8387ffe8616fe513c9f2ddd66dd0 AS miningcore
# Built for .NET 6, run on .NET 8 (see the top of this file).
ENV DOTNET_ROLL_FORWARD=Major
RUN apt-get update \
 && apt-get install -y --no-install-recommends libzmq5 libsodium23 gettext-base curl \
 && rm -rf /var/lib/apt/lists/* \
 && useradd --system --home-dir /app --shell /usr/sbin/nologin miningcore
WORKDIR /app
COPY --from=build /app ./
COPY docker/miningcore/config.template.json /app/config.template.json
COPY --chmod=0755 docker/miningcore/entrypoint.sh /usr/local/bin/entrypoint.sh
# /app/data is a volume; it must exist in the image, owned by miningcore, so a new volume starts with that owner.
RUN chown miningcore /app && mkdir -p /app/data && chown miningcore /app/data
USER miningcore
ENTRYPOINT ["/usr/local/bin/entrypoint.sh"]
