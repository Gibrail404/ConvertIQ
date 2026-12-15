"use client";
import { use, useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useSession } from "@/components/providers";
import { call, useApi, type Experiment, type Rec } from "@/lib/api";
import { PreviewModal } from "@/components/preview";
import { Chip, DECISION, EmptyViz, ICONS, Loading, PageHeader } from "@/components/ui";

export default function TestsPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const { session } = useSession();
  const router = useRouter();
  const recs = useApi<Rec[]>(session.token, `/v1/stores/${id}/recommendations`);
  const exps = useApi<Experiment[]>(session.token, `/v1/stores/${id}/experiments`);
  const [showForm, setShowForm] = useState(false);
  const [previewRec, setPreviewRec] = useState<Rec | null>(null);
  async function decide(rid: string, action: "approve" | "reject") { await call(session.token, `/v1/recommendations/${rid}/${action}`, { method: "POST" }); recs.reload(); exps.reload(); }
  void useEffect;
  return (
    <>
      <PageHeader title="Tests" lede="Ideas from the scan, and the A/B tests you run on them." action={<button type="button" className="btn primary" onClick={() => setShowForm(true)}>New test</button>} />
      <div className="dash-grid one">
        <section className="panel">
          <header className="panel-head"><div><h2>Test ideas</h2><p className="panel-hint">Nothing runs until you approve it.</p></div></header>
          {recs.loading ? <Loading lines={2} /> : !recs.data || recs.data.length === 0 ? <EmptyViz icon={ICONS.bulb} title="No test ideas yet" text="Ideas appear when a scan finds something to improve." /> : recs.data.map((x) => (
            <div key={x.id} className="rec"><div className="body"><h3>{x.title} {x.evidence.source === "agent" && <Chip kind="good">AI agent</Chip>} {x.evidence.verified && <Chip kind="good">Preview verified on the live page</Chip>} {x.evidence.change_kind === "template" && <Chip kind="neutral">Example placement</Chip>}</h3><p>{x.rationale}</p>{x.evidence.verified && <p className="muted small verified-line">Checked just after the audit: <code>{x.evidence.verified.selector}</code> exists on the page. {x.evidence.verified.action === "hide" ? "It would be hidden." : <>It reads &ldquo;{x.evidence.verified.before || "(empty)"}&rdquo; today.</>}</p>}{x.evidence.pages && x.evidence.pages.length > 0 && <div className="evid"><span>Seen on:</span>{x.evidence.pages.map((pg) => <a key={pg.url} href={pg.url} target="_blank" rel="noreferrer" title={pg.title}><Thumb src={pg.image} alt={pg.title} className="eimg" fallback="" /><em>{pg.title || "page"}</em></a>)}</div>}</div>
              <div className="acts">{x.evidence.change && <button className="btn" type="button" onClick={() => setPreviewRec(x)}>Preview change</button>}{x.status === "pending" ? <><button className="btn primary" type="button" onClick={() => decide(x.id, "approve")}>Approve</button><button className="btn" type="button" onClick={() => decide(x.id, "reject")}>Reject</button></> : x.experiment_id ? <Link className="btn" href={`/experiments/${x.experiment_id}`}>Open test</Link> : <Chip kind="neutral">Rejected</Chip>}</div></div>))}
        </section>
        <section className="panel">
          <header className="panel-head"><div><h2>A/B tests</h2><p className="panel-hint">Tests running or finished on this store.</p></div></header>
          {exps.loading ? <Loading lines={2} /> : !exps.data || exps.data.length === 0 ? <EmptyViz icon={ICONS.flask} title="No A/B tests yet" text="Approve a test idea, or create your own." /> : (
            <ul className="plain">{exps.data.map((x) => <li key={x.id}><Link href={`/experiments/${x.id}`}>{x.name}</Link> <Chip kind={x.status === "running" ? "open" : "neutral"}>{x.status}</Chip>{x.verdict && <Chip kind={DECISION[x.verdict.decision]?.kind ?? "neutral"}>{DECISION[x.verdict.decision]?.label}</Chip>}</li>)}</ul>)}
        </section>
      </div>
      {previewRec && <PreviewModal recId={previewRec.id} title={previewRec.title} example={previewRec.evidence.change_kind === "template"} verified={previewRec.evidence.verified} onClose={() => setPreviewRec(null)} />}
      {showForm && <NewTest storeId={id} onClose={() => setShowForm(false)} onDone={(eid) => router.push(`/experiments/${eid}`)} />}
    </>
  );
}

