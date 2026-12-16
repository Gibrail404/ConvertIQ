"""Walkthrough endpoints. Registered onto the main app with the shared dependencies (see intel.register)."""
from __future__ import annotations

import base64
import datetime as dt
import secrets
from types import SimpleNamespace
from typing import Any

import httpx
from fastapi import BackgroundTasks, Depends, HTTPException, Response
from sqlalchemy import func, select

from . import ask as ask_mod, auth, briefing, capture as capture_mod, livepage, walkthrough as wt
from .safefetch import FetchError
from .config import get_settings
from .db import Audit, Event, Opportunity, PageCapture, Store, StoreCollection, StoreProduct, TtsCache, User, UserSecret, Walkthrough, new_id, now

SHARE_DAYS = 7
CAPTURE_MAX_PAGES = 4
CAPTURE_FRESH_HOURS = 24
TTS_MAX_CHARS = 420


def tracked_for(s, store_id: str, days: int = 14, lang: str = "en") -> dict[str, Any] | None:
    t1 = now(); t0 = t1 - dt.timedelta(days=days); tp = t0 - dt.timedelta(days=days)

    def n(typ: str, a: dt.datetime, b: dt.datetime) -> int:
        return s.scalar(select(func.count(func.distinct(Event.visitor))).where(Event.store_id == store_id, Event.type == typ, Event.ts >= a, Event.ts < b)) or 0
    return wt.tracked_line({"visitors": n("pageview", t0, t1), "carts": n("add_to_cart", t0, t1)}, {"visitors": n("pageview", tp, t0), "carts": n("add_to_cart", tp, t0)}, days, lang)


