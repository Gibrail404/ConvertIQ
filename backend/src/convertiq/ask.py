"""Ask: answer questions about a store from stored scan data.

Two paths, chosen in code (see docs/VOICE_AGENT_SPEC.md):
  1. router: the question is matched to an intent plus filters, run as a database query and answered from templates. 0 model tokens.
  2. model: only when the router cannot place the question. Gemini function calling over the same read-only queries, with hard caps
     (3 tool rounds, 12 rows per result, 300 output tokens). Every number in the answer must be in that question's tool results.
Nothing here writes to the store or its data.
"""
from __future__ import annotations

import hashlib
import json
import re
from typing import Any, Callable

from sqlalchemy import func, select

from . import referee
from .db import Alert, Opportunity, StoreCollection, StoreProduct

LLM = Callable[[list[dict[str, Any]], Any, str], dict[str, Any]]
MAX_ROWS = 12
MAX_ROUNDS = 3
MAX_OUTPUT_TOKENS = 300
SYSTEM = ("You answer a store owner's question using ONLY the tools provided, which read stored scan data. Call a tool when you need facts; never guess. "
          "Reply in plain text, under 60 words, spoken style, no markdown. Use only numbers that appear in tool results. Do not promise sales, revenue or traffic gains. "
          "If the data cannot answer, say so briefly and say what you can answer.")

ISSUES = {"out_of_stock": "sold out", "no_price": "without a price", "thin_description": "with a thin description", "few_images": "with fewer than 3 photos"}
SOLUTION = {
    "out_of_stock": "Restock the ones that sell. Hide or redirect the ones that will not return, so visitors do not land on dead ends.",
    "no_price": "Open each one in your store admin and set the price. A product without a price cannot be bought.",
    "thin_description": "Write at least 30 words for each: what it is, the material, the size, and who it is for.",
    "few_images": "Add at least 3 photos each: front, a close detail, and the product in use.",
}
OPP_FOR = {"out_of_stock": "stock", "no_price": "prices", "thin_description": "descriptions", "few_images": "images"}


def norm(q: str) -> str:
    """Lower case, punctuation gone, Devanagari kept (a Hindi question must not collapse to an empty key)."""
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9\s\u0900-\u097f]", " ", q.lower())).strip()


def cache_key(run_id: str, q: str) -> str:
    return hashlib.sha256(f"{run_id}\n{norm(q)}".encode()).hexdigest()


# ---------- data access (read only) ----------
def issues_of(p: StoreProduct) -> list[str]:
    out = []
    if p.price is None:
        out.append("no_price")
    if p.description_words < 30:
        out.append("thin_description")
    if p.images < 3:
        out.append("few_images")
    if p.in_stock is False:
        out.append("out_of_stock")
    return out


def prod_out(p: StoreProduct) -> dict[str, Any]:
    return {"id": p.id, "title": p.title, "url": p.url, "price": p.price, "currency": p.currency, "in_stock": p.in_stock, "images": p.images, "image": p.image, "variants": p.variants,
            "description_words": p.description_words, "vendor": p.vendor, "product_type": p.product_type, "issues": issues_of(p)}


def _cond(run_id: str, issue: str, search: str) -> list[Any]:
    c: list[Any] = [StoreProduct.run_id == run_id]
    if issue == "no_price":
        c.append(StoreProduct.price.is_(None))
    elif issue == "thin_description":
        c.append(StoreProduct.description_words < 30)
    elif issue == "few_images":
        c.append(StoreProduct.images < 3)
    elif issue == "out_of_stock":
        c.append(StoreProduct.in_stock.is_(False))
    if search:
        c.append(StoreProduct.title.ilike(f"%{search[:80]}%"))
    return c


ORDERS = {"title": lambda: StoreProduct.title.asc(), "price_low": lambda: StoreProduct.price.asc().nullslast(), "price_high": lambda: StoreProduct.price.desc().nullslast(),
          "words": lambda: StoreProduct.description_words.asc()}


