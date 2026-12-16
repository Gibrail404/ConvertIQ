from __future__ import annotations

import datetime as dt
import secrets
from typing import Any

from sqlalchemy import LargeBinary, JSON, Boolean, DateTime, Float, ForeignKey, Index, Integer, String, Text, UniqueConstraint, create_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker


def now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)


def new_id(prefix: str) -> str:
    return f"{prefix}_{secrets.token_hex(6)}"


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(120), default="")
    pw_hash: Mapped[str] = mapped_column(String(255))
    created: Mapped[dt.datetime] = mapped_column(DateTime, default=now)


class Session(Base):
    __tablename__ = "sessions"
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    expires: Mapped[dt.datetime] = mapped_column(DateTime)


class Store(Base):
    __tablename__ = "stores"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    url: Mapped[str] = mapped_column(String(500))
    host: Mapped[str] = mapped_column(String(255))
    name: Mapped[str] = mapped_column(String(200), default="")
    platform: Mapped[str] = mapped_column(String(40), default="custom")
    public_key: Mapped[str] = mapped_column(String(40), unique=True, index=True)
    is_demo: Mapped[bool] = mapped_column(Boolean, default=False)
    created: Mapped[dt.datetime] = mapped_column(DateTime, default=now)
    snippet_seen: Mapped[dt.datetime | None] = mapped_column(DateTime, nullable=True)
    connector: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)     # {"kind":..., "secret": <encrypted>, "shop":...}


class Audit(Base):
    __tablename__ = "audits"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    store_id: Mapped[str] = mapped_column(ForeignKey("stores.id", ondelete="CASCADE"), index=True)
    created: Mapped[dt.datetime] = mapped_column(DateTime, default=now)
    status: Mapped[str] = mapped_column(String(20), default="running")     # running | done | failed
    score: Mapped[float | None] = mapped_column(Float, nullable=True)
    result: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)


class Event(Base):
    __tablename__ = "events"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    store_id: Mapped[str] = mapped_column(ForeignKey("stores.id", ondelete="CASCADE"))
    event_id: Mapped[str] = mapped_column(String(64))
    ts: Mapped[dt.datetime] = mapped_column(DateTime, default=now)
    visitor: Mapped[str] = mapped_column(String(64))
    type: Mapped[str] = mapped_column(String(32))
    path: Mapped[str] = mapped_column(String(300), default="")
    product: Mapped[str | None] = mapped_column(String(200), nullable=True)
    value: Mapped[float | None] = mapped_column(Float, nullable=True)
    device: Mapped[str | None] = mapped_column(String(12), nullable=True)
    exp_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    variant: Mapped[str | None] = mapped_column(String(32), nullable=True)
    __table_args__ = (UniqueConstraint("store_id", "event_id", name="uq_event"), Index("ix_event_store_type_ts", "store_id", "type", "ts"), Index("ix_event_exp", "store_id", "exp_id"))


class Experiment(Base):
    __tablename__ = "experiments"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    store_id: Mapped[str] = mapped_column(ForeignKey("stores.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(200))
    hypothesis: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(16), default="draft")     # draft | running | paused | stopped | completed
    path_match: Mapped[str] = mapped_column(String(200), default="/")     # URL path prefix the test runs on
    changes: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)     # applied to the variant only
    primary_event: Mapped[str] = mapped_column(String(32), default="add_to_cart")
    base_rate: Mapped[float | None] = mapped_column(Float, nullable=True)
    rel_mde: Mapped[float] = mapped_column(Float, default=0.15)
    planned_n_per_arm: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created: Mapped[dt.datetime] = mapped_column(DateTime, default=now)
    started: Mapped[dt.datetime | None] = mapped_column(DateTime, nullable=True)
    ended: Mapped[dt.datetime | None] = mapped_column(DateTime, nullable=True)
    recommendation_id: Mapped[str | None] = mapped_column(String(32), nullable=True)


