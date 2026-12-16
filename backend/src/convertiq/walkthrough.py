"""The spoken tour of a scan. Built by code from stored opportunities, so the default costs no model tokens and no waiting.

Cost and latency rules (see docs/VOICE_COST_LATENCY.md):
  * the script is built from fixed sentence templates filled with stored numbers: 0 model calls, a few milliseconds;
  * it is stored under a hash of its inputs, so an unchanged scan returns the stored tour without rebuilding;
  * the optional wording pass is ONE call for the whole tour (never one per step), on the cheapest model, with a hard output cap,
    run in the background after the template tour is already playable, and cached by the same hash so it never repeats;
  * every line from the model is checked in code (numbers must be ours, no outcome promises, length cap); a line that fails keeps its template text;
  * spoken audio is the browser's own voice by default (free); neural audio is made only on request, per sentence, and cached by text hash.
"""
from __future__ import annotations

import hashlib
import json
import re
import struct
from typing import Any, Callable

from . import referee

LLM = Callable[[list[dict[str, Any]], Any, str], dict[str, Any]]
SCRIPT_VERSION = 2
MAX_STEPS = 6
MAX_LINE = 320
LANGS = {"en": "English", "hi": "Hindi"}
OUTCOME_HI = re.compile(r"(बिक्री|कमाई|रेवेन्यू|ट्रैफ़िक|ऑर्डर)[^।]{0,30}(बढ़ेगी|बढ़ेगा|बढ़ेंगे|बढ़ जाएगी|दोगुनी|बेहतर होगी)")
OUTCOME = re.compile(r"\b(will|would|should|can|could|expected to|likely to)\b[^.]{0,40}\b(increase|improve|boost|lift|grow|raise|drive|double)\b[^.]{0,40}\b(sales|revenue|conversion|conversions|traffic|orders)\b", re.I)