def query_products(s, run_id: str, issue: str = "", search: str = "", sort: str = "title", limit: int = 8) -> dict[str, Any]:
    cond = _cond(run_id, issue if issue in ISSUES else "", search.strip())
    total = s.scalar(select(func.count()).select_from(StoreProduct).where(*cond)) or 0
    order = ORDERS.get(sort, ORDERS["title"])()
    rows = s.scalars(select(StoreProduct).where(*cond).order_by(order, StoreProduct.id).limit(max(1, min(limit, MAX_ROWS)))).all()
    return {"total_matching": total, "returned": len(rows), "products": [prod_out(p) for p in rows]}


def store_facts(s, run_id: str) -> dict[str, Any]:
    base = StoreProduct.run_id == run_id
    n = lambda *c: s.scalar(select(func.count()).select_from(StoreProduct).where(base, *c)) or 0   # noqa: E731
    priced = s.execute(select(func.min(StoreProduct.price), func.max(StoreProduct.price)).where(base, StoreProduct.price.is_not(None))).one()
    vendors = s.execute(select(StoreProduct.vendor, func.count()).where(base, StoreProduct.vendor.is_not(None)).group_by(StoreProduct.vendor).order_by(func.count().desc()).limit(5)).all()
    return {"products": n(), "out_of_stock": n(StoreProduct.in_stock.is_(False)), "no_price": n(StoreProduct.price.is_(None)), "thin_description": n(StoreProduct.description_words < 30),
            "few_images": n(StoreProduct.images < 3), "cheapest_price": priced[0], "highest_price": priced[1], "top_brands": [{"brand": v, "products": c} for v, c in vendors],
            "collections": s.scalar(select(func.count()).select_from(StoreCollection).where(StoreCollection.run_id == run_id)) or 0}


def open_opps(s, store_id: str) -> list[Opportunity]:
    return list(s.scalars(select(Opportunity).where(Opportunity.store_id == store_id, Opportunity.status == "open")))


def opportunities(s, store_id: str, limit: int = 5) -> list[dict[str, Any]]:
    rows = s.scalars(select(Opportunity).where(Opportunity.store_id == store_id, Opportunity.status == "open").order_by(Opportunity.priority.desc()).limit(max(1, min(limit, 8)))).all()
    return [{"id": o.id, "key": o.key, "title": o.title, "severity": o.severity, "affected": o.affected, "of_total": o.of_total, "effort": o.effort, "action": o.action} for o in rows]