class Recommendation(Base):
    __tablename__ = "recommendations"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    store_id: Mapped[str] = mapped_column(ForeignKey("stores.id", ondelete="CASCADE"), index=True)
    audit_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    check_id: Mapped[str] = mapped_column(String(40))
    title: Mapped[str] = mapped_column(String(300))
    rationale: Mapped[str] = mapped_column(Text)
    evidence: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    severity: Mapped[str] = mapped_column(String(8), default="medium")
    status: Mapped[str] = mapped_column(String(12), default="pending")     # pending | approved | rejected
    experiment_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    created: Mapped[dt.datetime] = mapped_column(DateTime, default=now)


def make_engine(url: str):
    kw: dict[str, Any] = {"pool_pre_ping": True}
    if url.startswith("sqlite"):
        kw["connect_args"] = {"check_same_thread": False}
        if ":memory:" in url:
            from sqlalchemy.pool import StaticPool
            kw["poolclass"] = StaticPool
    eng = create_engine(url, **kw)
    if url.startswith("sqlite"):
        from sqlalchemy import event

        @event.listens_for(eng, "connect")
        def _fk_on(conn, _rec):           # enforce foreign keys like Postgres does, so ordering bugs show up in tests
            conn.execute("PRAGMA foreign_keys=ON")
    return eng


def make_sessionmaker(engine) -> sessionmaker:
    Base.metadata.create_all(engine)
    return sessionmaker(engine, expire_on_commit=False)


class UserSecret(Base):
    """A user's own LLM key, encrypted. A separate table so existing databases need no column changes."""
    __tablename__ = "user_secrets"
    user_id: Mapped[str] = mapped_column(String(32), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    llm_key_enc: Mapped[str] = mapped_column(Text)
    llm_key_last4: Mapped[str] = mapped_column(String(8), default="")
    llm_model: Mapped[str] = mapped_column(String(80), default="")
    updated: Mapped[dt.datetime] = mapped_column(DateTime, default=now)


class GoogleLink(Base):
    """A store's read-only Search Console link. The refresh token is encrypted; only the owner can use it."""
    __tablename__ = "google_links"
    store_id: Mapped[str] = mapped_column(String(32), ForeignKey("stores.id", ondelete="CASCADE"), primary_key=True)
    refresh_enc: Mapped[str] = mapped_column(Text)
    site: Mapped[str] = mapped_column(String(300), default="")
    created: Mapped[dt.datetime] = mapped_column(DateTime, default=now)


class AgentRun(Base):
    """One finished AI agent run, used to meter the shared key's monthly allowance."""
    __tablename__ = "agent_runs"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(32), ForeignKey("users.id", ondelete="CASCADE"), index=True)
    store_id: Mapped[str] = mapped_column(String(32), default="")
    own_key: Mapped[bool] = mapped_column(Boolean, default=False)
    ts: Mapped[dt.datetime] = mapped_column(DateTime, default=now, index=True)


class GeminiUsage(Base):
    """One real call to Google Gemini made with a user's own key: the status and token counts are exactly what Google reported."""
    __tablename__ = "gemini_usage"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(32), ForeignKey("users.id", ondelete="CASCADE"), index=True)
    ts: Mapped[dt.datetime] = mapped_column(DateTime, default=now, index=True)
    model: Mapped[str] = mapped_column(String(80), default="")
    status: Mapped[int] = mapped_column(Integer, default=0)
    prompt_tokens: Mapped[int] = mapped_column(Integer, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0)
    total_tokens: Mapped[int] = mapped_column(Integer, default=0)
    reason: Mapped[str] = mapped_column(String(220), default="")
    daily: Mapped[bool] = mapped_column(Boolean, default=False)
    retry_at: Mapped[dt.datetime | None] = mapped_column(DateTime, nullable=True)


