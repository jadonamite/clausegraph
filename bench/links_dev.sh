#!/bin/sh
# Cross-reference and defined-term links on the dev split, each link type as its own ablation.
# Uses the v3 graph (clausegraph-dev-v3: `python -m clausegraph.ingest --split dev --namespace
# clausegraph-dev-v3 --links`). Every run is graph routing at depth 0, as selfgraph_v2_route_d0, and is
# compared against plain-text routing and against v2. Dev split only. WORKERS defaults to 8.
set -e
cd "$(dirname "$0")/.."
PY=.venv/bin/python
W=${WORKERS:-8}
run() {
  name=$1; shift
  $PY bench/run_selfgraph.py --split dev --name "$name" --mode route --depth 0 --workers "$W" \
    --namespace clausegraph-dev-v3 "$@" > "results/dev/log_$name.txt" 2>&1
  echo "done $name"
}
run v3_route_d0
run v3_xref --xref
run v3_defs --defs
run v3_links --xref --defs
for name in v3_route_d0 v3_xref v3_defs v3_links; do
  $PY bench/compare.py --split dev "selfgraph_$name" twostage_bm25
  $PY bench/compare.py --split dev "selfgraph_$name" selfgraph_v2_route_d0
done
