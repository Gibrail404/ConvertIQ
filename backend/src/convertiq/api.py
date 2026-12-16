from __future__ import annotations

import logging
import datetime as dt
import re
import secrets
import time
from collections import defaultdict
from pathlib import Path
from typing import Any

from fastapi import BackgroundTasks, Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from . import ask_api, walkthrough_api, agent as agent_mod, crawl as crawl_mod, intel as intel_mod, monitor as monitor_mod, shared as shared_mod, preview as preview_mod, queue as queue_mod, auth, connectors, gsc, referee, signals as signals_mod, stats
from .assign import bucket, variant_name
from .audit import run_audit
from .config import get_settings
from .db import Audit, CrawlRun, Finding, PageSignal, ScoreSnapshot, Event, StoreCollection, StoreEdge, StorePage, StoreProduct, Experiment, GeminiUsage, GoogleLink, Recommendation, Session as DbSession, Store, User, UserSecret, make_engine, make_sessionmaker, new_id, now
from .safefetch import FetchError

PUBLIC_PREFIXES = ("/v1/collect", "/v1/assign", "/v1/snippet.js")
EVENT_TYPES = {"pageview", "product_view", "add_to_cart", "begin_checkout", "purchase", "exposure", "custom"}
SNIPPET = (Path(__file__).parent / "snippet.js").read_text()


class SignupIn(BaseModel):
    email: str = Field(min_length=5, max_length=255)
    password: str = Field(min_length=8, max_length=200)
    name: str = Field(default="", max_length=120)


class LoginIn(BaseModel):
    email: str
    password: str


class StoreIn(BaseModel):
    url: str = Field(min_length=3, max_length=500)


class ExperimentIn(BaseModel):
    name: str = Field(min_length=3, max_length=200)
    hypothesis: str = Field(default="", max_length=1000)
    path_match: str = Field(default="/", max_length=200)
    primary_event: str = "add_to_cart"
    changes: list[dict[str, Any]] = Field(default_factory=list, max_length=20)
    base_rate: float | None = Field(default=None, gt=0, lt=1)
    rel_mde: float = Field(default=0.15, gt=0.01, le=2)


class ConnectIn(BaseModel):
    kind: str
    shop: str = Field(default="", max_length=255)
    secret: str = Field(default="", max_length=500)
    key: str = Field(default="", max_length=200)


class KeyBody(BaseModel):
    api_key: str = Field(min_length=20, max_length=200)
    model: str = Field(default="", max_length=80)


