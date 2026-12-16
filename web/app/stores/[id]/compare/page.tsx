"use client";
import { use, useEffect, useRef, useState } from "react";
import { useSession } from "@/components/providers";
import { call, fmtWhen, useApi, type CompetitorT, type Store } from "@/lib/api";
import { BrandMark, EmptyViz, ErrorBox, ICONS, Loading, PageHeader } from "@/components/ui";

type Mine = Record<string, number | null> | null;
type Data = { yours: Mine; items: CompetitorT[] };
type Sug = { items: { url: string; host: string; name: string; why: string; platform: string; checked: boolean }[]; searched: string | null; can_search: boolean; caveat: string; dropped: { asked: number; mode?: string; why_not?: string } | null };

const fmt = (v: number | null | undefined, kind: string) => v == null ? "–" : kind === "pct" ? `${Math.round(v * 100)}%` : kind === "money" ? v.toLocaleString(undefined, { maximumFractionDigits: 2 }) : v.toLocaleString();

/** Who is ahead on one row: compared with your number, a competitor wins when it is clearly better in the row's direction. */
function lead(better: "high" | "low" | null, a: number | null, b: number | null): "you" | "them" | null {
  if (!better || a == null || b == null) return null;
  const d = better === "high" ? b - a : a - b, tol = Math.max(Math.abs(a), Math.abs(b), 0.01) * 0.05;
  return d > tol ? "them" : -d > tol ? "you" : null;
}

type Bench = { currency: string | null; stores: { host: string; products: number; same_total: number; same: { title: string; yours: { price: number; url: string }; theirs: { title: string; price: number; url: string; diff_pct: number } }[]; types: { type: string; yours: { n: number; median: number }; theirs: { n: number; median: number }; diff_pct: number | null }[] }[]; notes: string[]; caveat: string };
type Speed = { available: boolean; note?: string; caveat?: string; labels?: Record<string, { label: string; unit: string }>; rows?: Record<string, { found: boolean; error?: string; until?: string; metrics?: Record<string, { p75: number; rating: string }> }> };
const money = (v: number, cur: string | null) => `${cur ? cur + " " : ""}${v.toLocaleString(undefined, { maximumFractionDigits: 0 })}`;
const signed = (v: number) => `${v > 0 ? "+" : ""}${v}%`;

function PriceCheck({ token, id, enabled }: { token: string; id: string; enabled: boolean }) {
  const b = useApi<Bench>(token, enabled ? `/v1/stores/${id}/benchmark` : null);
  if (!enabled || !b.data) return null;
  const d = b.data, anyRows = d.stores.some((s) => s.same.length || s.types.length);
  return (
    <section className="card cmp-price">
      <h3>Price check</h3>
      <p className="muted small">Your public prices next to theirs, same currency only.</p>
      {d.notes.map((n) => <p key={n} className="muted small">{n}</p>)}
      {!anyRows && <p className="muted small">No product of yours matches one of theirs closely enough, and no product type has 3 or more products on both sides yet. That is normal when each store sells its own brand.</p>}
      {d.stores.map((s) => (s.same.length || s.types.length) ? (
        <div key={s.host} className="cmp-price-store"><h4>{s.host}</h4>
          {s.types.length > 0 && <div className="table-wrap"><table className="table"><thead><tr><th>Product type</th><th>You (median)</th><th>Them (median)</th><th>Their price vs yours</th></tr></thead>
            <tbody>{s.types.map((t) => <tr key={t.type}><th scope="row">{t.type} <span className="muted small">{t.yours.n} vs {t.theirs.n} products</span></th><td>{money(t.yours.median, d.currency)}</td><td>{money(t.theirs.median, d.currency)}</td><td>{t.diff_pct == null ? "–" : signed(t.diff_pct)}</td></tr>)}</tbody></table></div>}
          {s.same.length > 0 && <><p className="muted small" style={{ marginTop: 10 }}>Products that look the same ({s.same_total} found, biggest gaps first). Gap is their price against yours: minus means they charge less.</p>
            <ul className="cmp-same">{s.same.map((x) => <li key={x.yours.url}><div><a href={x.yours.url} target="_blank" rel="noreferrer">{x.title}</a> <span className="muted small">{money(x.yours.price, d.currency)}</span></div><div className="muted small">vs <a href={x.theirs.url} target="_blank" rel="noreferrer">{x.theirs.title}</a> {money(x.theirs.price, d.currency)}</div><b>{signed(x.theirs.diff_pct)}</b></li>)}</ul></>}
        </div>) : null)}
      <p className="disclaimer">{d.caveat}</p>
    </section>);
}

