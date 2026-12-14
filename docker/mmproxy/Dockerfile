# The merged-mining proxy: Python's standard library and nothing else (no package is installed).
# Its own tests run while the image is built: an image exists only if they pass.
FROM python:3.12-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64 AS tested
WORKDIR /app
COPY mmproxy ./mmproxy
COPY tests ./tests
RUN python -m unittest discover -s tests -t . 2>&1 | tail -4 && python -m compileall -q mmproxy

FROM python:3.12-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64
RUN useradd --system --home-dir /app --shell /usr/sbin/nologin mmproxy \
 && mkdir -p /data /config && chown mmproxy /data
WORKDIR /app
COPY --from=tested /app/mmproxy ./mmproxy
COPY --chmod=0755 entrypoint.sh /usr/local/bin/entrypoint.sh
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
USER mmproxy
VOLUME ["/data"]
ENTRYPOINT ["/usr/local/bin/entrypoint.sh"]
