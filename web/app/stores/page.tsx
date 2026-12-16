"use client";
import { Suspense, useState } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { CompareTable } from "@/app/portfolio/page";
import { useSession } from "@/components/providers";
import { call, useApi, type Store } from "@/lib/api";
import { BrandMark, Chip, EmptyViz, ErrorBox, ICONS, Loading, PageHeader, PlatformBadge, ScoreRing } from "@/components/ui";

function StoresInner() {
  const { session } = useSession();
  const router = useRouter();
  const { data, error, loading, reload } = useApi<Store[]>(session.token, "/v1/stores", { pollMs: 3000, poll: (d) => d.some((s) => s.audit?.status === "running") });
  const view = useSearchParams().get("view") === "compare" ? "compare" : "cards";
  const [url, setUrl] = useState(""); const [busy, setBusy] = useState(false); const [err, setErr] = useState<string | null>(null);
  async function add(e: React.FormEvent) {
    e.preventDefault(); setBusy(true); setErr(null);
    try { const st = await call<Store>(session.token, "/v1/stores", { method: "POST", body: { url } }); router.push(`/stores/${st.id}`); }
    catch (x) { setErr((x as Error).message); setBusy(false); }
  }
  return (
    <>
      <PageHeader title="Stores" lede="Add a store by its link. We scan the public pages and show you what to fix first." action={<div className="seg" role="group" aria-label="View"><Link href="/stores" className={view === "cards" ? "on" : ""} scroll={false}>Cards</Link><Link href="/stores?view=compare" className={view === "compare" ? "on" : ""} scroll={false}>Compare</Link></div>} />
      <section className="panel">
        <form className="add-store" onSubmit={add}>
          <input value={url} onChange={(e) => setUrl(e.target.value)} placeholder="yourstore.com or https://yourstore.com" aria-label="Store URL" required />
          <button className="btn primary" type="submit" disabled={busy}>{busy ? "Starting the scan…" : "Scan this store"}</button>
        </form>
        {err && <p role="alert" className="error-text" style={{ marginTop: 10 }}>{err}</p>}
        <p className="disclaimer">We read only public pages, one at a time, like a visitor. Password-protected stores cannot be scanned.</p>
      </section>
      <div style={{ height: 14 }} />
      {view === "compare" ? <CompareTable /> : loading && !data ? <Loading what="Loading your stores" /> : error ? <ErrorBox message={error} onRetry={reload} /> : !data || data.length === 0 ? (
        <section className="panel"><EmptyViz icon={ICONS.store} title="No stores yet" text="Paste any Shopify or WooCommerce link above to see a scan in seconds." /></section>
      ) : (
        <div className="store-grid">{data.map((s) => (
          <article key={s.id} className="scard">
            <ScoreRing score={s.audit?.score ?? null} size={64} />
            <div style={{ minWidth: 0 }}>
              <h3 className="scard-title"><BrandMark key={s.logo ?? s.host} logo={s.logo} host={s.host} name={s.name} size={26} /><Link href={`/stores/${s.id}`} className="stretch">{s.name || s.host}</Link></h3>
              <div className="meta"><PlatformBadge platform={s.platform} />
                {s.audit?.status === "running" && <Chip kind="open">Scanning</Chip>}{s.audit?.status === "failed" && <Chip kind="high">Scan failed</Chip>}
                {s.snippet_seen && <Chip kind="good">Snippet live</Chip>}</div>
              <div className="meta" style={{ marginTop: 4 }}>{s.host}</div>
            </div>
          </article>))}</div>)}
    </>
  );
}

export default function Stores() { return <Suspense fallback={null}><StoresInner /></Suspense>; }
