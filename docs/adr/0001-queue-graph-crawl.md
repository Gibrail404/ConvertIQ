# ADR 0001: job queue, store graph, crawl rules (Phase 1)

Status: accepted 2026-12-16.

## Decisions

1. **Job queue lives in Postgres** (table `jobs`, claim with `SELECT ... FOR UPDATE SKIP LOCKED`), not Redis, for now.
   - Why: one fewer service to run and pay for; jobs survive restarts because they are rows; the volume (audits and crawls, not millions of tasks) is far below where Postgres queues struggle.
   - Redis is still added later for what a database is bad at: shared rate limits, live progress pub/sub and short caches across replicas.
   - Trigger to revisit: queue depth or claim latency becomes a visible cost in the metrics.
2. **Worker is the same codebase, three modes** (`CONVERTIQ_WORKER`): `inline` (tests: drain right after enqueue), `embedded` (a thread in the API process: simplest deploy), `off` (API only, run `python -m convertiq.worker` as its own service when load needs it).
3. **Delivery is at-least-once, handlers are idempotent.** A job has a unique `key`; a crashed job (lock older than the lease) is reclaimed; a stage rewrites its own rows for the run in one transaction, so a retry never duplicates.
4. **Retries**: exponential backoff with jitter, `max_attempts`, then status `dead` with the last error kept for inspection.
5. **Store graph in plain tables** (`store_products`, `store_collections`, `store_edges`), not a graph database. Edges are typed rows (`in_collection` now; `similar_to`, `links_to`, `canonical_of` later).
6. **The full crawler honours robots.txt** (RFC 9309: 4xx means allowed, 5xx means disallow everything, unreachable means stop) and waits between requests to the same host. The quick audit (8 pages) keeps its current behaviour.

## Consequences
- Audits move from `BackgroundTasks` (lost on deploy) to the queue.
- Per-host politeness is enforced per process for now; with several workers it needs the Redis limiter (Phase 1, later slice).