class Job(Base):
    """A durable background job. Claimed with a lock and a lease; a crashed worker's job is reclaimed after the lease."""
    __tablename__ = "jobs"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    key: Mapped[str] = mapped_column(String(120), unique=True)           # idempotency: the same key is never queued twice
    kind: Mapped[str] = mapped_column(String(32), index=True)
    payload: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(10), default="queued", index=True)     # queued | running | done | dead
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, default=3)
    run_after: Mapped[dt.datetime] = mapped_column(DateTime, default=now)
    locked_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    locked_at: Mapped[dt.datetime | None] = mapped_column(DateTime, nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created: Mapped[dt.datetime] = mapped_column(DateTime, default=now)
    finished: Mapped[dt.datetime | None] = mapped_column(DateTime, nullable=True)


class CrawlRun(Base):
    __tablename__ = "crawl_runs"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    store_id: Mapped[str] = mapped_column(ForeignKey("stores.id", ondelete="CASCADE"), index=True)
    status: Mapped[str] = mapped_column(String(16), default="queued")     # queued | running | done | partial | blocked | failed
    stage: Mapped[str] = mapped_column(String(16), default="")
    created: Mapped[dt.datetime] = mapped_column(DateTime, default=now)
    started: Mapped[dt.datetime | None] = mapped_column(DateTime, nullable=True)
    finished: Mapped[dt.datetime | None] = mapped_column(DateTime, nullable=True)
    stats: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)


class StorePage(Base):
    """A URL found for the store (from the sitemap), typed by what it looks like."""
    __tablename__ = "store_pages"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    store_id: Mapped[str] = mapped_column(ForeignKey("stores.id", ondelete="CASCADE"))
    run_id: Mapped[str] = mapped_column(ForeignKey("crawl_runs.id", ondelete="CASCADE"))
    url: Mapped[str] = mapped_column(String(600))
    type: Mapped[str] = mapped_column(String(12), default="other")     # product | collection | policy | other
    __table_args__ = (UniqueConstraint("run_id", "url", name="uq_page_run_url"), Index("ix_page_store_run_type", "store_id", "run_id", "type"))


class StoreProduct(Base):
    __tablename__ = "store_products"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    store_id: Mapped[str] = mapped_column(ForeignKey("stores.id", ondelete="CASCADE"))
    run_id: Mapped[str] = mapped_column(ForeignKey("crawl_runs.id", ondelete="CASCADE"))
    handle: Mapped[str] = mapped_column(String(300), default="")
    url: Mapped[str] = mapped_column(String(600))
    title: Mapped[str] = mapped_column(String(500), default="")
    price: Mapped[float | None] = mapped_column(Float, nullable=True)
    currency: Mapped[str | None] = mapped_column(String(8), nullable=True)
    in_stock: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    images: Mapped[int] = mapped_column(Integer, default=0)
    image: Mapped[str | None] = mapped_column(String(600), nullable=True)
    variants: Mapped[int] = mapped_column(Integer, default=1)
    description_words: Mapped[int] = mapped_column(Integer, default=0)
    vendor: Mapped[str | None] = mapped_column(String(200), nullable=True)
    product_type: Mapped[str | None] = mapped_column(String(200), nullable=True)
    attributes: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    source: Mapped[str] = mapped_column(String(40), default="")
    __table_args__ = (UniqueConstraint("run_id", "url", name="uq_product_run_url"), Index("ix_product_store_run", "store_id", "run_id"))


class StoreCollection(Base):
    __tablename__ = "store_collections"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    store_id: Mapped[str] = mapped_column(ForeignKey("stores.id", ondelete="CASCADE"))
    run_id: Mapped[str] = mapped_column(ForeignKey("crawl_runs.id", ondelete="CASCADE"))
    handle: Mapped[str] = mapped_column(String(300))
    url: Mapped[str] = mapped_column(String(600), default="")
    title: Mapped[str] = mapped_column(String(300), default="")
    declared_count: Mapped[int | None] = mapped_column(Integer, nullable=True)      # what the store says it holds
    read_count: Mapped[int] = mapped_column(Integer, default=0)                      # members we actually read
    source: Mapped[str] = mapped_column(String(40), default="")
    __table_args__ = (UniqueConstraint("run_id", "handle", name="uq_collection_run_handle"), Index("ix_collection_store_run", "store_id", "run_id"))


