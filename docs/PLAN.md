# ConvertIQ: production plan (v2, live stores)

## What changed from v1
v1 was a synthetic-data portfolio demo. v2 is a real multi-tenant product: anyone signs up, adds a store URL (Shopify, WooCommerce, or any other site), and gets value on day one. Synthetic data stays only as a clearly labelled demo workspace and for the evaluation suite.

## Product
ConvertIQ is a conversion intelligence and experimentation service for online stores. It looks at a store, finds why products convert badly, proposes tests, waits for a human yes, runs the test on the live store, judges it with real statistics, and explains the result in plain words.

Core rule, unchanged: the language model never computes or invents a number. Stats and audit code produce every figure. A Guard rejects any text whose numbers do not trace to that output.

## Three ways a store connects (all three are built)
1. **URL audit, no install.** Paste any store URL. The backend detects the platform, reads the public catalog and product pages, and scores them with deterministic checks (content depth, images, price clarity, reviews and rating markup, shipping and returns information, trust signals, stock, variants, mobile viewport, structured data, page weight). Works on any public store immediately. It has no traffic numbers and says so.
2. **Tracking snippet.** One script tag served by ConvertIQ. It auto-detects Shopify and WooCommerce events (product view, add to cart, checkout, purchase) and also exposes a manual API for custom sites. This is what gives real funnel data and lets ConvertIQ run real A/B tests on the live store (text, style, hide/show changes applied in the browser, bucketing by hashed visitor id, no cookies beyond a first-party id).
3. **Platform connectors, read only.** Shopify Admin API (custom app token) and WooCommerce REST (consumer key and secret) import products and recent orders for baseline conversion and revenue. Credentials are stored encrypted (Fernet) and never returned by the API.

## Honest limits (shown in the UI and README)
- URL audit works on public pages. Sites behind bot protection or that render everything in JavaScript give a thinner audit, and the result says what could not be read.
- No claim of "works on every store" without testing. A per-platform compatibility table lists what was actually tested on live public stores and what was tested only against recorded fixtures.
- Snippet and connector paths need store access. Without admin access to a store they are tested against a local test store and mocked platform APIs, and the README says so.
- Experiments need real traffic. With little traffic the referee reports "underpowered" instead of a winner.
- Nothing is changed on a store without an explicit approval click, and the snippet only applies changes for approved running experiments.

## Architecture
- **Backend:** Python 3.12, FastAPI, Pydantic, SQLAlchemy 2 (Postgres in production on Railway, SQLite locally), httpx, BeautifulSoup. Deployed on Railway (Dockerfile, reads PORT).
- **Frontend:** Next.js (App Router), TypeScript strict, plain CSS design tokens (same system as SafePay Command, so it ships fast and consistent), hand-built SVG charts, lucide icons. Deployed on Vercel. Talks to the API with the user session token (multi-tenant), CORS locked to the Vercel origin.
- **Auth:** email and password (scrypt), session tokens stored hashed, workspace per user, per-store public key for the snippet (collect endpoint only).
- **Safety:** SSRF guard on every fetch (http/https only, resolve then block private, loopback, link-local and metadata IPs, redirect re-check, size and time caps, polite user agent, robots.txt honoured for crawling beyond the given page). Rate limits per IP and per workspace. Event ingestion is idempotent by event id and validated.
- **LLM:** Gemini via API key (env), provider interface, response cache, daily budget, schema-validated JSON, rule-based fallback always available, Guard on every number. LLM is optional: the product works without it.

## Backend modules (`backend/src/convertiq/`)
`stats` (done, verified against scipy), `assign`, `referee` (SRM, early stopping, power, segment reversal, decision), `safefetch` (SSRF-safe HTTP), `platform` (detect Shopify, WooCommerce, BigCommerce, Magento, Wix, Squarespace, generic), `catalog` (products from Shopify products.json, Woo Store API, JSON-LD, sitemap fallback), `audit` (checks and score), `connectors` (shopify, woocommerce), `diagnose` (funnel leaks from events, peer comparison), `narrate` and `guard`, `llm`, `db` (models), `auth`, `api`, `evals`, `synth` (demo workspace and eval suite).

## API (`/v1`)
Auth: `POST /auth/signup`, `/auth/login`, `/auth/logout`, `GET /me`. Stores: `POST /stores` (url), `GET /stores`, `GET /stores/{id}`, `POST /stores/{id}/audit` (re-run), `GET /stores/{id}/audit`, `POST /stores/{id}/connect/shopify|woocommerce`, `GET /stores/{id}/snippet`. Public: `GET /snippet.js`, `POST /collect`, `GET /assign` (store public key). Insights: `GET /overview`, `GET /stores/{id}/insights`. Experiments: `POST/GET /experiments`, `/experiments/{id}`, `/approve`, `/pause`, `/verdict`. Recommendations: `GET /recommendations`, `POST /recommendations/{id}/approve|reject`. `POST /demo/seed`, `GET /evals/latest`, `GET /health`, `GET /meta`.

## Frontend pages
Sidebar shell like SafePay Command, with logo and favicon. Pages: Dashboard (KPI cards, active experiment, top issues, experiments table), Stores (add URL, platform badge, audit score, connect options, snippet install with copy button and live "snippet detected" status), Store audit detail (score ring, checks by severity, product table, evidence), Experiments (list, detail with design, live counts, referee checks, verdict with Guard badge), Recommendations (approve/reject), Evaluation (labelled synthetic), Settings. Every page has loading skeletons, empty states with a next action, error states, mobile layout, dark and light themes. Reference mockup is for structure and feel only.

## Phases (each ends runnable and tested)
- **P1 Backend core:** project, db, auth, safefetch, platform detect, catalog, audit, stats, referee, tests. 
- **P2 Collection and experiments:** snippet, collect, assign, experiments API, verdict, approvals, tests.
- **P3 Frontend:** shell, auth screens, Stores, Audit, Dashboard, Experiments, Recommendations.
- **P4 Connectors and LLM:** Shopify and Woo connectors with mocked tests, Gemini narrative with Guard and FakeLLM tests.
- **P5 Live verification and deploy:** run the audit against real public Shopify and WooCommerce stores, record results and failures in a compatibility table; Dockerfile, Railway Postgres, Vercel; smoke test the live URLs.
- **P6 Evals and README** with measured numbers and honest limits.

## Verification
pytest green (stats vs scipy, referee on planted flaws, Guard mutation check, SSRF blocks, audit on saved HTML fixtures, collect idempotency, auth and tenant isolation). Run the real audit on live stores. Click through the UI in the browser pane (desktop, mobile, dark). Smoke test the deployed API and web. Secrets in git-ignored env only; grep before any push.

## Constraints that still apply
Personal account Gibrail404 only, never gibrail200. No Claude co-author trailer. No Helium code, data or names. No "customers" or "in production use" claims until true. Resume lists ConvertIQ only when built and tested.
