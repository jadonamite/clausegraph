# Vendored from LegalBench-RAG

Copied unchanged from https://github.com/zeroentropy-cc/legalbenchrag at commit
`431bc8f2488a81569ab7259fa633dcc50ab77f9a` (MIT, see LICENSE in this folder).

- `benchmark_types.py`, `run_benchmark.py`: the official character-level precision and recall scorer.
- `methods/baseline.py`, `methods/retrieval_strategies.py`, `utils/`: the paper's vector baseline
  (500-character chunks, `text-embedding-3-large`, optional Cohere `rerank-english-v3.0`).

Nothing in this folder is edited. Our harness imports it.
