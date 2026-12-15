"""ClauseGraph on Modal: HydraDB and the API in one container, scaled to zero when idle.

    modal deploy deploy/modal/modal_app.py

Build inputs come from the staged Space bundle (deploy/hf/bundle.sh): the library's HydraDB store,
its contract texts and its clause vectors. The NVIDIA key is the Modal secret "clausegraph-nim".
"""

import os
import subprocess
from pathlib import Path

import modal

# Inside the container this file sits at /root/modal_app.py; the paths are only read when deploying.
_here = Path(__file__).resolve()
ROOT = _here.parents[2] if len(_here.parents) > 2 else Path("/")
STAGE = Path(os.environ.get("CLAUSEGRAPH_STAGE", ROOT.parent / "clausegraph-space"))

image = (
    modal.Image.from_registry("ghcr.io/hydra-db/hydradb:0.5.0", add_python="3.12")
    .dockerfile_commands(["USER root", "ENTRYPOINT []"])
    .pip_install_from_pyproject(str(ROOT / "pyproject.toml"))
    .env({
        "GRAPH_ID": "default", "GRAPH_NAMESPACE": "default", "GRAPH_CELL_ID": "cell-0",
        "GRAPH_CELLS": "cell-0", "GRAPH_NODE_ID": "node-0",
        "GRAPH_ADVERTISED_BOLT_ADDR": "127.0.0.1:7687", "GRAPH_BOLT_NODE_ADDRESSES": "node-0=127.0.0.1:7687",
        "GRAPH_AUTH_TOKEN_FILE": "/app/.hydradb/auth-token", "GRAPH_ALLOW_PLAINTEXT": "true",
        "GRAPH_USAGE_REPORT_ENABLED": "false", "CLOUD_PROVIDER": "local", "LOCAL_PATH": "/data",
        "RUST_MIN_STACK": "33554432",
        "CLAUSEGRAPH_ORIGINS": "https://clausegraph.namite.xyz", "RUST_LOG": "warn", "HYDRADB_URI": "bolt://127.0.0.1:7687",
    })
    .run_commands(
        "mkdir -p /app/.hydradb /var/cache/slatedb /tmp/graph",
        "head -c 48 /dev/urandom | base64 | tr -d '/+=\\n' > /app/.hydradb/auth-token",
    )
    # Data first: it changes least, so code edits do not re-upload it.
    .add_local_dir(str(STAGE / "hydradb-store"), "/data", copy=True)
    .add_local_dir(str(STAGE / "data"), "/app/data", copy=True)
    .add_local_dir(str(STAGE / ".cache"), "/app/.cache", copy=True)
    .add_local_dir(str(ROOT / "frontend/out"), "/app/frontend/out", copy=True)
    .add_local_dir(str(ROOT / "clausegraph"), "/app/clausegraph", copy=True, ignore=["__pycache__"])
    .add_local_file(str(ROOT / "deploy/hf/serve.sh"), "/app/serve.sh", copy=True)
    .run_commands("chmod +x /app/serve.sh")
)

app = modal.App("clausegraph", image=image)


@app.function(cpu=2, memory=4096, secrets=[modal.Secret.from_name("clausegraph-nim")],
              max_containers=1, scaledown_window=900, timeout=3600)
@modal.concurrent(max_inputs=32)
@modal.web_server(7860, startup_timeout=300)
def web():
    # One container: the NIM rate limiter and the embedding cache are per process.
    subprocess.Popen(["/app/serve.sh"], cwd="/app")
