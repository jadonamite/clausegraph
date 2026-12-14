PY := .venv/bin/python
DATA_URL := https://www.dropbox.com/scl/fo/r7xfa5i3hdsbxex1w6amw/AID389Olvtm-ZLTKAPrw6k4?rlkey=5n8zrbk4c08lbit3iiexofmwg&st=0hu354cq&dl=1
DATA_SHA256 := 27431be37db9b1db23f8ab790a42d076adb1f72d7f9e7562e36a10573405f88d

.PHONY: setup up down data splits check ingest-dev ingest-test dev compare baseline eval

setup:
	uv venv -p 3.12 && uv pip install -r pyproject.toml

up:
	@test -f .hydradb/auth-token || (mkdir -p .hydradb/store && umask 077 && openssl rand -hex 24 > .hydradb/auth-token)
	docker compose up -d
	@./bench/wait_ready.sh

down:
	docker compose down

data:
	mkdir -p data/download
	test -f data/download/legalbenchrag.zip || curl -sSL -o data/download/legalbenchrag.zip "$(DATA_URL)"
	echo "$(DATA_SHA256)  data/download/legalbenchrag.zip" | shasum -a 256 -c -
	unzip -q -o data/download/legalbenchrag.zip 'corpus/*' 'benchmarks/*' -d data/
	test "$$(find data/corpus -type f | wc -l | tr -d ' ')" = 714
	$(PY) bench/corpus_names.py

splits:
	$(PY) bench/splits.py
	shasum -a 256 -c bench/splits.sha256

check: up
	$(PY) bench/scorer_check.py
	$(PY) bench/span_probe.py

ingest-dev: up
	$(PY) -m clausegraph.ingest --split dev --namespace clausegraph-dev-v2

ingest-test: up
	$(PY) -m clausegraph.ingest --split test

# Tuning runs: dev split only. The test split is never used to choose a setting.
dev: ingest-dev
	$(PY) bench/run_bm25.py --split dev
	$(PY) bench/run_twostage.py --split dev
	$(PY) bench/route_check.py --split dev --namespace clausegraph-dev-v2
	$(PY) bench/run_selfgraph.py --split dev --name v2_route_d0 --mode route --depth 0 --namespace clausegraph-dev-v2
	$(PY) bench/compare.py --split dev selfgraph_v2_route_d0 twostage_bm25
	$(PY) bench/citation_check.py

baseline:
	$(PY) bench/run_baseline.py --split test --config rcts
	$(PY) bench/run_baseline.py --split test --config rcts_cohere

eval: up splits check baseline
