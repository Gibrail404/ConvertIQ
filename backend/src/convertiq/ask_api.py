"""Ask endpoints. Registered onto the main app with the shared dependencies."""
from __future__ import annotations

import base64
import time
from types import SimpleNamespace
from typing import Any

import httpx
from fastapi import Depends, HTTPException, Response
from sqlalchemy import select

from . import ask as ask_mod, auth, briefing, walkthrough as wt
from .config import get_settings
from .db import Audit, AskAnswer, AskCache, TtsCache, User, UserSecret, new_id
from .walkthrough_api import tracked_for

ROUTER_PER_HOUR = 120
MODEL_PER_HOUR = 30


def photo_cards(cards: list[dict]) -> list[dict]:
    """Product cards show only products that have a picture; a card with none left is dropped."""
    out = []
    for c in cards or []:
        if c.get("type") == "products":
            items = [p for p in c.get("items", []) if p.get("image")]
            if items:
                out.append({**c, "items": items})
        else:
            out.append(c)
    return out


def register(app, ctx: SimpleNamespace) -> None:
    db, current_user, own_store, readable_run = ctx.db, ctx.current_user, ctx.own_store, ctx.readable_run
    cfg = get_settings()

    @app.post("/v1/stores/{store_id}/ask")
    def ask(store_id: str, body: dict[str, Any], s=Depends(db), user: User = Depends(current_user)):
        t0 = time.perf_counter()
        st = own_store(store_id, user, s)
        q = str(body.get("q", "")).strip()[:400]
        if not q:
            raise HTTPException(422, "Ask a question.")
        if not ctx.limiter.allow("ask:" + user.id, ROUTER_PER_HOUR, 3600):
            raise HTTPException(429, "That is a lot of questions in an hour. Try again in a little while.")
        lang = "hi" if body.get("lang") == "hi" else "en"
        context = body.get("context") if isinstance(body.get("context"), dict) else {}
        base = f"/stores/{st.id}"
        run = readable_run(s, st.id)
        source, res = "rules", None
        if not run:
            msg = "I have nothing to look at yet. Scan the store first, then ask me anything."
            res = {"answer": msg, "say": msg, "cards": [], "actions": [], "tools": [], "intent": "empty"}
        else:
            a = s.scalar(select(Audit).where(Audit.store_id == st.id, Audit.status == "done").order_by(Audit.created.desc()).limit(1))
            routed = ask_mod.route(q, context)
            if routed:
                intent, params = routed
                if intent == "score":
                    params = {**params, "score": a.score if a else None}
                if intent == "report":
                    ops = [{"id": o.id, "key": o.key, "title": o.title, "affected": o.affected, "of_total": o.of_total, "priority": o.priority} for o in ask_mod.open_opps(s, st.id)]
                    params = {**params, "reports": briefing.gather(s, st.id, run.id, ops, tracked_for(s, st.id))}
                res = ask_mod.answer_rules(s, st, run.id, intent, params, base, tracked_for(s, st.id) if intent == "traffic" else None)
            if res is None:                                                # the router could not place it: cache, then the model, then an honest fallback
                key = ask_mod.cache_key(run.id, q)
                hit = s.get(AskCache, key)
                if hit:
                    res, source = {**hit.payload, "ai": {"calls": 0}}, "cache"
                else:
                    llm, calls = ctx.llm_for(s, user.id)
                    if llm is None:
                        res = {"answer": ask_mod.FALLBACK + " Add your Gemini key in Settings and I can handle open questions too.", "say": ask_mod.FALLBACK, "cards": [], "actions": [], "tools": [], "intent": "none"}
                        source = "fallback"
                    elif not ctx.limiter.allow("ask-model:" + user.id, MODEL_PER_HOUR, 3600):
                        res = {"answer": "You have used the open-question allowance for this hour. The common questions still work.", "say": "", "cards": [], "actions": [], "tools": [], "intent": "limited"}
                        source = "fallback"
                    else:
                        try:
                            res = ask_mod.ask_model(s, st.id, run.id, q, llm, base)
                        except Exception:
                            res = {"answer": "", "tools": [], "cards": [], "actions": [], "say": "", "verified": False, "ai": {"calls": 1}, "intent": "model"}
                        ctx.record_calls(s, user.id, calls)
                        if res.get("verified"):
                            source = "ai"
                            s.add(AskCache(key=key, store_id=st.id, payload={k: res[k] for k in ("answer", "say", "cards", "actions", "tools", "intent")}))
                        else:
                            source = "fallback"
                            res = {**res, "answer": ask_mod.FALLBACK, "say": ask_mod.FALLBACK, "actions": []}
                        res["ai"] = {**(res.get("ai") or {}), "prompt_tokens": sum(c.get("prompt_tokens", 0) for c in calls), "output_tokens": sum(c.get("output_tokens", 0) for c in calls)}
        spoken = "en"
        if lang == "hi" and res.get("answer") and res.get("intent") not in ("empty",):
            lkey = ask_mod.cache_key("loc-hi", res["answer"])
            hit = s.get(AskCache, lkey)
            if hit:
                res = {**res, **hit.payload}; spoken = "hi"
            else:
                llm, calls = ctx.llm_for(s, user.id)
                if llm is not None and ctx.limiter.allow("ask-loc:" + user.id, MODEL_PER_HOUR * 2, 3600):
                    loc, _u = ask_mod.localize(llm, res["answer"], res.get("say") or res["answer"])
                    ctx.record_calls(s, user.id, calls)
                    if loc:
                        s.add(AskCache(key=lkey, store_id=st.id, payload=loc))
                        res = {**res, **loc}; spoken = "hi"
        aid = new_id("aq")
        s.add(AskAnswer(id=aid, store_id=st.id, user_id=user.id, question=q, answer=res["answer"], say=res.get("say") or res["answer"], source=source))
        s.commit()
        return {"id": aid, "answer": res["answer"], "say": res.get("say") or res["answer"], "cards": photo_cards(res.get("cards", [])), "actions": res.get("actions", []), "source": source, "intent": res.get("intent"), "lang": spoken,
                "tools": res.get("tools", []), "ai": res.get("ai") or {"calls": 0, "prompt_tokens": 0, "output_tokens": 0}, "ms": round((time.perf_counter() - t0) * 1000)}

    @app.post("/v1/stores/{store_id}/ask/transcribe")
    def transcribe(store_id: str, body: dict[str, Any], s=Depends(db), user: User = Depends(current_user)):
        """Speech to text for browsers whose own speech recognition is missing or offline. One small Gemini call on the owner's key; the audio is not stored."""
        own_store(store_id, user, s)
        data, mime = str(body.get("audio", "")), str(body.get("mime", "audio/webm"))[:40]
        if not data or len(data) > 2_000_000 or not mime.startswith("audio/"):
            raise HTTPException(422, "Send a short recording.")
        if not ctx.limiter.allow("stt:" + user.id, 60, 3600):
            raise HTTPException(429, "Too many voice questions in an hour. Type this one.")
        llm, calls = ctx.llm_for(s, user.id)
        if llm is None:
            raise HTTPException(409, "Add your Gemini key in Settings to ask by voice in this browser.")
        hint = "Hindi (Devanagari) or English" if body.get("lang") == "hi" else "English"
        try:
            out = llm([{"role": "user", "parts": [{"inlineData": {"mimeType": mime, "data": data}}, {"text": f"Transcribe this short spoken question about an online store, in {hint}. Reply with only the words spoken. If there is no speech, reply with an empty string."}]}], None,
                      "You are a speech-to-text engine. Output only the transcript.")
            text = "".join(p.get("text", "") for p in (out.get("candidates") or [{}])[0].get("content", {}).get("parts", [])).strip().strip('"')[:400]
        except Exception:
            raise HTTPException(502, "I could not understand the recording. Try again or type.") from None
        ctx.record_calls(s, user.id, calls)
        s.commit()
        return {"text": text}

    @app.post("/v1/stores/{store_id}/ask/audio")
    def ask_audio(store_id: str, body: dict[str, Any], s=Depends(db), user: User = Depends(current_user)):
        """Neural voice for one stored answer. Only text we produced is ever spoken, cached by text so the same sentence is made once."""
        st = own_store(store_id, user, s)
        a = s.get(AskAnswer, str(body.get("id", "")))
        if not a or a.store_id != st.id:
            raise HTTPException(404, "Not found.")
        text = (a.say or a.answer)[:600]
        voice = str(body.get("voice") or wt.DEFAULT_VOICE)
        voice = voice if voice in wt.VOICES else wt.DEFAULT_VOICE
        lang = str(body.get("lang") or "en")
        lang = lang if lang in wt.LANGS else "en"
        key = wt.tts_key(voice, text, lang)
        hit = s.get(TtsCache, key)
        if hit:
            return Response(hit.data, media_type=hit.mime, headers={"X-Cache": "hit"})
        if not ctx.limiter.allow("tts:" + user.id, 40, 3600):
            raise HTTPException(429, "Too many voice requests. The browser voice still works.")
        sec = s.get(UserSecret, user.id)
        gkey = auth.decrypt(sec.llm_key_enc) if sec else ""
        if not gkey:
            raise HTTPException(409, "Add your Gemini key in Settings to use the neural voice.")
        if app.state.llm_override is not None:
            pcm, usage = b"\x00\x00" * 2400, {}
        else:
            try:
                r = httpx.post(f"https://generativelanguage.googleapis.com/v1beta/models/{cfg.tts_model}:generateContent", headers={"x-goog-api-key": gkey}, timeout=60,
                               json={"contents": [{"parts": [{"text": wt.tts_text(text, lang)}]}], "generationConfig": {"responseModalities": ["AUDIO"], "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": voice}}}}})
                r.raise_for_status()
                j = r.json()
                pcm = base64.b64decode(j["candidates"][0]["content"]["parts"][0]["inlineData"]["data"])
                u = j.get("usageMetadata") or {}
                usage = {"model": cfg.tts_model, "status": r.status_code, "prompt_tokens": int(u.get("promptTokenCount") or 0), "output_tokens": int(u.get("candidatesTokenCount") or 0), "total_tokens": int(u.get("totalTokenCount") or 0)}
            except Exception:
                raise HTTPException(502, "The voice service did not answer. The browser voice still works.") from None
        wav = wt.pcm_to_wav(pcm)
        s.add(TtsCache(key=key, mime="audio/wav", data=wav))
        if usage:
            ctx.record_calls(s, user.id, [usage])
        s.commit()
        return Response(wav, media_type="audio/wav", headers={"X-Cache": "miss"})
