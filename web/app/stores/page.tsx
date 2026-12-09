"use client";
import { useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useSession } from "@/components/providers";
import { call, useApi, type Store } from "@/lib/api";
import { Chip, EmptyViz, ErrorBox, ICONS, Loading, PageHeader, PlatformBadge, ScoreRing } from "@/components/ui";

export default function Stores() {
  const { session } = useSession();
  const router = useRouter();
  const { data, error, loading, reload } = useApi<Store[]>(session.token, "/v1/stores", { pollMs: 3000, poll: (d) => d.some((s) => s.audit?.status === "running") });
  const [url, setUrl] = useState(""); const [busy, setBusy] = useState(false); const [err, setErr] = useState<string | null>(null);
  async function add(e: React.FormEvent) {
    e.preventDefault(); setBusy(true); setErr(null);
    try { const st = await call<Store>(session.token, "/v1/stores", { method: "POST", body: { url } }); router.push(`/stores/${st.id}`); }
    catch (x) { setErr((x as Error).message); setBusy(false); }
  }
  return (
    <>
      <PageHeader title="Stores" lede="Add any online store by its link. ConvertIQ reads the public pages, finds the platform, and audits what shoppers see." />
      <section className="panel">
        <form className="add-store" onSubmit={add}>
          <input value={url} onChange={(e) => setUrl(e.target.value)} placeholder="yourstore.com or https://yourstore.com" aria-label="Store URL" required />
          <button className="btn primary" type="submit" disabled={busy}>{busy ? "Starting the audit" : "Audit this store"}</button>
        </form>
        {err && <p role="alert" className="error-text" style={{ marginTop: 10 }}>{err}</p>}
        <p className="disclaimer">Only public pages are read, one at a time, the way a visitor would. Private or password-protected stores cannot be audited.</p>
      </section>
      <div style={{ height: 14 }} />
      {loading && !data ? <Loading what="Loading your stores" /> : error ? <ErrorBox message={error} onRetry={reload} /> : !data || data.length === 0 ? (
        <section className="panel"><EmptyViz icon={ICONS.store} title="No stores yet" text="Try the link of any Shopify or WooCommerce store to see an audit in seconds." /></section>
      ) : (
        <div className="store-grid">{data.map((s) => (
          <article key={s.id} className="scard">
            <ScoreRing score={s.audit?.score ?? null} size={64} />
            <div style={{ minWidth: 0 }}>
              <h3><Link href={`/stores/${s.id}`} className="stretch">{s.name || s.host}</Link></h3>
              <div className="meta"><PlatformBadge platform={s.platform} />
                {s.audit?.status === "running" && <Chip kind="open">Auditing</Chip>}{s.audit?.status === "failed" && <Chip kind="high">Audit failed</Chip>}
                {s.snippet_seen && <Chip kind="good">Snippet live</Chip>}</div>
              <div className="meta" style={{ marginTop: 4 }}>{s.host}</div>
            </div>
          </article>))}</div>)}
    </>
  );
}
