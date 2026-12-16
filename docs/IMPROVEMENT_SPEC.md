# What ConvertIQ needs next

Written after measuring the app, not from memory. Numbers marked "measured" were taken on 2026-12-16 against the production API and a local production build (a live Shopify store, 207 products).

## 1. The gap behind "no tracked visits yet"

The voice briefing says: the catalog reader scanned 207 products in 78 collections, and the tracker has nothing. That is the product's central gap, not a wording problem.

* The scan can say what is wrong (no shipping page, thin titles, possible duplicates). It cannot say **what it costs**, **whether a fix worked**, or **what changed this week**, because there is no traffic or sales data.
* Today real numbers come only from the snippet (one script line in the theme) or an admin-key connector. Both need work from the owner before they see any value, so most stores stay at "nothing tracked".

What closes it, in order of effort:

| # | Idea | Why it matters | Effort |
|---|---|---|---|
| 1 | **Guided "turn on tracking" in the app**: one card with the snippet, a "check it is working" button that listens for the first event live, and a Shopify-specific path (theme app embed or custom pixel) | Shortens the longest step in time-to-value | S |
| 2 | **Read-only Shopify and WooCommerce analytics without the snippet**: orders, revenue and add-to-cart from the platform API (connector code exists; needs a guided OAuth-style setup instead of pasting keys) | Real numbers on day one | M |
| 3 | **Google Search Console and GA4 read connection** | Search clicks, queries and pages per product with no theme change | M |
| 4 | **Impact in money, labelled by source**: observed (tracked), estimated (assumptions shown), measured (A/B). Already in the model; the UI must show which one each number is | Turns a to-do list into a ranked business case | S |
| 5 | **Benchmarks**: how this store compares with stores of the same platform and size, from our own scans (opt-in, aggregated) | Gives a meaning to "score 23" without traffic | M |

Until tracking exists the product should say so once, clearly, and spend the briefing on what it does know. The tracker report already does this; the empty state in the Overview should too.

## 2. Latency and the "I click and nothing happens" problem

### What was measured

* **Every API call is slow, before any code runs.** `GET /health` on production: about 0.49 s time-to-first-byte (connection 0.08 s, TLS 0.17 s, the rest waiting). The same endpoint locally: 2 ms. The Railway edge is in Singapore (`x-railway-edge: sin1`); the service region itself is not visible from outside and should be checked in Railway settings. A request that costs 2 ms of work costs about half a second on the wire.
* **One page costs many requests.** Opening a store overview makes 11 API calls, the catalog 9, priorities 7. Clicking through 18 store tabs made **128 API calls**, including **36 calls to `/v1/usage`**, 22 to the store, 20 to crawl status and 20 to alerts. At half a second each that is the lag.
* **No client cache.** `useApi` in `web/lib/api.ts` fetches on every mount, resets `loading` to true and shows a skeleton, with no sharing between components and no "show the last value while refreshing". Every tab switch therefore waits for the network again, even for data that changed seconds ago.
* **No response compression.** The API has no gzip middleware. The catalog and product endpoints send full JSON.
* **Bundle size is moderate, not the problem.** Largest chunks: 230 kB, 166 kB, 113 kB, CSS 90 kB (before compression). Local page loads were 0.6 to 0.8 s with no long main-thread tasks, so the lag is waiting, not rendering.
* **Background work shares the process.** The scan worker runs as a thread inside the API (`CONVERTIQ_WORKER=embedded`). While a scan runs the API answers more slowly.

### Fix plan

P0, do first (each is small):
1. **One shared client cache with stale-while-revalidate** (`useApi` backed by a keyed store, 30 s fresh, 5 min stale, in-flight de-duplication, mutations invalidate by key). Tab switches show data instantly and refresh quietly. Fixes most of the felt lag.
2. **One call per page, not seven.** Add `GET /v1/stores/{id}/summary` returning store, crawl status, unread alert count and usage flag together, used by the layout. Layout currently asks four things separately.
3. **Move the API next to the users** (Railway region Singapore or Mumbai, same as the database) and confirm Postgres is in the same region. Expect the 0.49 s floor to drop towards 0.1 s.
4. **Gzip** (`GZipMiddleware`, minimum size 1 kB). Cache headers (`ETag`) on read-only lists.
5. **Optimistic buttons.** Every action button disables itself on click and shows a spinner at once, so repeated clicks cannot queue duplicate requests (approve, reject, scan, rescan).

P1:
6. Prefetch the next likely route data on hover of a store tab.
7. Run the worker as its own Railway service (`python -m convertiq.worker`) so scans never slow the API.
8. Server-side pagination everywhere a list can pass 50 rows; virtualised table for the catalog.
9. Request timing log with a p50/p95 per endpoint, and a budget test in CI: no endpoint over 300 ms at 50 stores locally.

Targets: tab switch under 100 ms to first paint with cached data; first load of any store page under 1.2 s from India; p95 API under 250 ms.

### Done so far

