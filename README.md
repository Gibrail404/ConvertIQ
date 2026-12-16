# ConvertIQ

**What can you tell a store owner when all you have is a public URL?** ConvertIQ reads a storefront the way a visitor and a search engine do, then reports only what it can prove: each finding links to the page it was seen on, and every number comes from code, never from a language model.

**Live:** [web app](https://convert-iq-six.vercel.app) · [API](https://convertiq-production.up.railway.app/health)

![A tour of the app on a live Shopify store (207 products read from its public catalog): the dashboard, the store overview, product cards with a hover detail card and one product opened, then Compare: ConvertIQ searches the web for stores like this one by itself, verifies each address, adds one with a click and shows the side-by-side numbers, then the ranked priorities](docs/figures/demo.gif)

## Why it exists
Most store tools need admin access or a tracking script before they say anything. Most of the time the owner, a prospect, or a competitor-watcher has neither. ConvertIQ starts from the one thing everybody has, the public storefront, and is strict about the line between what it **saw**, what it **estimates**, and what it **measured**.

## What you get from a public URL alone
| | What it does | How it is kept honest |
|---|---|---|
| **Storefront audit** | Reads the whole public catalog (Shopify `products.json`, WooCommerce Store API, schema.org fallback), collections and which product sits in which, then runs deterministic checks: prices, photos, description depth, titles, brand and type, stock, structured data, canonicals, headings, page status, shipping and returns pages, HTTPS, viewport, page weight. | Every finding carries the page it was seen on. A read that the store throttled (HTTP 429) is never reported as a broken page, and policy pages are looked for at their usual addresses before anyone is told they are missing. |
| **Storefront health** | One score from 0 to 100. | It counts how many of these public-page checks pass. It is **not** a sales or conversion number and the app says so next to it. |
| **Competitor discovery** | "Stores like yours": an AI web search (Gemini with Google Search, on the owner's own key) proposes competitors. | The model's list is never trusted. Code drops marketplaces, social sites and the store itself, then opens each home page and checks it looks like a real storefront. A store that blocks our server stays listed as *unchecked* instead of being silently lost. |
| **Compare** | Side by side with the stores you pick: catalog size, median price, share in stock, thin descriptions, photo coverage, plus a competitor **price benchmark** and **real-visitor speed** (Chrome UX Report field data via PageSpeed). | Public catalog facts only, read politely with robots.txt honoured, and only for stores the owner confirms. Different currencies and catalog sizes make the numbers a rough guide, and the page says so. |
| **Signals** | What changed on the public store between two reads: sold out, back in stock, price cuts and rises, new and removed products, trend lines. | Observed facts, not traffic. New and removed products are reported only when both reads completed. |
| **Spoken team briefing** | "Walk me through it" (it also opens by itself when a scan you are watching finishes): specialist agents (catalog reader, search auditor, conversion auditor, monitor) report in turn while a cursor goes to the problem on the store's real page. Names the actual products affected. | Built from stored findings with fixed templates. An optional narrator pass rewrites the wording in one call, and every line is checked in code: numbers must come from the reports, no promises about sales. English and Hindi. |
| **Ask** | Voice and text agent for one store: "which products are out of stock?", "what should I fix first?". Answers with the real product cards. | Common questions are answered by code with 0 model tokens. Open questions use a capped, read-only tool loop, and any number in the answer must appear in the data it read. |
| **Fix drafts** | Titles, meta descriptions, headings, canonicals, product structured data, AI-written descriptions. | A person edits and approves. ConvertIQ never changes a store, then re-reads the page to verify. |

<table>
<tr>
<td width="50%"><img src="docs/figures/overview.png" alt="Store overview: storefront health 94 of 100, products read, checks to improve, home page speed, and the three things to fix first"><br><sub><b>Overview.</b> Health score, what was read, what to fix first. The banner says plainly that no visits are tracked yet.</sub></td>
<td width="50%"><img src="docs/figures/compare.png" alt="Compare tab: Stores like yours, two competitor suggestions that passed the checks, each with a Compare button"><br><sub><b>Compare.</b> Competitor suggestions after the checks; the two shown here were verified to load and look like stores.</sub></td>
</tr>
<tr>
<td><img src="docs/figures/catalog.png" alt="Catalog cards with photos and a hover detail card"><br><sub><b>Catalog.</b> Only products with a photo are shown as cards; the table lists all.</sub></td>
<td><img src="docs/figures/pdp.png" alt="One product opened: photo and a five-point checklist for photos, description, price, stock and brand"><br><sub><b>One product.</b> Five basics, each with what is there and what to add.</sub></td>
</tr>
<tr>
<td colspan="2"><img src="docs/figures/collections.png" alt="Collections as cards with a mosaic of real product photos and counts"><br><sub><b>Collections.</b> Which collections are empty, thin or mostly sold out, with the real products in each.</sub></td>
</tr>
</table>

Screenshots are of a live Shopify store read through its public pages only, on a development copy of the app.

## Three levels of evidence
| Level | Meaning | Where it comes from |
|---|---|---|
| **Observed** | A fact read from a public page. | The crawl: prices, stock, photos, titles, policies, status codes. This is everything above. |
| **Estimated** | A figure with its assumptions listed. | Opportunity impact. The ranking formula is published (severity x breadth x confidence / effort) and the confidence values are judgement calls, not measurements. |
| **Measured** | A result from real visitors or a statistical test. | Only with an optional connection: the tracking snippet (visits, add to cart, purchase), Search Console (the owner connects it, read-only) or an A/B test judged by the referee. |

Nothing is labelled measured unless it came from one of those. Without them the app cannot say what an issue costs or whether a fix worked, and it does not pretend to.

## Optional, when the owner connects more
1. **Tracking snippet.** One script tag, with setup guides per platform (a Shopify custom pixel covers checkout) and a "check it is working" button that reports the events it has received.
2. **Search Console.** Read-only OAuth link for the verified owner of the property: clicks, impressions, queries.
3. **A/B tests on the live store.** Approved experiments apply a change in the browser. Visitors are bucketed deterministically and judged by a referee: sample ratio mismatch, enough visitors for the planned effect, confidence interval and p-value, then ship, keep running, stop, no difference or invalid.
4. **Read-only connectors.** Shopify Admin API and WooCommerce REST for recent orders and revenue; keys encrypted at rest and never returned.
5. **Your own Gemini key.** Powers competitor discovery, the audit agent and the narrator. Checked with Google, stored encrypted, never shown again. Without a key those parts are off and the code-only features keep working.

![The voice agent and the walkthrough on the same store: an Ask popup with language and voice choice, the orb listening and speaking, an answer with real product cards, then the briefing on the store's real page with a cursor that goes to each problem and the agents reporting in turn](docs/figures/voice.gif)

**Core rule:** the language model never computes or invents a number. Audit and statistics code produce every figure, verdict text is a template filled from those figures, and a guard rejects any number that does not trace back to them.

## Live
- Web app (Vercel): https://convert-iq-six.vercel.app
- API (Railway, PostgreSQL): https://convertiq-production.up.railway.app (`/health`, `/v1/meta`)
- Railway does not auto-deploy on push for this setup: change a variable or connect the GitHub App, then Deploy.

## Architecture
- `backend/` Python 3.12, FastAPI, SQLAlchemy (PostgreSQL in production, SQLite locally), httpx, BeautifulSoup. Dockerfile for Railway.
- `web/` Next.js (App Router), TypeScript strict, plain CSS tokens, hand-built SVG charts. For Vercel.
- Multi-tenant: email and password accounts (scrypt), hashed session tokens, every store scoped to its owner.
- Background work runs on a durable job queue kept in the database (`queue.py`): audits and crawls survive a deploy, failed jobs retry with backoff, an abandoned job is taken over after its lease. `CONVERTIQ_WORKER=embedded` (default) runs the worker as a thread in the API; set `off` on the API and run `python -m convertiq.worker` as its own service when load needs it. Design notes: `docs/adr/0001-queue-graph-crawl.md`.
- Store crawler (`crawl.py`): reads robots.txt first, waits between requests to the same host (`CONVERTIQ_CRAWL_DELAY`), reads the whole public catalog (Shopify products.json, WooCommerce Store API, schema.org fallback), collections and which product is in which collection, and saves them as tables (`store_products`, `store_collections`, `store_edges`). API: `POST/GET /v1/stores/{id}/crawl`, `/products`, `/collections`, `/profile`.
- Scaling to more than one API replica: set `CONVERTIQ_REDIS_URL` and rate limits plus live audit traces move to Redis, so every replica agrees. Without it everything stays in memory (one process). If Redis goes down the API keeps serving on per-process state. `GET /ready` is the load-balancer probe (database reachable, Redis state reported). Queue claims use compare-and-set, so many workers never run one job twice. Load test: `PYTHONPATH=src:. python scripts/loadtest.py --stores 50 --workers 1 4`.
- Safety: SSRF-safe fetcher (public addresses only, redirects re-checked, size and time caps), rate limits, idempotent event ingestion, CORS open only on the public snippet endpoints.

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
Environment variables are listed in `.env.example`. Search Console additionally needs `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` and `CONVERTIQ_WEB_URL` on the API.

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
- **No traffic or sales data from a public URL.** The audit cannot say what an issue costs, which fix will lift conversion, or how many people visit. Storefront health is a count of passed checks. The tracking snippet or Search Console supply real numbers once connected.
- **Competitor suggestions are AI-proposed.** Code checks that each one loads and looks like a store, but whether it truly competes with you is the owner's call. Compare and the price benchmark use public catalog facts that differ by currency, catalog size and how each store lists products. Rough guides, not a ranking.
- **Signals need two completed reads** and show observed changes, not demand.
- Rules, similarity and alert thresholds are tuned on planted and fixture stores and a handful of live ones, not measured across many real stores. There is no eval of how good a real model's recommendations or wording are.
- Sites that block automated visitors or render products only with JavaScript give a thinner audit, and the result says what could not be read. Some large retail sites (for example Nike, Bata, Zara) returned no products or pages when tested.
- A/B tests need real traffic. With little traffic the referee says "keep running" instead of naming a winner. Changes are applied after page load, so a brief flash of the original is possible.
- Scheduled reads and alerts need a running worker (embedded thread or `python -m convertiq.worker`). Alerts are shown in the app only; no email is sent.
- The voice features were verified in a browser with scripted speech, a fake model and the browser voice. The neural Gemini voice, Hindi wording, live competitor search and the open-question loop have not been listened to or read with a real key in production.
- The tour shows the store's real page in a sandboxed, script-free frame fetched by the API; pages that only draw with JavaScript fall back to a screenshot (optional headless browser, `CONVERTIQ_CAPTURE`) or to a drawing from the scanned data.
- Rate limiting and the live audit trace are in memory unless `CONVERTIQ_REDIS_URL` is set, which is right for one Railway service and not for many replicas.

Next steps, measured latency findings and the feature roadmap: `docs/IMPROVEMENT_SPEC.md`.
