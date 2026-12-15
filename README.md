# ClauseGraph

Contract clause search built on HydraDB and SelfGraph. Ask a question about a contract and get
back the exact clauses that answer it, with the path through the graph that found them and the
character span in the source document.

ClauseGraph is scored on LegalBench-RAG mini (776 questions over 72 real contracts: NDAs, merger
agreements, commercial contracts and privacy policies), against the vector retrieval baselines
from the LegalBench-RAG paper, using the paper's own scorer.

**Live:** https://jadonamite--clausegraph-web.us-east.modal.run (scales to zero; the first question
after a quiet spell waits about a minute while the database starts).

## The app

One question searches the whole library of 72 contracts (plus amendments) and returns clause cards:
the contract and section, the wording in force, its defined terms and the sections it refers to,
and the graph path that found it. Amendments are versions of a clause, so a question can be asked
**as of a date** and gets the wording in force then. A question no contract covers is refused
plainly, by `check_answerable` over the library catalog, before any retrieval. Every answer is
checked sentence by sentence against the cited clauses.

Models are NVIDIA NIM: `nemotron-3-ultra` writes the plan and the answer, `nemotron-3.5-embed-8b`
embeds the clauses and the question.

## Results on the test split

LegalBench-RAG mini, 776 questions over the 72 test contracts. Both methods use the same NIM
embeddings over the paper's 500-character chunks; ClauseGraph routes to the contract through the
graph first, then ranks that contract's passages and sections. Recall / precision, in percent.

| Method | top 1 | top 8 | top 64 | 2,000 chars | 8,000 chars |
|---|---|---|---|---|---|
| Vector search over the whole library | 9.6 / 13.0 | 32.5 / 6.5 | 67.3 / 2.0 | 26.5 / 8.3 | 49.2 / 4.1 |
| **ClauseGraph** | **20.1 / 25.2** | **54.7 / 11.6** | **83.7 / 3.0** | **48.6 / 14.3** | **71.3 / 6.1** |

The graph routes 735 of 776 questions to the right contract. Median retrieval time 0.48 s.

**Refusals.** 100 real benchmark questions (25 per dataset) and 30 that no contract answers
(invented contracts, topics no contract covers, off-topic questions), each through the app's own
plan and refusal decision:

| | refused |
|---|---|
| Real questions (should answer) | 1 / 100 |
| Questions to refuse | 25 / 30 (invented contracts 13/15, uncovered topics 9/10, off-topic 3/5) |

`results/test/refusal.json` holds every question, plan and reason.
Raw numbers: `results/test/nim_vector.json`, `results/test/nim_cg_lex1.json`.

## Tuning split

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
