"use client";
import { use, useState } from "react";
import Link from "next/link";
import { WeeklyBriefing } from "@/components/weekly-briefing";
import { useRouter } from "next/navigation";
import { useSession } from "@/components/providers";
import { call, useApi, type AuditFull, type OpportunityList, type ProductPage, type Store } from "@/lib/api";
import { AgentTrace } from "@/components/agent-trace";
import { ProductCard, AnatomyModal } from "@/components/anatomy";
import type { CatalogProduct } from "@/lib/api";
import { AuditError, Chip, EmptyViz, ErrorBox, ICONS, Loading, Num, ScoreRing } from "@/components/ui";
import { useScan } from "./layout";

export default function StorePage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const { session } = useSession();
  const router = useRouter();
  const scan = useScan();
  const store = useApi<Store>(session.token, `/v1/stores/${id}`);
  const audit = useApi<AuditFull>(session.token, `/v1/stores/${id}/audit`, { pollMs: 2500, poll: (a) => a.status === "running" });
  const opps = useApi<OpportunityList>(session.token, `/v1/stores/${id}/opportunities?view=recommended`);
  const prods = useApi<ProductPage>(session.token, `/v1/stores/${id}/products?limit=14&sort=title`);
  const [all, setAll] = useState(false), [open, setOpen] = useState<CatalogProduct | null>(null);
  const st = store.data, a = audit.data, r = a?.result;
  if (store.loading && !st) return <Loading what="Loading the store" />;
  if (store.error || !st) return <ErrorBox message={store.error ?? "Store not found."} onRetry={store.reload} />;
  async function remove() { if (confirm("Delete this store and all its data? This cannot be undone.")) { await call(session.token, `/v1/stores/${id}`, { method: "DELETE" }); router.push("/stores"); } }
  const sorted = r ? [...r.checks].sort((x, y) => (x.status === "pass" ? 1 : 0) - (y.status === "pass" ? 1 : 0) || y.weight - x.weight) : [];
  const weak = sorted.filter((c) => c.status !== "pass");
  const top = opps.data?.items.slice(0, 3) ?? [];
  const base = `/stores/${id}`;
  return (
    <>
      {st && !st.snippet_seen && !st.connector && r && <p className="callout" role="status"><strong>No visits tracked yet.</strong> The scan shows what is wrong, but not what it costs or whether a fix worked. <Link href={`${base}/setup`}>Turn on tracking in two minutes</Link>.</p>}
      {a?.status === "failed" && <AuditError message={a.error ?? "The scan failed."} host={st.host} onRetry={scan.scan} />}
      {!r ? (
        <EmptyViz icon={ICONS.store} title="Not scanned yet" text="One click and we read the store, score it, and rank what to fix." cta="Scan store" onClick={scan.scan} />
      ) : (
        <>
          <section className="ov-hero">
            <div className="ov-score"><ScoreRing score={a?.score ?? null} size={132} /><span>Conversion score</span></div>
            <div className="ov-stats">
              <Link href={`${base}/catalog`}><b><Num value={r.catalog.products_read} /></b><span>products read</span></Link>
              <Link href={`${base}/health`}><b><Num value={weak.length} /></b><span>checks to improve</span></Link>
              <Link href={`${base}/opportunities`}><b><Num value={opps.data?.counts?.all ?? top.length} /></b><span>priorities</span></Link>
              <div><b>{r.home.status >= 400 ? "–" : <><Num value={r.home.ms} /><small>ms</small></>}</b><span>home page speed</span></div>
            </div>
          </section>
          <WeeklyBriefing storeId={id} token={session.token} />
          <section className="ov-fix">
            <header><h2>Fix first</h2><Link href={`${base}/opportunities`}>All priorities</Link></header>
            {top.length === 0 ? <p className="muted">Nothing urgent found.</p> : top.map((o, i) => (
              <Link key={o.id} href={`${base}/opportunities`} className="fix-row" style={{ animationDelay: `${i * 90}ms` }}>
                <span className="n">{i + 1}</span><span className="t">{o.title}</span><Chip kind={o.severity === "high" ? "high" : o.severity === "medium" ? "warn" : "neutral"}>{o.severity}</Chip>
              </Link>))}
          </section>
          <section className="ov-strip">
            <header><h2>Your products</h2><Link href={`${base}/catalog`}>Open catalog</Link></header>
            {prods.data && prods.data.items.length > 0 ? <div className="strip">{prods.data.items.map((p, i) => <ProductCard key={p.id} p={p} i={i} onOpen={setOpen} />)}</div> : <Loading lines={1} />}
          </section>
          <section className="ov-checks">
            <header><h2>Weakest checks</h2><button type="button" className="linkbtn" onClick={() => setAll(!all)}>{all ? "Show fewer" : `Show all ${r.checks.length}`}</button></header>
            {(all ? sorted : weak.slice(0, 4)).map((c) => (
              <div key={c.id} className="mini-check"><span className="t" title={c.why}>{c.title}</span><div className="bar"><i className={c.status} style={{ width: `${Math.round(c.pass_rate * 100)}%` }} /></div><span className="v">{c.passed}/{c.total}</span></div>))}
            {r.notes.map((n) => <p key={n} className="muted small">{n}</p>)}
          </section>
        </>)}
      {open && <AnatomyModal p={open} onClose={() => setOpen(null)} />}
      <footer className="ov-foot"><AgentTrace token={session.token} storeId={id} running={false} /><button type="button" className="linkbtn danger" onClick={remove}>Delete this store</button></footer>
    </>
  );
}
