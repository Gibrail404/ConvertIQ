# ConvertIQ

Conversion intelligence and experimentation for online stores. Paste any store link and ConvertIQ reads it, finds what hurts conversion, and lets you run real A/B tests on the live store with statistics you can trust.

**Live:** [web app](https://convert-iq-six.vercel.app) · [API](https://convertiq-production.up.railway.app/health)

![The app in motion on a live Shopify store (207 products read from its public catalog): the dashboard, a store's overview with its score and priorities, the product cards with a hover detail card, the annotated anatomy of one product, the ranked priorities and the suggested tests](docs/figures/demo.gif)

![The voice agent on the same live store, with real product photos: a language and voice popup (English or Hindi, Gemini female voices), a Siri-style orb that listens, thinks and speaks, a spoken answer to "which products are out of stock?" with the real product cards and the fix, then the spoken walkthrough: real screenshots of the store's own pages, a cursor that glides to each problem and clicks, and the agents of the team reporting in turn](docs/figures/voice.gif)

**Core rule:** the language model never computes or invents a number. Audit and statistics code produce every figure. Verdict text is a template filled from those figures, and a guard rejects any number that does not trace back to them.

## What it does
1. **Store audit, no install.** Detects the platform from 26 named ones (Shopify, WooCommerce, Magento, BigCommerce, Wix, Squarespace, Webflow, PrestaShop, OpenCart, Shopware, VTEX, Salesforce and SAP Commerce and more; a store built from scratch is reported as custom-built, never "unknown"), reads the public catalog and product pages, and runs deterministic checks: reviews, shipping and returns information, images, description depth, structured data, add-to-cart button, trust signals, stock clarity, price clarity, HTTPS, mobile viewport, speed, page weight. Each check is counted across the product pages that were read.
2. **Tracking snippet.** One script tag. Auto-detects Shopify and WooCommerce events (product view, add to cart, checkout, purchase), and has a manual API for custom sites.
3. **A/B tests on the live store.** Approved experiments apply a change to the variant group in the browser. Visitors are bucketed deterministically, counted once from first exposure, and judged by a referee: sample ratio mismatch, enough visitors for the planned effect, confidence interval and p-value, then a decision (ship, keep running, stop, no difference, invalid).
4. **Read-only connectors.** Shopify Admin API and WooCommerce REST for recent orders and revenue. Keys are encrypted at rest and never returned.
5. **AI agent loop, on your own Gemini key.** After the audit, an agent (Google Gemini) runs a real loop: it plans from the audit facts, opens product pages with a read tool (same-store only), drafts recommendations, then **verifies every one in code** and sends each failure back to the model with the exact reason (up to two repair rounds): a number that is not in the audit or the pages it read, an unknown check id, a selector that reaches no visible element on the live page. Only what passes is shown. The owner sees every step live while it runs and keeps the trace afterwards ("How the agent worked"). It runs only on a Gemini API key you add in Settings (checked with Google, stored encrypted, never shown again). Without a key it is off and the built-in rule-based suggestions are used. Usage shown in the app (tokens, calls, rate limit or daily quota and its reset time) is what Google itself reported for your calls. Google offers no API to read a key's remaining balance, so none is shown or guessed.
6. **Preview before you approve.** Each suggested change opens in a Before and After view of the real page, with the changed part highlighted and a button that jumps to it. A preview is offered only when the agent's target element was found on the live page, and the card shows the element's real text before and after. Where there is no verified change, the suggestion stays without a preview, or is marked as an example placement that is never copied into a live test.
7. **Many stores, one place.** The dashboard can be filtered per store, and Recommendations and Experiments have a brand filter.
8. **Human in the loop.** Suggested tests from the audit need an approval, and a test changes nothing on the store until it is started.
9. **Talk to your store (Ask).** A voice and text agent on the side of every store. Ask "which products are out of stock?" and it answers from the stored scan with the real products as cards, says the answer aloud, and gives the fix. Common questions (sold out, no price, thin descriptions, photos, cheapest, counts, brands, what to fix first, score, alerts, traffic, a named product, a full team report) are answered by code with **0 model tokens**; only open questions go to one capped Gemini loop over read-only tools, and every number in its answer is checked against the data it read. Answers are cached per scan. A Siri-style orb shows listening, thinking and speaking. English or Hindi, by voice (browser speech recognition) or typing. Spec: `docs/VOICE_AGENT_SPEC.md`.
10. **Spoken walkthrough by a team of agents.** "Walk me through it" opens a popup to pick English or Hindi and one of Gemini's female voices (Aoede, Kore, Leda, Zephyr). The tour is a briefing: the catalog reader, search auditor, conversion auditor, monitor and tracker each file a report from stored data, one narrator call (cached per scan and language) turns them into natural spoken lines, every line is checked in code (numbers must come from the reports, no sales promises), and the orb speaks while the page animates to the problem. With no Gemini key it falls back to fixed sentence templates (English and Hindi) read by the browser voice. Cost and latency notes: `docs/VOICE_COST_LATENCY.md`.
11. **Growth opportunities (Phases 4 to 6).** Findings are grouped into ranked opportunities by a published formula (severity x breadth x confidence / effort); impact is labelled observed, estimated (assumptions listed) or measured (an A/B verdict). The AI explains an opportunity, and its text is checked in code against the evidence before it is shown. Fix drafts (titles, meta descriptions, headings, canonicals, product structured data, AI-written descriptions under strict checks) are for a person to edit, approve and apply: ConvertIQ never changes a store. It then re-reads the page to verify, and a scheduled read raises in-app alerts when scores drop, the catalog shrinks, pages go noindex, or an applied fix is undone. Competitors can be compared on public catalog facts after the owner confirms consent. See docs/MASTER_PLAN.md and docs/adr/.

## Live
- Web app (Vercel): https://convert-iq-six.vercel.app
- API (Railway, PostgreSQL): https://convertiq-production.up.railway.app (`/health`, `/v1/meta`)
- Railway does not auto-deploy on push for this setup: change a variable or connect the GitHub App, then Deploy.

## Architecture
- `backend/` Python 3.12, FastAPI, SQLAlchemy (PostgreSQL in production, SQLite locally), httpx, BeautifulSoup. Dockerfile for Railway.
- `web/` Next.js (App Router), TypeScript strict, plain CSS tokens, hand-built SVG charts. For Vercel.
- Multi-tenant: email and password accounts (scrypt), hashed session tokens, every store scoped to its owner.
- Background work runs on a durable job queue kept in the database (`queue.py`): audits and crawls survive a deploy, failed jobs retry with backoff, an abandoned job is taken over after its lease. `CONVERTIQ_WORKER=embedded` (default) runs the worker as a thread in the API; set `off` on the API and run `python -m convertiq.worker` as its own service when load needs it. Design notes: `docs/adr/0001-queue-graph-crawl.md`.
- Store crawler (`crawl.py`, Phase 1 of `docs/MASTER_PLAN.md`): reads robots.txt first, waits between requests to the same host (`CONVERTIQ_CRAWL_DELAY`), reads the whole public catalog (Shopify products.json, WooCommerce Store API, schema.org fallback), collections and which product is in which collection, and saves them as tables (`store_products`, `store_collections`, `store_edges`). API: `POST/GET /v1/stores/{id}/crawl`, `/products`, `/collections`, `/profile`.
- Scaling to more than one API replica: set `CONVERTIQ_REDIS_URL` and rate limits plus live audit traces move to Redis, so every replica agrees. Without it everything stays in memory (one process). If Redis goes down the API keeps serving on per-process state. `GET /ready` is the load-balancer probe (database reachable, Redis state reported). Queue claims use compare-and-set, so many workers never run one job twice. Load test: `PYTHONPATH=src:. python scripts/loadtest.py --stores 50 --workers 1 4`.
- Safety: SSRF-safe fetcher (public addresses only, redirects re-checked, size and time caps), rate limits, idempotent event ingestion, CORS open only on the public snippet endpoints.

Next steps, measured latency findings and the feature roadmap: `docs/IMPROVEMENT_SPEC.md`.

## Agent harness
The model is never trusted with a number, a link or a write. Every agent in ConvertIQ runs inside the same kind of harness: code decides what the model may see and do, and code checks what comes back.

| Agent | What it does | Where |
|---|---|---|
| Audit agent | Plans from the audit facts, reads same-store product pages, drafts recommendations | `agent.py` |
| Ask agent (voice and text) | Answers questions about the stored scan | `ask.py`, `ask_api.py` |
| Team briefing (tour narrator) | Turns the specialist reports into spoken lines | `briefing.py`, `walkthrough.py` |
| Helpers | Hindi translation and speech-to-text, one small call each | `ask.py`, `ask_api.py` |

What the harness contains:
1. **Router first.** Common questions never reach a model. A pattern router (English and Hindi) maps them to a database query and a template answer: 0 tokens, a few milliseconds. Only what it cannot place goes to the model.
2. **Tools are allow-listed and read-only.** The model can call `query_products`, `store_facts` and `opportunities` (Ask), or a same-store page reader behind an SSRF-safe fetcher (audit agent). There is no tool that changes a store, and tool results are trimmed (12 rows, no links or ids) before the model sees them.
3. **A bounded loop.** The model chooses tools, code executes them. Ask allows 3 tool rounds and a 300-token answer; the audit agent has a turn cap and at most 2 repair rounds. A loop that does not finish ends in a fallback, never in a hang.
4. **Verification in code.** The referee guard rejects any number in a model answer that is not in that question's tool results or the agent reports. Outcome promises ("will boost sales"), links and over-long lines are rejected; for the audit agent an unknown check id or a selector that reaches no visible element on the live page is rejected too. Failures are sent back to the model with the exact reason (audit agent) or replaced by the template text (Ask, tour).
5. **Reports from specialist agents.** The catalog reader, search auditor, conversion auditor, monitor and tracker each file a short report from stored data. The Ask "full report" and the tour narrator read these, so the voice speaks for the whole team. Real sales and traffic are reported only from tracked events with enough visitors.
6. **Cache and budgets.** Model answers are cached by (scan, question) and narrations by (scan, language), so the same question costs nothing until the next scan. Per-user rate limits, output caps, and every call metered from the tokens Google reports.
7. **Honest trace.** Each Ask answer shows which tools ran, how long it took and how many tokens (usually 0). The audit agent saves its step trace.
8. **Human in the loop.** Agents suggest; a person approves. Nothing is applied to a store by an agent.
9. **Offline eval harness.** A scripted fake model plays the ways a real one fails (invented numbers, bad selectors, outcome promises, malformed JSON, outages), plus router coverage and the tour narrator. `PYTHONPATH=src python -m evals.run` runs it with no key and it is part of `pytest`.

Not covered by the harness or its evals: how good a real model's wording is, and the quality of the neural Gemini voice. Those need a live key and a person listening.

## Run locally
```bash
cd backend && uv venv --python 3.12 .venv && uv pip install --python .venv/bin/python -e ".[dev]"
PYTHONPATH=src .venv/bin/python -m uvicorn --factory convertiq.api:create_app --port 8000
cd ../web && npm install && NEXT_PUBLIC_API_URL=http://localhost:8000 npm run dev
cd ../backend && .venv/bin/python -m pytest
```
Environment variables are listed in `.env.example`.

## Tested on live public stores
`backend/scripts/compat.py` runs the real audit on live stores and writes `results/compat.json`. Last run:

| Store | Platform found | Products read | Product pages checked | Result |
|---|---|---|---|---|
| allbirds.com | Shopify | 60 | 5 | Full audit |
| colourpop.com | Shopify | 60 | 5 | Full audit |
| harney.com | Shopify | 60 | 5 | Full audit |
| blendjet.com | Shopify | 25 | 5 | Full audit |
| gymshark.com | Shopify | 0 (product list disabled) | 5 | Full audit via sitemap |
| nutribullet.com | WooCommerce | 60 | 5 | Full audit |
| offermanwoodshop.com | WooCommerce | 53 | 5 | Full audit |
| bobbibrown.com | Not recognised | 0 | 5 | Full audit via sitemap |
| daelmans.com | WordPress, no store plugin found | 0 | 0 | Site-only (no score) |
| singer.com.au | Not recognised | 0 | 0 | Site-only (no score) |
| mightyape.co.nz | n/a | n/a | n/a | Blocked automated visitors (HTTP 403) |

So 8 of 11 stores gave a full audit, 2 gave a site-only result with the score withheld, and 1 blocked us. The snippet and connectors were not tested on third-party live stores, because that needs admin access to the store. They are tested against a local test store in a real browser (events arrive, the variant change is applied, counts and verdict update) and, for the connectors, against mocked platform responses.

## Evaluation
`python -m evals.run` (from `backend/`, with `PYTHONPATH=src`) scores the project and writes `backend/evals/results/latest.md`. It runs offline, with no API key, and is also part of `pytest`, so a worse audit rule or a weaker guard fails the build.
- **Audit accuracy against planted defects.** 24 synthetic stores x 3 product pages, features switched on or off independently of the audit code, so the right answer is known by construction. Currently 288 of 288 check outcomes match (perfect, which on fixtures I wrote myself shows the rules do what they say and catches regressions; it does not show the rules generalise). Breaking one rule on purpose drops precision, which is how I checked the harness can fail.
- **Agent guardrail scenarios.** A scripted model plays 12 ways a real model fails: an invented number (and one it fixes when told), a selector that does not exist (and one it fixes), a mobile-only element, an unknown check id, a read of another website, `<script>` in model-written HTML, a malformed answer, a provider outage. 12 of 12 hold. This tests the loop, not any model's wording.
- **Known limits are listed, not hidden.** A review widget from an unknown vendor, or a shipping line added by JavaScript, are missed by a static read; they are reported separately and never counted in the headline.
- **Not measured:** the quality or business impact of a real model's recommendations, which needs a live model and human judgement.

## Honest limits
- Scheduled reads and alerts need a running worker (embedded thread or `python -m convertiq.worker`). Alerts are shown in the app only; no email is sent. Rules, similarity and alert thresholds are tuned on planted and fixture stores, not measured on many real stores.
- Competitor comparison covers public catalog numbers only (product count, median price, share in stock) and is a rough guide.
- The audit reads public pages. It has no traffic or sales data and cannot say what an issue costs. The snippet provides that.
- Sites that block automated visitors or render products only with JavaScript give a thinner audit, and the result says what could not be read.
- A/B tests need real traffic. With little traffic the referee reports "keep running" instead of a winner, and it will not call a result early.
- Experiment changes are applied in the browser after page load, so a brief flash of the original is possible.
- The voice features were verified in a browser with scripted speech and a fake model, and with the browser voice. The neural Gemini voice, Hindi wording and the open-question loop have not been listened to or read with a real key in production. The tour shows the store's real page in a sandboxed, script-free frame fetched by the API (scripts removed); pages that only draw with JavaScript fall back to a screenshot (needs an optional headless browser, `CONVERTIQ_CAPTURE`) or to a drawing from the scanned data.
- Single-process in-memory rate limiting, which is right for one Railway service and not for many replicas.
- The AI agent only writes suggestions. Verdict text is still a template. The evaluation covers the audit rules and the agent's guardrails on synthetic stores; there is no eval yet of a real model's recommendation quality, and none of the referee on synthetic flawed experiments beyond its unit tests.
- The live step trace is held in memory by the API process while an audit runs (right for one Railway service, not for several replicas); the finished trace is saved with the audit.
- Some large retail sites (for example Nike, Bata, Zara) returned no products or pages to the audit when tested: they block automated visitors or render products only with JavaScript.
