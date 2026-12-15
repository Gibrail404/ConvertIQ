"use client";
import { Fragment, use, useEffect, useState } from "react";
import Link from "next/link";
import { useSession } from "@/components/providers";
import { call, useApi, type CatalogProduct, type CollectionT, type CrawlRunT, type ProductPage, type StoreProfile } from "@/lib/api";
import { AnatomyModal, ProductCard } from "@/components/anatomy";
import { Chip, EmptyViz, ErrorBox, ICONS, Kpi, Loading, PageHeader } from "@/components/ui";

const PAGE = 25;
const ISSUE: Record<string, string> = { no_price: "No price", thin_description: "Thin description", few_images: "Few images", out_of_stock: "Out of stock" };
const STAGE: Record<string, string> = { robots: "Reading robots.txt", pages: "Finding pages in the sitemap", catalog: "Reading the product catalog", collections: "Reading collections and what is in them" };

function money(v: number | null, cur: string | null) {
  if (v == null) return "–";
  try { return new Intl.NumberFormat(undefined, { style: "currency", currency: cur || "USD", maximumFractionDigits: 2 }).format(v); } catch { return v.toFixed(2); }
}

function CrawlStatus({ run }: { run: CrawlRunT }) {
  if (run.status === "queued" || run.status === "running") return null;            // the scan panel above shows live progress
  if (run.status === "blocked") return <ErrorBox message={run.error ?? run.stats.note ?? "The store could not be crawled."} />;
  if (run.status === "failed") return <ErrorBox message={run.error ?? "The crawl failed."} />;
  const s = run.stats;
  return <p className="muted">{run.status === "partial" ? "Partial read. " : ""}{s.requests} polite requests, robots.txt {s.robots}{s.skipped_by_robots ? `, ${s.skipped_by_robots} paths skipped because robots.txt asks crawlers to stay out` : ""}.{s.budget_hit ? " Stopped at the time limit, so some of the catalog may be missing." : ""}{s.membership_partial ? " Which product is in which collection was read for the largest collections only." : ""}</p>;
}

function Overview({ p }: { p: StoreProfile }) {
  const c = p.catalog, cov = p.coverage;
  if (!c || !cov) return null;
  const max = Math.max(1, ...c.price_bands.map((b) => b.count));
  const label = (b: { from: number; to: number | null }) => (b.to == null ? `${b.from}+` : `${b.from}–${b.to}`);
  return (
    <>
      <div className="kpis">
        <Kpi tone="blue" icon={ICONS.store} value={c.products} label="Products read" sub={cov.products_declared ? `of ${cov.products_declared} declared` : cov.source ?? undefined} />
        <Kpi tone="violet" icon={ICONS.check} value={c.collections} label="Collections" sub={cov.membership_partial ? "membership partly read" : "membership read"} />
        <Kpi tone="green" icon={ICONS.pulse} value={money(c.price_median, c.currency)} label="Median price" sub={c.price_min != null ? `${money(c.price_min, c.currency)} to ${money(c.price_max, c.currency)}` : undefined} />
        <Kpi tone="orange" icon={ICONS.bulb} value={c.in_stock_share == null ? "–" : `${Math.round(c.in_stock_share * 100)}%`} label="In stock" sub="of products that report stock" />
      </div>
      <div className="grid2">
        <section className="card"><h3>Price spread</h3>
          <div className="bands">{c.price_bands.map((b) => <div key={b.from} className="band"><span className="band-bar" style={{ height: `${Math.max(2, (b.count / max) * 100)}%` }} title={`${b.count} products`} /><span className="band-n">{b.count}</span><span className="band-l">{label(b)}</span></div>)}</div>
        </section>
        <section className="card"><h3>What the catalog shows</h3>
          <ul className="plain">
            <li><strong>{c.thin_descriptions}</strong> products have a description under 30 words.</li>
            <li><strong>{c.few_images}</strong> products have fewer than 3 images.</li>
            {c.vendors.length > 0 && <li>Top brands: {c.vendors.map((v) => `${v.name} (${v.count})`).join(", ")}.</li>}
            {c.types.length > 0 && <li>Top product types: {c.types.map((v) => `${v.name} (${v.count})`).join(", ")}.</li>}
          </ul>
          <p className="muted" style={{ marginTop: 8 }}>These are facts read from the public catalog, not scores.</p>
        </section>
      </div>
    </>
  );
}