# key -> (page kind, element role to point at, sentence with {affected} {of_total} {pct}, why it matters)
STEP_TEMPLATES: dict[str, tuple[str, str, str, str]] = {
    "prices": ("product", "price", "{affected} of {of_total} products have no price here, so nobody can buy them.", "A product without a price cannot be bought."),
    "descriptions": ("product", "description", "{affected} of {of_total} products have a thin or missing description. Shoppers have little to go on.", "Short descriptions leave questions unanswered."),
    "images": ("product", "image", "{affected} of {of_total} products have fewer than three photos.", "Shoppers cannot touch the product, so photos do the work."),
    "titles": ("product", "title", "{affected} of {of_total} product names are too short, too long or repeated.", "Clear names help shoppers and search find the right item."),
    "brand_type": ("product", "title", "{affected} of {of_total} products are missing a brand or a type.", "Brand and type power filters and search."),
    "stock": ("collection", "collection", "{affected} of {of_total} products are sold out. The catalog looks empty to a visitor.", "Sold-out pages are dead ends."),
    "page_errors": ("site", "page", "{affected} pages fail or link to pages that do not exist.", "Broken pages lose visitors."),
    "titles_meta": ("site", "seo", "{affected} pages have a missing, repeated or badly sized page title or description.", "These are what search results show."),
    "headings": ("product", "title", "{affected} pages have no main heading or more than one.", "One clear heading tells shoppers and search what the page is."),
    "canonicals": ("site", "seo", "{affected} pages have a missing or wrong canonical link.", "It tells search which version of a page counts."),
    "indexing": ("site", "seo", "Search may not be able to find {affected} important pages.", "Pages that search cannot see cannot bring visitors."),
    "structured_data": ("product", "price", "{affected} of {of_total} product pages are missing product markup.", "Markup makes a page eligible for richer search results."),
    "conv_trust": ("product", "reviews", "{affected} of {of_total} product pages show no reviews, shipping or returns information.", "Shoppers look for proof and delivery terms before they buy."),
    "conv_content": ("product", "description", "{affected} of {of_total} product pages are thin on photos, price clarity or stock status.", "Unclear pages make shoppers hesitate."),
    "conv_cta": ("product", "button", "On {affected} of {of_total} product pages the add to cart button is hard to find.", "If the button is hard to find, fewer people add to cart."),
    "conv_site": ("site", "header", "Site-wide basics fail: {affected} of them, such as security or phone layout.", "Basics affect every visitor on every page."),
    "conv_policy": ("site", "trust", "Shipping and returns pages are missing.", "Shoppers want to know the terms before paying."),
    "duplicates": ("collection", "collection", "{affected} of {of_total} products sit in groups that may be duplicates, and are worth a review.", "Duplicates can split attention and search ranking; some groups are just variants."),
    "collections": ("collection", "collection", "{affected} collections are empty, thin or mostly sold out.", "Visitors land there and find little to buy."),
    "collection_nav": ("collection", "filters", "{affected} large collections have no filters or sorting.", "Without filters shoppers scroll or leave."),
    "collection_mix": ("collection", "collection", "{affected} collections are lopsided in brand or price.", "Uneven collections hide good products."),
}
HI: dict[str, str] = {
    "prices": "{of_total} में से {affected} प्रोडक्ट्स पर कीमत नहीं है, इसलिए ग्राहक उन्हें खरीद नहीं सकते।",
    "descriptions": "{of_total} में से {affected} प्रोडक्ट्स का विवरण बहुत छोटा या खाली है। ग्राहक को जानकारी कम मिलती है।",
    "images": "{of_total} में से {affected} प्रोडक्ट्स में तीन से कम फ़ोटो हैं।",
    "titles": "{of_total} में से {affected} प्रोडक्ट्स के नाम बहुत छोटे, बहुत लंबे या दोहराए हुए हैं।",
    "brand_type": "{of_total} में से {affected} प्रोडक्ट्स में ब्रांड या टाइप नहीं भरा है।",
    "stock": "{of_total} में से {affected} प्रोडक्ट्स स्टॉक में नहीं हैं। विज़िटर को दुकान खाली लगती है।",
    "page_errors": "{affected} पेज खुलते नहीं हैं, या ऐसे पेज से जुड़े हैं जो मौजूद ही नहीं।",
    "titles_meta": "{affected} पेजों का टाइटल या विवरण गायब, दोहराया हुआ या गलत लंबाई का है।",
    "headings": "{affected} पेजों पर मुख्य हेडिंग नहीं है, या एक से ज़्यादा है।",
    "canonicals": "{affected} पेजों पर canonical लिंक गायब या गलत है।",
    "indexing": "सर्च इंजन शायद {affected} ज़रूरी पेज ढूँढ नहीं पा रहा।",
    "structured_data": "{of_total} में से {affected} प्रोडक्ट पेजों पर प्रोडक्ट मार्कअप नहीं है।",
    "conv_trust": "{of_total} में से {affected} प्रोडक्ट पेजों पर रिव्यू, शिपिंग या रिटर्न की जानकारी नहीं दिखती।",
    "conv_content": "{of_total} में से {affected} प्रोडक्ट पेजों पर फ़ोटो, कीमत या स्टॉक की जानकारी साफ़ नहीं है।",
    "conv_cta": "{of_total} में से {affected} प्रोडक्ट पेजों पर ऐड टू कार्ट बटन ढूँढना मुश्किल है।",
    "conv_site": "पूरी साइट की बुनियादी चीज़ें {affected} जगह फ़ेल हैं, जैसे सिक्योरिटी या फ़ोन पर लेआउट।",
    "conv_policy": "शिपिंग और रिटर्न के पेज गायब हैं।",
    "duplicates": "{of_total} में से {affected} प्रोडक्ट ऐसे ग्रुप में हैं जो डुप्लिकेट हो सकते हैं, इन्हें जाँचना चाहिए।",
    "collections": "{affected} कलेक्शन खाली, पतले या ज़्यादातर स्टॉक से बाहर हैं।",
    "collection_nav": "{affected} बड़े कलेक्शन में फ़िल्टर या सॉर्ट नहीं है।",
    "collection_mix": "{affected} कलेक्शन ब्रांड या कीमत में एकतरफ़ा हैं।",
}
HI_FALLBACK = "{of_total} में से {affected} आइटम प्रभावित हैं।"
# which specialist produced the finding (shown to the owner and given to the narrator, so the briefing reads as a team report)
AGENT_OF = {**{k: "Catalog reader" for k in ("duplicates", "prices", "descriptions", "images", "titles", "brand_type", "stock", "collections", "collection_nav", "collection_mix")},
            **{k: "Search auditor" for k in ("page_errors", "titles_meta", "headings", "canonicals", "indexing", "structured_data")},
            **{k: "Conversion auditor" for k in ("conv_trust", "conv_content", "conv_cta", "conv_site", "conv_policy")}}
