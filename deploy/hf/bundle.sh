#!/bin/sh
# Assemble the Space in $1 (default ../clausegraph-space): code, built web app, and this Space's files.
# The data parts (hydradb-store/, data/corpus/, .cache/embeddings.sqlite) are staged separately: copy
# the library store, and slim the embedding cache to the library's own chunks.
set -e
root=$(cd "$(dirname "$0")/../.." && pwd)
st=${1:-$root/../clausegraph-space}
mkdir -p "$st/deploy/hf" "$st/frontend"
rsync -a --delete --exclude __pycache__ "$root/clausegraph/" "$st/clausegraph/"
rsync -a --delete "$root/frontend/out/" "$st/frontend/out/"
cp "$root/pyproject.toml" "$st/"
cp "$root/deploy/hf/Dockerfile" "$st/Dockerfile"
cp "$root/deploy/hf/serve.sh" "$st/deploy/hf/serve.sh"
cp "$root/deploy/hf/README.md" "$st/README.md"
echo "staged in $st"
