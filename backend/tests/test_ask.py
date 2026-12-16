"""Ask: questions about a store answered from stored data. The router path must cost no model call; the model path must be capped, checked and cached."""
import json

import pytest

from convertiq import ask
from evals import planted
from evals.catalog_fixtures import serve_dynamic


@pytest.fixture()
def scanned(client, user):
    url, stop = serve_dynamic(planted.handler)
    try:
        sid = client.post("/v1/stores", json={"url": url}, headers=user).json()["id"]
        client.post(f"/v1/stores/{sid}/crawl", headers=user)
        yield sid
    finally:
        stop()


class Model:
    """A fake Gemini: first asks for the store facts, then answers with whatever number the tool returned (or a bad one)."""
    def __init__(self, lie=False):
        self.calls, self.lie = 0, lie

    def __call__(self, contents, tools, system):
        self.calls += 1
        last = contents[-1]["parts"][0]
        if "functionResponse" in last:
            n = last["functionResponse"]["response"]["result"]["products"]
            n = 777 if self.lie else n
            return {"candidates": [{"content": {"parts": [{"text": f"You have {n} products in total."}]}}], "usageMetadata": {"promptTokenCount": 300, "candidatesTokenCount": 20}}
        return {"candidates": [{"content": {"parts": [{"functionCall": {"name": "store_facts", "args": {}}}]}}], "usageMetadata": {"promptTokenCount": 200, "candidatesTokenCount": 10}}


def A(client, user, sid, q, **kw):
    r = client.post(f"/v1/stores/{sid}/ask", json={"q": q, **kw}, headers=user)
    assert r.status_code == 200, r.text
    return r.json()


@pytest.mark.parametrize("q,intent", [
    ("Which products are out of stock?", "out_of_stock"), ("what is sold out", "out_of_stock"), ("show me OOS items", "out_of_stock"),
    ("any products without a price", "no_price"), ("which have thin descriptions", "thin_description"), ("products with few images", "few_images"),
    ("what is my cheapest product", "cheapest"), ("most expensive item?", "priciest"), ("how many products do I have", "count"),
    ("what should I fix first", "priorities"), ("what's my score", "score"), ("any alerts", "alerts"), ("how are my sales", "traffic"), ("how do I fix thin descriptions", "fix_followup"),
    ("hello", "help"),
])
def test_router_places_common_questions(q, intent):
    got = ask.route(q)
    assert got and got[0] == intent, got


def test_router_leaves_open_questions_to_the_model():
    assert ask.route("why do customers leave my checkout") is None
    assert ask.route("") is None


def test_out_of_stock_answer_uses_no_model_and_matches_the_data(client, user, scanned):
    m = Model()
    client.app.state.llm_override = m
    r = A(client, user, scanned, "Which products are out of stock?")
    truth = client.get(f"/v1/stores/{scanned}/products?issue=out_of_stock&limit=100", headers=user).json()
    assert m.calls == 0 and r["source"] == "rules" and r["ai"]["calls"] == 0
    if truth["total"]:
        shown = {p["id"] for p in r["cards"][0]["items"]}
        assert str(truth["total"]) in r["answer"] and shown <= {p["id"] for p in truth["items"]} and "Restock" in r["answer"] and r["actions"]
    else:
        assert "none of your" in r["answer"]
    assert r["tools"] and r["tools"][0]["name"] == "query_products" and r["ms"] < 1500


def test_priorities_score_and_followup(client, user, scanned):
    p = A(client, user, scanned, "what should I fix first")
    assert p["cards"][0]["type"] == "priorities" and p["cards"][0]["items"]
    assert "out of 100" in A(client, user, scanned, "what is my score")["answer"]
    f = A(client, user, scanned, "how do I fix them?", context={"intent": "no_price"})
    assert "set the price" in f["answer"] and f["actions"][0]["label"] == "Draft the fix"


def test_traffic_without_tracking_does_not_invent_numbers(client, user, scanned):
    r = A(client, user, scanned, "how are my sales this week")
    assert "cannot say" in r["answer"] and r["tools"] == []


def test_named_product_lookup(client, user, scanned):
    r = A(client, user, scanned, "tell me about Classic Cotton Tee 1")
    assert r["source"] == "rules" and "Classic Cotton Tee" in r["answer"]
    assert r["cards"] == []        # the fixture product has no picture, and cards are only shown for products that have one


def test_open_question_without_a_key_says_what_it_can_do(client, user, scanned):
    r = A(client, user, scanned, "why do shoppers leave at checkout")
    assert r["source"] == "fallback" and "Gemini key" in r["answer"]


def _with_key(client, user):
    client.app.state.key_check = lambda k: (True, "")
    assert client.put("/v1/settings/llm-key", json={"api_key": "k" * 30}, headers=user).status_code == 200


def test_model_path_is_checked_capped_and_cached(client, user, scanned):
    _with_key(client, user)
    m = Model()
    client.app.state.llm_override = m
    r = A(client, user, scanned, "so overall how big is this catalogue really")
    assert r["source"] == "ai" and m.calls == 2 and "products in total" in r["answer"] and r["tools"][0]["name"] == "store_facts"
    again = A(client, user, scanned, "So overall, how big is this catalogue really?")
    assert again["source"] == "cache" and m.calls == 2 and again["ai"]["calls"] == 0 and again["answer"] == r["answer"]