class StoreEdge(Base):
    """Typed link between two things in the store graph. Today: a product belongs to a collection."""
    __tablename__ = "store_edges"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    store_id: Mapped[str] = mapped_column(ForeignKey("stores.id", ondelete="CASCADE"))
    run_id: Mapped[str] = mapped_column(ForeignKey("crawl_runs.id", ondelete="CASCADE"))
    rel: Mapped[str] = mapped_column(String(20))
    src: Mapped[str] = mapped_column(String(300))       # collection handle
    dst: Mapped[str] = mapped_column(String(600))       # product url
    __table_args__ = (UniqueConstraint("run_id", "rel", "src", "dst", name="uq_edge"), Index("ix_edge_store_run", "store_id", "run_id"))


class PageSignal(Base):
    """What one fetched page says about itself (title, meta, headings, canonical, structured data). Input to the SEO rules."""
    __tablename__ = "page_signals"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    store_id: Mapped[str] = mapped_column(ForeignKey("stores.id", ondelete="CASCADE"))
    run_id: Mapped[str] = mapped_column(ForeignKey("crawl_runs.id", ondelete="CASCADE"))
    url: Mapped[str] = mapped_column(String(600))
    type: Mapped[str] = mapped_column(String(12), default="other")      # home | product | collection | policy | linked
    status: Mapped[int] = mapped_column(Integer, default=0)             # HTTP status, 0 = could not fetch
    title: Mapped[str] = mapped_column(String(500), default="")
    meta: Mapped[str] = mapped_column(String(800), default="")
    h1: Mapped[int] = mapped_column(Integer, default=0)
    canonical: Mapped[str] = mapped_column(String(600), default="")
    noindex: Mapped[bool] = mapped_column(Boolean, default=False)
    jsonld: Mapped[list[str]] = mapped_column(JSON, default=list)       # schema.org types found
    jsonld_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    words: Mapped[int] = mapped_column(Integer, default=0)
    links: Mapped[list[str]] = mapped_column(JSON, default=list)        # same-host links found on the page (capped)
    found_on: Mapped[str] = mapped_column(String(600), default="")      # for type "linked": the page that linked to it
    content_hash: Mapped[str] = mapped_column(String(40), default="")
    __table_args__ = (UniqueConstraint("run_id", "url", name="uq_signal_run_url"), Index("ix_signal_store_run", "store_id", "run_id"))


class Finding(Base):
    """One piece of evidence: a rule fired on one thing. Scores are always recomputable from these rows."""
    __tablename__ = "findings"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    store_id: Mapped[str] = mapped_column(ForeignKey("stores.id", ondelete="CASCADE"))
    run_id: Mapped[str] = mapped_column(ForeignKey("crawl_runs.id", ondelete="CASCADE"))
    module: Mapped[str] = mapped_column(String(12))                     # catalog | seo | conversion
    rule_id: Mapped[str] = mapped_column(String(40))
    rule_version: Mapped[int] = mapped_column(Integer, default=1)
    entity_type: Mapped[str] = mapped_column(String(12))                # product | page | collection | site
    entity_ref: Mapped[str] = mapped_column(String(600), default="")
    severity: Mapped[str] = mapped_column(String(8), default="medium")
    evidence: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    __table_args__ = (Index("ix_finding_store_run_module", "store_id", "run_id", "module"), Index("ix_finding_run_rule", "run_id", "rule_id"))


class ScoreSnapshot(Base):
    __tablename__ = "score_snapshots"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    store_id: Mapped[str] = mapped_column(ForeignKey("stores.id", ondelete="CASCADE"))
    run_id: Mapped[str] = mapped_column(ForeignKey("crawl_runs.id", ondelete="CASCADE"))
    module: Mapped[str] = mapped_column(String(12))                     # catalog | seo | conversion | overall
    score: Mapped[float | None] = mapped_column(Float, nullable=True)
    detail: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)  # totals and per-rule penalties, enough to recompute the score
    created: Mapped[dt.datetime] = mapped_column(DateTime, default=now)
    __table_args__ = (UniqueConstraint("run_id", "module", name="uq_score_run_module"), Index("ix_score_store", "store_id", "created"))


