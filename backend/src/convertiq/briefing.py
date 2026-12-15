"""What the specialist agents have found, gathered from stored data into short reports.

Each report is {agent, headline, facts}. The tour narrator and the Ask agent both read them, so the voice speaks for the whole team
instead of repeating fixed sentences. Reading is database-only: 0 model tokens.
"""
from __future__ import annotations

from typing import Any

from sqlalchemy import select

from . import ask as ask_mod, referee
from .db import Alert


def unread_alerts(s, store_id: str) -> dict[str, Any] | None:
    rows = s.scalars(select(Alert).where(Alert.store_id == store_id, Alert.read.is_(False)).order_by(Alert.created.desc()).limit(20)).all()
    return {"count": len(rows), "title": rows[0].title, "items": [r.title for r in rows[:3]]} if rows else None


def gather(s, store_id: str, run_id: str, ops: list[dict[str, Any]], tracked: dict[str, Any] | None) -> list[dict[str, Any]]:
    f = ask_mod.store_facts(s, run_id)
    reports: list[dict[str, Any]] = [{
        "agent": "Catalog reader",
        "headline": f"Read {f['products']} products in {f['collections']} collections. {f['out_of_stock']} sold out, {f['no_price']} without a price, {f['thin_description']} with a thin description, {f['few_images']} with fewer than three photos.",
        "facts": {k: f[k] for k in ("products", "collections", "out_of_stock", "no_price", "thin_description", "few_images")}}]
    top = sorted(ops, key=lambda o: -float(o.get("priority") or 0))[:4]
    if top:
        reports.append({"agent": "Conversion auditor", "headline": "Top open fixes: " + "; ".join(f"{o['title']} ({o['affected']} of {o['of_total'] or o['affected']})" for o in top) + ".",
                        "facts": {f"o{i}_{k}": int(o[k] or 0) for i, o in enumerate(top) for k in ("affected", "of_total")}})
    al = unread_alerts(s, store_id)
    if al:
        reports.append({"agent": "Monitor", "headline": f"{al['count']} unread alerts. Latest: " + "; ".join(al["items"]) + ".",
                        "facts": {"alerts": al["count"], **{f"a{i}": float(x) for i, x in enumerate(referee.NUM.findall(" ".join(al["items"])))}}})
    if tracked:
        reports.append({"agent": "Tracker", "headline": tracked["line"], "facts": {k: v for k, v in tracked.items() if isinstance(v, (int, float))}})
    else:
        reports.append({"agent": "Tracker", "headline": "No tracked visits yet, so nothing is said about real sales or traffic.", "facts": {}})
    return reports