function SpeedCheck({ token, id }: { token: string; id: string }) {
  const sp = useApi<Speed>(token, `/v1/stores/${id}/speed`);
  if (!sp.data) return null;
  if (!sp.data.available) return <section className="card"><h3>Real-visitor speed</h3><p className="muted small">{sp.data.note}</p></section>;
  const rows = Object.entries(sp.data.rows ?? {}), labels = sp.data.labels ?? {};
  return (
    <section className="card cmp-speed">
      <h3>Real-visitor speed</h3>
      <div className="table-wrap"><table className="table"><thead><tr><th /> {rows.map(([k]) => <th key={k}>{k === "you" ? "You" : k}</th>)}</tr></thead>
        <tbody>{Object.keys(labels).map((m) => <tr key={m}><th scope="row">{labels[m].label}</th>{rows.map(([k, r]) => { const v = r.metrics?.[m]; return <td key={k} className={v ? (v.rating === "good" ? "ahead" : v.rating === "poor" ? "behind" : "") : ""}>{!r.found ? <span className="muted small">no data</span> : v ? `${m === "cumulative_layout_shift" ? v.p75 : Math.round(v.p75) + " ms"} · ${v.rating}` : "–"}</td>; })}</tr>)}</tbody></table></div>
      <p className="disclaimer">{sp.data.caveat}</p>
    </section>);
}

