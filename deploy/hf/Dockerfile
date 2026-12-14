# ClauseGraph on a Hugging Face Docker Space: HydraDB and the API in one container.
# HydraDB listens on loopback; only the API is exposed (7860). The graph store, the library's
# contract texts and its clause vectors are copied in by bundle.sh, so nothing is ingested at boot.
FROM ghcr.io/astral-sh/uv:0.9 AS uv

FROM ghcr.io/hydra-db/hydradb:0.5.0
USER root
COPY --from=uv /uv /usr/local/bin/uv

ENV UV_PYTHON_INSTALL_DIR=/opt/python UV_LINK_MODE=copy
WORKDIR /app
COPY pyproject.toml ./
RUN uv venv /opt/venv --python 3.12 && uv pip install --python /opt/venv -r pyproject.toml

COPY clausegraph ./clausegraph
COPY frontend/out ./frontend/out
COPY data ./data
COPY .cache ./.cache
COPY hydradb-store /data
COPY deploy/hf/serve.sh ./serve.sh

# Spaces run the container as uid 1000. The store is read-only after its first restart
# (SlateDB on a local filesystem has no conditional put); the app only reads.
RUN mkdir -p .hydradb /var/cache/slatedb /tmp/graph \
 && head -c 48 /dev/urandom | base64 | tr -d '/+=\n' > .hydradb/auth-token \
 && chmod +x serve.sh \
 && chown -R 1000:1000 /app /data /var/cache/slatedb /tmp/graph
USER 1000:1000

ENV GRAPH_ID=default GRAPH_NAMESPACE=default GRAPH_CELL_ID=cell-0 GRAPH_CELLS=cell-0 GRAPH_NODE_ID=node-0 \
    GRAPH_ADVERTISED_BOLT_ADDR=127.0.0.1:7687 GRAPH_BOLT_NODE_ADDRESSES=node-0=127.0.0.1:7687 \
    GRAPH_AUTH_TOKEN_FILE=/app/.hydradb/auth-token GRAPH_ALLOW_PLAINTEXT=true GRAPH_USAGE_REPORT_ENABLED=false \
    CLOUD_PROVIDER=local LOCAL_PATH=/data RUST_MIN_STACK=33554432 RUST_LOG=warn \
    HYDRADB_URI=bolt://127.0.0.1:7687 PATH=/opt/venv/bin:$PATH

EXPOSE 7860
ENTRYPOINT []
CMD ["./serve.sh"]