function Products({ token, id }: { token: string; id: string }) {
  const [q, setQ] = useState(""), [issue, setIssue] = useState(""), [sort, setSort] = useState("title"), [offset, setOffset] = useState(0), [dq, setDq] = useState("");
  useEffect(() => { const t = setTimeout(() => { setDq(q); setOffset(0); }, 300); return () => clearTimeout(t); }, [q]);
  const path = `/v1/stores/${id}/products?limit=${PAGE}&offset=${offset}&sort=${sort}&issue=${issue}&q=${encodeURIComponent(dq)}`;
  const { data, error, loading, reload } = useApi<ProductPage>(token, path);
  const [view, setView] = useState<"cards" | "table">("cards"), [open, setOpen] = useState<CatalogProduct | null>(null);
  return (
    <section className="card">
      <div className="row" style={{ marginTop: 0, flexWrap: "wrap", gap: 8 }}>
        <input className="input" type="search" placeholder="Search products" aria-label="Search products" value={q} onChange={(e) => setQ(e.target.value)} />
        <select className="input" aria-label="Show" value={issue} onChange={(e) => { setIssue(e.target.value); setOffset(0); }}><option value="">All products</option>{Object.entries(ISSUE).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select>
        <select className="input" aria-label="Sort" value={sort} onChange={(e) => { setSort(e.target.value); setOffset(0); }}><option value="title">Name</option><option value="price">Price, low to high</option><option value="-price">Price, high to low</option><option value="words">Shortest description</option></select>
      </div>
      <div className="row" style={{ marginTop: 10 }}><div className="views" role="group" aria-label="Layout"><button type="button" className={view === "cards" ? "on" : ""} onClick={() => setView("cards")}>Cards</button><button type="button" className={view === "table" ? "on" : ""} onClick={() => setView("table")}>Table</button></div></div>
      {view === "cards" && data && data.items.length > 0 && <div className="prod-grid" style={{ marginTop: 14 }}>{data.items.map((p, i) => <ProductCard key={p.id} p={p} i={i} onOpen={setOpen} />)}</div>}
      {view === "cards" && data && data.total > PAGE && <div className="row" style={{ justifyContent: "space-between", alignItems: "center" }}><span className="muted">{offset + 1} to {Math.min(offset + PAGE, data.total)} of {data.total}</span><span className="row" style={{ marginTop: 0 }}><button type="button" className="btn" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - PAGE))}>Previous</button><button type="button" className="btn" disabled={offset + PAGE >= data.total} onClick={() => setOffset(offset + PAGE)}>Next</button></span></div>}
      {open && <AnatomyModal p={open} onClose={() => setOpen(null)} />}
      {view === "table" && (error ? <ErrorBox message={error} onRetry={reload} /> : loading && !data ? <Loading what="Loading products" /> : !data || data.items.length === 0 ? <p className="muted" style={{ marginTop: 12 }}>No products match.</p> : (
        <>
          <div className="table-wrap"><table className="table"><thead><tr><th>Product</th><th className="num">Price</th><th>Stock</th><th className="num">Images</th><th className="num">Words</th><th>Visible issues</th></tr></thead>
            <tbody>{data.items.map((p: CatalogProduct) => (
              <tr key={p.id}><td><div className="pcell">{p.image ? /* eslint-disable-next-line @next/next/no-img-element */ <img src={p.image} alt="" width={36} height={36} loading="lazy" /> : <span className="pthumb" />}<div><a href={p.url} target="_blank" rel="noreferrer">{p.title || p.url}</a>{(p.vendor || p.product_type) && <div className="muted">{[p.vendor, p.product_type].filter(Boolean).join(" · ")}</div>}</div></div></td>
                <td className="num">{money(p.price, p.currency)}</td><td>{p.in_stock == null ? "–" : p.in_stock ? "In stock" : "Sold out"}</td><td className="num">{p.images}</td><td className="num">{p.description_words}</td>
                <td>{p.issues.filter((i) => i !== "out_of_stock").map((i) => <Chip key={i} kind="warn">{ISSUE[i]}</Chip>)}</td></tr>))}</tbody></table></div>
          <div className="row" style={{ justifyContent: "space-between", alignItems: "center" }}>
            <span className="muted">{offset + 1} to {Math.min(offset + PAGE, data.total)} of {data.total}</span>
            <span className="row" style={{ marginTop: 0 }}><button type="button" className="btn" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - PAGE))}>Previous</button><button type="button" className="btn" disabled={offset + PAGE >= data.total} onClick={() => setOffset(offset + PAGE)}>Next</button></span>
          </div>
        </>))}
    </section>
  );
}