* Shared client cache (stale-while-revalidate, shared in-flight requests) in `useApi`, hover prefetch on store tabs, gzip on the API.
* Not done: `/summary` endpoint (the store layout stays mounted between tabs, so page-level hooks caused the repeat calls), Railway region (owner's setting), worker as its own service.

### Tracking setup, done

* `POST /v1/stores/{id}/snippet/check` opens the store's home page and looks for its own key; Setup has a "Check it is working" button; the Overview shows a one-line prompt until a visit or a connector exists.
* Search Console (read only): sign-in with Google, encrypted refresh token, 28-day clicks, impressions, position and top queries on the Setup page. It needs `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET` (a Google Cloud OAuth client with redirect `<API>/v1/google/callback`, scope `webmasters.readonly`) and `CONVERTIQ_WEB_URL`. Tested with Google faked, never against real Google.
* Still open: GA4 read connection, platform analytics without the snippet, a Shopify theme app embed.

## 3. The walkthrough must show the real store page

The tour used a drawing or, where a browser was installed, a screenshot. The owner wants the real page, with the cursor moving over it.

Built now, without a browser service: the API fetches the store's public page (public addresses only, robots.txt respected), strips scripts, frames and event handlers, points links at the store so its own CSS and photos load, hides popups, and the app shows it in a sandboxed, script-free frame. The frame scrolls to the problem like a screen recording, finds the element in the real page, and the ring and cursor go to it. Order of preference: live page, then screenshot, then data-drawn page.

Known limits (honest): a theme that draws everything with JavaScript comes back nearly empty and falls back; pages behind a login or bot wall fall back; fonts that the store restricts may differ. A real headless browser still gives the most faithful pictures and mobile views (needs Chromium on a server; the capture code exists).

Next for this feature: mobile frame, scroll through several elements on one page, highlight the actual failing text (for example the missing title), and a "pause and try it" mode.

## 4. Product improvements that are missing

* **Apply fixes with approval.** Today fixes are drafts to copy. Shopify write-back (metafields, product titles and descriptions, redirects) behind an approval and an undo is the step that turns advice into outcomes and into something worth paying for.
* **Speed and Core Web Vitals** from the public PageSpeed API, per template (home, collection, product), shown with the other findings.
* **Mobile audit.** Most store traffic is mobile; the scan looks at desktop HTML.
* **Alerts that leave the app.** Email or WhatsApp digest ("3 things changed this week"). Alerts exist but only inside the app.
* **Accounts and teams.** Invite a teammate, read-only roles, an agency view across many stores.
* **Billing and plans** if this becomes a product: limits per plan on stores and AI calls.
* **Reliability:** error tracking (Sentry), uptime checks, and a status line in the app when a scan source blocks us (for example "this store blocks automated visitors").

## 5. New features that build on what already exists

1. **Weekly voice briefing.** The team of agents already reports from stored data. Schedule it: every Monday the owner gets a 60-second audio and a short text, in English or Hindi, with what changed since last week. Reuses the narrator, the cache and the voice.
2. **Ask that can act, with permission.** "Fix the titles on the 12 products without one" produces a reviewed draft set the owner approves in one screen. The agent never writes without a yes.
3. **Product-level coach.** Open a product, ask "why is this not selling?", get an answer from its facts (photos, words, price against the collection, stock history) and the tracker if present.
4. **Competitor watch in the briefing.** The competitor comparison exists; let the monitor agent mention "a competitor dropped prices on 14 products this week".
5. **Catalog health score per collection** with a one-click "show me the worst five" in the Ask panel.
6. **Experiment suggestions from the agents' reports**, ranked, with expected sample size, started from the walkthrough ("test this fix").
7. **Share a briefing with a client**: public read-only link with the real-page tour (exists in a basic form; add branding and expiry controls).

### Weekly briefing, first version done

* `GET /v1/stores/{id}/briefing/weekly?lang=en|hi` and a "This week" card with a play button on the Overview: score change since the previous read (about a week back if one exists), things fixed, alerts, open tasks and the top priority. Built from stored scans, no model call; spoken with the neural voice (cached by text) or the browser voice.
* Not yet: sending it by email or WhatsApp (needs a mail provider), and a scheduled push. The Monitor schedule already re-scans weekly, so the card refreshes on its own.

### Compare and per-platform tracking, done

* Compare tab: your store next to up to 5 competitors (public catalog facts, owner consent): products, median price, in stock, thin descriptions, few images, main photo, description length, with plain gap sentences. Numbers come from stored reads only.
* Setup: guides for Shopify (custom pixel, includes checkout), WooCommerce, BigCommerce, Wix/Squarespace and custom sites. "Check it is working" now also shows which events arrived (visits, add to cart, purchases). The Shopify pixel code is written to Shopify's documented customer-events API but has not been run on a live Shopify store yet.

### Signals (works on a public URL), done

* `GET /v1/stores/{id}/signals`: compares the last two reads of a store: price cuts and rises (1% or more), sold out, back in stock, new and removed products, plus a trend of product count, in-stock share and median price. New and removed products are reported only when both reads were complete. No model call, no new fetch.
* It shows observed facts, never visits or sales. Competitors still keep summary numbers only (see Compare).

## 6. Suggested order

1. Client cache, summary endpoint, gzip, region move (days, biggest felt improvement).
2. Guided tracking setup and a platform-analytics read connection (closes the "no tracked visits" gap).
3. Real-page tour polish and mobile.
4. Shopify write-back with approval.
5. Weekly voice briefing and email digest.

## 7. How we will know

* Per-endpoint p50 and p95 in CI and in production.
* Share of new stores that reach "first real visit tracked" within 24 hours.
* Share of stores that open a briefing in week two.
* Fixes applied per store per month, and for A/B tests, measured verdicts.
