# ClauseGraph handoff, 13 December 2026

Where the work stands, how to pick it up on another machine, and what comes next. The running log of
decisions and results is in [docs/log/2026-12-13.md](docs/log/2026-12-13.md).

## Pick it up

```bash
git clone https://github.com/jadonamite/clausegraph && cd clausegraph
make setup              # uv venv on Python 3.12, SelfGraph 0.3.0
make up                 # HydraDB 0.5.0; creates .hydradb/auth-token on first run
make data splits check  # corpus (checksum verified), splits (checksums in bench/splits.sha256), scorer + span checks
make dev                # ingest the tuning split (about 7 minutes), then every number below
cp .env.example .env    # add OPENAI_API_KEY and COHERE_API_KEY when they arrive, then: make baseline
```

`data/`, `.hydradb/`, `results/raw/` and `.env` are not in the repository. `make data` and `make dev`
rebuild them. The graph namespace for the tuning split is `clausegraph-dev-v2`.

## Current results (tuning split, 180 questions)

All methods are scored with the paper's scorer at equal characters returned. Recall / precision, %.

| Method | 2,000 chars | 8,000 chars |
|---|---|---|
| BM25 over 500-char chunks | 7.0 / 1.2 | 12.0 / 0.6 |
| SelfGraph retrieval alone (depth 2) | 17.8 / 3.8 | 28.2 / 1.7 |
| Plain-text routing, no graph (`bench/run_twostage.py`) | 36.0 / 8.8 | 52.5 / 5.8 |
| Graph routing, then sections and windows (`--mode route --depth 0`) | 40.0 / 9.1 | 56.5 / 5.1 |

- **Routing:** the graph finds the right contract for 168 of 180 questions (93%): ContractNLI 58/60,
  MAUD 56/60, CUAD 54/60. It does this through an entity search on Agreement and Party names, then the
  PARTY_TO link. Plain-text routing gets 166/180.
- **Graph lead over plain-text routing:** +4.0 recall points at both 2,000 and 8,000 chars. The 95%
  interval is -1.1 to +9.0 at 2,000 and -0.8 to +9.0 at 8,000 (`bench/compare.py`, paired bootstrap).
  Not yet distinguishable from zero.
- **Where the gain comes from:** almost all of the jump over flat retrieval comes from finding the
  contract first, and text search does that nearly as well.
- **Walk depth:** depth 1 and depth 2 scored the same on the first-version graph. Depth 3 and the
  other ablations in `bench/ablate_dev.sh` have not been run.

## Speed

- **Routing:** p50 3.6 s per question.
- **Full routed pipeline without the walk:** p50 6.9 s with 8 worker processes.
- **SelfGraph seeding:** every question pages through all ~14.7k entities (`_scan_seeds` calls
  `list_entities`), and that work is CPU-bound Python. Running questions concurrently inside one
  process does not help, so the runners use worker processes.
- **The walk** (`retrieve`, depth 1 or 2) takes 12 to 39 s per question on the second-version graph.
  It sometimes hits HydraDB's 30-second query limit, more often while other jobs load the node. In
  route mode a timed-out walk keeps the routed clauses, and the run records the miss as
  `walk_timeouts`.
- **Not yet measured:** latency without load (`--workers 1`).
- **Possible fix:** cache the seed index once per process; this could go back to SelfGraph as an
  open-source contribution.

## Blockers

1. **OpenAI and Cohere keys.** The paper's baseline (`text-embedding-3-large`, then
   `rerank-english-v3.0`) cannot run without them, so there is no vector-RAG comparison and no check
   against the paper's Tables 5 and 7 yet.
2. **The host's answer** on two points: does LegalBench-RAG mini count as an official test split, and
   does retrieval precision and recall count as "accuracy"? PrivacyQA has no held-out questions, so
   the tuning split covers three datasets.

## Claim decision

1. **Keep the plain-text routing row in the README** beside ClauseGraph. It shows exactly what the
   graph adds.
2. **Next, make the graph do work that text search cannot.**

## Next step: cross-reference and defined-term links

The graph already holds both kinds of link. REFERS_TO is parsed from "Section 7.2"-style references
and DEFINES from quoted defined terms. Nothing in the routed pipeline follows them yet.

1. **Cross-references.** When a top routed section says "subject to Section 7.2" or "as set forth in
   Article VIII", follow REFERS_TO and add the target section's best window directly after it.
2. **Defined terms.** When a top routed section uses a defined term ("Material Adverse Effect",
   "Confidential Information", "Superior Proposal"), follow DEFINES and add the definition's span.
   This needs a USES link from Section to DefinedTerm at ingest, matched on capitalised whole terms.
   Re-ingest into a new namespace (`clausegraph-dev-v3`) and leave v2 untouched.
3. **Measure on the tuning split only.**
   - Run `bench/compare.py` against both `twostage_bm25` and `selfgraph_v2_route_d0`.
   - Report each link type as its own ablation (cross-references on or off, definitions on or off).
   - Merger agreements are where to look first. They are the weakest dataset (12.8 recall at 2,000
     chars) and the heaviest in cross-references and defined terms.
4. **Then the test split, once per configuration** (after the keys and the host's answer arrive):
   `make ingest-test`, then `make baseline`, then the chosen configurations, scored once each.

## Code map

| Path | What it does |
|---|---|
| `clausegraph/parse.py` | Sections, headings, definitions, cross-references and parties (preamble and cover page) |
| `clausegraph/graph.py` | Schema (Agreement, Party, Section, DefinedTerm), facts with exact evidence offsets |
| `clausegraph/ingest.py` | Single-writer ingest (file lock), one document at a time |
| `clausegraph/route.py` | Graph routing, then section windows, whole-document windows and walk hits |
| `clausegraph/search.py` | SelfGraph `retrieve` expanded to exact character spans |
| `clausegraph/focus.py` | Narrows long spans to the best window for the question |
| `clausegraph/answer.py`, `ask.py` | Extractive answer with `[n]` citations, checked by `check_citations` |
| `bench/score.py` | Official scorer wrapper; overlaps trimmed; scoring by k and by character budget |
| `bench/run_*.py` | BM25, plain-text routing, SelfGraph (walk or route), and the paper's baseline |
| `bench/rescore.py`, `compare.py` | Rescore saved spans; paired bootstrap between two runs |
| `bench/route_check.py` | How often routing reaches the gold contract |