# ---------- router ----------
HI_INTENTS: list[tuple[str, re.Pattern[str]]] = [          # Hindi in Devanagari; no \\b because combining marks are not word characters in Python
    ("fix_followup", re.compile(r"(कैसे ठीक|ठीक कैसे|इसका हल|समाधान|क्या करूँ|क्या करूं)")),
    ("out_of_stock", re.compile(r"(स्टॉक में नहीं|स्टॉक नहीं|स्टॉक खत्म|स्टॉक ख़त्म|आउट ऑफ स्टॉक|बिक गए|बिक चुके|खत्म हो गए)")),
    ("no_price", re.compile(r"(कीमत नहीं|बिना कीमत|प्राइस नहीं|दाम नहीं|कीमत नहीं लिखी)")),
    ("thin_description", re.compile(r"(विवरण (छोटा|खाली|कम)|डिस्क्रिप्शन (छोटा|कम|खाली))")),
    ("few_images", re.compile(r"(फ़ोटो (कम|नहीं)|फोटो (कम|नहीं)|तस्वीर(ें)? (कम|नहीं))")),
    ("cheapest", re.compile(r"(सबसे सस्ता|सबसे कम कीमत)")), ("priciest", re.compile(r"(सबसे महंगा|सबसे महँगा)")),
    ("count", re.compile(r"(कितने प्रोडक्ट|प्रोडक्ट्स की संख्या|कुल प्रोडक्ट)")),
    ("report", re.compile(r"(रिपोर्ट|सारांश|पूरा हाल|स्टोर कैसा|हालचाल|सब बताओ|सब कुछ बताओ)")),
    ("priorities", re.compile(r"(पहले क्या ठीक|क्या ठीक करूँ|क्या ठीक करूं|सबसे बड़ी समस्या|कहाँ से शुरू|कहां से शुरू|क्या करना चाहिए)")),
    ("score", re.compile(r"(स्कोर|रेटिंग)")), ("alerts", re.compile(r"(अलर्ट|चेतावनी|नया क्या)")),
    ("traffic", re.compile(r"(बिक्री|विज़िटर|ट्रैफ़िक|ट्रैफिक|कन्वर्ज़न रेट)")),
    ("help", re.compile(r"^(नमस्ते|हेलो|हाय|मदद)")),
]
INTENTS: list[tuple[str, re.Pattern[str]]] = [
    ("report", re.compile(r"\b(report|briefing|brief me|summary|summarise|summarize|overview|status|catch me up|tell me everything|everything about my store)\b")),
    ("fix_followup", re.compile(r"\b(how (do|can|should) i fix|how to fix|fix (it|them|this|these)|solution|what (do|should) i do (about|with)|what can i do)\b")),
    ("out_of_stock", re.compile(r"\b(out of stock|sold out|oos|stock ?out|stockout|unavailable|not available|no stock|inventory)\b")),
    ("no_price", re.compile(r"\b(no price|without (a )?price|missing price|price missing|unpriced|zero price)\b")),
    ("thin_description", re.compile(r"\b(thin|short|missing|no|empty|weak|poor|bad) (product )?descriptions?\b|\bdescriptions? (are|is) (thin|short|missing)\b")),
    ("few_images", re.compile(r"\b(few|no|missing|low|not enough|without) (product )?(images?|photos?|pictures?)\b|\bimages? (are|is) (missing|few)\b")),
    ("cheapest", re.compile(r"\b(cheapest|lowest price|least expensive|lowest priced)\b")),
    ("priciest", re.compile(r"\b(most expensive|priciest|highest price|highest priced)\b")),
    ("count", re.compile(r"\b(how many|number of|count of|total) (products?|items?|skus?)\b|\bcatalog size\b")),
    ("brands", re.compile(r"\b(brands?|vendors?)\b")),
    ("collections", re.compile(r"\bcollections?\b")),
    ("priorities", re.compile(r"\b(fix first|priorit|biggest (problem|issue)|top (issues?|problems?)|what should i (fix|do|work on)|what.?s wrong|what is wrong|issues?|problems?|where (do|should) i start)\b")),
    ("score", re.compile(r"\b(score|how am i doing|how is my store|health|rating)\b")),
    ("alerts", re.compile(r"\b(alerts?|notifications?|anything new|what changed)\b")),
    ("traffic", re.compile(r"\b(visitors?|traffic|add to cart|conversion rate|sales|revenue|orders?)\b")),
    ("help", re.compile(r"^(hi|hello|hey|help|what can you do)\b")),
]
LOOKUP = re.compile(r"\b(?:about|price of|is|show me|find|details (?:of|for)|tell me about)\s+(?:the\s+)?(.{3,60})$")
NUM = re.compile(r"\b(?:top|first|show|list)?\s*(\d{1,2})\b")


