"""Run the paper's vector baseline, unchanged, on a split and score it with the official scorer.

Configurations: RCTS 500-character chunks, text-embedding-3-large, with and without Cohere
rerank-english-v3.0 (Tables 5 and 7 of the paper). Each configuration retrieves once at k=64;
results at smaller k are the top-k prefix of that ranking, which is what the paper's loop
computes when it reruns the same retrieval with a smaller limit.

Needs OPENAI_API_KEY, and COHERE_API_KEY for the rerank configuration.
Writes results/<split>/baseline_<config>.json and, for the test split, compares with the paper.
"""

import argparse
import asyncio
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
os.chdir(ROOT)
sys.path.insert(0, str(ROOT / "bench"))

K_LIST = [1, 2, 4, 8, 16, 32, 64]


def write_credentials() -> None:
    """The vendored code reads ./credentials/credentials.toml; fill it from the environment."""
    Path("credentials").mkdir(exist_ok=True)
    keys = {k: os.environ.get(k.upper(), "unset") for k in
            ("openai_api_key", "anthropic_api_key", "cohere_api_key", "voyageai_api_key")}
    Path("credentials/credentials.toml").write_text(
        "[ai]\n" + "".join(f'{k} = "{v}"\n' for k, v in keys.items())
    )


async def run(split_name: str, config: str) -> dict:
    write_credentials()
    from legalbenchrag.benchmark_types import Document, QAGroundTruth
    from legalbenchrag.methods.baseline import BaselineRetrievalMethod, ChunkingStrategy, RetrievalStrategy
    from legalbenchrag.run_benchmark import BenchmarkResult, QAResult
    from legalbenchrag.utils.ai import AIEmbeddingModel, AIRerankModel

    split = json.loads(Path(f"data/splits/{split_name}.json").read_text())
    tests = [QAGroundTruth(query=t["query"], snippets=t["snippets"], tags=[t["dataset"]]) for t in split["tests"]]
    corpus = [Document(file_path=d, content=Path("data/corpus", d).read_text()) for d in split["documents"]]

    rerank = AIRerankModel(company="cohere", model="rerank-english-v3.0") if config == "rcts_cohere" else None
    method = BaselineRetrievalMethod(RetrievalStrategy(
        chunking_strategy=ChunkingStrategy(strategy_name="rcts", chunk_size=500),
        embedding_model=AIEmbeddingModel(company="openai", model="text-embedding-3-large"),
        embedding_topk=300 if rerank else 64,
        rerank_model=rerank,
        rerank_topk=64,
        token_limit=None,
    ))
    for doc in corpus:
        await method.ingest_document(doc)
    t0 = time.perf_counter()
    await method.sync_all_documents()
    ingest_s = time.perf_counter() - t0

    latencies, responses = [], []
    for t in tests:
        q0 = time.perf_counter()
        responses.append(await method.query(t.query))
        latencies.append(time.perf_counter() - q0)
    await method.cleanup()

    # Equal weight per dataset, as in the paper.
    datasets = sorted({t.tags[0] for t in tests})
    per_ds = {d: sum(1 for t in tests if t.tags[0] == d) for d in datasets}
    weights = [1.0 / per_ds[t.tags[0]] for t in tests]

    out = {"split": split_name, "config": config, "queries": len(tests), "ingest_seconds": ingest_s,
           "latency_ms_p50": sorted(latencies)[len(latencies) // 2] * 1000, "by_k": {}}
    for k in K_LIST:
        results = [QAResult(qa_gt=t, retrieved_snippets=r.retrieved_snippets[:k]) for t, r in zip(tests, responses)]
        res = BenchmarkResult(qa_result_list=results, weights=weights)
        row = {"all": {"precision": res.avg_precision * 100, "recall": res.avg_recall * 100}}
        for d in datasets:
            r_, p_ = res.get_avg_recall_and_precision(d)
            row[d] = {"precision": p_ * 100, "recall": r_ * 100}
        out["by_k"][k] = row
    return out


def compare(out: dict) -> None:
    paper = json.loads(Path("bench/paper_table.json").read_text())[out["config"]]
    print(f"{'dataset':12s} {'k':>3s} {'P ours':>8s} {'P paper':>8s} {'R ours':>8s} {'R paper':>8s}")
    for ds in ["privacy_qa", "contractnli", "maud", "cuad", "all"]:
        for i, k in enumerate(K_LIST):
            o = out["by_k"][k][ds]
            print(f"{ds:12s} {k:3d} {o['precision']:8.2f} {paper[ds]['precision'][i]:8.2f} "
                  f"{o['recall']:8.2f} {paper[ds]['recall'][i]:8.2f}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", default="test", choices=["test", "dev"])
    ap.add_argument("--config", default="rcts", choices=["rcts", "rcts_cohere"])
    args = ap.parse_args()
    if not os.environ.get("OPENAI_API_KEY"):
        print("OPENAI_API_KEY is not set; the paper's baseline uses text-embedding-3-large.")
        return 2
    if args.config == "rcts_cohere" and not os.environ.get("COHERE_API_KEY"):
        print("COHERE_API_KEY is not set; needed for rerank-english-v3.0.")
        return 2
    out = asyncio.run(run(args.split, args.config))
    dest = Path(f"results/{args.split}/baseline_{args.config}.json")
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(json.dumps(out, indent=1))
    print(f"wrote {dest}")
    if args.split == "test":
        compare(out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
