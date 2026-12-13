"""Build the test and dev splits.

test: LegalBench-RAG mini, selected exactly as the paper's benchmark.py does it
      (194 queries per dataset, ordered by a random key seeded with each query's first file path).
dev:  queries outside mini whose documents never appear in mini, sampled with a fixed seed.
      Used for every tuning decision. The test split is scored once per reported configuration.

Writes data/splits/{test,dev}.json and prints a summary. Deterministic: rerunning gives identical files.
"""

import hashlib
import json
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BENCH = ROOT / "data/benchmarks"
OUT = ROOT / "data/splits"

DATASETS = ["privacy_qa", "contractnli", "maud", "cuad"]
MINI_PER_DATASET = 194
DEV_PER_DATASET = 60
DEV_SEED = "clausegraph-dev-v1"


def query_id(dataset: str, test: dict) -> str:
    key = json.dumps([dataset, test["query"], test["snippets"]], sort_keys=True)
    return hashlib.sha256(key.encode()).hexdigest()[:16]


def mini_order_key(test: dict) -> float:
    # Same expression as the paper's benchmark.py with SORT_BY_DOCUMENT = True.
    random.seed(test["snippets"][0]["file_path"])
    return random.random()


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    test_rows, dev_rows = [], []
    for ds in DATASETS:
        tests = json.loads((BENCH / f"{ds}.json").read_text())["tests"]
        for t in tests:
            t["id"] = query_id(ds, t)
            t["dataset"] = ds
        if len(tests) > MINI_PER_DATASET:
            ordered = sorted(tests, key=mini_order_key)
            mini = ordered[:MINI_PER_DATASET]
        else:
            mini = list(tests)
        mini_ids = {t["id"] for t in mini}
        mini_docs = {s["file_path"] for t in mini for s in t["snippets"]}
        pool = [
            t for t in tests
            if t["id"] not in mini_ids and not ({s["file_path"] for s in t["snippets"]} & mini_docs)
        ]
        rng = random.Random(f"{DEV_SEED}:{ds}")
        pool.sort(key=lambda t: t["id"])
        dev = rng.sample(pool, min(DEV_PER_DATASET, len(pool)))
        test_rows += mini
        dev_rows += dev
        print(f"{ds:12s} total={len(tests):5d} test={len(mini):4d} test_docs={len(mini_docs):3d} "
              f"dev_pool={len(pool):5d} dev={len(dev):3d}")

    for name, rows in (("test", test_rows), ("dev", dev_rows)):
        docs = sorted({s["file_path"] for t in rows for s in t["snippets"]})
        (OUT / f"{name}.json").write_text(json.dumps({"tests": rows, "documents": docs}, indent=1))
        print(f"{name}: {len(rows)} queries over {len(docs)} documents")

    test_docs = set(json.loads((OUT / "test.json").read_text())["documents"])
    dev_docs = set(json.loads((OUT / "dev.json").read_text())["documents"])
    overlap = test_docs & dev_docs
    print(f"document overlap test/dev: {len(overlap)}")
    return 1 if overlap else 0


if __name__ == "__main__":
    sys.exit(main())