export default function ComparePage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const { session } = useSession();
  const { data, error, loading, reload } = useApi<Data>(session.token, `/v1/stores/${id}/competitors`, { pollMs: 4000, poll: (d) => d.items.some((c) => c.last_status === "pending") });
  const store = useApi<Store>(session.token, `/v1/stores/${id}`);
  const sug = useApi<Sug>(session.token, `/v1/stores/${id}/competitors/suggestions`);
  const [finding, setFinding] = useState(false), [findErr, setFindErr] = useState<string | null>(null), auto = useRef(false);
  async function findThem() {
    setFinding(true); setFindErr(null);
    try { await call(session.token, `/v1/stores/${id}/competitors/discover`, { method: "POST" }); sug.reload(); } catch (x) { setFindErr((x as Error).message); } finally { setFinding(false); }
  }
  // the first time the page opens with nobody to compare, ConvertIQ searches by itself
  useEffect(() => {
    if (auto.current || !sug.data || !data) return;
    if (sug.data.can_search && !sug.data.searched && data.items.length === 0) { auto.current = true; void findThem(); }
  }, [sug.data, data]);   // eslint-disable-line react-hooks/exhaustive-deps
  async function addFound(host: string, u: string) {
    setBusy(true); setMsg(null);
    try { await call(session.token, `/v1/stores/${id}/competitors`, { method: "POST", body: { url: u, consent: true } }); setMsg(`${host} added. The first read takes about a minute.`); reload(); sug.reload(); }
    catch (x) { setMsg((x as Error).message); } finally { setBusy(false); }
  }
  const [url, setUrl] = useState(""), [consent, setConsent] = useState(false), [msg, setMsg] = useState<string | null>(null), [busy, setBusy] = useState(false);
  async function add(e: React.FormEvent) {
    e.preventDefault(); setBusy(true); setMsg(null);
    try { await call(session.token, `/v1/stores/${id}/competitors`, { method: "POST", body: { url, consent } }); setUrl(""); setConsent(false); setMsg("Added. The first read takes about a minute."); reload(); }
    catch (x) { setMsg((x as Error).message); } finally { setBusy(false); }
  }
  if (error) return <ErrorBox message={error} onRetry={reload} />;
  if (loading && !data) return <Loading what="Loading" />;
  const comps = data?.items ?? [], ready = comps.filter((c) => c.comparison), rows = ready[0]?.comparison ?? [];
  return (
    <>
      <PageHeader title="Compare" lede="Your store next to the stores you compete with. Public catalog facts only, read politely, and only stores you choose." />
      <section className="card cmp-found">
        <div className="cmp-found-head">
          <div><h3>Stores like yours</h3><p className="muted small">{finding ? "Searching the web for stores that sell what you sell…" : sug.data?.searched ? sug.data.caveat : sug.data?.can_search === false ? "ConvertIQ searches the web with your Gemini model. Add your Gemini key in Settings and it finds your competitors for you." : "Let ConvertIQ search the web for your competitors."}</p></div>
          <button type="button" className="btn" onClick={findThem} disabled={finding || sug.data?.can_search === false}>{finding ? "Searching" : sug.data?.searched ? "Search again" : "Find competitors"}</button>
        </div>
        {findErr && <p role="alert" className="muted small">{findErr}</p>}
        {finding && <div className="ghosts" aria-hidden="true">{Array.from({ length: 3 }, (_, i) => <div key={i} className="ghost"><span /><i /><i /></div>)}</div>}
        {!finding && sug.data?.searched && sug.data.items.length === 0 && <p className="muted small">Nothing usable came back{sug.data.dropped ? ` (${sug.data.dropped.asked} names found; the rest were marketplaces, not stores, or already added)` : ""}.{sug.data.dropped?.why_not ? ` Live search failed: ${sug.data.dropped.why_not}.` : ""} Add a store by its address below.</p>}
        <ul className="cmp-found-list">{(finding ? [] : sug.data?.items ?? []).map((x) => (
          <li key={x.host}>
            <BrandMark host={x.host} size={34} />
            <div className="cmp-found-main"><a href={x.url} target="_blank" rel="noreferrer"><b>{x.name || x.host}</b></a> <span className="muted small">{x.host}{x.platform ? ` · ${x.platform}` : ""}{x.checked ? "" : " · unchecked"}</span><p className="muted small">{x.why}</p></div>
            <button type="button" className="btn primary" disabled={busy || comps.length >= 5} onClick={() => addFound(x.host, x.url)} title="I may compare this store's public prices and catalog">Compare</button>
          </li>))}</ul>
        {(sug.data?.items.length ?? 0) > 0 && <p className="muted small">Pressing Compare confirms this is a public store and you may compare its public prices and catalog. Public pages only, read politely.</p>}
      </section>
      <section className="card">
        <form className="cmp-add" onSubmit={add}>
          <input className="input" type="url" required placeholder="https://their-store.com" aria-label="Competitor store address" value={url} onChange={(e) => setUrl(e.target.value)} />
          <button className="btn primary" type="submit" disabled={busy || !consent || comps.length >= 5}>{busy ? "Adding" : "Add store"}</button>
          <label className="cmp-consent"><input type="checkbox" checked={consent} onChange={(e) => setConsent(e.target.checked)} /> This is a public store and I may compare its public prices and catalog.</label>
        </form>
        {msg && <p role="status" className="muted small">{msg}</p>}
        {comps.length >= 5 && <p className="muted small">You can compare against up to 5 stores.</p>}
      </section>
      {comps.length === 0 ? <EmptyViz icon={ICONS.store} title="No competitors yet" text="Add a store above. You will see catalog size, price, stock and how complete their product pages are, side by side with yours." /> : (
        <section className="card cmp-wrap">
          <div className="table-wrap"><table className="table cmp">
            <thead><tr><th />
              <th className="cmp-you"><span className="cmp-head"><BrandMark logo={store.data?.logo} host={store.data?.host ?? ""} name={store.data?.name} size={28} />You</span></th>
              {comps.map((c) => <th key={c.id}><span className="cmp-head"><BrandMark host={c.host} size={28} /><a href={c.url} target="_blank" rel="noreferrer">{c.host}</a></span><span className="muted small">{c.last_status === "done" ? `Read ${fmtWhen(c.last_read)}` : c.last_status === "pending" ? "Reading…" : c.note ?? "Could not be read"}</span></th>)}
            </tr></thead>
            <tbody>{rows.map((r, i) => (
              <tr key={r.metric}><th scope="row">{r.label}</th>
                <td className="cmp-you">{fmt(r.yours, r.kind)}</td>
                {comps.map((c) => { const cc = c.comparison?.[i]; const w = cc ? lead(cc.better, cc.yours, cc.theirs) : null;
                  return <td key={c.id} className={w === "them" ? "ahead" : w === "you" ? "behind" : ""}>{cc ? fmt(cc.theirs, cc.kind) : "–"}</td>; })}
              </tr>))}</tbody>
          </table></div>
          <p className="muted small cmp-legend"><i className="ahead" /> They are clearly ahead <i className="behind" /> You are clearly ahead</p>
          {ready.some((c) => (c.gaps?.length ?? 0) > 0) && (
            <div className="cmp-gaps"><h3>Where they are ahead</h3>
              <ul>{ready.flatMap((c) => (c.gaps ?? []).map((g) => <li key={c.id + g}>{g}</li>))}</ul></div>)}
          <div className="row cmp-actions">{comps.map((c) => (
            <span key={c.id} className="cmp-act"><b>{c.host}</b>
              <button type="button" className="btn" onClick={async () => { await call(session.token, `/v1/stores/${id}/competitors/${c.id}/refresh`, { method: "POST" }); setTimeout(reload, 4000); }}>Read again</button>
              <button type="button" className="btn" onClick={async () => { await call(session.token, `/v1/stores/${id}/competitors/${c.id}`, { method: "DELETE" }); reload(); }}>Remove</button></span>))}</div>
          <p className="disclaimer">{ready[0]?.caveat ?? "Public catalog facts only. Different currencies and catalog sizes make these rough guides, not a ranking."}</p>
        </section>)}
      {comps.length > 0 && <PriceCheck token={session.token} id={id} enabled={ready.length > 0} />}
      {comps.length > 0 && <SpeedCheck token={session.token} id={id} />}
    </>
  );
}