def route(q: str, ctx: dict[str, Any] | None = None) -> tuple[str, dict[str, Any]] | None:
    n = norm(q)
    if not n:
        return None
    limit = 8
    m = re.search(r"\b(?:top|first|show|list|give me)\s+(\d{1,2})\b", n)
    if m:
        limit = max(1, min(int(m.group(1)), MAX_ROWS))
    for intent, rx in [*HI_INTENTS, *INTENTS]:
        if rx.search(n):
            if intent == "fix_followup":
                for other, rx2 in [*HI_INTENTS, *INTENTS]:
                    if other in ISSUES and rx2.search(n):
                        return "fix_followup", {"about": other}
                prior = (ctx or {}).get("intent")
                return ("fix_followup", {"about": prior}) if prior in ISSUES else ("priorities", {"limit": 3})
            if intent == "help":
                return intent, {}
            return intent, {"limit": limit}
    m = LOOKUP.search(n)
    if m and not re.search(r"\b(the|my|our) (store|shop|site)\b", m.group(1)):
        return "lookup", {"search": m.group(1)}
    return None


# ---------- answers ----------
def _money(p: dict[str, Any]) -> str:
    return "no price" if p["price"] is None else f"{p['currency'] or ''} {p['price']:g}".strip()


def _names(items: list[dict[str, Any]], k: int = 3) -> str:
    t = [p["title"] for p in items[:k]]
    return ", ".join(t[:-1]) + (" and " if len(t) > 1 else "") + t[-1] if t else ""


def _plural(n: int, one: str, many: str) -> str:
    return one if n == 1 else many


def answer_issue(s, store_id: str, run_id: str, issue: str, limit: int, base: str) -> dict[str, Any]:
    r = query_products(s, run_id, issue=issue, limit=limit)
    f = store_facts(s, run_id)
    total, items = r["total_matching"], r["products"]
    label = ISSUES[issue]
    tools = [{"name": "query_products", "args": {"issue": issue, "limit": limit}}]
    if total == 0:
        txt = f"Good news: none of your {f['products']} products are {label}."
        return {"answer": txt, "say": txt, "cards": [], "actions": [], "facts": {"total": total, "products": f["products"]}, "tools": tools, "intent": issue}
    verb = "is" if total == 1 else "are"
    txt = f"{total} of your {f['products']} {_plural(total, 'product', 'products')} {verb} {label}. {SOLUTION[issue]}"
    say = f"{total} of your {f['products']} {_plural(total, 'product', 'products')} {verb} {label}. For example {_names(items)}. {SOLUTION[issue]}"
    opp = s.scalar(select(Opportunity).where(Opportunity.store_id == store_id, Opportunity.key == OPP_FOR[issue], Opportunity.status == "open"))
    actions = [{"label": "Open Catalog", "href": f"{base}/catalog"}]
    if opp:
        actions.append({"label": "See the fix in Priorities", "href": f"{base}/opportunities"})
    return {"answer": txt, "say": say, "cards": [{"type": "products", "items": items}], "actions": actions, "facts": {"total": total, "products": f["products"], "shown": len(items)}, "tools": tools, "intent": issue}


