"use client";
import Link from "next/link";
import { useSession } from "@/components/providers";
import { useState } from "react";
import { PreviewModal } from "@/components/preview";
import { BrandFilter, inBrand, useBrandFilter } from "@/components/brand-filter";
import { call, useApi, type Rec } from "@/lib/api";
import { Chip, EmptyViz, ErrorBox, ICONS, Loading, PageHeader } from "@/components/ui";

export default function Recommendations() {
  const { session } = useSession();
  const { data, error, loading, reload } = useApi<Rec[]>(session.token, "/v1/recommendations");
  async function decide(id: string, action: "approve" | "reject") { await call(session.token, `/v1/recommendations/${id}/${action}`, { method: "POST" }); reload(); }
  const [previewRec, setPreviewRec] = useState<Rec | null>(null);
  const [brand, setBrand] = useBrandFilter();
  const shown = (data ?? []).filter((r) => inBrand(r, brand, data ?? []));
  const pending = shown.filter((r) => r.status === "pending"), done = shown.filter((r) => r.status !== "pending");
  return (
    <>
      <PageHeader title="Recommendations" lede="Tests suggested by the audits. Approving creates a draft test. Nothing changes on your store until you also start it." action={<BrandFilter items={data ?? []} value={brand} onChange={setBrand} />} />
      {loading && !data ? <Loading what="Loading suggestions" /> : error ? <ErrorBox message={error} onRetry={reload} /> : !data || data.length === 0 ? (
        <section className="panel"><EmptyViz icon={ICONS.bulb} title="No suggestions yet" text="Audit a store and the issues found turn into suggested tests here." href="/stores" cta="Audit a store" /></section>
      ) : (
        <>
          <section className="panel"><header className="panel-head"><div><h2>Waiting for your decision</h2></div></header>
            {pending.length === 0 ? <p className="muted">All caught up.</p> : pending.map((x) => (
              <div key={x.id} className="rec"><div className="body"><h3>{x.title} <Chip kind={x.severity === "high" ? "high" : "warn"}>{x.severity}</Chip> {x.evidence.source === "agent" && <Chip kind="good">Written by the AI agent</Chip>}</h3><p>{x.rationale}</p><p className="small"><Link href={`/stores/${x.store_id}`}>{x.store_name}</Link></p></div>
                <div className="acts">{x.evidence.change && <button className="btn" type="button" onClick={() => setPreviewRec(x)}>Preview change</button>}<button className="btn primary" type="button" onClick={() => decide(x.id, "approve")}>Approve</button><button className="btn" type="button" onClick={() => decide(x.id, "reject")}>Reject</button></div></div>))}
          </section>
          {done.length > 0 && <><div style={{ height: 14 }} /><section className="panel"><header className="panel-head"><div><h2>Decided</h2></div></header>
            <ul className="plain">{done.map((x) => <li key={x.id}>{x.title} <Chip kind={x.status === "approved" ? "good" : "neutral"}>{x.status}</Chip>{x.experiment_id && <Link href={`/experiments/${x.experiment_id}`}>Open test</Link>}</li>)}</ul></section></>}
        </>)}
      {previewRec && <PreviewModal recId={previewRec.id} title={previewRec.title} example={previewRec.evidence.change_kind === "template"} onClose={() => setPreviewRec(null)} />}
    </>
  );
}
