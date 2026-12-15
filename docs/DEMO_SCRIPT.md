# ConvertIQ: walkthrough video script (about 5 minutes)

How to use: read the VOICE lines in your own natural way and change any word that feels strange to say. SCREEN lines tell you what to show. If a number on screen differs from what you say, say the number on screen.

Before you record:
1. Open https://convert-iq-six.vercel.app in a full-width browser and close other tabs.
2. Sign in with your own account (not the test account), and add your Gemini key in Settings first.
3. Add two or three real stores (for example allbirds.com and one Magento or WooCommerce store) and wait until their audits finish. Run the audit once more after saving the key, so the AI agent writes the recommendations.
4. Approve one recommendation so there is a draft test to show.

---

## 1. Intro (0:00 to 0:25). Screen: the sign-in page

VOICE:
"Hi, I'm Gibrail. This is ConvertIQ, a tool I built to find what is costing an online store sales, and then to prove the fix with a real A/B test. You paste a store link, and it does the rest. The one rule I kept: the AI never makes up a number."

SCREEN: let the platform logos scroll on the left, point at "Platforms we serve".

VOICE:
"It reads stores on Shopify, WooCommerce, Magento, Wix and many more. A store built from scratch is audited too."

## 2. Add a store (0:25 to 1:05). Screen: Stores

SCREEN: paste a store link, press "Audit this store".

VOICE:
"I paste a link. No install, no admin access. ConvertIQ reads only the public pages, one request at a time. It finds the platform, reads the product catalog, and checks real product pages: reviews, shipping and returns information, images, description depth, trust signals, stock and price clarity, speed and more. Each check is counted across the pages it actually read, so the score has a number behind it."

SCREEN: open the store, point at the score ring and the checks.

VOICE:
"Where something could not be read, it says so, instead of guessing."

## 3. The AI agent (1:05 to 1:50). Screen: Settings, then Recommendations

SCREEN: Settings, the Gemini API key card.

VOICE:
"The AI agent runs on my own Gemini key from Google AI Studio. Google checks the key when I save it. It is stored encrypted and never shown again. Without a key the agent is off and the built-in checks are used. This card shows what Google reported for my calls: tokens, last call, and any rate limit or daily quota with its reset time. Google gives no way to read a key's balance, so I do not show one or guess one."

SCREEN: Recommendations.

VOICE:
"After the audit the agent opens the product pages itself, reads them, and writes tests. Every number it quotes is checked against the audit. If it invents one, that suggestion is dropped."

## 4. Preview a change (1:50 to 2:50). Screen: Recommendations, Preview change. Take your time, this is the main demo.

SCREEN: press "Preview change" on a description or reviews recommendation. Switch Before, then After. Press "Go to the change".

VOICE:
"Here is what I like most. Before I approve anything, I can see it on the real page. Before is the store as it is. After shows the change, highlighted, and this button jumps straight to it. Nothing here touches the live store. It is a picture made on our server."

SCREEN: open one that says "example placement".

VOICE:
"When the agent could not give an exact change, the preview says it is an example placement, with placeholder wording. That kind never goes into a live test."

SCREEN: use the Brand filter.

VOICE:
"With many stores, I can filter recommendations, and experiments, by brand."

## 5. Approve and run a test (2:50 to 3:40). Screen: Recommendations, then the store page and Experiments

SCREEN: press Approve, open the draft test.

VOICE:
"Approving only creates a draft test. A human has to start it. The store's own snippet, one script tag, shows the change to half the visitors and counts add to cart and purchases for both groups. Visitors are split the same way every time, and counted once from their first exposure."

SCREEN: open a test with data, or the Experiments table.

VOICE:
"A referee judges the result. It checks the visitor split for errors, checks there are enough visitors for the effect I planned for, then gives a confidence interval and a p-value, and one decision: ship, keep running, stop, no difference, or invalid. With little traffic it says keep running. It will not call a winner early."

## 6. Dashboard (3:40 to 4:20). Screen: Dashboard

SCREEN: pick a store in the dropdown.

VOICE:
"The dashboard shows visitors, add to cart, conversion and revenue. These come only from the tracking snippet, so a store without the snippet shows dashes, not made-up zeros. The dropdown filters the whole dashboard to one store, and the table shows all stores side by side. I should only install the snippet on stores I have access to."

## 7. Honest limits and close (4:20 to 5:00). Screen: the README, "Honest limits"

VOICE:
"I tested the audit on eleven live stores. Eight gave a full audit, two gave a site-only result, and one blocked automated visitors. Some large sites show no products to the audit because they render with JavaScript. The audit reads public pages, so it cannot say what an issue costs. The snippet gives real numbers, and A/B tests need real traffic.

The AI writes suggestions, code does every number, and a human approves every test. Thanks for watching."

---

Keep ready: `README.md` (compatibility table and honest limits), `backend/tests` (29 tests) for "how do you know it works".