FALLBACK = ("site", "page", "{affected} of {of_total} items are affected.", "Open the priority for details.")


def slots(op: dict[str, Any]) -> dict[str, int]:
    a, t = int(op.get("affected") or 0), int(op.get("of_total") or 0)
    return {"affected": a, "of_total": t or a, "pct": round(100 * a / t) if t else 100}


def _line(tpl: str, op: dict[str, Any]) -> str:
    return tpl.format(**slots(op))


def numbers_for(op: dict[str, Any]) -> dict[str, Any]:
    """The facts a sentence about this opportunity may quote."""
    s = slots(op)
    return {"affected": s["affected"], "of_total": s["of_total"], "pct": s["pct"]}


def _page_for(op: dict[str, Any], kind: str, store_url: str) -> str:
    for e in (op.get("evidence") or {}).get("examples", []):
        ref = str(e.get("entity_ref") or "")
        if ref.startswith("http"):
            return ref
    return store_url


def _pct(n: int, total: int) -> int:
    return round(100 * n / total) if total else 0


def _strength(snap: dict[str, Any], hi: bool) -> tuple[str, dict[str, int]]:
    """The best and the weakest basic of this catalog, from the scan itself, so no two stores read alike."""
    n = int(snap.get("products") or 0)
    items = [("priced", n - int(snap.get("no_price") or 0), "have a price", "पर कीमत है"), ("photos", n - int(snap.get("few_images") or 0), "have three or more photos", "में तीन या ज़्यादा फ़ोटो हैं"),
             ("described", n - int(snap.get("thin_description") or 0), "have a proper description", "का विवरण ठीक है"), ("stocked", n - int(snap.get("out_of_stock") or 0), "are in stock", "स्टॉक में हैं")]
    scored = sorted(((_pct(v, n), k, en, hin) for k, v, en, hin in items), reverse=True)
    best, worst = scored[0], scored[-1]
    facts = {"best_pct": best[0], "worst_pct": worst[0]}
    if best[0] == worst[0]:
        return "", facts
    if hi:
        return f"{best[0]} प्रतिशत प्रोडक्ट्स {best[3]}, पर सिर्फ़ {worst[0]} प्रतिशत {worst[3]}।", facts
    return f"{best[0]} percent of products {best[2]}, but only {worst[0]} percent {worst[2]}.", facts


def opening_line(score: float | None, products: int, issues: int, tracked: dict[str, Any] | None, lang: str = "en", snap: dict[str, Any] | None = None, top: str = "") -> tuple[str, dict[str, Any]]:
    facts: dict[str, Any] = {"products": products, "issues": issues, "scale": 100}
    parts = []
    hi = lang == "hi"
    name = str((snap or {}).get("name") or "").strip()
    cols = int((snap or {}).get("collections") or 0)
    if hi:
        parts.append(f"{name + ': ' if name else ''}मैंने {products} प्रोडक्ट्स" + (f" और {cols} कलेक्शन" if cols else "") + " पढ़े।")
    else:
        parts.append(f"{name + ': ' if name else ''}I read {products} products" + (f" in {cols} {'collection' if cols == 1 else 'collections'}." if cols else "."))
    facts.update({f"name_{i}": float(x) for i, x in enumerate(referee.NUM.findall(name))})      # digits in a store name are ours too
    if cols:
        facts["collections"] = cols
    if snap and products:
        line, f = _strength({**snap, "products": products}, hi)
        if line:
            parts.append(line)
            facts.update(f)
    if score is not None:
        facts["score"] = round(score)
        parts.append(f"स्टोरफ़्रंट हेल्थ स्कोर 100 में से {round(score)} है।" if hi else f"The storefront health score is {round(score)} out of 100.")
    if issues and top:
        parts.append(f"{issues} चीज़ें ठीक करने लायक हैं, सबसे पहले: {top}।" if hi else f"{issues} {'fix' if issues == 1 else 'fixes'} found. Start with: {top}.")
    elif issues:
        parts.append(f"{issues} चीज़ें ठीक करने लायक हैं।" if hi else f"{issues} {'fix' if issues == 1 else 'fixes'} found.")
    else:
        parts.append("कुछ ज़रूरी नहीं मिला।" if hi else "Nothing urgent turned up.")
    if tracked:
        facts.update({k: v for k, v in tracked.items() if isinstance(v, (int, float))})
        parts.append(tracked["line"])
    else:
        parts.append("ये नतीजे स्कैन से हैं, बिक्री के आँकड़ों से नहीं।" if hi else "This is from the scan, not your sales.")
    return " ".join(parts), facts