def answer_rules(s, store: Any, run_id: str, intent: str, params: dict[str, Any], base: str, tracked: dict[str, Any] | None) -> dict[str, Any] | None:
    sid = store.id
    limit = int(params.get("limit", 8))
    if intent in ISSUES:
        return answer_issue(s, sid, run_id, intent, limit, base)
    if intent == "fix_followup":
        about = params.get("about")
        if about in SOLUTION:
            return {"answer": SOLUTION[about], "say": SOLUTION[about], "cards": [], "actions": [{"label": "Draft the fix", "href": f"{base}/opportunities"}], "facts": {}, "tools": [], "intent": about}
        return None
    if intent in ("cheapest", "priciest"):
        r = query_products(s, run_id, sort="price_low" if intent == "cheapest" else "price_high", limit=3)
        priced = [p for p in r["products"] if p["price"] is not None]
        if not priced:
            return {"answer": "None of your products has a price yet.", "say": "None of your products has a price yet.", "cards": [], "actions": [], "facts": {}, "tools": [], "intent": intent}
        p = priced[0]
        txt = f"Your {'cheapest' if intent == 'cheapest' else 'most expensive'} product is {p['title']} at {_money(p)}."
        return {"answer": txt, "say": txt, "cards": [{"type": "products", "items": priced[:3]}], "actions": [], "facts": {"price": p["price"]}, "tools": [{"name": "query_products", "args": {"sort": intent}}], "intent": intent}
    if intent == "count":
        f = store_facts(s, run_id)
        txt = f"I read {f['products']} products and {f['collections']} collections. {f['out_of_stock']} are sold out and {f['no_price']} have no price."
        return {"answer": txt, "say": txt, "cards": [], "actions": [{"label": "Open Catalog", "href": f"{base}/catalog"}], "facts": f, "tools": [{"name": "store_facts", "args": {}}], "intent": intent}
    if intent == "brands":
        f = store_facts(s, run_id)
        b = f["top_brands"]
        txt = "Your biggest brands are " + ", ".join(f"{x['brand']} with {x['products']}" for x in b[:3]) + "." if b else "No brand is set on your products."
        return {"answer": txt, "say": txt, "cards": [], "actions": [], "facts": {"n": [x["products"] for x in b]}, "tools": [{"name": "store_facts", "args": {}}], "intent": intent}
    if intent == "collections":
        f = store_facts(s, run_id)
        txt = f"I found {f['collections']} {_plural(f['collections'], 'collection', 'collections')}."
        return {"answer": txt, "say": txt, "cards": [], "actions": [{"label": "Open Collections", "href": f"{base}/merch"}], "facts": {"n": f["collections"]}, "tools": [{"name": "store_facts", "args": {}}], "intent": intent}
    if intent == "priorities":
        ops = opportunities(s, sid, min(limit, 5) if limit != 8 else 3)
        if not ops:
            txt = "Nothing urgent is open right now."
            return {"answer": txt, "say": txt, "cards": [], "actions": [], "facts": {}, "tools": [{"name": "opportunities", "args": {}}], "intent": intent}
        txt = "Fix first: " + "; ".join(f"{i + 1}. {o['title']}" for i, o in enumerate(ops)) + "."
        say = "Here is what to fix first. " + " ".join(f"Number {i + 1}: {o['title']}." for i, o in enumerate(ops))
        return {"answer": txt, "say": say, "cards": [{"type": "priorities", "items": ops}], "actions": [{"label": "Open Priorities", "href": f"{base}/opportunities"}],
                "facts": {"n": len(ops)}, "tools": [{"name": "opportunities", "args": {"limit": len(ops)}}], "intent": intent}
    if intent == "score":
        score = params.get("score")
        txt = f"Your storefront health score is {round(score)} out of 100." if score is not None else "There is no score yet. Scan the store first."
        return {"answer": txt, "say": txt, "cards": [], "actions": [{"label": "Open Health", "href": f"{base}/health"}], "facts": {"score": round(score) if score is not None else None, "scale": 100}, "tools": [{"name": "store_score", "args": {}}], "intent": intent}
    if intent == "alerts":
        n = s.scalar(select(func.count()).select_from(Alert).where(Alert.store_id == sid, Alert.read.is_(False))) or 0
        txt = f"You have {n} unread {_plural(n, 'alert', 'alerts')}." if n else "No unread alerts. Nothing has got worse since the last check."
        return {"answer": txt, "say": txt, "cards": [], "actions": [{"label": "Open Monitoring", "href": f"{base}/monitor"}], "facts": {"n": n}, "tools": [{"name": "alerts", "args": {}}], "intent": intent}
    if intent == "traffic":
        if tracked:
            txt = tracked["line"].replace(", measured by your tracking", "") + " This comes from your tracking."
            return {"answer": txt, "say": txt, "cards": [], "actions": [], "facts": {k: v for k, v in tracked.items() if isinstance(v, (int, float))}, "tools": [{"name": "tracked_traffic", "args": {}}], "intent": intent}
        txt = "I cannot say how sales or visitors are doing yet. Add the tracking line in Setup, and I can answer from real visits."
        return {"answer": txt, "say": txt, "cards": [], "actions": [{"label": "Open Setup", "href": f"{base}/setup"}], "facts": {}, "tools": [], "intent": intent}
    if intent == "lookup":
        r = query_products(s, run_id, search=params["search"], limit=3)
        if not r["products"]:
            return None
        p = r["products"][0]
        stock = "sold out" if p["in_stock"] is False else "in stock" if p["in_stock"] else "stock not reported"
        flags = [ISSUES[i] for i in p["issues"] if i != "out_of_stock"]
        txt = f"{p['title']}: {_money(p)}, {stock}, {p['images']} {_plural(p['images'], 'photo', 'photos')}, {p['description_words']} words of description." + (f" Needs work: {', '.join(flags)}." if flags else " Nothing obvious to fix.")
        return {"answer": txt, "say": txt, "cards": [{"type": "products", "items": r["products"]}], "actions": [], "facts": {"price": p["price"], "images": p["images"], "words": p["description_words"]},
                "tools": [{"name": "query_products", "args": {"search": params["search"]}}], "intent": intent}
    if intent == "report":
        reports = params.get("reports") or []
        if not reports:
            return None
        say = " ".join(f"{r['agent']}: {r['headline']}" for r in reports[:3])
        txt = "\n".join(f"{r['agent']}: {r['headline']}" for r in reports)
        return {"answer": txt, "say": say, "cards": [], "actions": [{"label": "Open Priorities", "href": f"{base}/opportunities"}, {"label": "Walk me through it", "href": f"{base}/tour"}],
                "facts": {}, "tools": [{"name": "agent_reports", "args": {"agents": [r["agent"] for r in reports]}}], "intent": intent}
    if intent == "help":
        txt = "Ask me about your store. For example: which products are sold out, what should I fix first, what is my cheapest product, or how do I fix thin descriptions."
        return {"answer": txt, "say": txt, "cards": [], "actions": [], "facts": {}, "tools": [], "intent": intent}
    return None


