"""The weekly briefing: what changed since the last read, in a few spoken sentences.

Built from stored scans only: no model call, no new fetch. Every number comes from the database, so nothing here can be invented.
"""
from __future__ import annotations

import datetime as dt
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from .db import Alert, Opportunity, ScoreSnapshot, Store, now

WEEK = dt.timedelta(days=7)


def _scores(s: Session, store_id: str) -> tuple[ScoreSnapshot | None, ScoreSnapshot | None]:
    rows = list(s.scalars(select(ScoreSnapshot).where(ScoreSnapshot.store_id == store_id, ScoreSnapshot.module == "overall").order_by(ScoreSnapshot.created.desc()).limit(30)))
    rows = [r for r in rows if r.score is not None]
    if not rows:
        return None, None
    cur = rows[0]
    older = [r for r in rows[1:] if r.run_id != cur.run_id]
    week_ago = [r for r in older if r.created <= cur.created - dt.timedelta(days=6)]
    return cur, (week_ago[0] if week_ago else (older[0] if older else None))


def build(s: Session, st: Store, lang: str = "en") -> dict[str, Any]:
    hi = lang == "hi"
    cur, prev = _scores(s, st.id)
    since = now() - WEEK
    opens = list(s.scalars(select(Opportunity).where(Opportunity.store_id == st.id, Opportunity.status == "open").order_by(Opportunity.priority.desc())))
    fixed = [o for o in s.scalars(select(Opportunity).where(Opportunity.store_id == st.id, Opportunity.status.in_(("resolved", "done")), Opportunity.updated >= since))]
    alerts = list(s.scalars(select(Alert).where(Alert.store_id == st.id, Alert.created >= since)))
    items: list[dict[str, Any]] = []
    facts: dict[str, Any] = {"open": len(opens), "fixed": len(fixed), "alerts": len(alerts)}
    if cur is None:
        text = "अभी कोई स्कैन नहीं है। पहले स्टोर स्कैन कीजिए।" if hi else "There is no scan yet. Scan the store first."
        return {"has_data": False, "headline": text, "say": text, "items": [], "facts": facts}
    score = round(cur.score)
    facts["score"] = score
    if prev is not None:
        d = round(cur.score) - round(prev.score)
        facts["score_change"] = d
        days = max(1, (cur.created - prev.created).days)
        facts["days"] = days
        if d > 0:
            t = f"आपका हेल्थ स्कोर {days} दिन में {d} बढ़कर 100 में से {score} हो गया।" if hi else f"Your store health score rose by {d} in {days} days, to {score} out of 100."
        elif d < 0:
            t = f"आपका हेल्थ स्कोर {days} दिन में {-d} घटकर 100 में से {score} रह गया।" if hi else f"Your store health score fell by {-d} in {days} days, to {score} out of 100."
        else:
            t = f"आपका हेल्थ स्कोर {days} दिन से 100 में से {score} पर स्थिर है।" if hi else f"Your store health score is steady at {score} out of 100 over {days} days."
        items.append({"kind": "score", "text": t})
    else:
        items.append({"kind": "score", "text": f"आपका हेल्थ स्कोर 100 में से {score} है। तुलना के लिए दूसरा स्कैन चाहिए।" if hi else f"Your store health score is {score} out of 100. One more scan is needed to compare."})
    if fixed:
        items.append({"kind": "fixed", "text": f"इस हफ़्ते {len(fixed)} काम पूरे हुए।" if hi else f"{len(fixed)} {'thing was' if len(fixed) == 1 else 'things were'} fixed this week."})
    if alerts:
        items.append({"kind": "alerts", "text": f"इस हफ़्ते {len(alerts)} अलर्ट आए।" if hi else f"{len(alerts)} {'alert' if len(alerts) == 1 else 'alerts'} came up this week."})
    if opens:
        top = opens[0]
        facts["top"] = top.title
        items.append({"kind": "next", "text": (f"{len(opens)} काम बाकी हैं। सबसे ज़रूरी: {top.title}।" if hi else f"{len(opens)} {'task is' if len(opens) == 1 else 'tasks are'} still open. The most important one: {top.title}.")})
    else:
        items.append({"kind": "next", "text": "कोई खुला काम नहीं है।" if hi else "Nothing is open right now."})
    say = " ".join(i["text"] for i in items)
    return {"has_data": True, "headline": items[0]["text"], "say": say, "items": items, "facts": facts, "as_of": cur.created.isoformat()}
