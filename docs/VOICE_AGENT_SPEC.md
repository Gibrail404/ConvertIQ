# Ask: the voice agent for your store

Say or type a question about your store ("which products are out of stock?", "what should I fix first?", "what is my cheapest product?"). It answers from your stored scan data, says the answer aloud, shows the products, and gives the fix. An orb on the side shows when it is listening, thinking and speaking.

## What makes it advanced and still cheap

Two paths, chosen in code, not by the model.

1. **Router path (0 tokens, about 20 ms).** Common questions are matched to an intent plus filters, run as a database query, and answered from templates filled with the real rows. Covers sold out, no price, thin descriptions, few photos, counts, cheapest and priciest, brands, collections, priorities, score, alerts, tracked traffic, a named product, and follow-ups such as "how do I fix them?".
2. **Model path (only when the router cannot place the question).** Gemini function calling over read-only tools on stored data. Budget per question: at most 3 tool rounds, tool results capped at 12 rows and trimmed fields, system prompt about 150 tokens, output at most 300 tokens. Needs the user's own key; without one the agent says what it can answer.

Cache: model answers are stored by hash of (scan run, normalised question) so asking again costs 0 tokens until the next scan. Router answers are cheap enough not to cache.

## Cost and latency budget

| Path | Model calls | Tokens (typical) | Server time |
|---|---|---|---|
| Router | 0 | 0 | under 50 ms |
| Cache hit | 0 | 0 | under 30 ms |
| Model, simple | 2 (ask tools, then answer) | about 1,200 in, 150 out | 1.5 to 3 s |
| Model, hard cap | 4 | about 3,000 in, 300 out | under 8 s then falls back |
| Browser voice (listen and speak) | 0 | 0 | starts at once |
| Neural voice | 1 TTS call per new answer, cached by text | text length | optional |

Limits: 30 model questions per user per hour, 120 router questions per hour. Every model call is metered into the existing Gemini usage table with the tokens Google reports; each answer reports its own `ai` usage.

## Safety and honesty

* Read-only. No tool changes the store or the data.
* Every number in a model answer must appear in the tool results of that question (the same guard used everywhere). A failing answer is replaced by a plain data summary.
* No promises about sales or revenue. No links except pages of the store that came from tool results.
* Sales and traffic are reported only from tracked events, and only with enough visitors; otherwise the agent says tracking is not installed.
* Scoped to the signed-in owner's store. Questions are not sent anywhere except, on the model path, the user's own Gemini key. Only trimmed rows go to the model, never keys or private settings.

## Voice and orb

* Listening uses the browser's speech recognition (free). Unsupported browsers get a text box with the same flow.
* Speaking uses the browser voice by default; the optional neural voice reuses the cached audio service.
* The orb is drawn on a canvas: idle (slow breathing), listening (reacts to the microphone level when allowed), thinking (swirl), speaking (pulses with the words). Reduced motion turns it into a still glow.

## Answer shape

`{ id, answer, say, cards: [{type: "products", items: [...]}], actions: [{label, href}], source: "rules" | "ai" | "cache" | "fallback", intent, tools: [{name, args}], ai: {calls, prompt_tokens, output_tokens}, ms }`

`tools` is what really ran, shown under the answer as "How I got this".

## Not in this version

No actions that change the store (say "fix it" and you get the draft link, you approve). No memory across sessions beyond the last intent. No streaming of partial answers; the orb shows the thinking state until the answer arrives.

## Update: language, team report, voice popup

* Clicking Ask or Walk me through it opens a popup: language (English or Hindi) and a Gemini female voice (Aoede, Kore, Leda, Zephyr). The choice is remembered.
* New intent `report` ("give me the full report", "रिपोर्ट सुनाओ"): collects the specialist agents' reports (catalog reader, conversion auditor, monitor, tracker) from stored data, 0 tokens.
* Hindi questions are routed by Devanagari patterns, so they cost 0 tokens too. Hindi answers: built in English from data, then one small translation call, kept only if every number survives, cached by text.
* The answer cache key keeps Devanagari, so two different Hindi questions never share an entry.