def register(app, ctx: SimpleNamespace) -> None:
    db, current_user, own_store, readable_run = ctx.db, ctx.current_user, ctx.own_store, ctx.readable_run
    cfg = get_settings()

    tracked = tracked_for

    def captures_for(s, store_id: str, steps: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
        out: dict[str, dict[str, Any]] = {}
        for st in steps:
            row = s.scalar(select(PageCapture).where(PageCapture.store_id == store_id, PageCapture.url == st["page_url"], PageCapture.viewport == "desktop").order_by(PageCapture.created.desc()).limit(1))
            if row:
                out[st["page_url"]] = {"capture_id": row.id, "width": row.width, "height": row.height, "elements": row.elements}
        return out

    def preview(s, w: Walkthrough, st: dict[str, Any], store: Store | None) -> dict[str, Any]:
        """Real content for the page drawing, from the stored scan, so the tour never shows an empty box when there is no screenshot."""
        def card(p: StoreProduct) -> dict[str, Any]:
            return {"title": p.title, "price": p.price, "currency": p.currency, "image": p.image, "words": p.description_words, "in_stock": p.in_stock, "images": p.images}
        base = [StoreProduct.run_id == w.run_id]
        prods = s.scalars(select(StoreProduct).where(*base).order_by(StoreProduct.title).limit(8)).all()
        one = s.scalar(select(StoreProduct).where(*base, StoreProduct.url == st["page_url"]).limit(1)) or (prods[0] if prods else None)
        return {"store": (store.name or store.host) if store else "", "host": store.host if store else "", "product": card(one) if one else None, "grid": [card(p) for p in prods[:6]]}

    def examples_for(s, run_id: str, ops: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
        """Real names from this store for each finding, so every step says which products or pages, and the tour points at one of them."""
        out: dict[str, dict[str, Any]] = {}
        prod = {p.url: p.title for p in s.scalars(select(StoreProduct).where(StoreProduct.run_id == run_id))}
        coll = {c.url: c.title for c in s.scalars(select(StoreCollection).where(StoreCollection.run_id == run_id))}
        for op in ops:
            urls = [str(e.get("entity_ref") or "") for e in (op.get("evidence") or {}).get("examples", []) if str(e.get("entity_ref") or "").startswith("http")]
            names = [prod[u] for u in urls if u in prod] or [coll[u] for u in urls if u in coll]
            ex: dict[str, Any] = {"names": list(dict.fromkeys(n for n in names if n))[:3]}
            if urls:
                ex["url"] = urls[0]
            out[op["key"]] = ex
        sold = s.scalars(select(StoreProduct).where(StoreProduct.run_id == run_id, StoreProduct.in_stock.is_(False)).order_by(StoreProduct.price.desc()).limit(3)).all()
        if sold and any(o["key"] == "stock" for o in ops):
            out["stock"] = {"names": [p.title for p in sold if p.title], "url": sold[0].url, "role": "button"}
        return out

    def view(s, w: Walkthrough) -> dict[str, Any]:
        caps = captures_for(s, w.store_id, w.steps)
        store = s.get(Store, w.store_id)
        steps = []
        for st in w.steps:
            c = caps.get(st["page_url"])
            steps.append({**st, "image": bool(c), "box": (c or {}).get("elements", {}).get(st["role"]), "capture_id": (c or {}).get("capture_id"), "preview": preview(s, w, st, store)})
        return {"id": w.id, "run_id": w.run_id, "polished": w.polished, "ai": w.ai, "steps": steps, "created": w.created.isoformat(),
                "shared": bool(w.share_token and w.share_expires and w.share_expires > now()), "share_expires": w.share_expires.isoformat() if w.share_expires else None,
                "capture_available": cfg.capture_enabled and capture_mod.available(), "estimate_polish": wt.estimate_tokens(w.steps)}

    def latest(s, store_id: str) -> Walkthrough | None:
        return s.scalar(select(Walkthrough).where(Walkthrough.store_id == store_id).order_by(Walkthrough.created.desc()).limit(1))

    def polish_job(wid: str, user_id: str, lang: str = "en", reports: list[dict[str, Any]] | None = None) -> None:
        """Background: one model call for the whole tour, then stored. Opens its own session; failures leave the template tour as it is."""
        with ctx.SessionLocal() as s:
            w = s.get(Walkthrough, wid)
            if not w or w.polished:
                return
            llm, calls = ctx.llm_for(s, user_id)
            steps, info = wt.polish(w.steps, llm, reports, lang)
            w.ai = info                          # token counts are what the model reply reported
            if info.get("accepted"):
                w.steps = steps
            w.polished = True                    # tried once for this content; never tried again for the same hash, accepted or not
            ctx.record_calls(s, user_id, calls)
            s.commit()

    @app.get("/v1/stores/{store_id}/walkthrough")
    def get_walkthrough(store_id: str, s=Depends(db), user: User = Depends(current_user)):
        st = own_store(store_id, user, s)
        w = latest(s, st.id)
        return view(s, w) if w else None

    @app.post("/v1/stores/{store_id}/walkthrough")
    def build_walkthrough(store_id: str, bg: BackgroundTasks, polish: bool = False, lang: str = "en", s=Depends(db), user: User = Depends(current_user)):
        """Builds the tour from stored findings: no model call, no network. Same inputs return the stored tour. polish=true adds ONE background wording call."""
        st = own_store(store_id, user, s)
        run = readable_run(s, st.id)
        if not run:
            raise HTTPException(409, "Scan the store first.")
        ops = [{"id": o.id, "key": o.key, "title": o.title, "affected": o.affected, "of_total": o.of_total, "priority": o.priority, "effort": o.effort, "severity": o.severity, "evidence": o.evidence}
               for o in s.scalars(select(Opportunity).where(Opportunity.store_id == st.id, Opportunity.status == "open"))]
        a = s.scalar(select(Audit).where(Audit.store_id == st.id, Audit.status == "done").order_by(Audit.created.desc()).limit(1))
        products = s.scalar(select(func.count()).select_from(StoreProduct).where(StoreProduct.run_id == run.id)) or 0
        lang = lang if lang in wt.LANGS else "en"
        trk = tracked(s, st.id, 14, lang)
        al = briefing.unread_alerts(s, st.id)
        facts = ask_mod.store_facts(s, run.id)
        snap = {"name": (st.host or "").removeprefix("www."), "collections": facts["collections"], "no_price": facts["no_price"], "few_images": facts["few_images"], "thin_description": facts["thin_description"], "out_of_stock": facts["out_of_stock"]}
        steps = wt.build_script(st.url, a.score if a else None, products, ops, trk, lang, al, snap, examples_for(s, run.id, ops))
        h = wt.content_hash(steps)
        w = s.scalar(select(Walkthrough).where(Walkthrough.store_id == st.id, Walkthrough.content_hash == h).limit(1))
        if not w:
            w = Walkthrough(id=new_id("wt"), store_id=st.id, run_id=run.id, content_hash=h, steps=steps)
            s.add(w)
            s.commit()
        if polish and not w.polished:
            llm, _ = ctx.llm_for(s, user.id)
            if llm is not None:
                bg.add_task(polish_job, w.id, user.id, lang, briefing.gather(s, st.id, run.id, ops, tracked(s, st.id, 14, "en")))
        return view(s, w)

    @app.post("/v1/stores/{store_id}/walkthrough/capture")
    def capture_pages(store_id: str, bg: BackgroundTasks, s=Depends(db), user: User = Depends(current_user)):
        """Takes screenshots for the tour's pages where this server has a browser; otherwise says so and the tour draws a wireframe."""
        st = own_store(store_id, user, s)
        w = latest(s, st.id)
        if not w:
            raise HTTPException(409, "Build the tour first.")
        if not (cfg.capture_enabled and capture_mod.available()):
            return {"available": False, "note": "No browser on this server, the tour uses a drawn wireframe."}
        fresh = now() - dt.timedelta(hours=CAPTURE_FRESH_HOURS)
        urls = []
        for step in w.steps:
            u = step["page_url"]
            if u in urls:
                continue
            if s.scalar(select(func.count()).select_from(PageCapture).where(PageCapture.store_id == st.id, PageCapture.url == u, PageCapture.created >= fresh)):
                continue                     # a fresh screenshot already exists: do not take another
            urls.append(u)
        urls = urls[:CAPTURE_MAX_PAGES]
        roles = sorted({x["role"] for x in w.steps})

        def job(store_id: str, urls: list[str]) -> None:
            for u in urls:
                try:
                    r = capture_mod.capture(u, "desktop", roles)
                except Exception:
                    continue
                with ctx.SessionLocal() as s2:
                    s2.add(PageCapture(id=new_id("pc"), store_id=store_id, url=u, viewport="desktop", width=r["width"], height=r["height"], image=r["image"], elements=r["elements"]))
                    s2.commit()
        if urls:
            bg.add_task(job, st.id, urls)
        return {"available": True, "queued": len(urls), "reused": len({x['page_url'] for x in w.steps}) - len(urls)}

    @app.get("/v1/stores/{store_id}/walkthrough/image/{capture_id}")
    def image(store_id: str, capture_id: str, s=Depends(db), user: User = Depends(current_user)):
        st = own_store(store_id, user, s)
        c = s.get(PageCapture, capture_id)
        if not c or c.store_id != st.id:
            raise HTTPException(404, "Not found.")
        return Response(c.image, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=86400"})

    @app.get("/v1/stores/{store_id}/walkthrough/page")
    def live_page(store_id: str, url: str, s=Depends(db), user: User = Depends(current_user)):
        """The store's real page, sanitised, for the tour's browser frame. Only pages of the owner's own store."""
        st = own_store(store_id, user, s)
        if not livepage.same_site(url, st.url):
            raise HTTPException(422, "That page is not on this store.")
        if not ctx.limiter.allow("livepage:" + user.id, 60, 60):
            raise HTTPException(429, "Slow down a little.")
        try:
            return livepage.render(url)
        except FetchError as e:
            raise HTTPException(502, str(e)) from None

    def speak(s, user: User, text: str, voice: str, lang: str) -> Response:
        """The neural voice for text we wrote, cached by text. Used by the tour and the weekly briefing."""
        key = wt.tts_key(voice, text, lang)
        hit = s.get(TtsCache, key)
        if hit:
            return Response(hit.data, media_type=hit.mime, headers={"X-Cache": "hit", "Cache-Control": "private, max-age=604800"})
        if not ctx.limiter.allow("tts:" + user.id, 40, 3600):
            raise HTTPException(429, "Too many voice requests. The browser voice still works.")
        sec = s.get(UserSecret, user.id)
        gkey = auth.decrypt(sec.llm_key_enc) if sec else ""
        if not gkey:
            raise HTTPException(409, "Add your Gemini key in Settings to use the neural voice. The browser voice works without it.")
        if app.state.llm_override is not None:             # tests: no network
            pcm, usage = b"\x00\x00" * 2400, {}
        else:
            try:
                r = httpx.post(f"https://generativelanguage.googleapis.com/v1beta/models/{cfg.tts_model}:generateContent", headers={"x-goog-api-key": gkey}, timeout=60,
                               json={"contents": [{"parts": [{"text": wt.tts_text(text, lang)}]}], "generationConfig": {"responseModalities": ["AUDIO"], "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": voice}}}}})
                r.raise_for_status()
                body_j = r.json()
                pcm = base64.b64decode(body_j["candidates"][0]["content"]["parts"][0]["inlineData"]["data"])
                u = body_j.get("usageMetadata") or {}
                usage = {"model": cfg.tts_model, "status": r.status_code, "prompt_tokens": int(u.get("promptTokenCount") or 0), "output_tokens": int(u.get("candidatesTokenCount") or 0), "total_tokens": int(u.get("totalTokenCount") or 0)}
            except Exception:
                raise HTTPException(502, "The voice service did not answer. The browser voice still works.") from None
        wav = wt.pcm_to_wav(pcm)
        s.add(TtsCache(key=key, mime="audio/wav", data=wav))
        if usage:
            ctx.record_calls(s, user.id, [usage])
        s.commit()
        return Response(wav, media_type="audio/wav", headers={"X-Cache": "miss"})

    # ---------- audio: free browser voice by default; neural voice only on request, cached by text ----------
    @app.post("/v1/stores/{store_id}/walkthrough/audio")
    def audio(store_id: str, body: dict[str, Any], s=Depends(db), user: User = Depends(current_user)):
        st = own_store(store_id, user, s)
        w = latest(s, st.id)
        n = body.get("n")
        if not w or not isinstance(n, int) or not 0 <= n < len(w.steps):
            raise HTTPException(422, "Choose a step of the tour.")
        text = w.steps[n]["say"][:TTS_MAX_CHARS]          # only text we wrote ever reaches the voice model
        voice = str(body.get("voice") or wt.DEFAULT_VOICE)
        voice = voice if voice in wt.VOICES else wt.DEFAULT_VOICE
        lang = str(body.get("lang") or "en")
        lang = lang if lang in wt.LANGS else "en"
        return speak(s, user, text, voice, lang)

    # ---------- weekly briefing: what changed since the last read, spoken ----------
    def weekly_text(s, st: Store, lang: str) -> dict[str, Any]:
        from . import weekly
        return weekly.build(s, st, lang if lang in wt.LANGS else "en")

    @app.get("/v1/stores/{store_id}/briefing/weekly")
    def weekly_briefing(store_id: str, lang: str = "en", s=Depends(db), user: User = Depends(current_user)):
        return weekly_text(s, own_store(store_id, user, s), lang)

    @app.post("/v1/stores/{store_id}/briefing/weekly/audio")
    def weekly_audio(store_id: str, body: dict[str, Any], s=Depends(db), user: User = Depends(current_user)):
        st = own_store(store_id, user, s)
        lang = str(body.get("lang") or "en"); lang = lang if lang in wt.LANGS else "en"
        voice = str(body.get("voice") or wt.DEFAULT_VOICE); voice = voice if voice in wt.VOICES else wt.DEFAULT_VOICE
        b = weekly_text(s, st, lang)
        if not b["has_data"]:
            raise HTTPException(409, "Scan the store first.")
        return speak(s, user, b["say"][:TTS_MAX_CHARS], voice, lang)      # only text we built from stored scans reaches the voice

    # ---------- share: read-only, expires, no store internals ----------
    @app.post("/v1/stores/{store_id}/walkthrough/share")
    def share(store_id: str, s=Depends(db), user: User = Depends(current_user)):
        st = own_store(store_id, user, s)
        w = latest(s, st.id)
        if not w:
            raise HTTPException(409, "Build the tour first.")
        w.share_token, w.share_expires = secrets.token_urlsafe(24), now() + dt.timedelta(days=SHARE_DAYS)
        s.commit()
        return {"token": w.share_token, "expires": w.share_expires.isoformat()}

    @app.delete("/v1/stores/{store_id}/walkthrough/share")
    def unshare(store_id: str, s=Depends(db), user: User = Depends(current_user)):
        st = own_store(store_id, user, s)
        w = latest(s, st.id)
        if w:
            w.share_token, w.share_expires = None, None
            s.commit()
        return {"ok": True}

    def shared(s, token: str) -> Walkthrough:
        w = s.scalar(select(Walkthrough).where(Walkthrough.share_token == token))
        if not w or not w.share_expires or w.share_expires <= now():
            raise HTTPException(404, "This link has expired or was turned off.")
        return w

    @app.get("/v1/share/walkthrough/{token}")
    def shared_view(token: str, s=Depends(db)):
        w = shared(s, token)
        v = view(s, w)
        for st in v["steps"]:                          # a public viewer gets the words and the pictures only
            st.pop("fix", None); st.pop("facts", None); st.pop("evidence", None); st.pop("capture_id", None)
            st["image"] = st["image"]
        return {"steps": v["steps"], "created": v["created"], "expires": v["share_expires"]}

    @app.get("/v1/share/walkthrough/{token}/image/{n}")
    def shared_image(token: str, n: int, s=Depends(db)):
        w = shared(s, token)
        if not 0 <= n < len(w.steps):
            raise HTTPException(404, "Not found.")
        c = captures_for(s, w.store_id, [w.steps[n]]).get(w.steps[n]["page_url"])
        row = s.get(PageCapture, c["capture_id"]) if c else None
        if not row:
            raise HTTPException(404, "Not found.")
        return Response(row.image, media_type="image/jpeg", headers={"Cache-Control": "public, max-age=3600"})