function NewTest({ storeId, onClose, onDone }: { storeId: string; onClose: () => void; onDone: (id: string) => void }) {
  const { session } = useSession();
  const [f, setF] = useState({ name: "", hypothesis: "", path_match: "/products", selector: "button[type=submit], .single_add_to_cart_button", action: "text", value: "", primary_event: "add_to_cart", base_rate: "0.05", rel_mde: "0.15" });
  const [err, setErr] = useState<string | null>(null); const [busy, setBusy] = useState(false);
  const set = (k: string) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement>) => setF({ ...f, [k]: e.target.value });
  async function save(e: React.FormEvent) {
    e.preventDefault(); setBusy(true); setErr(null);
    try {
      const ex = await call<Experiment>(session.token, `/v1/stores/${storeId}/experiments`, { method: "POST", body: { name: f.name, hypothesis: f.hypothesis, path_match: f.path_match, primary_event: f.primary_event, base_rate: Number(f.base_rate), rel_mde: Number(f.rel_mde), changes: [{ selector: f.selector, action: f.action, value: f.value }] } });
      onDone(ex.id);
    } catch (x) { setErr((x as Error).message); setBusy(false); }
  }
  return (
    <div className="modal-back" onClick={onClose}>
      <form className="modal card form" onClick={(e) => e.stopPropagation()} onSubmit={save}>
        <h2>New A/B test</h2>
        <p className="muted small">The change below is shown only to the variant group. The control group sees your store as it is.</p>
        <div className="formgrid">
          <label>Name<input value={f.name} onChange={set("name")} required minLength={3} placeholder="Add shipping note under the button" /></label>
          <label>Runs on pages starting with<input value={f.path_match} onChange={set("path_match")} required /></label>
          <label>Element to change (CSS selector)<input value={f.selector} onChange={set("selector")} required /></label>
          <label>What to do<select value={f.action} onChange={set("action")}><option value="text">Replace its text</option><option value="html">Replace its HTML</option><option value="hide">Hide it</option><option value="css">Apply CSS</option></select></label>
          {f.action !== "hide" && <label>New value<input value={f.value} onChange={set("value")} placeholder="Add to cart, free shipping" /></label>}
          <label>Goal<select value={f.primary_event} onChange={set("primary_event")}><option value="add_to_cart">Add to cart</option><option value="begin_checkout">Begin checkout</option><option value="purchase">Purchase</option></select></label>
          <label>Current goal rate<input value={f.base_rate} onChange={set("base_rate")} /><span className="muted">For example 0.05 is 5 in 100 visitors.</span></label>
          <label>Smallest change worth detecting<input value={f.rel_mde} onChange={set("rel_mde")} /><span className="muted">0.15 means 15% better.</span></label>
        </div>
        <label>Why do you think this will help?<textarea value={f.hypothesis} onChange={set("hypothesis")} rows={2} maxLength={1000} /></label>
        {err && <p role="alert" className="error-text">{err}</p>}
        <div className="row"><button className="btn primary" type="submit" disabled={busy}>{busy ? "Saving" : "Create as draft"}</button><button className="btn" type="button" onClick={onClose}>Cancel</button></div>
      </form>
    </div>
  );
}
function Thumb({ src, alt, className, fallback }: { src?: string | null; alt: string; className: string; fallback: string }) {
  const [bad, setBad] = useState(false);
  if (!src || bad) return <div className={`${className} ph`} aria-hidden="true">{fallback}</div>;
  // eslint-disable-next-line @next/next/no-img-element
  return <img className={className} src={small(src)} alt={alt} loading="lazy" referrerPolicy="no-referrer" onError={() => setBad(true)} />;
}

/** Product photos can be huge; Shopify's CDN can resize them, so cards load fast. */
function small(u: string) {
  const https = u.replace(/^http:/, "https:");
  return /cdn\.shopify\.com|\/cdn\/shop\//.test(https) ? https + (https.includes("?") ? "&" : "?") + "width=320" : https;
}
