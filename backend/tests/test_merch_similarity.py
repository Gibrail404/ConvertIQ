"""Phase 3: duplicate and variant detection, similar-product search, collection analysis and layout preview."""
import random

from convertiq import merch, rules as R, similarity as S
from evals import planted, similarity_eval
from evals.catalog_fixtures import Truth, serve_dynamic, shopify_like


def item(title, price=20.0, vendor="Acme", image=""):
    return S.make_item("u/" + title, title, price, vendor, image)


def test_classify_exact_variant_near_and_different_models():
    assert S.classify(item("Cotton Tee Blue Slim"), item("Slim Blue Cotton Tee"))[0] == "exact"                     # same words any order, same price
    assert S.classify(item("Cotton Tee Slim"), item("Cotton Tee Slim Red"))[0] == "variant"
    assert S.classify(item("Wireless Mouse X200", 30), item("Wireless Mouse X300", 55)) is None                 # different model numbers
    assert S.classify(item("Wireless Mouse", 30), item("Wireless Mouse X200", 30)) is None
    assert S.classify(item("Linen Shirt Relaxed Fit Summer", 40), item("Linen Shirt Relaxed Fit Summer", 44))[0] == "near"
    assert S.classify(item("Leather Wallet Slim", 40), item("Wool Scarf Long", 40)) is None
    assert S.classify(item("Cotton Tee Slim", 20, "Acme"), item("Cotton Tee Slim", 20, "Nordic")) is None          # different brand


def test_planted_duplicates_at_default_threshold():
    r = similarity_eval.run()
    d = r["at_default"]
    assert d["exact"]["precision"] >= 0.99 and d["exact"]["recall"] >= 0.99
    assert d["variant"]["precision"] >= 0.99 and d["variant"]["recall"] >= 0.99
    assert d["near"]["precision"] >= 0.95 and d["near"]["recall"] >= 0.8
    assert r["chosen_threshold"] == S.NEAR_THRESHOLD                      # the default is what the curve picks
    assert r["speed"]["search_p95_ms"] < 200 and r["speed"]["products"] == 50_000


def test_search_finds_the_related_product():
    items = [item("Waxed Cotton Jacket Olive"), item("Waxed Cotton Jacket Black"), item("Ceramic Mug Large"), item("Linen Cushion Cover")]
    got = S.Index(items).search("Waxed Cotton Jacket", 3)
    assert {g["title"] for g in got[:2]} == {"Waxed Cotton Jacket Olive", "Waxed Cotton Jacket Black"} and all("Mug" not in g["title"] for g in got)


def test_clusters_group_and_have_stable_signatures():
    items = [item("Waxed Cotton Jacket Olive"), item("Waxed Cotton Jacket Black"), item("Waxed Cotton Jacket Navy"), item("Ceramic Mug")]
    cl = S.clusters(items)
    assert len(cl) == 1 and cl[0]["kind"] == "variant" and cl[0]["size"] == 3
    assert S.signature(cl[0]) == S.signature(S.clusters(items)[0])


def test_collection_findings_each_rule():
    prods = {f"p{i}": {"url": f"p{i}", "price": 10.0 + i, "in_stock": i % 2 == 0, "vendor": "Acme"} for i in range(30)}
    prods.update({"cheap": {"url": "cheap", "price": 1.0, "in_stock": False, "vendor": "Acme"}, "dear": {"url": "dear", "price": 500.0, "in_stock": False, "vendor": "Acme"}})
    cols = [dict(handle="big", title="Big", url="/c/big", declared_count=32), dict(handle="tiny", title="Tiny", url="/c/tiny", declared_count=2), dict(handle="void", title="Void", url="/c/void", declared_count=0)]
    edges = [("big", u) for u in prods] + [("tiny", "p1"), ("tiny", "p2")]
    m = merch.collection_metrics(cols, edges, prods, {"/c/big": {"filters": False, "sort": False}})
    got = {(f["rule_id"], f["entity_ref"]) for f in merch.collection_findings(m, {"p1": 9}, True)}
    assert {("merch.no_filters", "big"), ("merch.no_sort", "big"), ("merch.vendor_dominance", "big"), ("merch.price_spread_wide", "big"), ("merch.thin_collection", "tiny"), ("merch.empty_collection", "void"), ("merch.over_placed", "p1")} <= got
    assert ("merch.mostly_sold_out", "big") in got                         # 17 of 32 are sold out: over half


