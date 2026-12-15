# ConvertIQ master plan: Public Store Intelligence Platform

Status: plan only, nothing here is built unless marked "exists". Written 2026-12-15.

## 0. Goal and promise

Turn any public store URL into a structured audit, ranked opportunities, generated fixes, and a re-crawl that proves whether a fix landed.

> Discover what is wrong, understand why it matters, decide what to improve, verify it was fixed.

Hard rules that stay true in every phase (they are the product's credibility):
1. Scores come from documented deterministic rules. An LLM never produces a score or a number.
2. Every finding carries evidence (URL, element, value seen, time seen).
3. Impact is labelled **Observed** (seen on the site), **Estimated** (explicit assumptions shown) or **Measured** (connected analytics or a finished experiment). Never mixed in one number.
4. Public crawling cannot prove revenue uplift. Only Measured can, and it needs the snippet or a connector.
5. We never claim "works on every store". Each audit reports what it could not read.

## 1. What exists today (starting point)

| Area | Exists | Gap |
|---|---|---|
| Audit | 10 product checks + 5 site checks, deterministic, 8 sampled pages | No full crawl, no collections, no persistence of pages/products |
| Agent | Plan, read, draft, verify, repair loop with live trace (97b000b) | One workflow only; no opportunity model |
| Preview | Verified before/after on live page | Per recommendation only |
| Experiments | Snippet, bucketing, referee (SRM, CI, p-value) | Not linked to opportunities |
| Evals | 24 planted stores, 12 guardrail scenarios, runs in pytest | No catalog/SEO/merch evals, no real-store set |
| Infra | One FastAPI process, BackgroundTasks, in-memory rate limiter and live traces, Postgres on Railway | Cannot scale beyond one replica, jobs die with the process |

## 2. Product modules and screens (what the images map to)

| Module | Reference image | Screen elements to build |
|---|---|---|
| Store overview | Katapic dashboard | Score ring with 30-day delta, score-over-time line, four stat tiles (products, analysed, need work, ready), "weakest signals" bars, by-category bars |
| Catalog intelligence | Katapic/Butterflai table | Product table: image, name, SKU, quality gauge, missing-attribute chips, SEO-error chips, filter and sort, row menu (view details, fix) |
| Merchandising intelligence | Experro | Collection view with product cards and the data we really have (price, availability, attributes). Rule builder for a *preview* of boost/bury/pin/slot. No sales columns unless a connector supplies them |
| SEO intelligence | DAXRM audit | Site health gauge, crawled-pages breakdown (healthy / critical / warning / info), on-page categories (titles, meta, headings, canonical, structured data), Core Web Vitals only if measured via PageSpeed API (labelled as such) |
| Conversion intelligence | Lighthouse CRO audit | Annotated product page: numbered findings pinned to real elements, tagged Friction point / Revenue leak / Fix first. Pins come from verified selectors, not stock text |
| Growth opportunities | none (the core) | Ranked list: evidence, business area, impact label, confidence, effort, action, verification status |

Navigation: Overview, Store Intelligence (Profile, Products, Collections), Intelligence (Catalog, Merchandising, SEO, Conversion), Growth Opportunities (All, Recommended, Verification), Experiments, Settings (Store, Brand guidelines, Integrations).

## 3. Core data model (the Store Knowledge Graph)

Keep it in PostgreSQL. A graph database adds operations cost and nothing we need at this scale.

- `crawl_run(id, store_id, status, started, finished, config, stats)`
- `page(id, store_id, url, type[home|collection|product|policy|other], status, fetched_at, content_hash, snapshot_ref)`
- `product(id, store_id, handle, title, description, price, currency, availability, attributes jsonb, image_urls, embedding vector)`
- `collection(id, store_id, handle, title, product_ids ordered, source_page_id)`
- `edge(store_id, src_type, src_id, dst_type, dst_id, rel[in_collection|links_to|variant_of|similar_to|canonical_of], weight)`
- `finding(id, crawl_run_id, rule_id, rule_version, entity_ref, severity, evidence jsonb, seen_at)`
- `opportunity(id, store_id, rule_ids[], title, area, impact_kind[observed|estimated|measured], impact_label, confidence, effort, status, priority_score, assumptions jsonb)`
- `fix(id, opportunity_id, kind, proposed jsonb, preview_ref, status[draft|approved|applied|verified|failed])`
- `verification(id, fix_id, crawl_run_id, result[verified|not_found|regressed], evidence)`
- `score_snapshot(crawl_run_id, module, score, rule_version)`; scores are always recomputable from findings.

Rules are versioned (`rule_id`, `rule_version`) so a score change is explainable and old runs stay comparable.

Opportunity priority is a deterministic formula, e.g. `priority = severity_weight x breadth (share of pages/products affected) x confidence / effort`, with the weights published in the UI. The LLM may *explain* and *draft fixes*, never rank.

## 4. System design for performance, scale and fault tolerance

Design for 100x today's load, build for 10x. Do not buy complexity early; each step below has a trigger.

### 4.1 Target architecture

```
Browser (Next.js, Vercel CDN)
   |  HTTPS, SSE for progress
Load balancer (Railway/Cloudflare)  -> API replicas (stateless FastAPI, N>=2)
                                          |-- Postgres (primary + read replica later; pgvector)
                                          |-- Redis (queue, cache, rate limits, live traces, SSE pub/sub)
                                          |-- Object storage (S3-compatible: HTML snapshots, screenshots)
Workers (separate deployables, scale independently):
   crawl-worker   : fetch + extract, politeness per domain
   analyze-worker : rules -> findings -> scores
   ai-worker      : embeddings, diagnosis, fix generation (LLM calls)
   scheduler      : scheduled re-crawls, retention, verification runs
Observability: OpenTelemetry traces -> collector; Langfuse for LLM calls; structured JSON logs; health + readiness probes
```

### 4.2 Concerns and decisions

| Concern | Decision | Why / trigger |
|---|---|---|
| Stateless API | No in-process state. Move rate limiter and live traces to Redis (today they are in memory, README already says so) | Required before the 2nd replica |
| Load balancing | 2+ API replicas behind the platform LB, round robin, `/health` (liveness) and `/ready` (DB + Redis) probes, graceful shutdown that drains SSE | Zero-downtime deploys |
| Background jobs | Replace FastAPI BackgroundTasks (die with the process) with a durable queue. Start with Redis + `arq` (or Postgres `SELECT ... FOR UPDATE SKIP LOCKED` if we want one fewer service). Separate worker process | A deploy must not kill a running audit |
| Idempotency | Every job has a deterministic key (`store_id + crawl_run_id + stage`); re-running a stage upserts, never duplicates | Retries are safe |
| Retries and backoff | Exponential backoff with jitter, max attempts per stage, dead-letter queue with the error kept | Transient failures self-heal |
| Politeness and abuse | Per-domain concurrency cap (default 2), crawl delay, honour `robots.txt` for the full crawler, identify with a UA string, global per-user quotas, SSRF-safe fetcher (exists) | Legal and ethical, avoids bans |
| Backpressure | Bounded queues, per-user and global concurrency limits, reject with 429 + `Retry-After` when full | Protects the DB and targets |
| Circuit breakers | Per external dependency (target domain, Gemini, PageSpeed). Open after N failures, half-open probe, fall back (rules only if LLM is down) | LLM outage must not fail an audit (a guardrail scenario already tests this) |
| Timeouts | Every outbound call has connect and total timeouts; every job has a wall-clock budget; partial results are saved | No hung audits |
| Partial results | A crawl that reads 60% of pages still yields a scored audit that states coverage. Stages save progress so a retry resumes | Smooth UX when sites are slow |
| Caching | HTTP cache by ETag/Last-Modified and content hash (skip unchanged pages on re-crawl); Redis cache for dashboard aggregates with short TTL; embeddings cached by content hash | Re-crawls get cheap, dashboards stay fast |
| Database performance | Indexes on `(store_id, crawl_run_id)`, `(store_id, rule_id)`, partial indexes for open opportunities; pgvector HNSW index for similarity; partition `finding` by month when large; read replica for dashboards | Add on measured need |
| LLM cost and rate limits | Per-user Gemini key (exists), token budget per audit, batch embeddings, response cache, retry on 429 honouring `retryDelay`, fallback model | Predictable cost |
| Large stores | Crawl in bounded waves: sitemap first, sample by template, deep-crawl budget configurable; progress is per wave | 50k-product stores do not block the queue |
| Real-time UX | SSE (not polling) from Redis pub/sub for crawl and agent steps; skeleton states; results stream in per module as stages finish | The UI never shows a blank spinner |
| Security | Tenant scoping on every query (exists), encrypted secrets (exists), snapshot URLs signed and short-lived, preview served script-free with CSP (exists) | |
| Data lifecycle | Retain snapshots 30 days (configurable), findings and scores long-term, user deletion removes everything | Cost and privacy |
| Observability and SLOs | Trace id per crawl; metrics: queue depth, job latency p50/p95, error rate by stage, LLM tokens and failures; SLOs: audit overview in < 60 s p95 for a 5k-product store, API p95 < 300 ms on cached reads, job success > 99% excluding blocked targets; alerts on queue age and error budget burn | Fault tolerance you can see |
| Deploy safety | Migrations backward compatible (expand, then contract), feature flags per module, canary on one replica, one-command rollback | Ship phases independently |
| Load testing | k6 or Locust scripts per phase; test with 50 concurrent audits against local fixture stores (no external load on real sites) | Proves the claims |

### 4.3 What we deliberately do not build

- Ten independent agents. One deterministic engine plus three AI workflows: diagnose, plan, generate fixes.
- LangGraph unless the verification workflow genuinely needs durable multi-step state beyond the job queue. Decide at Phase 5 with a written reason.
- A graph database, Kubernetes, or microservices. Workers are separate processes of the same codebase.
- Embeddings beyond the two problems they solve (duplicate and similar products, attribute normalisation).

## 5. Phases

Each phase ends in something demoable, with eval numbers, and is shippable alone.

### Phase 1: Reliable foundation (crawler, store map, catalog data) , about 2 to 3 weeks
Build:
- Crawl pipeline: sitemap discovery, template sampling, product/collection extraction into the tables above (Shopify `products.json`, WooCommerce Store API, JSON-LD, HTML fallback), robots.txt, politeness, per-domain concurrency.
- Durable job queue + separate worker, idempotent stages, retries, dead-letter, progress events over Redis -> SSE.
- Move rate limiter and live traces to Redis; `/ready` probe; two API replicas.
- Store profile, Products and Collections screens (read-only, filterable).
Exit criteria: crawl of a 2,000-product fixture store completes < 2 min; killing the worker mid-crawl resumes, no duplicates; two replicas serve the same audit's live trace; load test of 50 concurrent fixture audits with no failed jobs.
Evals: extraction accuracy on planted catalogs (products, prices, availability, collections) per platform fixture.

### Phase 2: Evidence-backed analysis (catalog, SEO, technical, conversion rules) , about 3 weeks
Build:
- Versioned rule engine producing `finding` rows and `score_snapshot`s for Catalog, SEO, Conversion. Catalog: missing description/attributes/images, title quality, price and variant sanity. SEO: titles/meta duplicates, heading hierarchy, canonical, structured-data validity, sitemap/robots, broken internal links, indexability. Conversion: PDP, cart and checkout-page signals visible publicly, trust and policy visibility, mobile viewport.
- Overview dashboard (score ring, trend, weakest signals), Catalog table, SEO audit page with the page-status breakdown, annotated product page with verified pins.
Exit criteria: every finding has evidence; every score is reproducible from findings; rule docs page in the app.
Evals: extend planted-defect set to 40 checks; add a real-store set (about 20 public stores, hand-labelled sample of 5 findings each) to measure precision, reported honestly.

### Phase 3: Merchandising and similarity , about 2 to 3 weeks
Build:
- Collection analysis: assortment, price-band distribution, duplicate placement, filter/sort availability, thin collections.
- Product Similarity Engine: embeddings (title + attributes) in pgvector, duplicate and near-duplicate clusters, attribute normalisation suggestions.
- Collection Optimizer as a *preview* of reordering/grouping by category, price, attributes, availability, merchant objective. Labelled "layout suggestion", never "revenue-maximising" (no sales data).
Exit criteria: similarity search p95 < 200 ms on 50k products; clusters reviewable and dismissible.
Evals: planted duplicates (exact, near, variant) with precision/recall; threshold chosen from the curve, not guessed.

### Phase 4: Growth Opportunity Engine and AI diagnosis , about 3 weeks
Build:
- Opportunity aggregation: group findings into opportunities, deterministic priority score, impact labelled Observed/Estimated/Measured, assumptions listed for Estimated.
- AI diagnostician: explains an opportunity from its evidence (agent loop from 97b000b, generalised); output checked by the existing number guard and evidence-link check.
- Opportunities screens: all, recommended, verification.
Exit criteria: no opportunity without evidence links; LLM off => ranked list still fully works.
Evals: guardrail scenarios extended (invented evidence, wrong entity, estimate shown as measured); human-labelled sample of explanation faithfulness.

### Phase 5: Fix generation and autonomous verification (closed loop) , about 3 weeks
Build:
- Fix generator: structured outputs (Pydantic) for metadata, descriptions, attribute values, structured data; preview before anything; export as CSV / theme snippet / platform API (write access only through explicit connector approval, off by default).
- Verification engine: after a fix is marked applied, re-crawl only the affected pages, compare content hash and rule result, mark verified / not found / regressed. Change detection between crawls with a diff view.
- Decide here, in writing, whether the workflow needs LangGraph.
Exit criteria: a planted fix is detected as verified; an unapplied or wrong fix is detected as not verified; no fix ever applied without a person's approval.
Evals: verification accuracy on planted before/after store versions.

### Phase 6: Monitoring, competitors, experiments, multi-store , about 3 weeks
Build:
- Scheduled monitoring: periodic re-crawl, regression alerts (email), anomaly rules on score and catalog changes (deterministic).
- Competitor intelligence: public assortment, price distribution, SEO signals compared with consented competitor URLs; strictly public data, same politeness rules.
- Experiments module re-linked: an opportunity can spawn an experiment; its verdict becomes the **Measured** impact for that opportunity.
- Multi-store workspace comparison; Brand Guidelines in Settings used by the fix generator.
Exit criteria: scheduled run survives a worker restart; regression alert fires on a planted regression.

## 6. Cross-cutting tracks (run in every phase)

- **Evaluation:** every new rule or AI workflow ships with a planted-defect or guardrail eval in `backend/evals`, enforced in CI. Add Langfuse tracing for live LLM calls so quality can be sampled.
- **Testing:** unit (rules), integration (fixture stores), load (k6), chaos (kill worker, drop Redis, slow target, LLM 429).
- **Docs:** rule catalogue, honest limits, architecture decision records (queue choice, LangGraph decision, graph-in-Postgres).
- **UX:** every long operation shows live steps, partial results and a clear "what we could not read".

## 7. Risks

| Risk | Mitigation |
|---|---|
| Scope creep across six modules | Phase gates; each phase must be demoable and evaluated before the next |
| Sites block crawlers or are JS-rendered | Report coverage honestly; optional headless rendering (Playwright) only if a measured share of target stores needs it |
| Legal/ethical crawling | robots.txt, rate limits, identifying UA, public pages only, takedown contact |
| LLM cost and quality drift | Budgets, caching, fallbacks, eval gate in CI |
| Overclaiming impact | The Observed/Estimated/Measured separation enforced in the data model, not only in copy |
| Solo-developer bandwidth | Phases are independently valuable; stop after any phase with a coherent product |

## 8. Suggested order for the next two weeks

1. Redeploy the current backend and check the live agent trace (deploy guide in chat).
2. Phase 1 design: write ADRs for the queue (arq vs Postgres queue) and snapshot storage; create the schema migrations.
3. Build the crawler against the existing fixture servers first; only then try real stores.
4. Stand up Redis, move rate limiting and live traces, run two API replicas.