def alert_step(n: int, store_url: str, alerts: dict[str, Any], lang: str) -> dict[str, Any]:
    c, title = int(alerts["count"]), str(alerts["title"])
    facts = {"alerts": c, **{f"a{i}": float(x) for i, x in enumerate(referee.NUM.findall(title))}}
    if lang == "hi":
        text = f"मॉनिटर की {c} बिना पढ़ी चेतावनियाँ हैं। ताज़ा चेतावनी: {title}"
    else:
        text = f"The monitor has {c} unread {'alert' if c == 1 else 'alerts'}. The latest: {title}"
    return {"n": n, "key": "alerts", "agent": "Monitor", "page_kind": "site", "page_url": store_url, "role": "header", "say": text, "template": text, "why": "Changes since the last read are easy to miss.",
            "facts": facts, "fix": None, "evidence": []}


SAMPLED = {"conv_trust", "conv_content", "conv_cta"}      # counted on the product pages the audit opened, not on the whole catalog


def _tidy(names: list[str]) -> list[str]:
    """Short, distinct, speakable names: a shared brand prefix is dropped, a cut never leaves a dangling bracket."""
    names = [re.sub(r"\s+", " ", n).strip() for n in names if n]
    if len(names) > 1:
        cut = names[0].split(" - ")[0] + " - " if " - " in names[0] else ""
        if cut and all(n.startswith(cut) for n in names):
            names = [n[len(cut):] for n in names]
    out: list[str] = []
    for n in names:
        if len(n) > 34:
            n = n[:34].rsplit(" ", 1)[0]
        n = re.sub(r"[\s(\[,-]+$", "", n)
        if n.count("(") > n.count(")"):
            n = n.rsplit("(", 1)[0].strip()
        if n and n not in out:
            out.append(n)
    return out


def name_list(names: list[str], hi: bool) -> str:
    short = _tidy(names)[:3]
    if len(short) <= 1:
        return "".join(short)
    return ", ".join(short[:-1]) + (" और " if hi else " and ") + short[-1]


SITE_CHECKS = {"conv.https": ("a secure connection", "सुरक्षित कनेक्शन"), "conv.viewport": ("the phone layout", "फ़ोन का लेआउट"), "conv.meta": ("the home page title and description", "होम पेज का टाइटल और विवरण"),
               "conv.speed": ("page speed", "पेज की स्पीड"), "conv.weight": ("page weight", "पेज का वज़न")}