def create_app(shared: shared_mod.Shared | None = None) -> FastAPI:
    cfg = get_settings()
    engine = make_engine(cfg.database_url)
    SessionLocal = make_sessionmaker(engine)
    limiter = shared or shared_mod.Shared.from_url(cfg.redis_url)
    worker = queue_mod.Worker(SessionLocal, {})
    app = FastAPI(title="ConvertIQ API", version="0.2.0")
    from starlette.middleware.gzip import GZipMiddleware
    app.add_middleware(GZipMiddleware, minimum_size=1024)   # smaller JSON on the wire

    # ---------- CORS: public collection endpoints are open to any store; everything else only to our own web app ----------
    @app.middleware("http")
    async def cors(request: Request, call_next):
        origin = request.headers.get("origin", "")
        public = request.url.path.startswith(PUBLIC_PREFIXES)
        allow = "*" if public else (origin if origin in cfg.cors_origins else None)
        if request.method == "OPTIONS":
            resp = Response(status_code=204)
        else:
            try:
                resp = await call_next(request)
            except Exception:
                logging.getLogger("convertiq").exception("Unhandled error on %s %s", request.method, request.url.path)
                resp = JSONResponse({"detail": "Something went wrong on our side."}, status_code=500)
        if allow:
            resp.headers["Access-Control-Allow-Origin"] = allow
            resp.headers["Access-Control-Allow-Headers"] = "authorization, content-type"
            resp.headers["Access-Control-Allow-Methods"] = "GET, POST, PUT, DELETE, OPTIONS"
            if allow != "*":
                resp.headers["Vary"] = "Origin"
        return resp

    def db():
        s = SessionLocal()
        try:
            yield s
        finally:
            s.close()

    def ip_of(request: Request) -> str:
        return (request.headers.get("x-forwarded-for", "").split(",")[0].strip() or (request.client.host if request.client else "?"))

    def current_user(request: Request, s=Depends(db)) -> User:
        h = request.headers.get("authorization", "")
        if not h.lower().startswith("bearer "):
            raise HTTPException(401, "Please sign in.")
        sess = s.get(DbSession, auth.token_hash(h[7:].strip()))
        if not sess or sess.expires < now():
            raise HTTPException(401, "Your session has ended. Please sign in again.")
        u = s.get(User, sess.user_id)
        if not u:
            raise HTTPException(401, "Please sign in.")
        return u

    def own_store(store_id: str, user: User, s) -> Store:
        st = s.get(Store, store_id)
        if not st or st.user_id != user.id:
            raise HTTPException(404, "Store not found.")       # same answer for 'not yours' and 'does not exist'
        return st

    # ---------- health ----------
    @app.get("/health")
    def health():
        return {"ok": True}

    @app.get("/ready")
    def ready():
        """Readiness for a load balancer: can this replica reach the database? Redis trouble is reported but does not remove the replica, since the API still works without it."""
        try:
            with SessionLocal() as qs:
                qs.execute(select(1))
        except Exception:
            return JSONResponse({"ready": False, "database": "down"}, status_code=503)
        return {"ready": True, "database": "up", "shared_state": limiter.backend, "degraded": not limiter.ping(), "worker": cfg.worker_mode}

    @app.get("/v1/usage")
    def usage(s=Depends(db), user: User = Depends(current_user)):
        return gemini_state(s, user.id)

    @app.put("/v1/settings/llm-key")
    def save_llm_key(body: KeyBody, request: Request, s=Depends(db), user: User = Depends(current_user)):
        if not limiter.allow("key:" + user.id, 10, 3600):
            raise HTTPException(429, "Too many attempts. Try again in an hour.")
        key = body.api_key.strip()
        if re.search(r"\s", key) or key.startswith(("sk-", "sk_")):
            raise HTTPException(422, "This does not look like a Gemini API key. Create one in Google AI Studio. Keys from other providers do not work here.")
        ok, why = (app.state.key_check or agent_mod.check_gemini_key)(key)
        if not ok:
            raise HTTPException(422, why)
        sec = s.get(UserSecret, user.id)
        if sec:
            sec.llm_key_enc, sec.llm_key_last4, sec.llm_model, sec.updated = auth.encrypt(key), key[-4:], body.model.strip(), now()
        else:
            s.add(UserSecret(user_id=user.id, llm_key_enc=auth.encrypt(key), llm_key_last4=key[-4:], llm_model=body.model.strip()))
        s.commit()
        return gemini_state(s, user.id)

    @app.post("/v1/settings/llm-key/check")
    def check_llm_key(s=Depends(db), user: User = Depends(current_user)):
        """Ask Google right now about this user's key and model. Free for the user, and records what Google answers."""
        if not limiter.allow("keycheck:" + user.id, 30, 3600):
            raise HTTPException(429, "Too many checks. Try again later.")
        sec = s.get(UserSecret, user.id)
        key = auth.decrypt(sec.llm_key_enc) if sec else None
        if not key:
            raise HTTPException(404, "No Gemini key saved.")
        res = (app.state.live_check or agent_mod.gemini_live_check)(key, sec.llm_model or cfg.gemini_model)
        if res["status"] in (401, 403, 429) or (res["status"] == 400):
            record_calls(s, user.id, [{"model": res["model"], "status": res["status"], "reason": res.get("reason"), "retry_seconds": res.get("retry_seconds"), "daily": res.get("daily")}])
            s.commit()
        return {"check": res, "usage": gemini_state(s, user.id)}

    @app.delete("/v1/settings/llm-key")
    def delete_llm_key(s=Depends(db), user: User = Depends(current_user)):
        sec = s.get(UserSecret, user.id)
        if sec:
            s.delete(sec); s.commit()
        return gemini_state(s, user.id)

    @app.get("/v1/meta")
    def meta():
        return {"version": "0.2.0", "llm_configured": bool(cfg.gemini_api_key), "snippet_url": f"{cfg.public_api_url}/v1/snippet.js"}

    # ---------- auth ----------
    @app.post("/v1/auth/signup")
    def signup(body: SignupIn, request: Request, s=Depends(db)):
        if not limiter.allow("signup:" + ip_of(request), 10, 3600):
            raise HTTPException(429, "Too many sign-ups from this address. Try again later.")
        email = body.email.strip().lower()
        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
            raise HTTPException(422, "Enter a valid email address.")
        u = User(id=new_id("u"), email=email, name=body.name.strip(), pw_hash=auth.hash_password(body.password))
        s.add(u)
        try:
            s.flush()
        except IntegrityError:
            s.rollback()
            raise HTTPException(409, "An account with this email already exists.") from None
        token = auth.new_session(s, u.id)
        s.commit()
        return {"token": token, "user": {"id": u.id, "email": u.email, "name": u.name}}

    @app.post("/v1/auth/login")
    def login(body: LoginIn, request: Request, s=Depends(db)):
        if not limiter.allow("login:" + ip_of(request), 20, 600):
            raise HTTPException(429, "Too many attempts. Try again in a few minutes.")
        u = s.scalar(select(User).where(User.email == body.email.strip().lower()))
        if not u or not auth.verify_password(body.password, u.pw_hash):
            raise HTTPException(401, "Email or password is not right.")
        token = auth.new_session(s, u.id)
        s.commit()
        return {"token": token, "user": {"id": u.id, "email": u.email, "name": u.name}}

    @app.post("/v1/auth/logout")
    def logout(request: Request, s=Depends(db), user: User = Depends(current_user)):
        sess = s.get(DbSession, auth.token_hash(request.headers["authorization"][7:].strip()))
        if sess:
            s.delete(sess)
            s.commit()
        return {"ok": True}

    @app.get("/v1/me")
    def me(user: User = Depends(current_user)):
        return {"id": user.id, "email": user.email, "name": user.name}

    # ---------- stores and audits ----------
    def store_out(st: Store, s) -> dict[str, Any]:
        a = s.scalar(select(Audit).where(Audit.store_id == st.id).order_by(Audit.created.desc()).limit(1))
        ev = s.scalar(select(func.count()).select_from(Event).where(Event.store_id == st.id)) or 0
        return {"id": st.id, "url": st.url, "host": st.host, "name": st.name or st.host, "platform": st.platform, "is_demo": st.is_demo, "created": st.created.isoformat(),
                "public_key": st.public_key, "snippet_seen": st.snippet_seen.isoformat() if st.snippet_seen else None, "events": ev,
                "logo": ((a.result or {}).get("logo") if a and isinstance(a.result, dict) else None),
                "connector": ({"kind": st.connector.get("kind"), "shop": st.connector.get("shop")} if st.connector else None),
                "audit": ({"id": a.id, "status": a.status, "score": a.score, "created": a.created.isoformat(), "error": a.error} if a else None)}

    app.state.llm_override = None
    app.state.worker = worker
    app.state.shared = limiter            # rate limits and live traces: Redis when configured, so replicas agree
    app.state.key_check = None            # tests replace these; by default a key is checked against Google itself
    app.state.live_check = None

    def month_start() -> dt.datetime:
        return now().replace(day=1, hour=0, minute=0, second=0, microsecond=0)

    def reset_at(info: dict[str, Any]) -> dt.datetime | None:
        """When Google says the limit lifts: its own retry delay, or for a daily quota the next midnight Pacific time (Google's documented reset)."""
        if info.get("daily"):
            from zoneinfo import ZoneInfo
            pac = dt.datetime.now(ZoneInfo("America/Los_Angeles"))
            nxt = (pac + dt.timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
            return nxt.astimezone(dt.timezone.utc).replace(tzinfo=None)
        return now() + dt.timedelta(seconds=info.get("retry_seconds") or 60)

    def record_calls(s, user_id: str, calls: list[dict[str, Any]]) -> None:
        for c in calls:
            limited = c["status"] == 429
            s.add(GeminiUsage(id=new_id("gu"), user_id=user_id, model=c.get("model", ""), status=c["status"], prompt_tokens=c.get("prompt_tokens", 0), output_tokens=c.get("output_tokens", 0),
                              total_tokens=c.get("total_tokens", 0), reason=(c.get("reason") or "")[:220], daily=bool(c.get("daily")), retry_at=reset_at(c) if limited else None))

    def gemini_state(s, user_id: str) -> dict[str, Any]:
        """Everything here was measured: tokens and status come from Google's own responses to calls made with this user's key."""
        sec = s.get(UserSecret, user_id)
        out: dict[str, Any] = {"has_key": bool(sec), "key_last4": sec.llm_key_last4 if sec else None, "model": (sec.llm_model if sec and sec.llm_model else cfg.gemini_model),
                               "state": "no_key", "reason": None, "retry_at": None, "prompt_tokens": 0, "output_tokens": 0, "total_tokens": 0, "calls": 0, "last_call": None, "last_status": None}
        if not sec:
            return out
        ms = month_start()
        ok = (GeminiUsage.user_id == user_id, GeminiUsage.ts >= ms, GeminiUsage.status == 200)
        pt, ot, tt, n = s.execute(select(func.coalesce(func.sum(GeminiUsage.prompt_tokens), 0), func.coalesce(func.sum(GeminiUsage.output_tokens), 0), func.coalesce(func.sum(GeminiUsage.total_tokens), 0), func.count()).where(*ok)).one()
        out.update(state="ok", prompt_tokens=int(pt), output_tokens=int(ot), total_tokens=int(tt), calls=int(n))
        last = s.scalar(select(GeminiUsage).where(GeminiUsage.user_id == user_id).order_by(GeminiUsage.ts.desc()).limit(1))
        if last:
            out.update(last_call=last.ts.isoformat() + "Z", last_status=last.status, reason=last.reason or None)
            if last.status in (401, 403) or (last.status == 400 and "api key" in (last.reason or "").lower()):
                out["state"] = "invalid"
            elif last.status == 429 and last.retry_at and last.retry_at > now():
                out.update(state="quota" if last.daily else "limited", retry_at=last.retry_at.isoformat() + "Z")
        return out

    def do_audit(store_id: str, audit_id: str):
        s = SessionLocal()
        try:
            st, a = s.get(Store, store_id), s.get(Audit, audit_id)
            limiter.trace_start(audit_id)
            tr = agent_mod.Trace(sink=lambda step: limiter.trace_add(audit_id, step))
            try:
                res = run_audit(st.url, progress=tr.add)
                a.result, a.score, a.status = res, res["score"], "done"
                st.platform = res["platform"]
                if res["name"] and not st.name:
                    st.name = res["name"]
                s.query(Recommendation).filter(Recommendation.store_id == st.id, Recommendation.status == "pending").delete()
                recs = res["recommendations"]
                use, diag, calls = app.state.llm_override, [], []
                sec = s.get(UserSecret, st.user_id) if use is None else None
                if sec:
                    key = auth.decrypt(sec.llm_key_enc)
                    if key:
                        use = agent_mod.gemini_llm(key, sec.llm_model or cfg.gemini_model, on_call=calls.append)
                elif use is None:
                    diag.append("The AI agent is off. Add your Gemini API key in Settings to turn it on.")
                got = None
                if use is not None and res["pages_sampled"]:
                    try:
                        got = agent_mod.run_agent(res, use, st.host, diag=diag, trace=tr)
                    finally:
                        if calls:
                            record_calls(s, st.user_id, calls)
                    recs = got or recs
                if use is None or not res["pages_sampled"]:
                    tr.add("final", "The AI agent is off, so these suggestions come from the audit rules. Add a Gemini key in Settings to turn the agent on." if use is None else "No product page could be read, so there is nothing to recommend.", ok=False)
                a.result = {**a.result, "agent": {"used": bool(got), "diagnostics": diag[:6], "trace": tr.steps}}
                missing = [r["check_id"] for r in recs if not (r["evidence"] or {}).get("change")]
                pool = [p["url"] for r in recs for p in (r["evidence"] or {}).get("pages", [])] + [u for r in recs for u in (r["evidence"] or {}).get("examples", [])]
                defaults = preview_mod.default_changes(missing, list(dict.fromkeys(pool))) if missing else {}
                for r in recs:
                    ev = {"source": "rules", **r["evidence"]}
                    if not ev.get("change") and r["check_id"] in defaults:
                        ev["change"], ev["change_kind"] = defaults[r["check_id"]], "template"
                    s.add(Recommendation(id=new_id("rec"), store_id=st.id, audit_id=a.id, check_id=r["check_id"], title=r["title"], rationale=r["rationale"] + " Suggested test: " + r["test"], evidence=ev, severity=r["severity"]))
            except FetchError as e:
                a.status, a.error = "failed", str(e)
            except Exception:
                a.status, a.error = "failed", "The audit hit an unexpected problem. Try again, or try another page of the store."
            s.commit()
        finally:
            limiter.trace_end(audit_id)
            s.close()

    def submit(bg: BackgroundTasks, kind: str, payload: dict[str, Any], key: str) -> None:
        """Queue a durable job. In tests (inline) it also runs right after the response; otherwise a worker thread or process picks it up."""
        with SessionLocal() as qs:
            queue_mod.enqueue(qs, kind, payload, key)
        if cfg.worker_mode == "inline":
            bg.add_task(worker.drain)
        else:
            worker.wake.set()

    @app.post("/v1/stores", status_code=201)
    def add_store(body: StoreIn, bg: BackgroundTasks, request: Request, s=Depends(db), user: User = Depends(current_user)):
        if not limiter.allow("audit:" + user.id, 30, 3600):
            raise HTTPException(429, "You have started many audits this hour. Try again later.")
        from .safefetch import normalise_store_url, check_url
        try:
            url = check_url(normalise_store_url(body.url))
        except FetchError as e:
            raise HTTPException(422, str(e)) from None
        from urllib.parse import urlparse
        host = urlparse(url).netloc
        if s.scalar(select(func.count()).select_from(Store).where(Store.user_id == user.id)) >= 20:
            raise HTTPException(409, "You can add up to 20 stores.")
        st = Store(id=new_id("st"), user_id=user.id, url=url, host=host, public_key="pk_" + secrets.token_urlsafe(18))
        a = Audit(id=new_id("au"), store_id=st.id)
        s.add(st)
        s.flush()          # parent row first: Postgres enforces the foreign key, SQLite does not
        s.add(a)
        s.commit()
        submit(bg, "audit", {"store_id": st.id, "audit_id": a.id}, f"audit:{a.id}")
        return store_out(st, s)

    @app.get("/v1/stores")
    def list_stores(s=Depends(db), user: User = Depends(current_user)):
        return [store_out(st, s) for st in s.scalars(select(Store).where(Store.user_id == user.id).order_by(Store.created.desc()))]

    @app.get("/v1/stores/{store_id}")
    def get_store(store_id: str, s=Depends(db), user: User = Depends(current_user)):
        return store_out(own_store(store_id, user, s), s)

    @app.post("/v1/stores/{store_id}/snippet/check")
    def snippet_check(store_id: str, s=Depends(db), user: User = Depends(current_user)):
        """Looks at the store's own home page for the tracking line, so setup can be confirmed before any visitor arrives."""
        st = own_store(store_id, user, s)
        if not limiter.allow("snipcheck:" + user.id, 20, 600):
            raise HTTPException(429, "Too many checks. Wait a few minutes.")
        from . import safefetch
        seen = {t: n for t, n in s.execute(select(Event.type, func.count()).where(Event.store_id == st.id, Event.ts >= now() - dt.timedelta(days=30)).group_by(Event.type))}
        try:
            page = safefetch.fetch(st.url)
        except FetchError as e:
            return {"installed": sum(seen.values()) > 0, "seen_visit": bool(st.snippet_seen), "reason": "We could not open your store: " + str(e), "events": seen, "in_page": False}
        in_page = st.public_key in page.text
        found = in_page or sum(seen.values()) > 0       # a Shopify custom pixel never appears in the page HTML
        reason = None if found else ("The tracking line is not on your home page yet. Add it as the guide below says, then check again."
                                     if page.status < 400 else f"Your store answered with status {page.status}.")
        return {"installed": found, "seen_visit": bool(st.snippet_seen), "reason": reason, "events": seen, "in_page": in_page}

    @app.delete("/v1/stores/{store_id}")
    def delete_store(store_id: str, s=Depends(db), user: User = Depends(current_user)):
        st = own_store(store_id, user, s)
        for model in (Finding, ScoreSnapshot, PageSignal, StoreEdge, StoreCollection, StoreProduct, StorePage, CrawlRun, Event, Experiment, Recommendation, Audit):
            s.query(model).filter(model.store_id == st.id).delete()
        s.delete(st)
        s.commit()
        return {"ok": True}

    @app.post("/v1/stores/{store_id}/audit", status_code=202)
    def rerun_audit(store_id: str, bg: BackgroundTasks, s=Depends(db), user: User = Depends(current_user)):
        st = own_store(store_id, user, s)
        if not limiter.allow("audit:" + user.id, 30, 3600):
            raise HTTPException(429, "You have started many audits this hour. Try again later.")
        a = Audit(id=new_id("au"), store_id=st.id)
        s.add(a)
        s.commit()
        submit(bg, "audit", {"store_id": st.id, "audit_id": a.id}, f"audit:{a.id}")
        return {"audit_id": a.id}

    @app.get("/v1/stores/{store_id}/audit")
    def latest_audit(store_id: str, s=Depends(db), user: User = Depends(current_user)):
        st = own_store(store_id, user, s)
        a = s.scalar(select(Audit).where(Audit.store_id == st.id).order_by(Audit.created.desc()).limit(1))
        if not a:
            raise HTTPException(404, "No audit yet.")
        return {"id": a.id, "status": a.status, "score": a.score, "created": a.created.isoformat(), "error": a.error, "result": a.result}

    @app.get("/v1/stores/{store_id}/audit/trace")
    def audit_trace(store_id: str, s=Depends(db), user: User = Depends(current_user)):
        """What the audit and the agent are doing right now (live), or what they did (saved with the finished audit)."""
        st = own_store(store_id, user, s)
        a = s.scalar(select(Audit).where(Audit.store_id == st.id).order_by(Audit.created.desc()).limit(1))
        if not a:
            raise HTTPException(404, "No audit yet.")
        live = limiter.trace_get(a.id)
        if live is not None:
            return {"audit_id": a.id, "running": True, "steps": list(live)}
        return {"audit_id": a.id, "running": a.status == "running", "steps": ((a.result or {}).get("agent") or {}).get("trace", [])}

    # ---------- store graph: crawl, catalog, collections ----------
    def run_out(r: CrawlRun) -> dict[str, Any]:
        return {"id": r.id, "status": r.status, "stage": r.stage, "created": r.created.isoformat(), "started": r.started.isoformat() if r.started else None,
                "finished": r.finished.isoformat() if r.finished else None, "stats": r.stats or {}, "error": r.error}

    def readable_run(s, store_id: str) -> CrawlRun | None:
        return s.scalar(select(CrawlRun).where(CrawlRun.store_id == store_id, CrawlRun.status.in_(["done", "partial"])).order_by(CrawlRun.created.desc()).limit(1))

    @app.post("/v1/stores/{store_id}/crawl", status_code=202)
    def start_crawl(store_id: str, bg: BackgroundTasks, s=Depends(db), user: User = Depends(current_user)):
        st = own_store(store_id, user, s)
        active = s.scalar(select(CrawlRun).where(CrawlRun.store_id == st.id, CrawlRun.status.in_(["queued", "running"])).order_by(CrawlRun.created.desc()).limit(1))
        if active and (now() - active.created).total_seconds() < 1800:
            return {"run_id": active.id, "already_running": True}
        if not limiter.allow("crawl:" + user.id, 12, 3600):
            raise HTTPException(429, "You have started many crawls this hour. Try again later.")
        run = CrawlRun(id=new_id("cr"), store_id=st.id)
        s.add(run)
        s.commit()
        submit(bg, "crawl", {"run_id": run.id}, f"crawl:{run.id}")
        return {"run_id": run.id, "already_running": False}

    @app.get("/v1/stores/{store_id}/crawl")
    def latest_crawl(store_id: str, s=Depends(db), user: User = Depends(current_user)):
        st = own_store(store_id, user, s)
        r = s.scalar(select(CrawlRun).where(CrawlRun.store_id == st.id).order_by(CrawlRun.created.desc()).limit(1))
        return {"run": run_out(r) if r else None}

    def issues(p: StoreProduct) -> list[str]:
        """What is plainly visible in the catalog data. Observed facts, not scores."""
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

    @app.get("/v1/stores/{store_id}/products")
    def store_products(store_id: str, q: str = "", issue: str = "", sort: str = "title", limit: int = 50, offset: int = 0, live: bool = False, photo: bool = False, s=Depends(db), user: User = Depends(current_user)):
        st = own_store(store_id, user, s)
        run = readable_run(s, st.id)
        if live:                                    # during a scan: show what the running read has stored so far, if that is newer
            newest = s.scalar(select(CrawlRun).where(CrawlRun.store_id == st.id).order_by(CrawlRun.created.desc()).limit(1))
            if newest and newest.status in ("queued", "running") and s.scalar(select(func.count()).select_from(StoreProduct).where(StoreProduct.run_id == newest.id)):
                run = newest
        if not run:
            return {"run_id": None, "total": 0, "items": []}
        cond = [StoreProduct.run_id == run.id]
        if q.strip():
            cond.append(StoreProduct.title.ilike(f"%{q.strip()[:80]}%"))
        if photo:                                   # cards are for products with a picture; the table lists everything
            cond.append(StoreProduct.image.is_not(None))
            cond.append(StoreProduct.image != "")
        if issue == "no_price":
            cond.append(StoreProduct.price.is_(None))
        elif issue == "thin_description":
            cond.append(StoreProduct.description_words < 30)
        elif issue == "few_images":
            cond.append(StoreProduct.images < 3)
        elif issue == "out_of_stock":
            cond.append(StoreProduct.in_stock.is_(False))
        order = {"price": StoreProduct.price.asc(), "-price": StoreProduct.price.desc(), "words": StoreProduct.description_words.asc()}.get(sort, StoreProduct.title.asc())
        total = s.scalar(select(func.count()).select_from(StoreProduct).where(*cond)) or 0
        rows = s.scalars(select(StoreProduct).where(*cond).order_by(order, StoreProduct.id).limit(max(1, min(limit, 100))).offset(max(0, offset))).all()
        return {"run_id": run.id, "total": total, "items": [{"id": p.id, "title": p.title, "url": p.url, "price": p.price, "currency": p.currency, "in_stock": p.in_stock, "images": p.images, "image": p.image,
                                                             "variants": p.variants, "description_words": p.description_words, "vendor": p.vendor, "product_type": p.product_type,
                                                             "attributes": p.attributes, "issues": issues(p)} for p in rows]}

    @app.get("/v1/stores/{store_id}/signals")
    def store_signals(store_id: str, s=Depends(db), user: User = Depends(current_user)):
        st = own_store(store_id, user, s)
        return signals_mod.build(s, st.id)

    @app.get("/v1/stores/{store_id}/collections")
    def store_collections(store_id: str, s=Depends(db), user: User = Depends(current_user)):
        st = own_store(store_id, user, s)
        run = readable_run(s, st.id)
        if not run:
            return {"run_id": None, "items": [], "membership_partial": False}
        rows = s.scalars(select(StoreCollection).where(StoreCollection.run_id == run.id).order_by(StoreCollection.declared_count.desc().nullslast(), StoreCollection.title)).all()
        covers: dict[str, list[str]] = {}               # up to four product pictures per collection, for its cover
        for handle, image in s.execute(select(StoreEdge.src, StoreProduct.image).join(StoreProduct, (StoreProduct.url == StoreEdge.dst) & (StoreProduct.run_id == run.id))
                                       .where(StoreEdge.run_id == run.id, StoreProduct.image.is_not(None), StoreProduct.image != "").limit(40000)):
            if len(covers.setdefault(handle, [])) < 60:
                covers[handle].append(image)
        for handle, imgs in covers.items():             # spread the pick so different collections do not all show the same four products
            step = max(1, len(imgs) // 4)
            start = sum(map(ord, handle)) % step
            covers[handle] = [imgs[(start + k * step) % len(imgs)] for k in range(min(4, len(imgs)))]
        return {"run_id": run.id, "membership_partial": bool((run.stats or {}).get("membership_partial")),
                "items": [{"handle": c.handle, "title": c.title, "url": c.url, "declared_count": c.declared_count, "read_count": c.read_count, "source": c.source, "covers": covers.get(c.handle, [])} for c in rows]}

    @app.get("/v1/stores/{store_id}/collections/{handle}/products")
    def collection_products(store_id: str, handle: str, limit: int = 100, s=Depends(db), user: User = Depends(current_user)):
        st = own_store(store_id, user, s)
        run = readable_run(s, st.id)
        if not run:
            raise HTTPException(404, "No crawl yet.")
        urls = s.scalars(select(StoreEdge.dst).where(StoreEdge.run_id == run.id, StoreEdge.src == handle).limit(max(1, min(limit, 250)))).all()
        rows = s.scalars(select(StoreProduct).where(StoreProduct.run_id == run.id, StoreProduct.url.in_(urls))).all() if urls else []
        return {"handle": handle, "items": [{"title": p.title, "url": p.url, "price": p.price, "currency": p.currency, "in_stock": p.in_stock, "image": p.image} for p in rows]}

    @app.get("/v1/stores/{store_id}/profile")
    def store_profile(store_id: str, s=Depends(db), user: User = Depends(current_user)):
        st = own_store(store_id, user, s)
        run = readable_run(s, st.id)
        if not run:
            return {"store": {"id": st.id, "name": st.name or st.host, "host": st.host, "platform": st.platform}, "crawl": None}
        rows = s.execute(select(StoreProduct.price, StoreProduct.currency, StoreProduct.in_stock, StoreProduct.vendor, StoreProduct.product_type, StoreProduct.description_words, StoreProduct.images).where(StoreProduct.run_id == run.id)).all()
        prices = sorted(r[0] for r in rows if r[0] is not None)

        def top(i: int, n: int = 5):
            c: dict[str, int] = {}
            for r in rows:
                if r[i]:
                    c[r[i]] = c.get(r[i], 0) + 1
            return [{"name": k, "count": v} for k, v in sorted(c.items(), key=lambda kv: -kv[1])[:n]]
        cur: dict[str, int] = {}
        for r in rows:
            if r[1]:
                cur[r[1]] = cur.get(r[1], 0) + 1
        known_stock = [r[2] for r in rows if r[2] is not None]
        bands = [0, 25, 50, 100, 250, 500, 1000]
        price_bands = [{"from": lo, "to": hi, "count": sum(1 for x in prices if lo <= x < (hi if hi is not None else float("inf")))} for lo, hi in zip(bands, bands[1:] + [None])]
        return {"store": {"id": st.id, "name": st.name or st.host, "host": st.host, "platform": st.platform},
                "crawl": run_out(run),
                "catalog": {"products": len(rows), "collections": s.scalar(select(func.count()).select_from(StoreCollection).where(StoreCollection.run_id == run.id)) or 0,
                            "with_price": len(prices), "price_min": prices[0] if prices else None, "price_median": prices[len(prices) // 2] if prices else None, "price_max": prices[-1] if prices else None,
                            "currency": max(cur, key=cur.get) if cur else None, "in_stock_share": (sum(1 for x in known_stock if x) / len(known_stock)) if known_stock else None,
                            "thin_descriptions": sum(1 for r in rows if r[5] < 30), "few_images": sum(1 for r in rows if r[6] < 3),
                            "vendors": top(3), "types": top(4), "price_bands": price_bands},
                "coverage": {"products_read": len(rows), "products_declared": (run.stats or {}).get("products_declared"), "source": (run.stats or {}).get("catalog_source"),
                             "membership_partial": bool((run.stats or {}).get("membership_partial")), "stopped_at_time_budget": bool((run.stats or {}).get("budget_hit")),
                             "robots": (run.stats or {}).get("robots"), "pages_discovered": (run.stats or {}).get("pages_discovered")}}

    def llm_for(s, user_id: str):
        """The model to use for this user: a test override, else their own Gemini key, else none (the product works without one)."""
        calls: list[dict[str, Any]] = []
        if app.state.llm_override is not None:
            return app.state.llm_override, calls
        sec = s.get(UserSecret, user_id)
        key = auth.decrypt(sec.llm_key_enc) if sec else ""
        return (agent_mod.gemini_llm(key, sec.llm_model or cfg.gemini_model, on_call=calls.append), calls) if key else (None, calls)

    from types import SimpleNamespace
    intel_mod.register(app, SimpleNamespace(llm_for=llm_for, record_calls=record_calls, db=db, current_user=current_user, own_store=own_store, readable_run=readable_run, limiter=limiter, SessionLocal=SessionLocal, submit=submit, exp_out=lambda s, ex: exp_out(s, ex)))
    walkthrough_api.register(app, SimpleNamespace(llm_for=llm_for, record_calls=record_calls, db=db, current_user=current_user, own_store=own_store, readable_run=readable_run, limiter=limiter, SessionLocal=SessionLocal, submit=submit, exp_out=lambda s, ex: exp_out(s, ex)))
    ask_api.register(app, SimpleNamespace(llm_for=llm_for, record_calls=record_calls, db=db, current_user=current_user, own_store=own_store, readable_run=readable_run, limiter=limiter, SessionLocal=SessionLocal, submit=submit, exp_out=lambda s, ex: exp_out(s, ex)))

    # ---------- connectors (read only) ----------
    def run_connector(st: Store) -> dict[str, Any]:
        c = st.connector or {}
        sec = auth.decrypt(c.get("secret", "")) if c else None
        if not c or sec is None:
            raise FetchError("No working connection. Connect the store again.")
        if c["kind"] == "shopify":
            return connectors.shopify_summary(c["shop"], sec)
        return connectors.woo_summary(st.url, c.get("key", ""), sec)

    @app.post("/v1/stores/{store_id}/connect")
    def connect(store_id: str, body: ConnectIn, s=Depends(db), user: User = Depends(current_user)):
        st = own_store(store_id, user, s)
        if body.kind not in ("shopify", "woocommerce") or not body.secret:
            raise HTTPException(422, "Choose Shopify or WooCommerce and enter the key.")
        c = {"kind": body.kind, "shop": body.shop.strip().lower(), "key": body.key.strip(), "secret": auth.encrypt(body.secret.strip())}
        old, st.connector = st.connector, c
        try:
            summary = run_connector(st)
        except FetchError as e:
            st.connector = old
            raise HTTPException(422, str(e)) from None
        s.commit()
        return {"connected": True, "kind": c["kind"], "summary": summary}

    @app.get("/v1/stores/{store_id}/connector")
    def connector_summary(store_id: str, s=Depends(db), user: User = Depends(current_user)):
        st = own_store(store_id, user, s)
        if not st.connector:
            return {"connected": False}
        try:
            return {"connected": True, "kind": st.connector["kind"], "summary": run_connector(st)}
        except FetchError as e:
            return {"connected": True, "kind": st.connector["kind"], "error": str(e)}

    @app.delete("/v1/stores/{store_id}/connector")
    def disconnect(store_id: str, s=Depends(db), user: User = Depends(current_user)):
        st = own_store(store_id, user, s)
        st.connector = None
        s.commit()
        return {"ok": True}

    # ---------- Search Console (read only) ----------
    gsc_cache: dict[str, tuple[float, dict]] = {}

    @app.post("/v1/stores/{store_id}/search/connect")
    def search_connect(store_id: str, s=Depends(db), user: User = Depends(current_user)):
        own_store(store_id, user, s)
        if not gsc.available():
            raise HTTPException(503, "Google sign-in is not set up on this server yet. The owner adds GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET.")
        return {"url": gsc.auth_url(gsc.make_state(store_id, user.id))}

    @app.get("/v1/google/callback")
    def google_callback(code: str = "", state: str = "", error: str = "", s=Depends(db)):
        web = get_settings().web_url
        who = gsc.read_state(state)
        if error or not code or not who:
            return RedirectResponse(f"{web}/stores/{who[0] if who else ''}/setup?google=denied" if who else f"{web}/stores", 303)
        store_id, user_id = who
        st = s.get(Store, store_id)
        if not st or st.user_id != user_id:
            return RedirectResponse(f"{web}/stores", 303)
        try:
            tok = gsc.exchange(code)
            access = tok["access_token"]
            site = gsc.pick_site(access, st.host) or ""
            refresh = tok.get("refresh_token")
            if not refresh:
                raise gsc.GscError("no refresh token")
        except (gsc.GscError, KeyError):
            return RedirectResponse(f"{web}/stores/{store_id}/setup?google=failed", 303)
        link = s.get(GoogleLink, store_id)
        if link:
            link.refresh_enc, link.site = auth.encrypt(refresh), site
        else:
            s.add(GoogleLink(store_id=store_id, refresh_enc=auth.encrypt(refresh), site=site))
        s.commit()
        gsc_cache.pop(store_id, None)
        return RedirectResponse(f"{web}/stores/{store_id}/setup?google={'ok' if site else 'nosite'}", 303)

    @app.get("/v1/stores/{store_id}/search")
    def search_summary(store_id: str, s=Depends(db), user: User = Depends(current_user)):
        st = own_store(store_id, user, s)
        link = s.get(GoogleLink, store_id)
        if not link:
            return {"connected": False, "available": gsc.available()}
        if not link.site:
            return {"connected": True, "error": f"Your Google account has no Search Console property for {st.host}. Add and verify it in Search Console, then connect again."}
        hit = gsc_cache.get(store_id)
        if hit and time.time() - hit[0] < 600:
            return {"connected": True, "site": link.site, "summary": hit[1]}
        if not limiter.allow("gsc:" + user.id, 30, 3600):
            raise HTTPException(429, "Too many requests. Wait a moment and try again.")
        try:
            refresh = auth.decrypt(link.refresh_enc)
            if not refresh:
                raise gsc.GscError("Reconnect Google: the saved link could not be read.")
            data = gsc.summary(gsc.access_token(refresh), link.site)
        except gsc.GscError as e:
            return {"connected": True, "site": link.site, "error": str(e)}
        gsc_cache[store_id] = (time.time(), data)
        return {"connected": True, "site": link.site, "summary": data}

    @app.delete("/v1/stores/{store_id}/search")
    def search_disconnect(store_id: str, s=Depends(db), user: User = Depends(current_user)):
        own_store(store_id, user, s)
        link = s.get(GoogleLink, store_id)
        if link:
            s.delete(link); s.commit()
        gsc_cache.pop(store_id, None)
        return {"ok": True}

    # ---------- snippet, collection and assignment (public) ----------
    @app.get("/v1/snippet.js")
    def snippet():
        return Response(SNIPPET, media_type="application/javascript", headers={"Cache-Control": "public, max-age=300"})

    def store_by_key(s, key: str) -> Store:
        st = s.scalar(select(Store).where(Store.public_key == key))
        if not st:
            raise HTTPException(404, "Unknown key.")
        return st

    @app.post("/v1/collect")
    async def collect(request: Request, s=Depends(db)):
        if not limiter.allow("collect:" + ip_of(request), 600, 60):
            raise HTTPException(429, "Slow down.")
        import json
        raw = await request.body()
        if len(raw) > 200_000:
            raise HTTPException(413, "Batch too large.")
        try:
            data = json.loads(raw)
            st = store_by_key(s, str(data.get("key", "")))
            events = data.get("events", [])
            assert isinstance(events, list)
        except (ValueError, AssertionError):
            raise HTTPException(400, "Bad request.") from None
        accepted = 0
        for e in events[:200]:
            try:
                typ = str(e["type"])
                if typ not in EVENT_TYPES:
                    continue
                eid = str(e["event_id"])[:64]
                if s.scalar(select(Event.id).where(Event.store_id == st.id, Event.event_id == eid)):
                    continue                  # idempotent: the same event sent twice is stored once
                ts = now()
                try:
                    t = dt.datetime.fromisoformat(str(e.get("ts", "")).replace("Z", "+00:00")).replace(tzinfo=None)
                    if abs((t - ts).total_seconds()) < 86400:
                        ts = t
                except ValueError:
                    pass
                v = e.get("value")
                s.add(Event(store_id=st.id, event_id=eid, ts=ts, visitor=str(e["visitor"])[:64], type=typ, path=str(e.get("path", ""))[:300], product=(str(e["product"])[:200] if e.get("product") else None),
                            value=float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None, device=(e.get("device") if e.get("device") in ("mobile", "desktop") else None),
                            exp_id=(str(e["exp_id"])[:32] if e.get("exp_id") else None), variant=(e.get("variant") if e.get("variant") in ("control", "variant") else None)))
                accepted += 1
            except (KeyError, TypeError, ValueError):
                continue
        st.snippet_seen = now()
        try:
            s.commit()
        except IntegrityError:
            s.rollback()
        return {"accepted": accepted}

    @app.get("/v1/assign")
    def assign(key: str, vid: str, path: str = "/", s=Depends(db)):
        st = store_by_key(s, key)
        out = []
        for ex in s.scalars(select(Experiment).where(Experiment.store_id == st.id, Experiment.status == "running")):
            if path.startswith(ex.path_match):
                out.append({"id": ex.id, "variant": variant_name(bucket(ex.id, vid[:64])), "changes": ex.changes})
        return {"experiments": out}

    # ---------- experiments ----------
    def counts(s, ex: Experiment) -> dict[str, tuple[int, int]]:
        """(visitors, converters) per variant, counting each visitor once, converting only after their first exposure."""
        exp_rows = s.execute(select(Event.visitor, Event.variant, func.min(Event.ts)).where(Event.store_id == ex.store_id, Event.exp_id == ex.id, Event.type == "exposure").group_by(Event.visitor, Event.variant)).all()
        first: dict[str, tuple[str, dt.datetime]] = {}
        for vis, var, ts in exp_rows:
            if vis not in first or ts < first[vis][1]:
                first[vis] = (var, ts)
        conv = dict(s.execute(select(Event.visitor, func.min(Event.ts)).where(Event.store_id == ex.store_id, Event.type == ex.primary_event, Event.visitor.in_(list(first) or [""])).group_by(Event.visitor)).all())
        out = {"control": [0, 0], "variant": [0, 0]}
        for vis, (var, ts) in first.items():
            out[var][0] += 1
            if vis in conv and conv[vis] >= ts:
                out[var][1] += 1
        return {k: (v[0], v[1]) for k, v in out.items()}

    def exp_out(s, ex: Experiment, detail: bool = False) -> dict[str, Any]:
        c = counts(s, ex)
        n_c, x_c = c["control"]
        n_v, x_v = c["variant"]
        d: dict[str, Any] = {"id": ex.id, "store_id": ex.store_id, "name": ex.name, "hypothesis": ex.hypothesis, "status": ex.status, "path_match": ex.path_match, "primary_event": ex.primary_event, "changes": ex.changes,
                             "created": ex.created.isoformat(), "started": ex.started.isoformat() if ex.started else None, "planned_n_per_arm": ex.planned_n_per_arm, "rel_mde": ex.rel_mde,
                             "visitors": {"control": n_c, "variant": n_v}, "conversions": {"control": x_c, "variant": x_v}}
        if n_c and n_v:
            v = referee.judge(n_c, x_c, n_v, x_v, planned_n_per_arm=ex.planned_n_per_arm, rel_mde=ex.rel_mde)
            d["verdict"] = {"decision": v.decision, "text": v.text, "facts": v.facts, "checks": [c.__dict__ for c in v.checks], "numbers_verified": referee.guard(v.text, v.facts)[0]}
        else:
            d["verdict"] = None
        return d

    @app.post("/v1/stores/{store_id}/experiments", status_code=201)
    def create_experiment(store_id: str, body: ExperimentIn, s=Depends(db), user: User = Depends(current_user)):
        st = own_store(store_id, user, s)
        if body.primary_event not in ("add_to_cart", "purchase", "begin_checkout", "product_view"):
            raise HTTPException(422, "Pick add_to_cart, begin_checkout, purchase or product_view as the main goal.")
        for ch in body.changes:
            if ch.get("action") not in ("text", "html", "hide", "css", "attr") or not isinstance(ch.get("selector"), str) or len(ch["selector"]) > 300:
                raise HTTPException(422, "Each change needs a selector and an action (text, html, hide, css or attr).")
        planned = stats.sample_size_per_arm(body.base_rate, body.rel_mde) if body.base_rate else None
        ex = Experiment(id=new_id("ex"), store_id=st.id, name=body.name, hypothesis=body.hypothesis, path_match=body.path_match if body.path_match.startswith("/") else "/" + body.path_match,
                        changes=body.changes, primary_event=body.primary_event, base_rate=body.base_rate, rel_mde=body.rel_mde, planned_n_per_arm=planned)
        s.add(ex)
        s.commit()
        return exp_out(s, ex)

    @app.get("/v1/stores/{store_id}/experiments")
    def list_experiments(store_id: str, s=Depends(db), user: User = Depends(current_user)):
        st = own_store(store_id, user, s)
        return [exp_out(s, e) for e in s.scalars(select(Experiment).where(Experiment.store_id == st.id).order_by(Experiment.created.desc()))]

    def own_exp(exp_id: str, user: User, s) -> Experiment:
        ex = s.get(Experiment, exp_id)
        if not ex:
            raise HTTPException(404, "Experiment not found.")
        own_store(ex.store_id, user, s)
        return ex

    @app.get("/v1/experiments/{exp_id}")
    def get_experiment(exp_id: str, s=Depends(db), user: User = Depends(current_user)):
        return exp_out(s, own_exp(exp_id, user, s), True)

    @app.post("/v1/experiments/{exp_id}/{action}")
    def experiment_action(exp_id: str, action: str, s=Depends(db), user: User = Depends(current_user)):
        ex = own_exp(exp_id, user, s)
        if action == "start" and ex.status in ("draft", "paused"):
            if not ex.changes:
                raise HTTPException(409, "Add at least one change before starting.")
            ex.status = "running"
            ex.started = ex.started or now()
        elif action == "pause" and ex.status == "running":
            ex.status = "paused"
        elif action == "stop" and ex.status in ("running", "paused"):
            ex.status, ex.ended = "completed", now()
        else:
            raise HTTPException(409, f"Cannot {action} an experiment that is {ex.status}.")
        s.commit()
        return exp_out(s, ex)

    @app.get("/v1/experiments")
    def all_experiments(s=Depends(db), user: User = Depends(current_user)):
        names = {st.id: (st.name or st.host) for st in s.scalars(select(Store).where(Store.user_id == user.id))}
        rows = s.scalars(select(Experiment).where(Experiment.store_id.in_(list(names) or [""])).order_by(Experiment.created.desc()))
        return [{**exp_out(s, e), "store_name": names[e.store_id]} for e in rows]

    @app.get("/v1/recommendations")
    def all_recs(s=Depends(db), user: User = Depends(current_user)):
        names = {st.id: (st.name or st.host) for st in s.scalars(select(Store).where(Store.user_id == user.id))}
        rows = s.scalars(select(Recommendation).where(Recommendation.store_id.in_(list(names) or [""])).order_by(Recommendation.created.desc()))
        return [{"id": r.id, "store_id": r.store_id, "store_name": names[r.store_id], "check_id": r.check_id, "title": r.title, "rationale": r.rationale, "severity": r.severity, "status": r.status, "evidence": r.evidence, "experiment_id": r.experiment_id} for r in rows]

    # ---------- recommendations ----------
    @app.get("/v1/stores/{store_id}/recommendations")
    def recs(store_id: str, s=Depends(db), user: User = Depends(current_user)):
        st = own_store(store_id, user, s)
        return [{"id": r.id, "check_id": r.check_id, "title": r.title, "rationale": r.rationale, "severity": r.severity, "status": r.status, "evidence": r.evidence, "experiment_id": r.experiment_id}
                for r in s.scalars(select(Recommendation).where(Recommendation.store_id == st.id).order_by(Recommendation.created.desc()))]

    @app.post("/v1/recommendations/{rec_id}/{action}")
    def rec_action(rec_id: str, action: str, s=Depends(db), user: User = Depends(current_user)):
        r = s.get(Recommendation, rec_id)
        if not r:
            raise HTTPException(404, "Not found.")
        own_store(r.store_id, user, s)
        if action not in ("approve", "reject") or r.status != "pending":
            raise HTTPException(409, "That recommendation is already decided.")
        r.status = "approved" if action == "approve" else "rejected"
        if action == "approve":
            ch = (r.evidence or {}).get("change")
            if (r.evidence or {}).get("change_kind") == "template":
                ch = None                  # example placement only: its wording is a placeholder, never run it on a live store
            from urllib.parse import urlparse as _up
            seg = [x for x in _up((ch or {}).get("page_url", "")).path.split("/") if x]
            ex = Experiment(id=new_id("ex"), store_id=r.store_id, name=r.title[:200], hypothesis=r.rationale, recommendation_id=r.id, status="draft",
                            path_match=("/" + seg[0] + "/") if seg else "/", changes=[{k: ch[k] for k in ("selector", "action", "value")}] if ch else [])
            s.add(ex)
            r.experiment_id = ex.id
        s.commit()
        return {"status": r.status, "experiment_id": r.experiment_id}

    @app.get("/v1/preview/{rec_id}")
    def preview(rec_id: str, request: Request, view: str = "after", s=Depends(db)):
        """Public on purpose (it is shown inside an iframe) and safe: the id is unguessable, the page is fetched through the SSRF-safe fetcher and served without scripts."""
        if not limiter.allow("preview:" + ip_of(request), 60, 600):
            raise HTTPException(429, "Too many previews. Try again in a few minutes.")
        r = s.get(Recommendation, rec_id)
        ch = ((r.evidence or {}).get("change") if r else None)
        if not r or not ch:
            raise HTTPException(404, "No preview for this suggestion.")
        try:
            proto = request.headers.get("x-forwarded-proto", request.url.scheme).split(",")[0].strip()
            me = f"{proto}://{request.headers.get('host', request.url.netloc)}{request.url.path}" + (f"?{request.url.query}" if request.url.query else "")
            html = preview_mod.render(ch["page_url"], ch, "before" if view == "before" else "after", me)
        except FetchError as e:
            raise HTTPException(502, str(e)) from None
        ancestors = " ".join(sorted(set(cfg.cors_origins))) or "'none'"
        return HTMLResponse(html, headers={"Content-Security-Policy": f"sandbox; script-src 'none'; frame-ancestors {ancestors}", "Referrer-Policy": "no-referrer", "Cache-Control": "no-store"})

    # ---------- overview ----------
    @app.get("/v1/overview")
    def overview(days: int = 30, store_id: str = "", s=Depends(db), user: User = Depends(current_user)):
        days = days if days in (7, 30, 90) else 30
        since = now() - dt.timedelta(days=days)
        all_stores = list(s.scalars(select(Store).where(Store.user_id == user.id)))
        stores = [st for st in all_stores if st.id == store_id] if store_id else all_stores     # one store when asked, else all
        if store_id and not stores:
            raise HTTPException(404, "Store not found")
        ids = [st.id for st in stores] or [""]
        all_ids = [st.id for st in all_stores] or [""]
        def n(typ): return s.scalar(select(func.count(func.distinct(Event.visitor))).where(Event.store_id.in_(ids), Event.type == typ, Event.ts >= since)) or 0
        visitors, carts, purchases = n("pageview"), n("add_to_cart"), n("purchase")
        revenue = s.scalar(select(func.coalesce(func.sum(Event.value), 0.0)).where(Event.store_id.in_(ids), Event.type == "purchase", Event.ts >= since)) or 0.0
        series: dict[str, dict[str, int]] = defaultdict(lambda: {"visitors": 0, "purchases": 0})
        for d, typ, c in s.execute(select(func.date(Event.ts), Event.type, func.count(func.distinct(Event.visitor))).where(Event.store_id.in_(ids), Event.type.in_(("pageview", "purchase")), Event.ts >= since).group_by(func.date(Event.ts), Event.type)).all():
            series[str(d)]["visitors" if typ == "pageview" else "purchases"] = c
        per: dict[str, dict[str, float]] = {st.id: {"visitors": 0, "add_to_cart": 0, "purchases": 0, "revenue": 0.0} for st in all_stores}
        for sid, typ, c in s.execute(select(Event.store_id, Event.type, func.count(func.distinct(Event.visitor))).where(Event.store_id.in_(all_ids), Event.type.in_(("pageview", "add_to_cart", "purchase")), Event.ts >= since).group_by(Event.store_id, Event.type)).all():
            per[sid]["visitors" if typ == "pageview" else typ] = c
        for sid, val in s.execute(select(Event.store_id, func.coalesce(func.sum(Event.value), 0.0)).where(Event.store_id.in_(all_ids), Event.type == "purchase", Event.ts >= since).group_by(Event.store_id)).all():
            per[sid]["revenue"] = val or 0.0
        by_store = [{"id": st.id, "name": st.name or st.host, "host": st.host, "platform": st.platform, "snippet_seen": st.snippet_seen.isoformat() if st.snippet_seen else None,
                     **per[st.id], "add_to_cart_rate": (per[st.id]["add_to_cart"] / per[st.id]["visitors"]) if per[st.id]["visitors"] else None,
                     "conversion_rate": (per[st.id]["purchases"] / per[st.id]["visitors"]) if per[st.id]["visitors"] else None} for st in all_stores]
        audits = [(st, s.scalar(select(Audit).where(Audit.store_id == st.id, Audit.status == "done").order_by(Audit.created.desc()).limit(1))) for st in stores]
        exps = list(s.scalars(select(Experiment).where(Experiment.store_id.in_(ids)).order_by(Experiment.created.desc())))
        pend = s.scalar(select(func.count()).select_from(Recommendation).where(Recommendation.store_id.in_(ids), Recommendation.status == "pending")) or 0
        return {"days": days, "stores": len(all_stores), "scope": stores[0].id if store_id else "all", "visitors": visitors, "add_to_cart": carts, "purchases": purchases, "revenue": revenue,
                "conversion_rate": (purchases / visitors) if visitors else None, "add_to_cart_rate": (carts / visitors) if visitors else None,
                "series": [{"date": k, **v} for k, v in sorted(series.items())], "pending_recommendations": pend, "by_store": by_store,
                "experiments": {"running": sum(1 for e in exps if e.status == "running"), "total": len(exps), "recent": [exp_out(s, e) for e in exps[:5]]},
                "audits": [{"store_id": st.id, "name": st.name or st.host, "platform": st.platform, "score": a.score if a else None, "top_issues": (a.result or {}).get("recommendations", [])[:3] if a else []} for st, a in audits]}

    worker.handlers["audit"] = lambda payload, ctx: do_audit(payload["store_id"], payload["audit_id"])
    def crawl_and_watch(payload, ctx):
        crawl_mod.run_crawl(payload, ctx)
        try:
            monitor_mod.after_crawl(SessionLocal, payload["run_id"], delay=cfg.crawl_delay)
        except Exception:                                   # alerts are a bonus: a failure here never fails the read
            logging.getLogger("convertiq.monitor").exception("after_crawl failed for %s", payload["run_id"])
    worker.handlers["crawl"] = crawl_and_watch
    worker.handlers["competitor"] = monitor_mod.read_competitor
    worker.tickers.append(lambda: monitor_mod.tick(SessionLocal))
    if cfg.worker_mode == "embedded":
        app.state.worker_stop = queue_mod.start_embedded(worker)
    return app


def build_worker() -> queue_mod.Worker:
    """For `python -m convertiq.worker`: the same handlers as the API, with the embedded thread switched off."""
    import os
    os.environ["CONVERTIQ_WORKER"] = "off"
    return create_app().state.worker