class ProductCluster(Base):
    """Products that look like the same thing: exact duplicates, near duplicates, or variants (colour, size). Reviewable and dismissible."""
    __tablename__ = "product_clusters"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    store_id: Mapped[str] = mapped_column(ForeignKey("stores.id", ondelete="CASCADE"))
    run_id: Mapped[str] = mapped_column(ForeignKey("crawl_runs.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(String(8))                         # exact | near | variant
    signature: Mapped[str] = mapped_column(String(24))                   # stable id of the member set, so a dismissal survives the next crawl
    score: Mapped[float] = mapped_column(Float, default=1.0)
    size: Mapped[int] = mapped_column(Integer, default=2)
    products: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    __table_args__ = (Index("ix_cluster_store_run", "store_id", "run_id"),)


class ClusterDismissal(Base):
    __tablename__ = "cluster_dismissals"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    store_id: Mapped[str] = mapped_column(ForeignKey("stores.id", ondelete="CASCADE"))
    signature: Mapped[str] = mapped_column(String(24))
    created: Mapped[dt.datetime] = mapped_column(DateTime, default=now)
    __table_args__ = (UniqueConstraint("store_id", "signature", name="uq_dismissal"),)


class Opportunity(Base):
    """A ranked piece of work for a store, grouped from findings. One row per store and key, updated each analysis so its status survives."""
    __tablename__ = "opportunities"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    store_id: Mapped[str] = mapped_column(ForeignKey("stores.id", ondelete="CASCADE"), index=True)
    key: Mapped[str] = mapped_column(String(60))
    run_id: Mapped[str] = mapped_column(String(32), default="")                       # the crawl run that last saw it
    title: Mapped[str] = mapped_column(String(200))
    area: Mapped[str] = mapped_column(String(12))                                     # catalog | seo | conversion | merch
    rule_ids: Mapped[list[str]] = mapped_column(JSON, default=list)
    affected: Mapped[int] = mapped_column(Integer, default=0)
    of_total: Mapped[int] = mapped_column(Integer, default=0)
    severity: Mapped[str] = mapped_column(String(8), default="medium")
    impact_kind: Mapped[str] = mapped_column(String(10), default="observed")         # observed | estimated | measured
    impact_label: Mapped[str] = mapped_column(String(300), default="")
    assumptions: Mapped[list[str]] = mapped_column(JSON, default=list)               # required when impact_kind is estimated
    confidence: Mapped[float] = mapped_column(Float, default=0.7)
    effort: Mapped[int] = mapped_column(Integer, default=2)                          # 1 low, 2 medium, 3 high
    priority: Mapped[float] = mapped_column(Float, default=0.0)
    status: Mapped[str] = mapped_column(String(10), default="open")                   # open | dismissed | done | resolved
    action: Mapped[str] = mapped_column(Text, default="")
    evidence: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    explanation: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    experiment_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    created: Mapped[dt.datetime] = mapped_column(DateTime, default=now)
    updated: Mapped[dt.datetime] = mapped_column(DateTime, default=now)
    __table_args__ = (UniqueConstraint("store_id", "key", name="uq_opportunity_key"),)


class Fix(Base):
    """A proposed change for one page or product. Nothing is ever applied by ConvertIQ: a person approves it, makes the change, and marks it applied."""
    __tablename__ = "fixes"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    store_id: Mapped[str] = mapped_column(ForeignKey("stores.id", ondelete="CASCADE"), index=True)
    opportunity_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    kind: Mapped[str] = mapped_column(String(20))                    # page_title | meta_description | h1 | canonical | structured_data | product_description
    entity_ref: Mapped[str] = mapped_column(String(600))
    rule_id: Mapped[str] = mapped_column(String(40), default="")
    current: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)      # what the page says now
    proposed: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)     # {"text": ..., "field": ..., "where": ...}
    status: Mapped[str] = mapped_column(String(12), default="draft")         # draft | approved | applied | verified | failed | needs_ai
    source: Mapped[str] = mapped_column(String(8), default="rules")          # rules | ai | edited
    note: Mapped[str] = mapped_column(Text, default="")
    created: Mapped[dt.datetime] = mapped_column(DateTime, default=now)
    updated: Mapped[dt.datetime] = mapped_column(DateTime, default=now)
    approved_at: Mapped[dt.datetime | None] = mapped_column(DateTime, nullable=True)
    applied_at: Mapped[dt.datetime | None] = mapped_column(DateTime, nullable=True)
    verified_at: Mapped[dt.datetime | None] = mapped_column(DateTime, nullable=True)
    __table_args__ = (Index("ix_fix_store_status", "store_id", "status"),)


