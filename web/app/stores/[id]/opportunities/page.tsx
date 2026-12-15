"use client";
import { use, useState } from "react";
import Link from "next/link";
import { useSession } from "@/components/providers";
import { call, useApi, type OpportunityList, type OpportunityT } from "@/lib/api";
import { Chip, EmptyViz, ErrorBox, ICONS, Loading, PageHeader } from "@/components/ui";

const VIEWS: [string, string][] = [["recommended", "Top 5"], ["all", "Everything"], ["verification", "Done and checked"]];
const KIND: Record<string, "good" | "warn" | "open"> = { observed: "good", estimated: "warn", measured: "open" };
const SEV: Record<string, "high" | "warn" | "neutral"> = { high: "high", medium: "warn", low: "neutral" };
const EFFORT = ["", "low effort", "medium effort", "high effort"];
const AREA: Record<string, string> = { catalog: "Catalog", seo: "SEO", conversion: "Conversion", merch: "Merchandising" };

function Card({ o, token, id, reload }: { o: OpportunityT; token: string; id: string; reload: () => void }) {
  const [busy, setBusy] = useState(false), [open, setOpen] = useState(false);
  async function status(s: string) { setBusy(true); try { await call(token, `/v1/stores/${id}/opportunities/${o.id}/status`, { method: "POST", body: { status: s } }); reload(); } finally { setBusy(false); } }
  async function explain() { setBusy(true); try { await call(token, `/v1/stores/${id}/opportunities/${o.id}/diagnose`, { method: "POST" }); reload(); setOpen(true); } finally { setBusy(false); } }
  const ex = o.explanation;
  return (
    <article className="card opp" style={{ marginBottom: 12 }}>
      <div className="row" style={{ marginTop: 0, justifyContent: "space-between", alignItems: "flex-start", gap: 12 }}>
        <div><h3 style={{ margin: 0 }}>{o.title}</h3>
          <div className="chips"><Chip kind="neutral">{AREA[o.area] ?? o.area}</Chip><Chip kind={SEV[o.severity]}>{o.severity}</Chip><Chip kind={KIND[o.impact_kind]} title={o.assumptions.join(" ")}>{o.impact_kind}</Chip><span className="muted">{o.impact_label}</span></div></div>
        <div className="prio" title="priority = 100 x severity x breadth x confidence / effort"><strong>{Math.round(o.priority)}</strong><span className="muted">priority</span></div>
      </div>
      <p className="muted">{EFFORT[o.effort]} · confidence {Math.round(o.confidence * 100)}%{o.status !== "open" ? ` · ${o.status}` : ""}</p>
      {o.assumptions.length > 0 && <ul className="plain muted">{o.assumptions.map((a) => <li key={a}>Assumption: {a}</li>)}</ul>}
      <p>{o.action}</p>
      {o.verification && <p className="muted"><strong>{o.verification}</strong></p>}
      <details open={open} onToggle={(e) => setOpen((e.target as HTMLDetailsElement).open)}><summary>Evidence ({o.evidence.examples.length} examples)</summary>
        <ul className="plain">{o.evidence.examples.map((e, i) => <li key={i}><code>{e.rule_id}</code> {e.entity_ref.startsWith("http") ? <a href={e.entity_ref} target="_blank" rel="noreferrer">{e.entity_ref.replace(/^https?:\/\/[^/]+/, "") || "/"}</a> : e.entity_ref} <span className="muted">{Object.entries(e.detail).map(([k, v]) => `${k}: ${v}`).join(", ")}</span></li>)}</ul></details>
      {ex && <div className="explain"><Chip kind={ex.source === "ai" ? "open" : "neutral"}>{ex.source === "ai" ? "AI explanation, checked against the evidence" : "Rule-based explanation"}</Chip><p><strong>{ex.summary}</strong></p><p>{ex.why_it_matters}</p><ol>{ex.steps.map((s, i) => <li key={i}>{s}</li>)}</ol>{ex.problems.map((p) => <p key={p} className="muted">{p}</p>)}</div>}
      <div className="row" style={{ marginTop: 8 }}>
        <button type="button" className="btn" disabled={busy} onClick={explain}>{ex ? "Explain again" : "Explain"}</button>
        {o.status === "open" && <><button type="button" className="btn primary" disabled={busy} onClick={() => status("done")}>Mark done</button><button type="button" className="btn" disabled={busy} onClick={() => status("dismissed")}>Dismiss</button></>}
        {(o.status === "dismissed" || o.status === "done") && <button type="button" className="btn" disabled={busy} onClick={() => status("open")}>Reopen</button>}
      </div>
    </article>
  );
}

export default function OpportunitiesPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const { session } = useSession();
  const [view, setView] = useState("recommended");
  const { data, error, loading, reload } = useApi<OpportunityList>(session.token, `/v1/stores/${id}/opportunities?view=${view}`);
  return (
    <>
      <PageHeader title="Priorities" lede="What to fix first, ranked by a published formula. The AI can explain an item, but it never decides the order." />
      <div className="tabs" role="tablist">{VIEWS.map(([k, l]) => <button key={k} type="button" role="tab" aria-selected={view === k} className={view === k ? "on" : ""} onClick={() => setView(k)}>{l}</button>)}</div>
      {error ? <ErrorBox message={error} onRetry={reload} /> : loading && !data ? <Loading what="Loading opportunities" /> : !data || data.items.length === 0 ? (
        <EmptyViz icon={ICONS.bulb} title={view === "verification" ? "Nothing to check yet" : "No priorities yet"} text={view === "verification" ? "Mark an item done after you fix it, then rescan to see whether it is gone." : "Scan the catalog first. Findings are then grouped into ranked work."} href={`/stores/${id}/catalog`} cta="Go to catalog" />
      ) : data.items.map((o) => <Card key={o.id} o={o} token={session.token} id={id} reload={reload} />)}
    </>
  );
}