def test_layout_preview_is_a_permutation_and_labelled():
    rng = random.Random(1)
    ps = [{"url": f"p{i}", "price": rng.choice([None, 5.0, 12.0, 30.0, 8.0]), "in_stock": rng.choice([True, False, None]), "vendor": rng.choice(["A", "B", "C", ""])} for i in range(40)]
    for obj in merch.OBJECTIVES:
        r = merch.preview_order(ps, obj)
        assert sorted(r["after"]) == sorted(r["before"]) and r["total"] == 40 and "not a prediction of sales" in r["label"]
    a = merch.preview_order(ps, "availability_first")["after"]
    stock = {p["url"]: p["in_stock"] for p in ps}
    first_sold_out = next((i for i, u in enumerate(a) if stock[u] is False), len(a))
    assert all(stock[u] is not False for u in a[:first_sold_out]) and all(stock[u] is False for u in a[first_sold_out:])
    v = merch.preview_order(ps, "variety")["after"]
    vend = {p["url"]: p["vendor"] for p in ps}
    assert sum(1 for x, y in zip(v, v[1:]) if vend[x] == vend[y] and vend[x]) <= sum(1 for x, y in zip(ps, ps[1:]) if x["vendor"] == y["vendor"] and x["vendor"])


def test_api_merchandising_clusters_dismissal_and_similar(client, user):
    url, stop = serve_dynamic(planted.handler)
    try:
        st = client.post("/v1/stores", json={"url": url}, headers=user).json()
        sid = st["id"]
        client.post(f"/v1/stores/{sid}/crawl", headers=user)
        cl = client.get(f"/v1/stores/{sid}/clusters", headers=user).json()
        assert any({p["url"] for p in c["products"]} == {f"{url}/products/item-7", f"{url}/products/item-8"} for c in cl["items"])      # the planted duplicate pair
        c = next(c for c in cl["items"] if c["size"] == 2 and "Duplicate" in c["products"][0]["title"])
        assert client.post(f"/v1/stores/{sid}/clusters/{c['id']}/dismiss", headers=user).status_code == 200
        assert all(x["signature"] != c["signature"] for x in client.get(f"/v1/stores/{sid}/clusters", headers=user).json()["items"])
        client.post(f"/v1/stores/{sid}/analyze", headers=user)                                       # a new analysis keeps the dismissal
        assert all(x["signature"] != c["signature"] for x in client.get(f"/v1/stores/{sid}/clusters", headers=user).json()["items"])
        assert any(x["signature"] == c["signature"] for x in client.get(f"/v1/stores/{sid}/clusters?dismissed=true", headers=user).json()["items"])
        sim = client.get(f"/v1/stores/{sid}/similar", params={"url": f"{url}/products/item-7"}, headers=user).json()
        assert sim["similar"] and sim["similar"][0]["url"].endswith("item-8")
        m = client.get(f"/v1/stores/{sid}/merchandising", headers=user).json()
        assert m["collections"][0]["handle"] == "all-tees" and m["collections"][0]["read"] == 20
        o = client.get(f"/v1/stores/{sid}/collections/all-tees/optimize?objective=price_low_high", headers=user).json()
        assert sorted(o["after"]) == sorted(o["before"]) and "not a prediction" in o["label"]
        assert client.get(f"/v1/stores/{sid}/collections/all-tees/optimize?objective=bogus", headers=user).status_code == 422
        other = client.post("/v1/auth/signup", json={"email": "q@example.com", "password": "password123", "name": "Q"}).json()["token"]
        assert client.get(f"/v1/stores/{sid}/clusters", headers={"Authorization": "Bearer " + other}).status_code == 404
    finally:
        stop()
