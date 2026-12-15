# Voice walkthrough: full plan

Goal: a founder presses **Walk me through my store**. A voice explains, page by page, what is hurting sales, while an animated tour points at the exact spot. Every sentence comes from a scan finding or a measured number. Nothing is invented.

## 1. What the user sees

1. Button on Priorities and Overview: **Walk me through it** (about 90 seconds).
2. Full-screen stage. Left: the store page. Right: transcript with the current line highlighted. Bottom: play/pause, skip step, speed, captions on/off, "Open this fix".
3. Per step: page loads, camera glides to the problem, a ring or arrow draws around it, a voice says one or two sentences, a chip shows the impact ("Why it matters"), and a button offers **Draft the fix**.
4. End card: top 3 fixes, estimated effort, buttons **Approve drafts** and **Rescan later**.
5. If tracking is installed, the opening line uses real numbers ("add-to-cart rate fell from 6.1% to 4.3% over 14 days"). If not, it says "from the scan" and never claims a sales drop.

## 2. The hard question: how to show the store

| Option | Pro | Con | Verdict |
|---|---|---|---|
| iframe of the live store | cheap | most stores send X-Frame-Options, cannot highlight inside | no |
| Headless browser screenshots + element boxes | real pixels, real positions | needs Chromium on the server, slower, cost | **yes, main path** |
| Redrawn wireframe from scan data | no browser, instant | not the real store | fallback and demo mode |

Decision: a **capture worker** (Playwright, separate Railway service) loads each page at desktop and mobile size, stores one screenshot per page and the bounding box of each target element. The player animates over those images (pan, zoom, ring). Fallback to wireframe when capture fails or the store blocks bots. Respect robots.txt and the existing polite request budget; no login-only pages.

## 3. Architecture

```
scan findings + opportunities  --->  Script builder  --->  Script (JSON steps)
store pages  --->  Capture worker  --->  screenshots + element boxes
Script + captures  --->  TTS  --->  audio per step (cached)
Player (web)  <---  /v1/stores/{id}/walkthrough
```

New backend pieces (new tables only, never new columns on existing ones):
- `Walkthrough(id, store_id, run_id, status, created)`
- `WalkthroughStep(id, walkthrough_id, order, page_url, target_selector, box_json, finding_ref, say, why, fix_ref, audio_key, screenshot_key)`
- `PageCapture(id, run_id, url, viewport, image_key, elements_json)`

Endpoints:
- `POST /v1/stores/{id}/walkthrough` build or rebuild (background job, same worker as crawl)
- `GET /v1/stores/{id}/walkthrough` steps with signed image and audio URLs
- `GET .../walkthrough/{step}/audio` cached mp3

Storage: images and audio in object storage (Railway volume or S3-compatible), keyed by hash, so a rescan with no change reuses them.

## 4. Script builder (the honesty layer)

1. Pick the top 3 to 5 ranked opportunities that have a visible location (product page, collection, home, cart). Skip those with none.
2. For each, take the evidence fields already stored (rule, entity, numbers).
3. Template first: a fixed sentence per rule id with slots filled from evidence ("Your add to cart button sits {px}px below the fold on mobile").
4. Optional Gemini pass only to smooth wording. Then a **checker** verifies every number in the output appears in the evidence; if not, fall back to the template. Same pattern as the existing AI text checks.
5. Banned: sales-drop claims without tracked data, revenue promises, causes the scan cannot see.

## 5. Voice

- v1: browser `speechSynthesis` (free, no keys, works offline). Good enough to ship.
- v2: pre-rendered neural voice (Gemini TTS or ElevenLabs) stored as mp3 per step, chosen in Settings, user's own key, with a clear "AI voice" label.
- Captions always on by default; the tour must work muted.
- Languages: English first; Hinglish and Hindi voice as a later option.

## 6. Animation spec (Framer-free, CSS + Web Animations)

- Camera: scale and translate the screenshot to the target box over 900 ms, ease-out.
- Spotlight: dim everything except the box (clip-path), pulsing ring.
- Hand-drawn arrow and note reuse the existing anatomy style.
- Scanline sweep on page change, progress dots per step, count-up on any metric.
- `prefers-reduced-motion`: cuts instead of glides, no pulses.

## 7. Phases

| Phase | Scope | Done when |
|---|---|---|
| W1 | Script builder, templates, checker, tests | every number in a script traces to evidence; evals section added |
| W2 | Player with wireframe fallback + browser voice | works on the fixture store end to end, muted and unmuted |
| W3 | Capture worker (Playwright) + element boxes, storage | real screenshots with correct boxes on 3 real public stores |
| W4 | Tracked-numbers opening, "Draft the fix" and "Approve" hooks inside the tour | tour can start a fix draft and return |
| W5 | Neural voice, caching, share link (read-only, expires) | share link plays without login, no private data |

Each phase: tests, evals, CI green, deploy, verify on live, commit with owner as sole author.

## 8. Risks

- **Chromium on Railway:** memory and image size. Mitigation: separate service, one capture at a time, 20 s page cap.
- **Bot blocking:** many stores block headless browsers. Mitigation: wireframe fallback, say so in the tour.
- **Wrong box:** element not found. Mitigation: only highlight when selector matched exactly one visible element; otherwise show the whole page with a caption.
- **Trust:** a voice sounds more certain than text. Mitigation: every step shows its evidence chip and a "How we know" link.
- **Cost:** TTS per step. Mitigation: cache by text hash, v1 uses free browser voice.
- **Privacy:** screenshots are of public pages only; share links expire; no Helium internals anywhere.

## 9. What I need from you

1. OK to add a second Railway service for capture (small extra cost).
2. Voice for v2: Gemini TTS (same key as the AI agent) or ElevenLabs.
3. The reel caption or any reference, if you want the tour to match a specific style.