# ---------- model path ----------
TOOL_DECLS = [{"functionDeclarations": [
    {"name": "query_products", "description": "List products from the latest scan. Filters: issue (out_of_stock, no_price, thin_description, few_images), search (title words), sort (title, price_low, price_high, words), limit (max 12). Also returns total_matching.",
     "parameters": {"type": "object", "properties": {"issue": {"type": "string"}, "search": {"type": "string"}, "sort": {"type": "string"}, "limit": {"type": "integer"}}}},
    {"name": "store_facts", "description": "Counts for the whole store: products, out_of_stock, no_price, thin_description, few_images, cheapest_price, highest_price, top_brands, collections.", "parameters": {"type": "object", "properties": {}}},
    {"name": "opportunities", "description": "Open ranked fixes with title, severity, affected, of_total, effort and the recommended action.", "parameters": {"type": "object", "properties": {"limit": {"type": "integer"}}}},
]}]


def _nums(obj: Any) -> list[float]:
    return [float(x) for x in referee.NUM.findall(json.dumps(obj))]


def ask_model(s, store_id: str, run_id: str, q: str, llm: LLM, base: str) -> dict[str, Any]:
    """One question through the model with read-only tools. Returns an answer dict; source 'ai' only when the guard passes."""
    contents: list[dict[str, Any]] = [{"role": "user", "parts": [{"text": q[:400]}]}]
    facts: dict[str, Any] = {}
    tools: list[dict[str, Any]] = []
    cards: list[dict[str, Any]] = []
    calls = 0
    text = ""
    for _ in range(MAX_ROUNDS + 1):
        calls += 1
        out = llm(contents, TOOL_DECLS, SYSTEM)
        parts = (out.get("candidates") or [{}])[0].get("content", {}).get("parts", [])
        fcs = [p["functionCall"] for p in parts if "functionCall" in p]
        if not fcs:
            text = "".join(p.get("text", "") for p in parts).strip()
            break
        if len(tools) >= MAX_ROUNDS * 2:
            break
        contents.append({"role": "model", "parts": parts})
        replies = []
        for fc in fcs[:2]:
            name, args = fc.get("name"), dict(fc.get("args") or {})
            if name == "query_products":
                res = query_products(s, run_id, str(args.get("issue", "")), str(args.get("search", "")), str(args.get("sort", "title")), int(args.get("limit") or 8))
                if res["products"]:
                    cards = [{"type": "products", "items": res["products"][:8]}]
            elif name == "store_facts":
                res = store_facts(s, run_id)
            elif name == "opportunities":
                res = {"items": opportunities(s, store_id, int(args.get("limit") or 5))}
            else:
                res = {"error": "unknown tool"}
            tools.append({"name": str(name), "args": args})
            for i, n in enumerate(_nums(res)):
                facts[f"t{len(tools)}_{i}"] = n
            slim = json.loads(json.dumps(res, default=str))
            for p in (slim.get("products") if isinstance(slim.get("products"), list) else []):
                for k in ("url", "image", "id"):
                    p.pop(k, None)                              # the model does not need links or ids, and they cost tokens
            replies.append({"functionResponse": {"name": name, "response": {"result": slim}}})
        contents.append({"role": "user", "parts": replies})
    usage = {"calls": calls}
    if text:
        ok, bad = referee.guard(text, facts)
        promise = re.search(r"\b(will|would|can|could)\b[^.]{0,40}\b(increase|boost|grow|improve|double)\b[^.]{0,40}\b(sales|revenue|traffic|conversion)", text, re.I)
        if ok and not promise and len(text) <= 600:
            return {"answer": text, "say": text, "cards": cards, "actions": [{"label": "Open Priorities", "href": f"{base}/opportunities"}] if "fix" in norm(q) else [], "facts": facts, "tools": tools, "intent": "model", "ai": usage, "verified": True}
    return {"answer": "", "say": "", "cards": cards, "actions": [], "facts": facts, "tools": tools, "intent": "model", "ai": usage, "verified": False}


