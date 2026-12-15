# Voice walkthrough: cost and latency spec

Goal: the tour feels instant and costs as few model tokens as possible. Default cost is zero.

## Budget per tour

| Step | Model calls | Tokens | Latency | When |
|---|---|---|---|---|
| Build the script from stored findings | 0 | 0 | under 1 ms in code (measured p95 0.09 ms), one DB read | every time the user presses Walk me through it |
| Same scan again | 0 | 0 | one indexed lookup by content hash | repeat press, replay, reload |
| Optional wording pass (`?polish=true`) | **1 for the whole tour** | about 120 in, at most 320 out (hard cap), reported by Google and stored | background; the tour is playable before it finishes | once per content hash, never repeated, accepted or not |
| Browser voice | 0 | 0 | starts immediately | default |
| Neural voice, one sentence | 1 per new sentence | the text we wrote, at most 240 characters | one call, then cached by hash of voice and text for every user | only when the user chooses it and has their own key |
| Screenshots | 0 | 0 | background, max 4 pages, 15 s each | only on a server with a browser; reused for 24 h |

## What keeps it cheap

1. Template first. Each priority has a fixed sentence with numbers filled from stored counts, so the default tour needs no model.
2. One call, never per step. The wording pass sends all lines together and asks for all lines back.
3. Cheapest model: the user's configured model with the existing lite fallback. Output is capped at 320 tokens.
4. Cache by content hash. The hash covers script version, sentence templates, pages and roles, not timestamps. An unchanged scan returns the stored tour; a polish attempt is recorded so it is not retried.
5. Stale while revalidate. The template tour is returned at once; polish upgrades the stored lines in the background and shows on next play.
6. Audio cache is global and keyed by voice plus text, so a sentence like "Shipping and returns pages are missing." is synthesised once for everyone.
7. Rate limits: 40 voice requests per user per hour.
8. Everything is metered. Token counts come from Google's own replies and are stored on the tour (`ai`) and in the existing Gemini usage table. `estimate_polish` shows the expected cost before any call.

## Honesty checks (cost of being wrong is higher than tokens)

Each model line is accepted only if: every number is one of the stored facts, no outcome promise, no link, under 220 characters. A rejected line keeps its template text. A malformed reply or wrong line count changes nothing. "Sales dropped" is spoken only when tracked traffic has at least 200 visitors in both 14-day windows; otherwise the opening says the numbers come from the scan.

## Measured (offline, `python -m evals.run` section 9)

60 generated tours: 0 unmatched numbers, 0 outcome promises, 0 lines over the cap, p95 build 0.09 ms, 0 model calls by default, 1 call with polish, 4 of 4 hostile rewrites rejected.

## Not measured yet

Real Gemini latency and token counts for polish and neural voice need a live key. The text-to-speech model name is a setting (`CONVERTIQ_TTS_MODEL`) because model names change. Screenshot capture needs the optional browser service (`Dockerfile.capture`, `CONVERTIQ_CAPTURE=1`) and has not been run against a real store from this machine.

## Update: dynamic briefing, language and voice

* The tour is no longer fixed sentences when the owner has a Gemini key. The page asks for the tour with `polish=true`; the server builds the template tour at once (0 tokens, playable), then runs ONE narrator call in the background. The narrator receives every agent's report (catalog reader, conversion auditor, search auditor, monitor, tracker) and writes one line per step. Output cap 700 tokens, about 1,000 tokens in and 200 to 400 out for a typical tour.
* The result is stored per scan and per language, so the same scan in the same language never calls the model again. Switching to Hindi is one more call, then cached.
* Each line is checked in code: numbers must be in the step or in an agent report, no promise about sales or revenue (English and Hindi patterns), no links, length cap. A rejected line keeps its template text.
* Voice: Gemini speech with a female voice (Aoede by default), one call per sentence, cached by (voice, language, text). The player fetches the next sentence while the current one plays, so the gap between steps is near zero after the first.
* Ask in Hindi: the answer is built in English from data (0 tokens for common questions), then translated by one small call (about 150 tokens), kept only if every number survives, and cached by text. Without a key the English answer stays.
