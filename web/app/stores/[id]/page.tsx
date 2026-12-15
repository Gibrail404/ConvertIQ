"use client";
import { use, useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useSession } from "@/components/providers";
import { SERVER, call, useApi, type AuditFull, type Experiment, type Rec, type Store } from "@/lib/api";
import { PreviewModal } from "@/components/preview";
import { AgentTrace } from "@/components/agent-trace";
import { AuditError, Chip, DECISION, EmptyViz, ErrorBox, ICONS, Kpi, Loading, PageHeader, PlatformBadge, ScoreRing } from "@/components/ui";

const GUIDE: Record<string, string[]> = {
  shopify: ["In Shopify admin open Online Store, then Themes.", "Click the three dots next to your live theme, then Edit code.", "Open layout/theme.liquid and paste the snippet just before </head>. Save."],
  woocommerce: ["In WordPress install the free plugin WPCode (or Insert Headers and Footers).", "Add a new snippet of type HTML, location Site Wide Header, and paste the snippet.", "Save and activate it."],
  other: ["Paste the snippet just before the closing </head> tag on every page of your site.", "For custom events call window.convertiq.track('purchase', { value: 49.9 }) after an order."],
};

export default function StorePage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const { session } = useSession();
  const router = useRouter();
  const store = useApi<Store>(session.token, `/v1/stores/${id}`, { pollMs: 3000, poll: (s) => s.audit?.status === "running" || !s.snippet_seen });
  const audit = useApi<AuditFull>(session.token, `/v1/stores/${id}/audit`, { pollMs: 2500, poll: (a) => a.status === "running" });
  const recs = useApi<Rec[]>(session.token, `/v1/stores/${id}/recommendations`);
  const exps = useApi<Experiment[]>(session.token, `/v1/stores/${id}/experiments`);
  const [tab, setTab] = useState<"shopify" | "woocommerce" | "other">("shopify");
  const [copied, setCopied] = useState(false);
  const [showForm, setShowForm] = useState(false);
  const [previewRec, setPreviewRec] = useState<Rec | null>(null);
  const status = audit.data?.status, reloadRecs = recs.reload, reloadExps = exps.reload;
  useEffect(() => { if (status === "done") { reloadRecs(); reloadExps(); } }, [status, reloadRecs, reloadExps]);   // suggestions are written when the audit finishes, so fetch them again then
  const st = store.data, a = audit.data;
  if (store.loading && !st) return <><PageHeader title="Store" lede="Loading." /><Loading what="Loading the store" /></>;
  if (store.error || !st) return <><PageHeader title="Store" lede="" /><ErrorBox message={store.error ?? "Store not found."} onRetry={store.reload} /></>;
  const snippet = `<script async src="${SERVER}/v1/snippet.js" data-key="${st.public_key}"></script>`;
  const r = a?.result;
  const running = a?.status === "running";
  async function rerun() { await call(session.token, `/v1/stores/${id}/audit`, { method: "POST" }); audit.reload(); store.reload(); }
  async function remove() { if (confirm("Delete this store and all its data? This cannot be undone.")) { await call(session.token, `/v1/stores/${id}`, { method: "DELETE" }); router.push("/stores"); } }
  async function decide(rid: string, action: "approve" | "reject") { await call(session.token, `/v1/recommendations/${rid}/${action}`, { method: "POST" }); recs.reload(); exps.reload(); }
  const sorted = r ? [...r.checks].sort((x, y) => (x.status === "pass" ? 1 : 0) - (y.status === "pass" ? 1 : 0) || y.weight - x.weight) : [];
  return (
    <>
      <PageHeader title={st.name || st.host} lede={<><a href={st.url} target="_blank" rel="noreferrer">{st.host}</a> <PlatformBadge platform={st.platform} /></>}
        action={<div className="row" style={{ marginTop: 0 }}><Link className="btn" href={`/stores/${id}/opportunities`}>Opportunities</Link><Link className="btn" href={`/stores/${id}/fixes`}>Fixes</Link><Link className="btn" href={`/stores/${id}/monitor`}>Monitoring</Link><Link className="btn" href={`/stores/${id}/health`}>Health</Link><Link className="btn" href={`/stores/${id}/merch`}>Merchandising</Link><Link className="btn" href={`/stores/${id}/catalog`}>Catalog</Link><button type="button" className="btn" onClick={rerun} disabled={running}>{running ? "Auditing" : "Run audit again"}</button><button type="button" className="btn danger" onClick={remove}>Delete</button></div>} />

      <AgentTrace token={session.token} storeId={id} running={!!running} />
      {a?.status === "failed" && <AuditError message={a.error ?? "The audit failed."} host={st.host} onRetry={rerun} />}

      {r && (
        <>
          <section className="store-hero">
            <Thumb src={r.logo} alt="" className="logo" fallback={(st.name || st.host).slice(0, 1).toUpperCase()} />
            <div><h2>{r.name}</h2><p>{r.platform_label}. We read {r.catalog.products_read} products from the public catalog and deep-checked {r.pages_sampled} product pages.</p></div>
          </section>
          <div className="kpis">
            <div className="kpi"><ScoreRing score={a?.score ?? null} size={72} /><div><div className="kpi-label">Audit score</div><div className="kpi-sub">{r.coverage === "full" ? `${r.pages_sampled} product pages checked` : "Site-only: no product page could be read"}</div></div></div>
            <Kpi tone="blue" icon={ICONS.store} value={r.catalog.products_read || "–"} label="Products read" sub={r.catalog.products_read >= 250 || r.catalog.products_read === 100 ? "first part of the catalog (read limit)" : r.catalog.source ?? "from product pages"} />
            <Kpi tone="orange" icon={ICONS.pulse} value={r.home.status >= 400 ? `HTTP ${r.home.status}` : `${r.home.ms} ms`} label="Home page response" sub={r.home.status >= 400 ? "blocked automated visitors, skipped" : `${Math.round(r.home.bytes / 1024)} KB of HTML`} />
            <Kpi tone="violet" icon={ICONS.check} value={r.checks.filter((c) => c.status !== "pass").length} label="Checks to improve" sub={`of ${r.checks.length} run`} />
          </div>
          {r.notes.map((n) => <p key={n} className="callout">{n}</p>)}
          {r.products_preview?.length > 0 && (
            <section className="panel">
              <header className="panel-head"><div><h2>Products we read</h2><p className="panel-hint">Straight from the store&apos;s public catalog, so you can check we are reading the right store. Showing {r.products_preview.length} of {r.catalog.products_read}.</p></div></header>
              <div className="pgrid">{r.products_preview.map((p) => (
                <a key={p.url} className="pcard" href={p.url} target="_blank" rel="noreferrer">
                  <Thumb src={p.image} alt={p.title} className="pimg" fallback="" />
                  <div className="pt">{p.title}</div>
                  <div className="pp">{p.price != null ? `${p.currency ?? ""} ${p.price}`.trim() : "Price on page"}{p.in_stock === false && <span className="oos"> Sold out</span>}</div>
                </a>))}</div>
            </section>)}
          <section className="panel">
            <header className="panel-head"><div><h2>What the audit found</h2><p className="panel-hint">Each row is counted by code across the product pages that were read. Worst first.</p></div></header>
            {sorted.map((c) => (
              <div key={c.id} className="check-row">
                <div><div className="t">{c.title}</div>{c.status !== "pass" && c.why && <div className="w">{c.why}</div>}
                  {c.failing_urls.length > 0 && c.status !== "pass" && <div className="w">Example: <a href={c.failing_urls[0]} target="_blank" rel="noreferrer">{c.failing_urls[0].replace(/^https?:\/\//, "").slice(0, 60)}</a></div>}</div>
                <div className="bar"><i className={c.status} style={{ width: `${Math.round(c.pass_rate * 100)}%` }} /></div>
                <Chip kind={c.status === "pass" ? "good" : c.status === "warn" ? "warn" : "high"}>{c.passed} of {c.total}</Chip>
              </div>))}
            {r.page_cards?.length > 0 && <><h3 className="subhead">Product pages we checked</h3><div className="pgrid">{r.page_cards.map((p) => (
              <a key={p.url} className="pcard" href={p.url} target="_blank" rel="noreferrer"><Thumb src={p.image} alt={p.title} className="pimg" fallback="" /><div className="pt">{p.title || p.url}</div>
                <div className="pp">{p.missing.length === 0 ? <span className="okc">Nothing missing</span> : <span className="oos">Missing: {p.missing.map((m) => r.checks.find((c) => c.id === m)?.title.toLowerCase() ?? m).slice(0, 3).join(", ")}{p.missing.length > 3 ? ` +${p.missing.length - 3}` : ""}</span>}</div></a>))}</div></>}
            <p className="disclaimer">{r.limits}</p>
          </section>
        </>)}

      <div className="dash-grid">
        <section className="panel">
          <header className="panel-head"><div><h2>Suggested tests</h2><p className="panel-hint">Based on the checks that failed on the pages above, each with the pages where it was seen. We show the top few. Nothing runs until you approve and start it.</p></div></header>
          {recs.loading ? <Loading lines={2} /> : !recs.data || recs.data.length === 0 ? <EmptyViz icon={ICONS.bulb} title="No suggestions yet" text="Suggestions appear when an audit finds something to improve." /> : recs.data.map((x) => (
            <div key={x.id} className="rec"><div className="body"><h3>{x.title} {x.evidence.source === "agent" && <Chip kind="good">AI agent</Chip>} {x.evidence.verified && <Chip kind="good">Preview verified on the live page</Chip>} {x.evidence.change_kind === "template" && <Chip kind="neutral">Example placement</Chip>}</h3><p>{x.rationale}</p>{x.evidence.verified && <p className="muted small verified-line">Checked just after the audit: <code>{x.evidence.verified.selector}</code> exists on the page. {x.evidence.verified.action === "hide" ? "It would be hidden." : <>It reads &ldquo;{x.evidence.verified.before || "(empty)"}&rdquo; today.</>}</p>}{x.evidence.pages && x.evidence.pages.length > 0 && <div className="evid"><span>Seen on:</span>{x.evidence.pages.map((pg) => <a key={pg.url} href={pg.url} target="_blank" rel="noreferrer" title={pg.title}><Thumb src={pg.image} alt={pg.title} className="eimg" fallback="" /><em>{pg.title || "page"}</em></a>)}</div>}</div>
              <div className="acts">{x.evidence.change && <button className="btn" type="button" onClick={() => setPreviewRec(x)}>Preview change</button>}{x.status === "pending" ? <><button className="btn primary" type="button" onClick={() => decide(x.id, "approve")}>Approve</button><button className="btn" type="button" onClick={() => decide(x.id, "reject")}>Reject</button></> : x.experiment_id ? <Link className="btn" href={`/experiments/${x.experiment_id}`}>Open test</Link> : <Chip kind="neutral">Rejected</Chip>}</div></div>))}
        </section>
        <section className="panel">
          <header className="panel-head"><div><h2>Experiments</h2><p className="panel-hint">A/B tests on this store.</p></div><button type="button" className="btn" onClick={() => setShowForm(true)}>New test</button></header>
          {exps.loading ? <Loading lines={2} /> : !exps.data || exps.data.length === 0 ? <EmptyViz icon={ICONS.flask} title="No experiments yet" text="Approve a suggestion or create your own test." /> : (
            <ul className="plain">{exps.data.map((x) => <li key={x.id}><Link href={`/experiments/${x.id}`}>{x.name}</Link> <Chip kind={x.status === "running" ? "open" : "neutral"}>{x.status}</Chip>{x.verdict && <Chip kind={DECISION[x.verdict.decision]?.kind ?? "neutral"}>{DECISION[x.verdict.decision]?.label}</Chip>}</li>)}</ul>)}
        </section>
      </div>
      <div style={{ height: 14 }} />
      <details className="acc"><summary><span>Turn on live A/B tests (optional)</span><small>Needs one line added to your store theme</small></summary>
      <section className="inner">
        <p className="panel-hint">The audit above works without this. Add this one line to your store only if you want ConvertIQ to count real visits, add-to-carts and purchases, and run A/B tests. Ask whoever manages your store theme to paste it, or follow the steps for your platform below.</p><div style={{ height: 8 }} /><div>
          <div className="status-line"><span className={`dot ${st.snippet_seen ? "on" : "pulse"}`} />{st.snippet_seen ? `Snippet detected, ${st.events.toLocaleString()} events received` : "Waiting for the first visit with the snippet"}</div></div>
        <div className="tabs">{(["shopify", "woocommerce", "other"] as const).map((t) => <button key={t} type="button" className={tab === t ? "on" : ""} onClick={() => setTab(t)}>{t === "other" ? "Other platforms" : t === "shopify" ? "Shopify" : "WooCommerce"}</button>)}</div>
        <div className="code" role="region" aria-label="Snippet"><button type="button" className="btn copy" onClick={() => { navigator.clipboard?.writeText(snippet); setCopied(true); setTimeout(() => setCopied(false), 1500); }}>{copied ? "Copied" : "Copy"}</button>{snippet}</div>
        <ol className="howto-list">{GUIDE[tab].map((x) => <li key={x}>{x}</li>)}</ol>
        <p className="disclaimer">The snippet stores one anonymous visitor id in the browser and collects page, add-to-cart and purchase events. It reads no names, emails or card details.</p>
      </section></details>

      <details className="acc"><summary><span>Platform connection (optional)</span><small>Read-only orders and revenue</small></summary><Connector storeId={id} platform={st.platform} /></details>
      <div style={{ height: 14 }} />
      {previewRec && <PreviewModal recId={previewRec.id} title={previewRec.title} example={previewRec.evidence.change_kind === "template"} verified={previewRec.evidence.verified} onClose={() => setPreviewRec(null)} />}
      {showForm && <NewTest storeId={id} onClose={() => setShowForm(false)} onDone={(eid) => router.push(`/experiments/${eid}`)} />}
    </>
  );
}

function NewTest({ storeId, onClose, onDone }: { storeId: string; onClose: () => void; onDone: (id: string) => void }) {
  const { session } = useSession();
  const [f, setF] = useState({ name: "", hypothesis: "", path_match: "/products", selector: "button[type=submit], .single_add_to_cart_button", action: "text", value: "", primary_event: "add_to_cart", base_rate: "0.05", rel_mde: "0.15" });
  const [err, setErr] = useState<string | null>(null); const [busy, setBusy] = useState(false);
  const set = (k: string) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement>) => setF({ ...f, [k]: e.target.value });
  async function save(e: React.FormEvent) {
    e.preventDefault(); setBusy(true); setErr(null);
    try {
      const ex = await call<Experiment>(session.token, `/v1/stores/${storeId}/experiments`, { method: "POST", body: { name: f.name, hypothesis: f.hypothesis, path_match: f.path_match, primary_event: f.primary_event, base_rate: Number(f.base_rate), rel_mde: Number(f.rel_mde), changes: [{ selector: f.selector, action: f.action, value: f.value }] } });
      onDone(ex.id);
    } catch (x) { setErr((x as Error).message); setBusy(false); }
  }
  return (
    <div className="modal-back" onClick={onClose}>
      <form className="modal card form" onClick={(e) => e.stopPropagation()} onSubmit={save}>
        <h2>New A/B test</h2>
        <p className="muted small">The change below is shown only to the variant group. The control group sees your store as it is.</p>
        <div className="formgrid">
          <label>Name<input value={f.name} onChange={set("name")} required minLength={3} placeholder="Add shipping note under the button" /></label>
          <label>Runs on pages starting with<input value={f.path_match} onChange={set("path_match")} required /></label>
          <label>Element to change (CSS selector)<input value={f.selector} onChange={set("selector")} required /></label>
          <label>What to do<select value={f.action} onChange={set("action")}><option value="text">Replace its text</option><option value="html">Replace its HTML</option><option value="hide">Hide it</option><option value="css">Apply CSS</option></select></label>
          {f.action !== "hide" && <label>New value<input value={f.value} onChange={set("value")} placeholder="Add to cart, free shipping" /></label>}
          <label>Goal<select value={f.primary_event} onChange={set("primary_event")}><option value="add_to_cart">Add to cart</option><option value="begin_checkout">Begin checkout</option><option value="purchase">Purchase</option></select></label>
          <label>Current goal rate<input value={f.base_rate} onChange={set("base_rate")} /><span className="muted">For example 0.05 is 5 in 100 visitors.</span></label>
          <label>Smallest change worth detecting<input value={f.rel_mde} onChange={set("rel_mde")} /><span className="muted">0.15 means 15% better.</span></label>
        </div>
        <label>Why do you think this will help?<textarea value={f.hypothesis} onChange={set("hypothesis")} rows={2} maxLength={1000} /></label>
        {err && <p role="alert" className="error-text">{err}</p>}
        <div className="row"><button className="btn primary" type="submit" disabled={busy}>{busy ? "Saving" : "Create as draft"}</button><button className="btn" type="button" onClick={onClose}>Cancel</button></div>
      </form>
    </div>
  );
}

type ConnectorInfo = { connected: boolean; kind?: string; error?: string; summary?: { orders: number; revenue: number; currency: string | null; products: number | string | null; days: number; capped: boolean } };

function Connector({ storeId, platform }: { storeId: string; platform: string }) {
  const { session } = useSession();
  const info = useApi<ConnectorInfo>(session.token, `/v1/stores/${storeId}/connector`);
  const [kind, setKind] = useState<"shopify" | "woocommerce">(platform === "woocommerce" ? "woocommerce" : "shopify");
  const [f, setF] = useState({ shop: "", key: "", secret: "" });
  const [err, setErr] = useState<string | null>(null); const [busy, setBusy] = useState(false);
  async function connect(e: React.FormEvent) {
    e.preventDefault(); setBusy(true); setErr(null);
    try { await call(session.token, `/v1/stores/${storeId}/connect`, { method: "POST", body: { kind, ...f } }); setF({ shop: "", key: "", secret: "" }); info.reload(); }
    catch (x) { setErr((x as Error).message); } finally { setBusy(false); }
  }
  async function disconnect() { await call(session.token, `/v1/stores/${storeId}/connector`, { method: "DELETE" }); info.reload(); }
  const d = info.data;
  return (
    <section className="panel">
      <header className="panel-head"><div><h2>Platform connection (optional)</h2><p className="panel-hint">Read-only access to recent orders and revenue, so ConvertIQ has a baseline even before the snippet has traffic. The key is encrypted and never shown again.</p></div></header>
      {info.loading ? <Loading lines={1} /> : d?.connected ? (
        <>
          {d.error ? <p className="error-text">{d.error}</p> : d.summary && <div className="stats"><div className="stat"><div className="stat-value">{d.summary.orders}{d.summary.capped ? "+" : ""}</div><div className="stat-label">Orders in the last {d.summary.days} days</div></div><div className="stat"><div className="stat-value">{d.summary.revenue.toLocaleString()} {d.summary.currency ?? ""}</div><div className="stat-label">Order value</div></div></div>}
          <div className="row"><Chip kind="good">Connected to {d.kind}</Chip><button className="btn" type="button" onClick={disconnect}>Disconnect</button></div>
        </>
      ) : (
        <form className="form" onSubmit={connect}>
          <div className="tabs">{(["shopify", "woocommerce"] as const).map((t) => <button key={t} type="button" className={kind === t ? "on" : ""} onClick={() => setKind(t)}>{t === "shopify" ? "Shopify" : "WooCommerce"}</button>)}</div>
          <div className="formgrid">
            {kind === "shopify" ? <label>Store address<input value={f.shop} onChange={(e) => setF({ ...f, shop: e.target.value })} placeholder="my-store.myshopify.com" required /></label> : <label>Consumer key<input value={f.key} onChange={(e) => setF({ ...f, key: e.target.value })} placeholder="ck_..." required autoComplete="off" /></label>}
            <label>{kind === "shopify" ? "Admin API access token (read_orders)" : "Consumer secret"}<input value={f.secret} onChange={(e) => setF({ ...f, secret: e.target.value })} type="password" placeholder={kind === "shopify" ? "shpat_..." : "cs_..."} required autoComplete="off" /></label>
          </div>
          {err && <p role="alert" className="error-text">{err}</p>}
          <div><button className="btn primary" type="submit" disabled={busy}>{busy ? "Checking the key" : "Connect"}</button></div>
        </form>)}
    </section>
  );
}

function Thumb({ src, alt, className, fallback }: { src?: string | null; alt: string; className: string; fallback: string }) {
  const [bad, setBad] = useState(false);
  if (!src || bad) return <div className={`${className} ph`} aria-hidden="true">{fallback}</div>;
  // eslint-disable-next-line @next/next/no-img-element
  return <img className={className} src={small(src)} alt={alt} loading="lazy" referrerPolicy="no-referrer" onError={() => setBad(true)} />;
}

/** Product photos can be huge; Shopify's CDN can resize them, so cards load fast. */
function small(u: string) {
  const https = u.replace(/^http:/, "https:");
  return /cdn\.shopify\.com|\/cdn\/shop\//.test(https) ? https + (https.includes("?") ? "&" : "?") + "width=320" : https;
}
