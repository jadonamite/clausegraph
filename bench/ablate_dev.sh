#!/bin/sh
# Graph ablations on the dev split. Each run saves spans to results/raw/dev/ and is rescored with the
# same focus step as the baselines. Uses the first-version graph (clausegraph-dev). Dev split only.
set -e
cd "$(dirname "$0")/.."
PY=.venv/bin/python
run() {
  name=$1; shift
  $PY bench/run_selfgraph.py --split dev --name "$name" --workers 8 --namespace clausegraph-dev "$@" > "results/dev/log_$name.txt" 2>&1
  $PY bench/rescore.py --split dev --source "selfgraph_$name" --name "${name}_f600" --focus 600 --top 10 > /dev/null
  echo "done $name"
}
run d0 --depth 0
run d1 --depth 1
run d3 --depth 3
run d2_light --depth 2 --level light
run d2_lexical --depth 2 --rerank lexical
run d2_ppr --depth 2 --strategy ppr
run d2_relations_only --depth 2 --no-passages
run d2_passages_only --depth 2 --relations NONE
# Unloaded latency: one process, one question at a time.
$PY bench/run_selfgraph.py --split dev --name d2_latency --workers 1 --limit 30 > results/dev/log_d2_latency.txt 2>&1
echo "done latency"
