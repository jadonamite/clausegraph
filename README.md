# ClauseGraph

Contract clause search built on HydraDB and SelfGraph. Ask a question about a contract and get
back the exact clauses that answer it, with the path through the graph that found them and the
character span in the source document.

ClauseGraph is scored on LegalBench-RAG mini (776 questions over 72 real contracts: NDAs, merger
agreements, commercial contracts and privacy policies), against the vector retrieval baselines
from the LegalBench-RAG paper, using the paper's own scorer.

**Status:** in progress. Test-split results, the vector baselines and the live app come next.

## Results so far (tuning split)

180 held-out questions (60 each from ContractNLI, CUAD and MAUD), on contracts that do not appear
in the test set. Recall and precision in percent, with every method given the same number of
characters to return.

| Method | 2,000 chars | 8,000 chars |
|---|---|---|
| BM25 over 500-character chunks | 7.0 / 1.2 | 12.0 / 0.6 |
| SelfGraph retrieval on its own | 17.8 / 3.8 | 28.2 / 1.7 |
| Plain-text routing: BM25 picks the contract, then its best passages | 36.0 / 9.2 | 52.5 / 5.8 |
| **ClauseGraph: graph routing (party to agreement), then sections and passages** | **40.0 / 9.1** | **56.5 / 5.1** |

ClauseGraph picks the right contract for 168 of 180 questions; plain-text routing gets 166. The
graph's lead over plain-text routing is +4.0 recall points, 95% interval -1.1 to +9.0, so on this
split it is not yet distinguishable from zero. The plain-text row stays in this table: it shows
what the graph adds over the same two steps done without it.

## Run it

Needs Docker, [uv](https://docs.astral.sh/uv/) and Python 3.12.

```bash
make setup     # Python environment, SelfGraph pinned at 0.3.0
make up        # one HydraDB 0.5.0 node, graph stored in .hydradb/store
make data      # LegalBench-RAG corpus and questions into data/ (checksum verified)
make splits    # test = LegalBench-RAG mini as the paper selects it; dev = held-out questions
make check     # scorer sanity check + passage-to-character-span check
make dev      # the tuning-split table above
make eval      # the test-split numbers
```

Copy `.env.example` to `.env` and fill in the keys the baseline needs.

## Layout

| Path | What it holds |
|---|---|
| `clausegraph/` | Parser, graph schema, single-writer ingest, routing, answers with citation checks |
| `bench/` | The benchmark harness: splits, runners, scoring, checks |
| `results/` | Scored runs per split |
| `bench/legalbenchrag/` | The paper's scorer and vector baseline, vendored unchanged (MIT) |
| `docker-compose.yml` | The HydraDB node |

## Data

LegalBench-RAG by Pipitone and Houir Alami ([paper](https://arxiv.org/abs/2408.10343),
[code](https://github.com/zeroentropy-cc/legalbenchrag)), built from ContractNLI, CUAD, MAUD and
PrivacyQA. `make data` downloads it; it is not stored in this repository.

## License

Apache-2.0. See [LICENSE](LICENSE).