FALLBACK = ("I could not answer that from your stored data with confidence. I can tell you about sold out products, missing prices, thin descriptions, photos, brands, collections, "
            "what to fix first, your score and alerts.")


# ---------- language: the answer is built in English from data, then spoken in the owner's language ----------
LOCAL_SYSTEM = ("Translate the owner-facing answer into natural spoken Hindi in Devanagari, as a friendly colleague would say it. Reply with JSON only: {\"answer\": str, \"say\": str}. "
                "Keep every number, product name and brand name exactly as given, add no facts and no promises. Keep words like canonical, checkout and SEO as they are.")


def localize(llm: LLM, answer: str, say: str, lang: str = "hi") -> tuple[dict[str, str] | None, dict[str, Any]]:
    """One small call. The translation is used only if it keeps every number of the original; otherwise None and the English stays."""
    try:
        reply = llm([{"role": "user", "parts": [{"text": json.dumps({"answer": answer, "say": say}, ensure_ascii=False)}]}], None, LOCAL_SYSTEM)
        text = (reply.get("candidates") or [{}])[0].get("content", {}).get("parts", [{}])[0].get("text", "") or ""
        m = re.search(r"\{.*\}", text, re.S)
        j = json.loads(m.group(0)) if m else {}
        a, sy = str(j.get("answer", "")).strip(), str(j.get("say", "")).strip()
        facts = {f"n{i}": float(x) for i, x in enumerate(_nums(answer) + _nums(say))}
        if a and sy and referee.guard(a, facts)[0] and referee.guard(sy, facts)[0] and len(a) < 1500:
            return {"answer": a, "say": sy}, reply.get("usageMetadata") or {}
    except Exception:
        pass
    return None, {}
