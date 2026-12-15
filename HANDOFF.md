# ClauseGraph handoff, 14 December 2026 (product build)

Prove It closes **Tue Dec 15, 04:30 Lagos**. Pushed to GitHub Dec 15.

## What works (checked with curl on the test library)
- `POST /ask` → plan (NIM `nemotron-3-ultra`, thinking off) → `check_answerable` on the library catalog →
  graph route → clause cards → NIM answer → `check_citations`.
- Cards carry: section, wording in force as of the date, version history, defined terms (USES), cited
  sections (REFERS_TO), the graph path, and the exact character span.
- **as_of**: NEON 14.1 as of 1997-06-01 gives the original two-year term; today it gives the 1999
  amendment ("through March 31, 2004"). Federated: 2005 gives the original Administration and Risk
  Management wording; today gives the 2009 wording plus the 2016 Exhibit A addition.
- **NEON bug fixed**: version facts are written with explicit evidence source ids (no call source_id),
  so re-ingesting a document with replace_source no longer retires them. A replace with no located
  target (15.11) becomes an add. Verified after three ingests of the families.
- **Refusals**: "Acme rocket fuel ... lunar royalties" and "Halvorsen Realty lease" are refused plainly.
- `GET /clause/{id}`, `/versions/{id}`, `/contracts`, `/health`, and the page at `/`.
- Web app: Next.js static export in `frontend/` (Sahel stack, blue palette), served by FastAPI from
  `frontend/out`. Build: `cd frontend && pnpm install && pnpm build`.
- Citations: evidence text now carries "contract | section" so `check_citations` accepts answers that
  name the contract (fixed the Federated failure). If NIM rate-limits the answer call, `/ask` still
  returns the cards with a quoted fallback answer instead of a 500.
- Checked Dec 15 00:55 on the live API: Federated (citations ok), NEON today (2004, amended),
  NEON as_of 1997-06-01 (original two-year term), and the Acme lunar lease refusal.
- Typical latency 15–30 s (two NIM chat calls + check_answerable ~5 s).

## Results so far
Test split, 776 LegalBench-RAG queries, same NIM embeddings (`nemotron-3.5-embed-8b`, RCTS 500) for both.
Recall / precision, %.

| method | k=1 | k=8 | k=64 | 2,000 chars | 8,000 chars |
|---|---|---|---|---|---|
| plain vector search (global cosine) | 9.6 / 13.0 | 32.5 / 6.5 | 67.3 / 2.0 | 26.5 / 8.3 | 49.2 / 4.1 |
| **ClauseGraph** (graph route + cosine/lexical in the routed contract) | **20.1 / 25.2** | **54.7 / 11.6** | **83.7 / 3.0** | **48.6 / 14.3** | **71.3 / 6.1** |

Routing puts 735 of 776 queries on the right contract (95%; title match first, then the graph). p50 retrieval 0.48 s.
Refusals (results/test/refusal.json): 1/100 real questions refused, 25/30 should-refuse refused.
Files: `results/test/nim_vector.json`, `results/test/nim_cg_lex1.json`, log `workbench/bench_cg.log`.
Dev (180 q, vector only): 16.4 / 4.2 at 2,000 chars, 49.8 / 1.2 at k=64.
Zero vectors: test 4,531 of 34,180 chunks (4,519 blank, 12 NIM content-screen rejections).

## Hosting (Dec 15, 02:15 WAT)
- **LIVE: https://jadonamite--clausegraph-web.us-east.modal.run** (verified Dec 15 02:25: health, page, Federated, NEON as_of 1997, Acme refusal).
- Modal app `clausegraph` (account jadonamite): `deploy/modal/modal_app.py`, secret `clausegraph-nim`
  holds NVIDIA_API_KEY. Deploy: `deploy/hf/bundle.sh` (stages ../clausegraph-space: store, corpus,
  slim vector cache), then `modal deploy deploy/modal/modal_app.py`. First deploy was started from the
  Dell at 02:12 and may not have finished before the battery ran out: check `modal app list` and the
  app's URL; if it is missing, re-run the deploy.
- Hugging Face Docker Spaces need PRO now (402 on create); `deploy/hf/` stays for that route.
- Quick tunnel (temporary): `cloudflared tunnel --url http://localhost:8765` while the Dell serves.

## Infra (read this before restarting anything)
- HydraDB store is now `.hydradb/app-store2` (set in `.hydradb/compose.env`). It holds `clausegraph-app`
  (72 test contracts + 5 family docs), `clausegraph-app-catalog`, and a **partial** `clausegraph-dev-app`
  (ingest died at ~135/145 when the machine restarted).
- **A local HydraDB store becomes read-only after a container restart** (SlateDB on LocalFileSystem has
  no conditional put). app-store2 has been restarted, so it now serves reads only. The app and the
  benchmark only read. Any new ingest needs a fresh store directory and must finish in one container lifetime.
- `.hydradb/app-store` is the first, wedged library store; keep or delete.
- Untyped `g.search`/`check_answerable` on the full library take ~25 s+; that is why the catalog exists.
- Embedding cache `.cache/embeddings.sqlite` holds all test and dev chunks and queries.

## Run it
```bash
sg docker -c 'docker compose --env-file .hydradb/compose.env up -d'
.venv/bin/uvicorn clausegraph.api:app --port 8765 --workers 1     # then open localhost:8765
.venv/bin/python -m clausegraph.qa "Under the NEON distributor agreement, when does the term end?" --as-of 1997-06-01
```

## What's left, in order
1. ClauseGraph benchmark on test: done (above). Not yet run: `--w-lex 0` ablation.
   Dev tuning needs `clausegraph-dev-app` complete: re-ingest dev into a fresh store
   (`mkdir .hydradb/app-store3{,-cache}`, point compose.env at it, ingest test+families+dev in one run).
2. Refusal set: done (1/100 false refusals, 25/30 refusals). Rerun: `.venv/bin/python bench/run_refusal.py --split test --sample 100` (shares the NIM rate limit with the live app).
3. README results table, then ask Jadon before push/deploy.

Known weak spots: one NEON as_of run came back from other contracts (routing/plan not deterministic; a retry was correct); parser misses some "Section X.Y" headings (NEON Articles 13–15), so some cards
carry a neighbouring section's name; card ranking for library-wide questions is cosine+lexical only.

---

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
| Plain-text routing, no graph (`bench/run_twostage.py`) | 36.0 / 9.2 | 52.5 / 5.8 |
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
