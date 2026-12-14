---
title: ClauseGraph
emoji: 📑
colorFrom: blue
colorTo: indigo
sdk: docker
app_port: 7860
pinned: false
license: apache-2.0
short_description: Contract Q&A with clause cards, amendments and as-of dates
---

# ClauseGraph

Ask a question across a library of 72 contracts and get the clauses that answer it, each with its
defined terms, referenced sections and amendment history. Answers use the wording in force on a date
you choose, and the app refuses plainly when no contract covers the question.

Built on HydraDB and SelfGraph; models are NVIDIA NIM (`nemotron-3-ultra` for answers,
`nemotron-3.5-embed-8b` for retrieval). Source: https://github.com/jadonamite/clausegraph

Try:
- *What does Federated's services agreement say about administration and risk management?*
- *Under the NEON distributor agreement, when does the term end?* (as of 1997-06-01, then today)
- *What royalties does the Acme lunar mining lease pay on helium-3?* (refused)