class Verification(Base):
    __tablename__ = "verifications"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    store_id: Mapped[str] = mapped_column(ForeignKey("stores.id", ondelete="CASCADE"))
    fix_id: Mapped[str] = mapped_column(ForeignKey("fixes.id", ondelete="CASCADE"), index=True)
    result: Mapped[str] = mapped_column(String(12))                  # verified | not_found | regressed | unreachable
    evidence: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    created: Mapped[dt.datetime] = mapped_column(DateTime, default=now)


class Schedule(Base):
    """Re-read a store on a timetable. The next time is stored here, so a restarted worker carries on without losing it."""
    __tablename__ = "schedules"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    store_id: Mapped[str] = mapped_column(ForeignKey("stores.id", ondelete="CASCADE"), unique=True)
    interval_hours: Mapped[int] = mapped_column(Integer, default=168)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    next_run: Mapped[dt.datetime] = mapped_column(DateTime, default=now, index=True)
    last_run_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    created: Mapped[dt.datetime] = mapped_column(DateTime, default=now)


class Alert(Base):
    """Something a person should look at, found by comparing two reads. Shown in the app; no email is sent unless a mail provider is configured."""
    __tablename__ = "alerts"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    store_id: Mapped[str] = mapped_column(ForeignKey("stores.id", ondelete="CASCADE"), index=True)
    key: Mapped[str] = mapped_column(String(160))                       # one alert per store and key: re-running the same comparison adds nothing
    kind: Mapped[str] = mapped_column(String(24))                        # score_drop | new_findings | fix_regressed | catalog_shrunk | competitor_change | crawl_problem
    severity: Mapped[str] = mapped_column(String(8), default="medium")
    title: Mapped[str] = mapped_column(String(300))
    detail: Mapped[str] = mapped_column(Text, default="")
    evidence: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    run_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    read: Mapped[bool] = mapped_column(Boolean, default=False)
    created: Mapped[dt.datetime] = mapped_column(DateTime, default=now)
    __table_args__ = (UniqueConstraint("store_id", "key", name="uq_alert_key"),)


class Competitor(Base):
    """A public store the owner chose to compare against. Only public catalog facts are read, politely, honouring robots.txt."""
    __tablename__ = "competitors"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    store_id: Mapped[str] = mapped_column(ForeignKey("stores.id", ondelete="CASCADE"), index=True)
    url: Mapped[str] = mapped_column(String(500))
    host: Mapped[str] = mapped_column(String(255))
    consented_at: Mapped[dt.datetime] = mapped_column(DateTime, default=now)
    created: Mapped[dt.datetime] = mapped_column(DateTime, default=now)
    __table_args__ = (UniqueConstraint("store_id", "host", name="uq_competitor_host"),)


class CompetitorProduct(Base):
    """A product read from a competitor's public catalog at its last read: enough to compare prices, not a copy of their store."""
    __tablename__ = "competitor_products"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    competitor_id: Mapped[str] = mapped_column(ForeignKey("competitors.id", ondelete="CASCADE"), index=True)
    url: Mapped[str] = mapped_column(String(600))
    title: Mapped[str] = mapped_column(String(500), default="")
    price: Mapped[float | None] = mapped_column(Float, nullable=True)
    currency: Mapped[str | None] = mapped_column(String(8), nullable=True)
    in_stock: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    image: Mapped[str | None] = mapped_column(String(600), nullable=True)
    product_type: Mapped[str | None] = mapped_column(String(200), nullable=True)