function Collections({ token, id }: { token: string; id: string }) {
  const { data, error, loading, reload } = useApi<{ items: CollectionT[]; membership_partial: boolean }>(token, `/v1/stores/${id}/collections`);
  const [open, setOpen] = useState<string | null>(null);
  const members = useApi<{ items: { title: string; url: string; price: number | null; currency: string | null; in_stock: boolean | null }[] }>(token, open ? `/v1/stores/${id}/collections/${encodeURIComponent(open)}/products?limit=50` : null);
  if (error) return <ErrorBox message={error} onRetry={reload} />;
  if (loading && !data) return <Loading what="Loading collections" />;
  if (!data || data.items.length === 0) return <p className="muted">No collections were found.</p>;
  return (
    <section className="card">
      {data.membership_partial && <p className="muted">Collections found but members were read for the largest ones only, so counts below can be lower than the store's own.</p>}
      <div className="table-wrap"><table className="table"><thead><tr><th>Collection</th><th className="num">Store says</th><th className="num">We read</th><th /></tr></thead>
        <tbody>{data.items.map((c) => (
          <Fragment key={c.handle}><tr><td>{c.url ? <a href={c.url} target="_blank" rel="noreferrer">{c.title || c.handle}</a> : c.title || c.handle}</td><td className="num">{c.declared_count ?? "–"}</td><td className="num">{c.read_count || "–"}</td>
            <td>{c.read_count > 0 && <button type="button" className="btn" onClick={() => setOpen(open === c.handle ? null : c.handle)}>{open === c.handle ? "Hide" : "Show products"}</button>}</td></tr>
          {open === c.handle && <tr><td colSpan={4}>{members.loading ? <Loading what="Loading" lines={1} /> : <ul className="plain">{(members.data?.items ?? []).map((m) => <li key={m.url}><a href={m.url} target="_blank" rel="noreferrer">{m.title}</a> <span className="muted">{money(m.price, m.currency)}</span></li>)}</ul>}</td></tr>}</Fragment>))}</tbody></table></div>
    </section>
  );
}

export default function CatalogPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const { session } = useSession();
  const profile = useApi<StoreProfile>(session.token, `/v1/stores/${id}/profile`);
  const latest = useApi<{ run: CrawlRunT | null }>(session.token, `/v1/stores/${id}/crawl`, { pollMs: 2000, poll: (d) => d.run?.status === "queued" || d.run?.status === "running" });
  const [tab, setTab] = useState<"overview" | "products" | "collections">("overview");
  const [busy, setBusy] = useState(false);
  const run = latest.data?.run ?? null, active = run?.status === "queued" || run?.status === "running";
  const reloadProfile = profile.reload;
  useEffect(() => { if (run?.status === "done" || run?.status === "partial") reloadProfile(); }, [run?.status, reloadProfile]);
  async function start() { setBusy(true); try { await call(session.token, `/v1/stores/${id}/crawl`, { method: "POST" }); latest.reload(); } finally { setBusy(false); } }
  const p = profile.data;
  const name = p?.store.name ?? "Store";
  return (
    <>
      <PageHeader title="Catalog" lede="Every public product and collection we could read, with what is missing from each."
        action={<button type="button" className="btn primary" onClick={start} disabled={busy || active}>{active ? "Scanning…" : run ? "Rescan catalog" : "Scan catalog"}</button>} />
      {run && <CrawlStatus run={run} />}
      {profile.error ? <ErrorBox message={profile.error} onRetry={profile.reload} /> : profile.loading && !p ? <Loading what="Loading" /> : !p?.catalog ? (
        !run && <EmptyViz icon={ICONS.store} title="No catalog yet" text="Scan reads robots.txt, the sitemap, every product and each collection, pausing politely between requests. Public pages only." cta="Scan catalog" onClick={start} />
      ) : (
        <>
          <div className="tabs" role="tablist">{(["overview", "products", "collections"] as const).map((t) => <button key={t} type="button" role="tab" aria-selected={tab === t} className={tab === t ? "on" : ""} onClick={() => setTab(t)}>{t[0].toUpperCase() + t.slice(1)}</button>)}</div>
          {tab === "overview" && <Overview p={p} />}
          {tab === "products" && <Products token={session.token} id={id} />}
          {tab === "collections" && <Collections token={session.token} id={id} />}
        </>)}
    </>
  );
}
