"""Shared scoring: every method's ranked spans go through the paper's scorer the same way."""

from __future__ import annotations

import json
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "bench"))

from legalbenchrag.benchmark_types import QAGroundTruth, RetrievedSnippet  # noqa: E402
from legalbenchrag.run_benchmark import BenchmarkResult, QAResult  # noqa: E402

K_LIST = [1, 2, 4, 8, 16, 32, 64]
# Equal reading cost: characters returned. The paper's k chunks of 500 characters is about k * 500.
CHAR_BUDGETS = [500, 1000, 2000, 4000, 8000, 16000, 32000]


def disjoint(spans: list[tuple[str, int, int]]) -> list[tuple[str, int, int]]:
    """Keep rank order, but cut away any part of a span already returned by an earlier one.

    The official scorer assumes retrieved spans do not overlap; overlapping spans would be counted twice.
    """
    covered: dict[str, list[tuple[int, int]]] = {}
    out = []
    for f, s, e in spans:
        pieces = [(s, e)]
        for cs, ce in covered.get(f, []):
            nxt = []
            for ps, pe in pieces:
                if ce <= ps or cs >= pe:
                    nxt.append((ps, pe))
                    continue
                if ps < cs:
                    nxt.append((ps, cs))
                if ce < pe:
                    nxt.append((ce, pe))
            pieces = nxt
        for ps, pe in pieces:
            if pe > ps:
                out.append((f, ps, pe))
                covered.setdefault(f, []).append((ps, pe))
    return out


def within_budget(spans: list[tuple[str, int, int]], budget: int) -> list[tuple[str, int, int]]:
    out, left = [], budget
    for f, s, e in spans:
        if left <= 0:
            break
        out.append((f, s, min(e, s + left)))
        left -= min(e, s + left) - s
    return out


def load_split(name: str) -> tuple[list[dict], list[QAGroundTruth]]:
    split = json.loads((ROOT / f"data/splits/{name}.json").read_text())
    rows = split["tests"]
    gts = [QAGroundTruth(query=t["query"], snippets=t["snippets"], tags=[t["dataset"]]) for t in rows]
    return rows, gts


def score(gts: list[QAGroundTruth], ranked: list[list[tuple[str, int, int]]], latencies: list[float],
          extra: dict | None = None) -> dict:
    """ranked[i] is query i's spans, best first, as (file_path, start, end). Equal weight per dataset."""
    datasets = sorted({g.tags[0] for g in gts})
    per_ds = {d: sum(1 for g in gts if g.tags[0] == d) for d in datasets}
    weights = [1.0 / per_ds[g.tags[0]] for g in gts]
    ranked = [disjoint(r) for r in ranked]
    out = {"queries": len(gts), "by_k": {}, "by_chars": {}}

    def measure(cut) -> dict:
        results = [
            QAResult(qa_gt=g, retrieved_snippets=[RetrievedSnippet(file_path=f, span=(s, e), score=1.0 / (i + 1))
                                                  for i, (f, s, e) in enumerate(cut(r))])
            for g, r in zip(gts, ranked)
        ]
        res = BenchmarkResult(qa_result_list=results, weights=weights)
        row = {"all": {"precision": res.avg_precision * 100, "recall": res.avg_recall * 100}}
        for d in datasets:
            rec, prec = res.get_avg_recall_and_precision(d)
            row[d] = {"precision": prec * 100, "recall": rec * 100}
        return row

    for k in K_LIST:
        out["by_k"][k] = measure(lambda r, k=k: r[:k])
    for b in CHAR_BUDGETS:
        out["by_chars"][b] = measure(lambda r, b=b: within_budget(r, b))
    if latencies:
        lat = sorted(latencies)
        out["latency_ms"] = {"p50": lat[len(lat) // 2] * 1000, "p95": lat[int(len(lat) * 0.95) - 1] * 1000,
                             "mean": statistics.mean(lat) * 1000}
    out.update(extra or {})
    return out


def table(out: dict, label: str, by: str = "by_chars") -> str:
    lines = [f"{label}: {out['queries']} queries"
             + (f", p50 {out['latency_ms']['p50']:.0f} ms" if "latency_ms" in out else "")]
    rows = out[by]
    first = next(iter(rows.values()))
    cols = [d for d in first if d != "all"] + ["all"]
    head = "chars" if by == "by_chars" else "k"
    lines.append(f"{head:>6s}  " + "  ".join(f"{c[:11]:>15s}" for c in cols) + "   (recall / precision)")
    for key, r in rows.items():
        lines.append(f"{key!s:>6s}  " + "  ".join(f"{r[c]['recall']:6.2f}/{r[c]['precision']:6.2f}  " for c in cols))
    return "\n".join(lines)


def save_ranked(path: Path, rows: list[dict], ranked: list[list[tuple[str, int, int]]], latencies: list[float]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps([{"id": t["id"], "spans": r, "seconds": s} for t, r, s in zip(rows, ranked, latencies)]))


def load_ranked(path: Path) -> tuple[list[list[tuple[str, int, int]]], list[float]]:
    data = json.loads(path.read_text())
    return [[tuple(x) for x in d["spans"]] for d in data], [d["seconds"] for d in data]
