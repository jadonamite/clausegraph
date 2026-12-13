"""Sanity-check the vendored official scorer on the test split without any model.

oracle: returns the gold spans, so precision and recall must both be 1.0.
whole_doc: returns every gold document whole, so recall must be 1.0 and precision low.
"""

import asyncio
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "bench"))

from legalbenchrag.benchmark_types import QAGroundTruth, RetrievedSnippet  # noqa: E402
from legalbenchrag.run_benchmark import BenchmarkResult, QAResult  # noqa: E402


def main() -> int:
    split = json.loads((ROOT / "data/splits/test.json").read_text())
    tests = [QAGroundTruth(query=t["query"], snippets=t["snippets"], tags=[t["dataset"]]) for t in split["tests"]]
    lengths = {d: len((ROOT / "data/corpus" / d).read_text()) for d in split["documents"]}

    def score(name: str, retrieve) -> BenchmarkResult:
        results = [QAResult(qa_gt=t, retrieved_snippets=retrieve(t)) for t in tests]
        res = BenchmarkResult(qa_result_list=results, weights=[1.0] * len(results))
        print(f"{name:10s} recall={res.avg_recall:.4f} precision={res.avg_precision:.4f}")
        return res

    oracle = score("oracle", lambda t: [RetrievedSnippet(file_path=s.file_path, span=s.span, score=1.0) for s in t.snippets])
    whole = score("whole_doc", lambda t: [
        RetrievedSnippet(file_path=f, span=(0, lengths[f]), score=1.0) for f in {s.file_path for s in t.snippets}
    ])
    ok = abs(oracle.avg_recall - 1) < 1e-9 and abs(oracle.avg_precision - 1) < 1e-9 and abs(whole.avg_recall - 1) < 1e-9
    print("SCORER", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