def test_model_answer_with_an_invented_number_is_replaced(client, user, scanned):
    _with_key(client, user)
    client.app.state.llm_override = Model(lie=True)
    r = A(client, user, scanned, "so overall how big is this catalogue really")
    assert r["source"] == "fallback" and "777" not in r["answer"]


def test_voice_for_an_answer_is_cached_and_owner_only(client, user, scanned):
    _with_key(client, user)
    client.app.state.llm_override = Model()
    a = A(client, user, scanned, "what is my score")
    x = client.post(f"/v1/stores/{scanned}/ask/audio", json={"id": a["id"]}, headers=user)
    y = client.post(f"/v1/stores/{scanned}/ask/audio", json={"id": a["id"]}, headers=user)
    assert x.status_code == 200 and x.content[:4] == b"RIFF" and x.headers["x-cache"] == "miss" and y.headers["x-cache"] == "hit"
    other = {"Authorization": "Bearer " + client.post("/v1/auth/signup", json={"email": "b@example.com", "password": "password123", "name": "Bo"}).json()["token"]}
    assert client.post(f"/v1/stores/{scanned}/ask", json={"q": "hi"}, headers=other).status_code in (403, 404)


def test_unscanned_store_asks_for_a_scan(client, user):
    url, stop = serve_dynamic(planted.handler)
    try:
        sid = client.post("/v1/stores", json={"url": url}, headers=user).json()["id"]
        assert "Scan the store first" in A(client, user, sid, "which products are out of stock")["answer"]
    finally:
        stop()


def test_report_intent_collects_every_agents_findings_with_no_model(client, user, scanned):
    m = Model()
    client.app.state.llm_override = m
    r = A(client, user, scanned, "give me a full report")
    assert m.calls == 0 and r["source"] == "rules" and "Catalog reader:" in r["answer"] and "Tracker:" in r["answer"] and r["tools"][0]["name"] == "agent_reports"


def test_hindi_questions_are_routed_and_never_share_a_cache_key():
    assert ask.route("कौन से प्रोडक्ट स्टॉक में नहीं हैं")[0] == "out_of_stock"
    assert ask.route("सबसे पहले क्या ठीक करूँ")[0] == "priorities"
    assert ask.cache_key("r", "कौन सा प्रोडक्ट सबसे सस्ता") != ask.cache_key("r", "मेरा स्कोर कितना है")


def test_hindi_answer_is_translated_once_checked_and_cached(client, user, scanned):
    _with_key(client, user)
    seen = {"n": 0}

    def llm(contents, tools, system):
        seen["n"] += 1
        d = json.loads(contents[0]["parts"][0]["text"])
        return {"candidates": [{"content": {"parts": [{"text": json.dumps({"answer": "हिंदी: " + d["answer"], "say": "हिंदी: " + d["say"]}, ensure_ascii=False)}]}}], "usageMetadata": {"promptTokenCount": 90, "candidatesTokenCount": 40}}
    client.app.state.llm_override = llm
    a = A(client, user, scanned, "what is my score", lang="hi")
    b = A(client, user, scanned, "what is my score", lang="hi")
    assert a["lang"] == "hi" and a["answer"].startswith("हिंदी") and seen["n"] == 1 and b["answer"] == a["answer"]


def test_translation_that_changes_a_number_is_dropped(client, user, scanned):
    _with_key(client, user)
    client.app.state.llm_override = lambda c, t, s: {"candidates": [{"content": {"parts": [{"text": json.dumps({"answer": "आपका स्कोर 99 है", "say": "आपका स्कोर 99 है"}, ensure_ascii=False)}]}}]}
    r = A(client, user, scanned, "what is my score", lang="hi")
    assert r["lang"] == "en" and "99" not in r["answer"]


def test_voice_question_is_transcribed_on_the_owners_key(client, user, scanned):
    _with_key(client, user)
    seen = {}

    def llm(contents, tools, system):
        seen["parts"] = contents[0]["parts"]
        return {"candidates": [{"content": {"parts": [{"text": "which products are out of stock"}]}}], "usageMetadata": {"promptTokenCount": 60, "candidatesTokenCount": 8}}
    client.app.state.llm_override = llm
    r = client.post(f"/v1/stores/{scanned}/ask/transcribe", json={"audio": "AAAA", "mime": "audio/webm"}, headers=user)
    assert r.status_code == 200 and r.json()["text"] == "which products are out of stock" and "inlineData" in seen["parts"][0]
    assert client.post(f"/v1/stores/{scanned}/ask/transcribe", json={"audio": "AAAA", "mime": "text/plain"}, headers=user).status_code == 422


def test_transcribe_needs_a_key(client, user, scanned):
    assert client.post(f"/v1/stores/{scanned}/ask/transcribe", json={"audio": "AAAA", "mime": "audio/webm"}, headers=user).status_code == 409
