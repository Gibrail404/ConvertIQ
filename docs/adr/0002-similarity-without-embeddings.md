# ADR 0002: Product similarity without embeddings (for now)

Status: accepted, Phase 3

## Context
The plan called for embeddings in pgvector to find duplicates and similar products. Embeddings need a model call per product (cost, a key, latency, an outage mode) and the pgvector extension on Postgres, which Railway's default Postgres does not guarantee.

## Decision
Use token overlap with an inverted index, plus explicit signals: same brand, price within 1% (exact) or within a ratio (near), same image file, differing model numbers (never duplicates), colour and size words (variants). Pairs are explained by rule.

## Why this is enough, and how we will know when it is not
- Planted-duplicate eval (`evals/similarity_eval.py`): exact and variant 100%, near duplicates precision about 97% and recall about 85% at the chosen threshold, which is read off the curve, not guessed.
- Search over 50,000 products: p95 under 5 ms, in memory, no service to run.
- Every cluster says why its members belong together, so a person can review and dismiss it.

## When to revisit
Add embeddings behind the same `classify` / `Index.search` functions only if a real-store review shows text overlap missing true duplicates (for example, duplicates written in different languages or with unrelated wording). Then compare both on the same labelled set before switching.

## Consequences
No new infrastructure. Accuracy on messy real catalogs is not yet measured and is stated as such in the eval report.
