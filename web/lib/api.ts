"use client";
import { useCallback, useEffect, useRef, useState } from "react";

export const SERVER = (process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000").replace(/\/$/, "");
export const STORAGE_KEY = "convertiq-session";
export const SIGNED_OUT_EVENT = "convertiq-signed-out";
export type Session = { token: string; name: string; email: string };

export class ApiError extends Error { status: number; constructor(status: number, message: string) { super(message); this.status = status; } }

function friendly(status: number, detail: unknown): string {
  if (typeof detail === "string" && status !== 500) return detail;
  if (status === 401) return "Your session has ended. Sign in again.";
  if (status === 429) return "Too many requests. Wait a moment and try again.";
  if (status === 404) return "Not found.";
  if (status >= 500) return "The server had a problem. Try again in a moment.";
  return "That did not work. Check what you entered.";
}

async function raw(path: string, init: RequestInit): Promise<Response> {
  try { return await fetch(SERVER + path, init); } catch { throw new ApiError(0, "Cannot reach the server. Check your connection and try again."); }
}

export async function call<T>(token: string | null, path: string, init: { method?: string; body?: unknown } = {}): Promise<T> {
  const res = await raw(path, { method: init.method ?? "GET", headers: { ...(token ? { Authorization: "Bearer " + token } : {}), ...(init.body ? { "Content-Type": "application/json" } : {}) }, body: init.body ? JSON.stringify(init.body) : undefined });
  if (!res.ok) {
    let detail: unknown = null;
    try { const j = await res.json(); detail = Array.isArray(j.detail) ? "Check the highlighted fields and try again." : j.detail; } catch { /* no body */ }
    if (res.status === 401 && token && typeof window !== "undefined") window.dispatchEvent(new Event(SIGNED_OUT_EVENT));
    throw new ApiError(res.status, friendly(res.status, detail));
  }
  return res.json() as Promise<T>;
}

export async function authenticate(mode: "login" | "signup", body: { email: string; password: string; name?: string }): Promise<Session> {
  const j = await call<{ token: string; user: { name: string; email: string } }>(null, "/v1/auth/" + mode, { method: "POST", body });
  return { token: j.token, name: j.user.name || j.user.email, email: j.user.email };
}

// Shared client cache: stale-while-revalidate. A page that was seen before shows its last data at once and refreshes quietly;
// identical requests made together (layout + page) share one network call.
const cache = new Map<string, { data: unknown; at: number }>();
const inflight = new Map<string, { p: Promise<unknown>; at: number }>();
const SHARE_MS = 1500;
function shared<T>(token: string, path: string, force: boolean): Promise<T> {
  const key = token + " " + path, f = inflight.get(key);
  if (f && !force && Date.now() - f.at < SHARE_MS) return f.p as Promise<T>;
  const p = call<T>(token, path).then((d) => { cache.set(key, { data: d, at: Date.now() }); return d; }).finally(() => { if (inflight.get(key)?.p === p) setTimeout(() => { if (inflight.get(key)?.p === p) inflight.delete(key); }, SHARE_MS); });
  inflight.set(key, { p, at: Date.now() });
  return p;
}
export function clearApiCache() { cache.clear(); inflight.clear(); }
if (typeof window !== "undefined") window.addEventListener(SIGNED_OUT_EVENT, clearApiCache);
export function peek<T>(token: string, path: string): T | null { return (cache.get(token + " " + path)?.data as T) ?? null; }
/** Warm the cache ahead of a click (for example on hover). */
export function prefetch(token: string, path: string) { const c = cache.get(token + " " + path); if (!c || Date.now() - c.at > 10_000) shared(token, path, false).catch(() => {}); }

export function useApi<T>(token: string, path: string | null, opts: { pollMs?: number; poll?: (d: T) => boolean } = {}) {
  const seed = path ? peek<T>(token, path) : null;
  const [data, setData] = useState<T | null>(seed);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(!seed);
  const [n, setN] = useState(0);
  const reload = useCallback(() => setN((x) => x + 1), []);
  const optsRef = useRef(opts); optsRef.current = opts;
  const prev = useRef<string | null>(null);
  useEffect(() => {
    if (!path) { setLoading(false); return; }
    let live = true, timer: number | undefined;
    const cached = peek<T>(token, path), forced = prev.current === token + path && n > 0;
    prev.current = token + path;
    if (cached) { setData(cached); setLoading(false); } else { setData(null); }
    const run = async (first: boolean) => {
      if (first && !cached) setLoading(true);
      try {
        const d = await shared<T>(token, path, !first || forced);
        if (!live) return;
        setData(d); setError(null);
        if (optsRef.current.pollMs && optsRef.current.poll?.(d)) timer = window.setTimeout(() => run(false), optsRef.current.pollMs);
      } catch (e) { if (live) setError((e as Error).message); } finally { if (live && first) setLoading(false); }
    };
    run(true);
    return () => { live = false; if (timer) clearTimeout(timer); };
  }, [token, path, n]);
  return { data, error, loading, reload };
}

// ---- types (mirror the API) ----
export type Check = { id: string; scope: "product" | "site"; title: string; weight: number; passed: number; total: number; pass_rate: number; status: "pass" | "warn" | "fail"; why: string; failing_urls: string[] };
export type AuditResult = { logo: string | null; products_preview: { title: string; url: string; image: string | null; price: number | null; currency: string | null; in_stock: boolean | null }[]; page_cards: { url: string; title: string; image: string | null; missing: string[] }[]; url: string; name: string; platform: string; platform_label: string; platform_signals: string[]; catalog: { source: string | null; products_read: number; median_price: number | null; out_of_stock: number; with_reviews: number }; pages_sampled: number; checks: Check[]; score: number | null; notes: string[]; limits: string; coverage: "full" | "site_only"; home: { status: number; ms: number; bytes: number; title: string } };
export type TraceStep = { i: number; kind: "open" | "detect" | "page" | "score" | "plan" | "read" | "observe" | "draft" | "check" | "repair" | "final" | "error"; text: string; t: number; ok?: boolean; url?: string };
export type AgentTraceT = { audit_id: string; running: boolean; steps: TraceStep[] };
export type AuditBrief = { id: string; status: "running" | "done" | "failed"; score: number | null; created: string; error: string | null };
export type Store = { id: string; url: string; host: string; logo?: string | null; name: string; platform: string; is_demo: boolean; created: string; public_key: string; snippet_seen: string | null; events: number; connector: { kind: string; shop: string } | null; audit: AuditBrief | null };
export type AuditFull = AuditBrief & { result: AuditResult | null };
export type Rec = { id: string; check_id: string; title: string; rationale: string; severity: "high" | "medium" | "low"; status: "pending" | "approved" | "rejected"; evidence: { source?: "agent" | "rules"; passed?: number; total?: number; examples: string[]; change_kind?: string; change?: { page_url: string; selector: string; action: string; value: string }; verified?: { selector: string; action: string; before: string; after: string; page_url: string; checked_at: string }; pages?: { url: string; title: string; image: string | null }[] }; experiment_id: string | null; store_id?: string; store_name?: string };
export type VerdictT = { decision: string; text: string; numbers_verified: boolean; facts: Record<string, number | string | string[]>; checks: { id: string; status: "ok" | "warn" | "fail"; title: string; detail: string }[] };
export type Experiment = { id: string; store_id: string; store_name?: string; name: string; hypothesis: string; status: "draft" | "running" | "paused" | "completed"; path_match: string; primary_event: string; changes: { selector: string; action: string; value?: string }[]; created: string; started: string | null; planned_n_per_arm: number | null; rel_mde: number; visitors: { control: number; variant: number }; conversions: { control: number; variant: number }; verdict: VerdictT | null };
export type StoreMetrics = { id: string; name: string; host: string; platform: string; snippet_seen: string | null; visitors: number; add_to_cart: number; purchases: number; revenue: number; add_to_cart_rate: number | null; conversion_rate: number | null };
export type Overview = { scope: string; by_store: StoreMetrics[]; days: number; stores: number; visitors: number; add_to_cart: number; purchases: number; revenue: number; conversion_rate: number | null; add_to_cart_rate: number | null; series: { date: string; visitors: number; purchases: number }[]; pending_recommendations: number; experiments: { running: number; total: number; recent: Experiment[] }; audits: { store_id: string; name: string; platform: string; score: number | null; top_issues: { check_id: string; title: string; severity: string; rationale: string }[] }[] };


export type Usage = { has_key: boolean; key_last4: string | null; model: string; state: "no_key" | "ok" | "limited" | "quota" | "invalid"; reason: string | null; retry_at: string | null; prompt_tokens: number; output_tokens: number; total_tokens: number; calls: number; last_call: string | null; last_status: number | null };
export type KeyCheck = { check: { ok: boolean; status: number; model: string; input_token_limit: number | null; output_token_limit: number | null; reason: string | null }; usage: Usage };
export function fmtTokens(n: number) { return n < 1000 ? String(n) : n < 1e6 ? (n / 1000).toFixed(n < 10000 ? 1 : 0).replace(".0", "") + "K" : (n / 1e6).toFixed(1).replace(".0", "") + "M"; }
export function fmtWhen(iso: string | null) { return iso ? new Date(iso).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" }) : ""; }

// ---- store graph (Phase 1) ----
export type CrawlStats = { robots?: string; pages_fetched?: number; pages_discovered?: Record<string, number>; catalog_source?: string; products_read?: number; products_declared?: number | null; collections?: number; memberships?: number; membership_partial?: boolean; requests?: number; skipped_by_robots?: number; budget_hit?: boolean; note?: string };
export type CrawlRunT = { id: string; status: "queued" | "running" | "done" | "partial" | "blocked" | "failed"; stage: string; created: string; started: string | null; finished: string | null; stats: CrawlStats; error: string | null };
export type CatalogProduct = { id: string; title: string; url: string; price: number | null; currency: string | null; in_stock: boolean | null; images: number; image: string | null; variants: number; description_words: number; vendor: string | null; product_type: string | null; issues: string[] };
export type ProductPage = { run_id: string | null; total: number; items: CatalogProduct[] };
export type CollectionT = { handle: string; title: string; url: string; declared_count: number | null; read_count: number; source: string };
export type StoreProfile = { store: { id: string; name: string; host: string; platform: string }; crawl: CrawlRunT | null; catalog?: { products: number; collections: number; with_price: number; price_min: number | null; price_median: number | null; price_max: number | null; currency: string | null; in_stock_share: number | null; thin_descriptions: number; few_images: number; vendors: { name: string; count: number }[]; types: { name: string; count: number }[]; price_bands: { from: number; to: number | null; count: number }[] }; coverage?: { products_read: number; products_declared: number | null; source: string | null; membership_partial: boolean; stopped_at_time_budget: boolean; robots: string | null; pages_discovered: Record<string, number> | null } };

// ---- findings and scores (Phase 2) ----
export type ModuleScore = { score: number | null; delta: number | null };
export type HealthOverview = { run_id: string | null; created?: string; scores?: Record<string, ModuleScore>; trend?: ({ run_id: string; created: string } & Record<string, number | string | null>)[]; weakest?: { rule_id: string; module: string; title: string; affected: number; of: number; penalty: number; severity: "high" | "medium" | "low" }[]; totals?: Record<string, number>; findings_by_severity?: Record<string, number>; coverage?: { stopped_at_time_budget: boolean; pages_fetched: number | null } };
export type FindingT = { id: number; module: string; rule_id: string; rule_title: string; why: string; rule_version: number; entity_type: string; entity_ref: string; severity: "high" | "medium" | "low"; evidence: Record<string, unknown> };
export type FindingPage = { run_id: string | null; total: number; items: FindingT[] };
export type SeoAudit = { run_id: string | null; pages_fetched?: number; by_type?: Record<string, number>; page_status?: { critical: number; warning: number; info: number; healthy: number }; categories?: { name: string; status: "ok" | "critical" | "warning" | "info"; rules: { rule_id: string; title: string; affected: number; severity: string }[] }[]; note?: string };
export type RuleDoc = { id: string; module: string; entity: string; title: string; why: string; weight: number; severity: "high" | "medium" | "low"; version: number };

// ---- merchandising and similarity (Phase 3) ----
export type CollectionMetric = { handle: string; title: string; url: string; declared: number | null; read: number; price_min: number | null; price_median: number | null; price_max: number | null; sold_out_share: number | null; top_vendor: string | null; top_vendor_share: number | null; vendors: number; filters: boolean | null; sort: boolean | null; issues: { rule_id: string; title: string; severity: string }[] };
export type MerchView = { run_id: string | null; collections: CollectionMetric[]; over_placed_products?: number; objectives?: Record<string, string>; note?: string };
export type LayoutPreview = { objective: string; description: string; moved: number; total: number; before: string[]; after: string[]; products: Record<string, { title: string; price: number | null; in_stock: boolean | null; image: string | null }>; label: string };
export type ClusterT = { id: number; kind: "exact" | "near" | "variant"; score: number; size: number; signature: string; products: { url: string; title: string; price: number | null }[] };
export type ClusterList = { run_id: string | null; counts: Record<string, number>; items: ClusterT[]; explain?: Record<string, string> };

// ---- growth opportunities (Phase 4) ----
export type Explanation = { source: "ai" | "rules"; summary: string; why_it_matters: string; steps: string[]; evidence_ids: string[]; problems: string[] };
export type OpportunityT = { id: string; key: string; title: string; area: string; severity: "high" | "medium" | "low"; affected: number; of_total: number; impact_kind: "observed" | "estimated" | "measured"; impact_label: string; assumptions: string[]; confidence: number; effort: number; priority: number; status: "open" | "done" | "dismissed" | "resolved"; action: string; evidence: { rules: Record<string, number>; examples: { finding_id: number | null; rule_id: string; entity_ref: string; detail: Record<string, string | number> }[] }; explanation: Explanation | null; experiment_id: string | null; verification?: string };
export type OpportunityList = { view: string; counts: Record<string, number>; items: OpportunityT[] };

// ---- fixes (Phase 5) ----
export type VerificationT = { result: "verified" | "not_found" | "regressed" | "unreachable"; evidence: Record<string, unknown>; at: string };
export type FixT = { id: string; opportunity_id: string | null; kind: string; field: string; entity_ref: string; rule_id: string; current: Record<string, unknown>; proposed: { text: string; where: string }; status: "draft" | "approved" | "applied" | "verified" | "failed" | "needs_ai" | "rejected"; source: "rules" | "ai" | "edited"; note: string; verifications?: VerificationT[] };
export type FixList = { counts: Record<string, number>; items: FixT[] };

// ---- monitoring, competitors, portfolio (Phase 6) ----
export type ScheduleT = { enabled: boolean; interval_hours: number | null; next_run: string | null };
export type AlertT = { id: string; store_id: string; kind: string; severity: "high" | "medium" | "low"; title: string; detail: string; read: boolean; created: string };
export type AlertList = { unread: number; delivery: string; items: AlertT[] };
export type CompetitorT = { id: string; url: string; host: string; last_status: string; last_read: string | null; note: string | null; stats: Record<string, number | null> | null; comparison?: { metric: string; label: string; kind: "count" | "money" | "pct"; better: "high" | "low" | null; yours: number | null; theirs: number | null }[]; gaps?: string[]; caveat?: string };
export type PortfolioT = { stores: { id: string; name: string; host: string; platform: string; last_read: string | null; scores: Record<string, number | null>; open_opportunities: number; top_opportunity: string | null; unread_alerts: number }[] };


export type TourPreview = { store: string; host: string; product: { title: string; price: number | null; currency: string | null; image: string | null; words: number; in_stock: boolean | null; images: number } | null; grid: { title: string; price: number | null; currency: string | null; image: string | null }[] };
export type TourStep = { preview?: TourPreview; n: number; key: string; agent?: string; page_kind: string; page_url: string; role: string; say: string; why: string; image: boolean; box?: { x: number; y: number; w: number; h: number } | null; capture_id?: string | null; fix?: { opportunity_id: string | null; title: string; effort: number; severity: string } | null };
export type Tour = { id: string; polished: boolean; ai: { calls?: number; accepted?: number; prompt_tokens?: number; output_tokens?: number }; steps: TourStep[]; shared: boolean; share_expires: string | null; capture_available: boolean; estimate_polish: { calls: number; prompt_tokens: number; output_tokens: number } };

export type AskCard = { type: "products"; items: CatalogProduct[] } | { type: "priorities"; items: { id: string; key: string; title: string; severity: string; affected: number; of_total: number; effort: number; action: string }[] };
export type AskAnswerT = { id: string; answer: string; say: string; cards: AskCard[]; actions: { label: string; href: string }[]; source: "rules" | "ai" | "cache" | "fallback"; lang?: "en" | "hi"; intent: string | null; tools: { name: string; args: Record<string, unknown> }[]; ai: { calls?: number; prompt_tokens?: number; output_tokens?: number }; ms: number };

export type SignalRow = { title: string; url: string; image: string | null; currency: string | null; price?: number | null; was?: number; now?: number; change?: number };
export type SignalsT = { has_data: boolean; reads: number; since?: string; until?: string; complete?: boolean; compared?: number; counts?: Record<"price_down" | "price_up" | "sold_out" | "back_in_stock" | "new" | "removed", number>; items?: Record<string, SignalRow[]>; trend: { at: string; products: number; price_median: number | null; in_stock_share: number | null }[] };
