"use client";
import { use, useState } from "react";
import { useSession } from "@/components/providers";
import { SERVER, call, useApi, type Store } from "@/lib/api";
import { Chip, ErrorBox, Loading, PageHeader } from "@/components/ui";

const GUIDE: Record<string, string[]> = {
  shopify: ["In Shopify admin open Online Store, then Themes.", "Click the three dots next to your live theme, then Edit code.", "Open layout/theme.liquid and paste the snippet just before </head>. Save."],
  woocommerce: ["In WordPress install the free plugin WPCode (or Insert Headers and Footers).", "Add a new snippet of type HTML, location Site Wide Header, and paste the snippet.", "Save and activate it."],
  other: ["Paste the snippet just before the closing </head> tag on every page of your site.", "For custom events call window.convertiq.track('purchase', { value: 49.9 }) after an order."],
};


export default function SetupPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const { session } = useSession();
  const store = useApi<Store>(session.token, `/v1/stores/${id}`, { pollMs: 3000, poll: (s) => !s.snippet_seen });
  const [tab, setTab] = useState<"shopify" | "woocommerce" | "other">("shopify");
  const [copied, setCopied] = useState(false);
  const st = store.data;
  const [chk, setChk] = useState<{ installed: boolean; reason: string | null } | null>(null), [checking, setChecking] = useState(false);
  async function check() { setChecking(true); try { setChk(await call(session.token, `/v1/stores/${id}/snippet/check`, { method: "POST" })); } catch (e) { setChk({ installed: false, reason: (e as Error).message }); } finally { setChecking(false); } }
  if (store.loading && !st) return <Loading what="Loading" />;
  if (store.error || !st) return <ErrorBox message={store.error ?? "Store not found."} onRetry={store.reload} />;
  const snippet = `<script async src="${SERVER}/v1/snippet.js" data-key="${st.public_key}"></script>`;
  return (
    <>
      <PageHeader title="Setup" lede="Optional. Turn on real visitor numbers and A/B tests." />
      <div className="dash-grid">
      <section className="panel"><header className="panel-head"><div><h2>Track visitors</h2><p className="panel-hint">One line in your theme.</p></div></header>
        <div style={{ height: 8 }} /><div>
          <div className="status-line"><span className={`dot ${st.snippet_seen ? "on" : "pulse"}`} />{st.snippet_seen ? `Snippet detected, ${st.events.toLocaleString()} events received` : "Waiting for the first visit with the snippet"}</div></div>
        <div className="row"><button className="btn primary" type="button" onClick={check} disabled={checking}>{checking ? "Checking your store" : "Check it is working"}</button>
          {chk && (chk.installed ? <Chip kind="good">Tracking line found on your home page</Chip> : <span className="error-text" role="alert">{chk.reason}</span>)}</div>
        <div className="tabs">{(["shopify", "woocommerce", "other"] as const).map((t) => <button key={t} type="button" className={tab === t ? "on" : ""} onClick={() => setTab(t)}>{t === "other" ? "Other platforms" : t === "shopify" ? "Shopify" : "WooCommerce"}</button>)}</div>
        <div className="code" role="region" aria-label="Snippet"><button type="button" className="btn copy" onClick={() => { navigator.clipboard?.writeText(snippet); setCopied(true); setTimeout(() => setCopied(false), 1500); }}>{copied ? "Copied" : "Copy"}</button>{snippet}</div>
        <ol className="howto-list">{GUIDE[tab].map((x) => <li key={x}>{x}</li>)}</ol>
        <p className="disclaimer">The snippet stores one anonymous visitor id in the browser and collects page, add-to-cart and purchase events. It reads no names, emails or card details.</p>
      </section>
        <Connector storeId={id} platform={st.platform} />
        <SearchConsole storeId={id} />
      </div>
    </>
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
      <header className="panel-head"><div><h2>Connect your platform</h2><p className="panel-hint">Read-only orders and revenue. The key is stored encrypted.</p></div></header>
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

type SearchInfo = { connected: boolean; available?: boolean; site?: string; error?: string; summary?: { days: number; clicks: number; impressions: number; ctr: number; position: number; queries: { query: string; clicks: number; impressions: number; position: number }[]; pages: { page: string; clicks: number }[] } };

function SearchConsole({ storeId }: { storeId: string }) {
  const { session } = useSession();
  const info = useApi<SearchInfo>(session.token, `/v1/stores/${storeId}/search`);
  const [err, setErr] = useState<string | null>(null), [busy, setBusy] = useState(false);
  const flag = typeof window !== "undefined" ? new URLSearchParams(window.location.search).get("google") : null;
  async function connect() { setBusy(true); setErr(null); try { const r = await call<{ url: string }>(session.token, `/v1/stores/${storeId}/search/connect`, { method: "POST" }); window.location.href = r.url; } catch (e) { setErr((e as Error).message); setBusy(false); } }
  async function disconnect() { await call(session.token, `/v1/stores/${storeId}/search`, { method: "DELETE" }); info.reload(); }
  const d = info.data, m = d?.summary;
  return (
    <section className="panel">
      <header className="panel-head"><div><h2>Google Search Console</h2><p className="panel-hint">Real search clicks and queries, read only. No change to your theme.</p></div></header>
      {flag === "failed" && <p className="error-text" role="alert">Google sign-in did not finish. Try again.</p>}
      {flag === "denied" && <p className="error-text" role="alert">Access was not granted.</p>}
      {info.loading && !d ? <Loading lines={1} /> : d?.connected ? (
        <>
          {d.error ? <p className="error-text">{d.error}</p> : m && (<>
            <div className="stats"><div className="stat"><div className="stat-value">{m.clicks.toLocaleString()}</div><div className="stat-label">Search clicks, last {m.days} days</div></div><div className="stat"><div className="stat-value">{m.impressions.toLocaleString()}</div><div className="stat-label">Impressions</div></div><div className="stat"><div className="stat-value">{m.position}</div><div className="stat-label">Average position</div></div></div>
            {m.queries.length > 0 && <ol className="howto-list">{m.queries.slice(0, 5).map((q) => <li key={q.query}>{q.query}: {q.clicks} clicks, position {q.position}</li>)}</ol>}
          </>)}
          <div className="row"><Chip kind="good">Connected{d.site ? `: ${d.site}` : ""}</Chip><button className="btn" type="button" onClick={disconnect}>Disconnect</button></div>
        </>
      ) : d?.available === false ? <p className="panel-hint">Not switched on for this server yet. The owner adds a Google sign-in key to enable it.</p> : (
        <div><button className="btn primary" type="button" onClick={connect} disabled={busy}>{busy ? "Opening Google" : "Connect Google"}</button>{err && <p role="alert" className="error-text">{err}</p>}</div>
      )}
    </section>
  );
}
