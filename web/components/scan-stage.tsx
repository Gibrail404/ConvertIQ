"use client";
import { useEffect, useState } from "react";
import { useApi, type CrawlRunT, type ProductPage, type CatalogProduct } from "@/lib/api";
import { Num } from "@/components/ui";
import { AnatomyModal, ProductAnatomy, ProductCard } from "@/components/anatomy";

const STAGES: [string, string, string, string][] = [
  ["robots", "Reading the rules", "Checking robots.txt so we only read what the store allows", "Rules"],
  ["pages", "Mapping the store", "Finding product and collection pages in the sitemap", "Map"],
  ["catalog", "Collecting products", "Reading every product's price, photos and description", "Products"],
  ["collections", "Sorting collections", "Seeing which products sit in which collection", "Collections"],
  ["signals", "Checking pages", "Reading titles, headings and structured data", "Pages"],
  ["analysis", "Scoring", "Turning findings into scores and priorities", "Scoring"],
];

/** Shown while a scan runs: stage by stage progress, live counts, and products dropping in as they are read. */
export function ScanStage({ token, id, host, run, auditing }: { token: string; id: string; host: string; run: CrawlRunT | null; auditing: boolean }) {
  const live = useApi<ProductPage>(token, `/v1/stores/${id}/products?limit=12&live=1&photo=true`, { pollMs: 2200, poll: () => true });
  const [open, setOpen] = useState<CatalogProduct | null>(null);
  const idx = run && (run.status === "running" || run.status === "queued") ? Math.max(0, STAGES.findIndex((s) => s[0] === run.stage)) : -1;
  const st = run?.stats ?? {};
  const items = live.data?.items ?? [];
  const [tick, setTick] = useState(0);
  useEffect(() => { const t = setInterval(() => setTick((n) => n + 1), 5200); return () => clearInterval(t); }, []);   // a new product is examined every few seconds
  const featured = items.length ? items[tick % items.length] : undefined;
  const cur = idx >= 0 ? STAGES[idx] : null;
  const pct = idx < 0 ? 8 : Math.round(((idx + 0.5) / STAGES.length) * 100);
  return (
    <section className="scan" aria-live="polite" aria-label="Scan in progress">
      <div className="scan-beam" aria-hidden="true" />
      <header className="scan-head">
        <div><span className="eyebrow">Scanning {host.replace(/^www\./, "")}</span><h2>{cur ? cur[1] : auditing ? "Checking product pages" : "Getting ready"}<span className="dots" aria-hidden="true"><i /><i /><i /></span></h2><p className="muted">{cur ? cur[2] : "Opening the store like a visitor would."}</p></div>
        <div className="scan-pct" aria-hidden="true"><svg viewBox="0 0 44 44" width="64" height="64"><circle cx="22" cy="22" r="19" fill="none" stroke="var(--line-2)" strokeWidth="3" /><circle cx="22" cy="22" r="19" fill="none" stroke="url(#sg)" strokeWidth="3" strokeLinecap="round" strokeDasharray={2 * Math.PI * 19} strokeDashoffset={2 * Math.PI * 19 * (1 - pct / 100)} transform="rotate(-90 22 22)" style={{ transition: "stroke-dashoffset .8s cubic-bezier(.2,.8,.2,1)" }} /><defs><linearGradient id="sg" x1="0" x2="1"><stop offset="0" stopColor="var(--accent)" /><stop offset="1" stopColor="var(--accent-2)" /></linearGradient></defs></svg><b>{pct}%</b></div>
      </header>
      <ol className="steps-row">
        {STAGES.map((s, i) => <li key={s[0]} className={i < idx ? "done" : i === idx ? "now" : ""}><span className="node">{i < idx ? "✓" : i + 1}</span><span className="lbl">{s[3]}</span></li>)}
      </ol>
      <div className="scan-counts">
        <div><b><Num value={(st.pages_discovered ? Object.values(st.pages_discovered).reduce((a, b) => a + b, 0) : 0)} /></b><span>pages found</span></div>
        <div><b><Num value={live.data?.total ?? st.products_read ?? 0} /></b><span>products read</span></div>
        <div><b><Num value={st.collections ?? 0} /></b><span>collections</span></div>
        <div><b><Num value={st.pages_fetched ?? 0} /></b><span>pages checked</span></div>
      </div>
      <div className="scan-body">
        {items.length === 0 ? (
          <div className="ghosts" aria-hidden="true">{Array.from({ length: 6 }, (_, i) => <div key={i} className="ghost" style={{ animationDelay: `${i * 120}ms` }}><span /><i /><i /></div>)}</div>
        ) : (
          <>
            <div className="stream">{items.slice(0, 12).map((p, i) => <ProductCard key={p.id} p={p} i={i} onOpen={setOpen} />)}</div>
            {featured && <div className="scan-anat"><span className="eyebrow">Reading closely</span><ProductAnatomy key={featured.id} p={featured} /></div>}
          </>
        )}
      </div>
      {open && <AnatomyModal p={open} onClose={() => setOpen(null)} />}
    </section>
  );
}
