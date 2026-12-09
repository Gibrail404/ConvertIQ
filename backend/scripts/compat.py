"""Run the real audit on live public stores and record what worked and what did not. Writes results/compat.json."""
import json, sys, time, datetime as dt
sys.path.insert(0, "src")
from convertiq.audit import run_audit
from convertiq.safefetch import FetchError

STORES = sys.argv[1:] or ["allbirds.com", "www.colourpop.com", "www.harney.com", "www.blendjet.com", "www.gymshark.com", "www.nutribullet.com", "offermanwoodshop.com", "www.daelmans.com", "www.bobbibrown.com", "www.singer.com.au", "www.mightyape.co.nz"]
rows = []
for u in STORES:
    t = time.time()
    try:
        r = run_audit(u, max_pages=5)
        rows.append({"store": u, "ok": True, "platform": r["platform_label"], "products_read": r["catalog"]["products_read"], "pages_sampled": r["pages_sampled"], "score": r["score"], "coverage": r["coverage"], "seconds": round(time.time() - t, 1), "notes": r["notes"]})
    except FetchError as e:
        rows.append({"store": u, "ok": False, "error": str(e), "seconds": round(time.time() - t, 1)})
    print(rows[-1], flush=True)
json.dump({"generated": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), "rows": rows}, open("../results/compat.json", "w"), indent=1)