def build_script(store_url: str, score: float | None, products: int, ops: list[dict[str, Any]], tracked: dict[str, Any] | None = None, lang: str = "en", alerts: dict[str, Any] | None = None,
                 snap: dict[str, Any] | None = None, examples: dict[str, dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    """Opening step, up to MAX_STEPS-2 open opportunities (best priority first), then the monitor's latest alert if there is one. Pure: same inputs, same script."""
    lang = lang if lang in LANGS else "en"
    steps: list[dict[str, Any]] = []
    ranked = sorted(ops, key=lambda o: -float(o.get("priority") or 0))
    say, facts = opening_line(score, products, len(ops), tracked, lang, snap, ranked[0]["title"].rstrip(".") if ranked else "")
    steps.append({"n": 0, "key": "opening", "agent": "Briefing lead", "page_kind": "site", "page_url": store_url, "role": "header", "say": say, "why": "", "facts": facts, "template": say, "fix": None, "evidence": []})
    room = MAX_STEPS - 1 - (1 if alerts else 0)
    ex_all = examples or {}
    for op in ranked[:room]:
        kind, role, tpl, why = STEP_TEMPLATES.get(op["key"], FALLBACK)
        if lang == "hi":
            tpl = HI.get(op["key"], HI_FALLBACK)
        elif op["key"] in SAMPLED:
            tpl = tpl.replace("{affected} of {of_total} product pages", "{affected} of the {of_total} product pages I checked")
        ex = ex_all.get(op["key"]) or {}
        names = [str(x) for x in ex.get("names", []) if x]
        sl = slots(op)
        if op["key"] == "conv_site":
            failed = [SITE_CHECKS[r][1 if lang == "hi" else 0] for r in ((op.get("evidence") or {}).get("rules") or {}) if r in SITE_CHECKS]
            joined = (" और " if lang == "hi" else " and ").join(failed[:3])
            tpl = (f"साइट की बुनियादी चीज़ें फ़ेल हैं: {joined}।" if lang == "hi" else f"These site-wide basics fail: {joined}.") if failed else tpl
            names = []
        elif op["key"] == "duplicates" and sl["pct"] > 50 and lang != "hi":
            tpl = "{affected} of {of_total} products look very similar to another product. That is often colour or size variants listed separately, so check it, but it is not a defect by itself."
        text = _line(tpl, op)
        if names:
            text += (f" जैसे {name_list(names, True)}।" if lang == "hi" else f" For example {name_list(names, False)}.")
        page = ex.get("url") or _page_for(op, kind, store_url)
        steps.append({"n": len(steps), "key": op["key"], "agent": AGENT_OF.get(op["key"], "Conversion auditor"), "page_kind": kind, "page_url": page, "role": ex.get("role") or role, "say": text, "template": text, "why": why, "examples": names[:3],
                      "facts": {**numbers_for(op), **{f"ex_{j}": float(x) for j, x in enumerate(referee.NUM.findall(" ".join(names[:3])))}}, "fix": {"opportunity_id": op.get("id"), "title": op["title"], "effort": op.get("effort"), "severity": op.get("severity")},
                      "evidence": [str(r) for r in ((op.get("evidence") or {}).get("rules") or {})][:4]})
    if alerts:
        steps.append(alert_step(len(steps), store_url, alerts, lang))
    return steps


def content_hash(steps: list[dict[str, Any]]) -> str:
    """Everything that would change a spoken word or a pointed-at page, and the script version. Not timestamps, not ids."""
    core = [{"k": s["key"], "t": s["template"], "u": s["page_url"], "r": s["role"]} for s in steps]  # the template text carries the language
    return hashlib.sha256(json.dumps([SCRIPT_VERSION, core], sort_keys=True).encode()).hexdigest()


# ---------- the narrator: one call for the whole briefing, given every specialist's report, checked line by line ----------
POLISH_SYSTEM = ("You are the voice of a store-analysis team. Specialist agents (catalog reader, search auditor, conversion auditor, monitor, tracker) have filed reports. "
                 "You give the store owner a spoken briefing, one line per step. Reply with JSON only: {\"lines\": [str, ...]} with exactly one line per step, in order. "
                 "Sound like a sharp colleague talking, not a template: vary sentence shape, connect findings across reports where the reports support it, name the agent who found it. "
                 "Step 0 opens the briefing and ties the reports together. Under 40 words per line, no lists, no markdown, no emoji. "
                 "Use only numbers that appear in the reports or steps and add none. Do not promise sales, revenue, traffic or conversion gains. Do not add facts. "
                 "Write the lines in the language requested; for Hindi use Devanagari script with natural spoken Hindi, keeping product and tech words like canonical or checkout as they are.")
MAX_OUTPUT_TOKENS = 700


def estimate_tokens(steps: list[dict[str, Any]], reports: list[dict[str, Any]] | None = None) -> dict[str, int]:
    """What the narrator would cost, before spending anything: characters over four, plus the output cap."""
    prompt = len(POLISH_SYSTEM) + sum(len(s["template"]) + 24 for s in steps) + sum(len(r.get("headline", "")) + 16 for r in (reports or []))
    return {"calls": 1, "prompt_tokens": prompt // 4, "output_tokens": min(MAX_OUTPUT_TOKENS, sum(len(s["template"]) for s in steps) // 3 + 40)}


def check_line(new: str, step: dict[str, Any], extra: dict[str, Any] | None = None) -> list[str]:
    problems = []
    if not new or len(new) > MAX_LINE:
        problems.append("empty or too long")
    ok, bad = referee.guard(new, {**step["facts"], **(extra or {})})
    if not ok:
        problems.append(f"numbers not ours: {bad[:3]}")
    if OUTCOME.search(new) or OUTCOME_HI.search(new):
        problems.append("promises an outcome")
    if "http" in new.lower():
        problems.append("contains a link")
    return problems


def polish(steps: list[dict[str, Any]], llm: LLM | None, reports: list[dict[str, Any]] | None = None, lang: str = "en") -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Returns (steps, ai info). One model call for all steps. Each line is accepted or reverts to its template; a failed call changes nothing."""
    if llm is None or not steps:
        return steps, {"calls": 0, "accepted": 0, "rejected": 0}
    reports = reports or []
    extra = {f"r{i}_{k}": v for i, r in enumerate(reports) for k, v in (r.get("facts") or {}).items() if isinstance(v, (int, float))}
    extra.update({f"ex{n}_{j}": float(x) for n, st in enumerate(steps) for j, x in enumerate(referee.NUM.findall(" ".join(st.get("examples") or [])))})
    brief = {"language": LANGS.get(lang, "English"), "reports": [{"agent": r["agent"], "report": r["headline"]} for r in reports],
             "steps": [{"i": s["n"], "agent": s.get("agent", ""), "draft": s["template"]} for s in steps]}
    try:
        reply = llm([{"role": "user", "parts": [{"text": json.dumps(brief, ensure_ascii=False)}]}], None, POLISH_SYSTEM)
        text = (reply.get("candidates") or [{}])[0].get("content", {}).get("parts", [{}])[0].get("text", "") or ""
        m = re.search(r"\{.*\}", text, re.S)
        lines = json.loads(m.group(0)).get("lines") if m else None
    except Exception:
        return steps, {"calls": 1, "accepted": 0, "rejected": 0, "failed": True}
    if not isinstance(lines, list) or len(lines) != len(steps):
        return steps, {"calls": 1, "accepted": 0, "rejected": len(steps), "failed": True}
    u = reply.get("usageMetadata") or {}
    out, acc = [], 0
    for s, new in zip(steps, lines):
        new = str(new).strip()
        if not check_line(new, s, extra):
            out.append({**s, "say": new}); acc += 1
        else:
            out.append(s)
    return out, {"calls": 1, "accepted": acc, "rejected": len(steps) - acc, "prompt_tokens": int(u.get("promptTokenCount") or 0), "output_tokens": int(u.get("candidatesTokenCount") or 0)}


# ---------- tracked numbers for the opening (only when real) ----------
MIN_VISITORS = 200


def tracked_line(cur: dict[str, int], prev: dict[str, int], days: int, lang: str = "en") -> dict[str, Any] | None:
    """cur/prev: {'visitors': n, 'carts': n}. Speaks only about a rate that has enough visitors in both windows."""
    if cur.get("visitors", 0) < MIN_VISITORS or prev.get("visitors", 0) < MIN_VISITORS:
        return None
    rc, rp = 100 * cur["carts"] / cur["visitors"], 100 * prev["carts"] / prev["visitors"]
    rc, rp = round(rc, 1), round(rp, 1)
    if lang == "hi":
        t = f"पिछले {days} दिनों में ऐड टू कार्ट रेट {rp} से {rc} प्रतिशत हुआ, आपकी ट्रैकिंग के अनुसार।" if rc != rp else f"पिछले {days} दिनों में ऐड टू कार्ट रेट {rc} प्रतिशत पर टिका रहा।"
        return {"line": t, "rate_now": rc, "rate_before": rp, "days": days}
    if rc == rp:
        return {"line": f"Add to cart rate held at {rc} percent over the last {days} days.", "rate_now": rc, "rate_before": rp, "days": days}
    word = "fell" if rc < rp else "rose"
    return {"line": f"Add to cart rate {word} from {rp} to {rc} percent over the last {days} days, measured by your tracking.", "rate_now": rc, "rate_before": rp, "days": days}


# ---------- audio helpers ----------
VOICES = {"Aoede": "Breezy and warm", "Kore": "Clear and steady", "Leda": "Young and bright", "Zephyr": "Soft and calm"}       # Gemini's female voices
DEFAULT_VOICE = "Aoede"


def tts_key(voice: str, text: str, lang: str = "en") -> str:
    return hashlib.sha256(f"{voice}\n{lang}\n{text}".encode()).hexdigest()


def tts_text(text: str, lang: str) -> str:
    """Gemini speech follows a plain style instruction in front of the text, which it does not read out."""
    return f"Say this in a warm, natural, friendly {LANGS.get(lang, 'English')} voice, like a colleague talking, not reading: {text}"


def pcm_to_wav(pcm: bytes, rate: int = 24000, channels: int = 1, bits: int = 16) -> bytes:
    return (b"RIFF" + struct.pack("<I", 36 + len(pcm)) + b"WAVEfmt " + struct.pack("<IHHIIHH", 16, 1, channels, rate, rate * channels * bits // 8, channels * bits // 8, bits)
            + b"data" + struct.pack("<I", len(pcm)) + pcm)
