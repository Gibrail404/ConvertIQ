"use client";
import { use, useState } from "react";
import { useSession } from "@/components/providers";
import { call, fmtWhen, useApi, type CompetitorT, type Store } from "@/lib/api";
import { BrandMark, EmptyViz, ErrorBox, ICONS, Loading, PageHeader } from "@/components/ui";

type Mine = Record<string, number | null> | null;
type Data = { yours: Mine; items: CompetitorT[] };

const fmt = (v: number | null | undefined, kind: string) => v == null ? "–" : kind === "pct" ? `${Math.round(v * 100)}%` : kind === "money" ? v.toLocaleString(undefined, { maximumFractionDigits: 2 }) : v.toLocaleString();

/** Who is ahead on one row: compared with your number, a competitor wins when it is clearly better in the row's direction. */
function lead(better: "high" | "low" | null, a: number | null, b: number | null): "you" | "them" | null {
  if (!better || a == null || b == null) return null;
  const d = better === "high" ? b - a : a - b, tol = Math.max(Math.abs(a), Math.abs(b), 0.01) * 0.05;
  return d > tol ? "them" : -d > tol ? "you" : null;
}

export default function ComparePage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const { session } = useSession();
  const { data, error, loading, reload } = useApi<Data>(session.token, `/v1/stores/${id}/competitors`, { pollMs: 4000, poll: (d) => d.items.some((c) => c.last_status === "pending") });
  const store = useApi<Store>(session.token, `/v1/stores/${id}`);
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
    </>
  );
}
