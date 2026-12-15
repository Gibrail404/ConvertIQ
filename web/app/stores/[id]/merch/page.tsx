"use client";
import { Fragment, use, useState } from "react";
import Link from "next/link";
import { useSession } from "@/components/providers";
import { call, useApi, type ClusterList, type LayoutPreview, type MerchView } from "@/lib/api";
import { Chip, EmptyViz, ErrorBox, ICONS, Loading, PageHeader } from "@/components/ui";

const SEV: Record<string, "high" | "warn" | "neutral"> = { high: "high", medium: "warn", low: "neutral" };
const money = (v: number | null) => (v == null ? "–" : v.toFixed(2));

function Preview({ token, id, handle, objectives }: { token: string; id: string; handle: string; objectives: Record<string, string> }) {
  const [obj, setObj] = useState("availability_first");
  const { data, error, loading } = useApi<LayoutPreview>(token, `/v1/stores/${id}/collections/${encodeURIComponent(handle)}/optimize?objective=${obj}`);
  return (
    <div className="card" style={{ marginTop: 8 }}>
      <div className="row" style={{ marginTop: 0, alignItems: "center", gap: 8 }}><strong>Layout suggestion</strong>
        <select className="input" aria-label="Objective" value={obj} onChange={(e) => setObj(e.target.value)}>{Object.entries(objectives).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></div>
      {error ? <ErrorBox message={error} /> : loading && !data ? <Loading what="Building preview" lines={1} /> : data && (
        <>
          <p className="muted">{data.moved} of {data.total} products would move. {data.label}</p>
          <div className="two-lists">
            {([["Now", data.before], ["Suggested", data.after]] as const).map(([label, urls]) => (
              <div key={label}><div className="muted" style={{ fontWeight: 600 }}>{label}</div><ol className="plain" style={{ paddingLeft: 18 }}>{urls.slice(0, 12).map((u) => <li key={u}>{data.products[u]?.title} <span className="muted">{money(data.products[u]?.price ?? null)}{data.products[u]?.in_stock === false ? " · sold out" : ""}</span></li>)}</ol></div>))}
          </div>
        </>)}
    </div>
  );
}

function Collections({ token, id }: { token: string; id: string }) {
  const { data, error, loading, reload } = useApi<MerchView>(token, `/v1/stores/${id}/merchandising`);
  const [open, setOpen] = useState<string | null>(null);
  if (error) return <ErrorBox message={error} onRetry={reload} />;
  if (loading && !data) return <Loading what="Loading collections" />;
  if (!data?.run_id) return <EmptyViz icon={ICONS.store} title="Read the catalog first" text="Collection analysis needs the catalog and collections." href={`/stores/${id}/catalog`} cta="Read the catalog" />;
  return (
    <section className="card"><p className="muted">{data.note}{data.over_placed_products ? ` ${data.over_placed_products} products sit in more than 6 collections.` : ""}</p>
      <div className="table-wrap"><table className="table"><thead><tr><th>Collection</th><th className="num">Products</th><th className="num">Median price</th><th className="num">Sold out</th><th>Filters / sort</th><th>Issues</th><th /></tr></thead><tbody>
        {data.collections.map((c) => (
          <Fragment key={c.handle}>
            <tr><td><strong>{c.title || c.handle}</strong>{c.top_vendor && <div className="muted">{c.top_vendor} {Math.round((c.top_vendor_share ?? 0) * 100)}%</div>}</td><td className="num">{c.declared ?? c.read}</td><td className="num">{money(c.price_median)}</td>
              <td className="num">{c.sold_out_share == null ? "–" : `${Math.round(c.sold_out_share * 100)}%`}</td><td>{c.filters == null ? "–" : c.filters ? "filters" : "no filters"} / {c.sort == null ? "–" : c.sort ? "sort" : "no sort"}</td>
              <td>{c.issues.map((i) => <Chip key={i.rule_id} kind={SEV[i.severity]} title={i.title}>{i.title.length > 34 ? i.title.slice(0, 32) + "…" : i.title}</Chip>)}</td>
              <td>{c.read > 1 && <button type="button" className="btn" onClick={() => setOpen(open === c.handle ? null : c.handle)}>{open === c.handle ? "Hide" : "Preview layout"}</button>}</td></tr>
            {open === c.handle && <tr><td colSpan={7}><Preview token={token} id={id} handle={c.handle} objectives={data.objectives ?? {}} /></td></tr>}
          </Fragment>))}</tbody></table></div></section>
  );
}

function Duplicates({ token, id }: { token: string; id: string }) {
  const [kind, setKind] = useState(""), [shown, setShown] = useState(false);
  const { data, error, loading, reload } = useApi<ClusterList>(token, `/v1/stores/${id}/clusters?kind=${kind}&dismissed=${shown}`);
  async function act(cid: number, what: "dismiss" | "restore") { await call(token, `/v1/stores/${id}/clusters/${cid}/${what}`, { method: "POST" }); reload(); }
  const KINDS: [string, string][] = [["", "All"], ["exact", "Exact"], ["near", "Near"], ["variant", "Variants"]];
  return (
    <section className="card">
      <div className="tabs">{KINDS.map(([k, l]) => <button key={k} type="button" className={kind === k ? "on" : ""} onClick={() => setKind(k)}>{l}{k && data?.counts[k] != null ? ` (${data.counts[k]})` : ""}</button>)}<button type="button" className={shown ? "on" : ""} onClick={() => setShown(!shown)}>{shown ? "Showing dismissed" : "Show dismissed"}</button></div>
      {error ? <ErrorBox message={error} onRetry={reload} /> : loading && !data ? <Loading what="Loading" /> : !data?.run_id ? <p className="muted">Read the catalog first.</p> : data.items.length === 0 ? <p className="muted">Nothing to review.</p> : data.items.map((c) => (
        <div key={c.id} className="cluster"><div className="row" style={{ marginTop: 0, justifyContent: "space-between", alignItems: "center" }}><span><Chip kind={c.kind === "exact" ? "high" : c.kind === "near" ? "warn" : "neutral"}>{c.kind}</Chip> <span className="muted">{c.size} products · {data.explain?.[c.kind]}</span></span>
          <button type="button" className="btn" onClick={() => act(c.id, shown ? "restore" : "dismiss")}>{shown ? "Restore" : "Not a duplicate"}</button></div>
          <ul className="plain">{c.products.slice(0, 6).map((p) => <li key={p.url}><a href={p.url} target="_blank" rel="noreferrer">{p.title}</a> <span className="muted">{money(p.price)}</span></li>)}</ul></div>))}
    </section>
  );
}

export default function MerchPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const { session } = useSession();
  const [tab, setTab] = useState<"collections" | "duplicates">("collections");
  return (
    <>
      <PageHeader title="Merchandising" lede={<>Collections and duplicate products, from the public catalog. <Link href={`/stores/${id}/health`}>Health</Link> · <Link href={`/stores/${id}/catalog`}>Catalog</Link></>} />
      <div className="tabs" role="tablist">{(["collections", "duplicates"] as const).map((t) => <button key={t} type="button" role="tab" aria-selected={tab === t} className={tab === t ? "on" : ""} onClick={() => setTab(t)}>{t[0].toUpperCase() + t.slice(1)}</button>)}</div>
      {tab === "collections" ? <Collections token={session.token} id={id} /> : <Duplicates token={session.token} id={id} />}
    </>
  );
}