class CompetitorSuggestion(Base):
    """The stores found for this store by the last "find competitors" search, kept so the page opens instantly and a search is never repeated by accident."""
    __tablename__ = "competitor_suggestions"
    store_id: Mapped[str] = mapped_column(ForeignKey("stores.id", ondelete="CASCADE"), primary_key=True)
    items: Mapped[list[Any]] = mapped_column(JSON, default=list)
    dropped: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    created: Mapped[dt.datetime] = mapped_column(DateTime, default=now)


class CompetitorSnapshot(Base):
    __tablename__ = "competitor_snapshots"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    competitor_id: Mapped[str] = mapped_column(ForeignKey("competitors.id", ondelete="CASCADE"), index=True)
    status: Mapped[str] = mapped_column(String(12), default="done")      # done | blocked | failed
    stats: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    created: Mapped[dt.datetime] = mapped_column(DateTime, default=now)


class BrandGuidelines(Base):
    """A user's brand voice notes. Passed to the fix writer as data; every checked rule still applies."""
    __tablename__ = "brand_guidelines"
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    text: Mapped[str] = mapped_column(Text, default="")
    updated: Mapped[dt.datetime] = mapped_column(DateTime, default=now)


class Walkthrough(Base):
    """A spoken, animated tour of what the scan found. The script is built by code from stored findings; one row per store and content hash, so an unchanged scan never rebuilds it."""
    __tablename__ = "walkthroughs"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    store_id: Mapped[str] = mapped_column(ForeignKey("stores.id", ondelete="CASCADE"), index=True)
    run_id: Mapped[str] = mapped_column(String(32), default="")
    content_hash: Mapped[str] = mapped_column(String(64), index=True)
    steps: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    polished: Mapped[bool] = mapped_column(Boolean, default=False)                   # true once the optional one-call wording pass was accepted
    ai: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)                   # what the wording pass cost: calls and the tokens Google reported
    share_token: Mapped[str | None] = mapped_column(String(48), nullable=True, unique=True)
    share_expires: Mapped[dt.datetime | None] = mapped_column(DateTime, nullable=True)
    created: Mapped[dt.datetime] = mapped_column(DateTime, default=now, index=True)


class TtsCache(Base):
    """Spoken audio kept by hash of (voice, text), so the same sentence is never synthesised twice, for any store or user."""
    __tablename__ = "tts_cache"
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    mime: Mapped[str] = mapped_column(String(40), default="audio/wav")
    data: Mapped[bytes] = mapped_column(LargeBinary)
    created: Mapped[dt.datetime] = mapped_column(DateTime, default=now)


class PageCapture(Base):
    """A screenshot of one public page of a store plus where named elements sit on it, for the tour to point at."""
    __tablename__ = "page_captures"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    store_id: Mapped[str] = mapped_column(ForeignKey("stores.id", ondelete="CASCADE"), index=True)
    url: Mapped[str] = mapped_column(String(500))
    viewport: Mapped[str] = mapped_column(String(10), default="desktop")
    width: Mapped[int] = mapped_column(Integer, default=0)
    height: Mapped[int] = mapped_column(Integer, default=0)
    image: Mapped[bytes] = mapped_column(LargeBinary)
    elements: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)             # role -> {x, y, w, h} as 0..1 fractions of the page image
    created: Mapped[dt.datetime] = mapped_column(DateTime, default=now)


class AskAnswer(Base):
    """One answered question, kept so the voice can be synthesised for it and the owner can see what was asked."""
    __tablename__ = "ask_answers"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    store_id: Mapped[str] = mapped_column(ForeignKey("stores.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[str] = mapped_column(String(32), index=True)
    question: Mapped[str] = mapped_column(String(400))
    answer: Mapped[str] = mapped_column(Text)
    say: Mapped[str] = mapped_column(Text, default="")
    source: Mapped[str] = mapped_column(String(10), default="rules")
    created: Mapped[dt.datetime] = mapped_column(DateTime, default=now, index=True)


class AskCache(Base):
    """A model answer kept for one scan run, so the same question costs no tokens again until the next scan."""
    __tablename__ = "ask_cache"
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    store_id: Mapped[str] = mapped_column(ForeignKey("stores.id", ondelete="CASCADE"), index=True)
    payload: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    created: Mapped[dt.datetime] = mapped_column(DateTime, default=now)
