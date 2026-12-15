"use client";
import { use, useState } from "react";
import Link from "next/link";
import { useSession } from "@/components/providers";
import { useApi, type FindingPage, type HealthOverview, type SeoAudit } from "@/lib/api";
import { Chip, EmptyViz, ErrorBox, ICONS, Loading, PageHeader, ScoreRing } from "@/components/ui";

const MODULES: [string, string][] = [["catalog", "Catalog"], ["seo", "SEO"], ["conversion", "Conversion"], ["merch", "Merchandising"]];
const SEV: Record<string, "high" | "warn" | "neutral"> = { high: "high", medium: "warn", low: "neutral" };
const STATUS_KIND: Record<string, "good" | "high" | "warn" | "neutral"> = { ok: "good", critical: "high", warning: "warn", info: "neutral" };

function Trend({ rows }: { rows: NonNullable<HealthOverview["trend"]> }) {
  const pts = rows.map((r) => (typeof r.overall === "number" ? r.overall : null));
  if (pts.filter((p) => p !== null).length < 2) return <p className="muted">The trend appears after two reads of the store.</p>;
  const w = 320, h = 70, xs = (i: number) => (i / (pts.length - 1)) * (w - 10) + 5, ys = (v: number) => h - 6 - (v / 100) * (h - 12);
  const d = pts.map((v, i) => (v === null ? "" : `${i === 0 || pts[i - 1] === null ? "M" : "L"}${xs(i).toFixed(1)},${ys(v).toFixed(1)}`)).join(" ");
  return <svg viewBox={`0 0 ${w} ${h}`} width="100%" height={h} role="img" aria-label="Overall score over time"><path d={d} fill="none" stroke="var(--accent)" strokeWidth="2.5" strokeLinecap="round" />{pts.map((v, i) => v !== null && <circle key={i} cx={xs(i)} cy={ys(v)} r="3.5" fill="var(--accent)" />)}</svg>;
}

function Overviewtab({ o }: { o: HealthOverview }) {
  const s = o.scores ?? {}, max = Math.max(0.0001, ...(o.weakest ?? []).map((w) => w.penalty));
  return (
    <>
      <div className="kpis">
        {[["overall", "Overall"], ...MODULES].map(([k, label]) => (
          <div key={k} className="kpi"><ScoreRing score={s[k]?.score ?? null} size={72} /><div><div className="kpi-label">{label}</div><div className="kpi-sub">{s[k]?.score == null ? "no data yet" : s[k]?.delta == null ? "first read" : s[k].delta! === 0 ? "no change" : `${s[k].delta! > 0 ? "+" : ""}${s[k].delta} since last read`}</div></div></div>
        ))}
      </div>
      <div className="grid2">
        <section className="card"><h3>Overall score over time</h3><Trend rows={o.trend ?? []} /></section>
        <section className="card"><h3>Weakest signals</h3>
          {(o.weakest ?? []).length === 0 ? <p className="muted">Nothing is pulling the score down.</p> : (o.weakest ?? []).map((w) => (
            <div key={w.rule_id} className="wbar"><div className="wbar-top"><span>{w.title}</span><span className="muted">{w.affected} of {w.of}</span></div><div className="wbar-track"><span style={{ width: `${(w.penalty / max) * 100}%` }} className={`wbar-fill sev-${w.severity}`} /></div></div>))}
          <p className="muted" style={{ marginTop: 8 }}>Bars show how much each rule lowers the score: its weight times the share of items affected. <Link href="/rules">How scores work</Link></p>
        </section>
      </div>
      {o.coverage?.stopped_at_time_budget && <p className="muted">The read stopped at its time limit, so this is a partial picture.</p>}
    </>
  );
}

function SeoTab({ token, id }: { token: string; id: string }) {
  const { data, error, loading, reload } = useApi<SeoAudit>(token, `/v1/stores/${id}/seo`);
  if (error) return <ErrorBox message={error} onRetry={reload} />;
  if (loading && !data) return <Loading what="Loading SEO audit" />;
  if (!data?.page_status) return <p className="muted">No SEO read yet.</p>;
  const ps = data.page_status, total = Math.max(1, data.pages_fetched ?? 1);
  return (
    <>
      <section className="card"><h3>Pages read: {data.pages_fetched}</h3>
        <div className="stack-bar" role="img" aria-label="Page health">{(["critical", "warning", "info", "healthy"] as const).map((k) => ps[k] > 0 && <span key={k} className={`seg seg-${k}`} style={{ width: `${(ps[k] / total) * 100}%` }} title={`${k}: ${ps[k]}`} />)}</div>
        <div className="legend">{(["critical", "warning", "info", "healthy"] as const).map((k) => <span key={k}><i className={`dot seg-${k}`} />{k} {ps[k]}</span>)}</div>
        <p className="muted" style={{ marginTop: 8 }}>{data.note}</p>
      </section>
      <div className="grid2" style={{ marginTop: 14 }}>
        {data.categories?.map((c) => (
          <section key={c.name} className="card"><h3>{c.name} <Chip kind={STATUS_KIND[c.status]}>{c.status === "ok" ? "healthy" : c.status}</Chip></h3>
            <ul className="plain">{c.rules.map((r) => <li key={r.rule_id}>{r.affected > 0 ? <strong>{r.affected}</strong> : <span className="muted">0</span>} {r.title}</li>)}</ul></section>))}
      </div>
    </>
  );
}

function FindingsTab({ token, id }: { token: string; id: string }) {
  const [module, setModule] = useState(""), [offset, setOffset] = useState(0);
  const { data, error, loading, reload } = useApi<FindingPage>(token, `/v1/stores/${id}/findings?limit=25&offset=${offset}&module=${module}`);
  return (
    <section className="card">
      <div className="tabs">{[["", "All"], ...MODULES].map(([k, l]) => <button key={k} type="button" className={module === k ? "on" : ""} onClick={() => { setModule(k); setOffset(0); }}>{l}</button>)}</div>
      {error ? <ErrorBox message={error} onRetry={reload} /> : loading && !data ? <Loading what="Loading findings" /> : !data || data.items.length === 0 ? <p className="muted">No findings.</p> : (
        <>
          <div className="table-wrap"><table className="table"><thead><tr><th>Finding</th><th>Where</th><th>Evidence</th></tr></thead><tbody>
            {data.items.map((f) => (<tr key={f.id}><td><Chip kind={SEV[f.severity]}>{f.severity}</Chip> <strong>{f.rule_title}</strong><div className="muted">{f.why}</div></td>
              <td>{f.entity_ref.startsWith("http") ? <a href={f.entity_ref} target="_blank" rel="noreferrer">{f.entity_ref.replace(/^https?:\/\/[^/]+/, "") || "/"}</a> : f.entity_ref}</td>
              <td className="muted">{Object.entries(f.evidence).filter(([, v]) => typeof v !== "object").map(([k, v]) => `${k.replace(/_/g, " ")}: ${v}`).join(", ") || "–"}</td></tr>))}</tbody></table></div>
          <div className="row" style={{ justifyContent: "space-between", alignItems: "center" }}><span className="muted">{offset + 1} to {Math.min(offset + 25, data.total)} of {data.total}</span>
            <span className="row" style={{ marginTop: 0 }}><button type="button" className="btn" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - 25))}>Previous</button><button type="button" className="btn" disabled={offset + 25 >= data.total} onClick={() => setOffset(offset + 25)}>Next</button></span></div>
        </>)}
    </section>
  );
}

export default function HealthPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const { session } = useSession();
  const ov = useApi<HealthOverview>(session.token, `/v1/stores/${id}/overview`);
  const [tab, setTab] = useState<"overview" | "seo" | "findings">("overview");
  return (
    <>
      <PageHeader title="Store health" lede={<>Scores computed from findings, each with its evidence. <Link href={`/stores/${id}/catalog`}>Catalog</Link> · <Link href={`/stores/${id}/merch`}>Merchandising</Link> · <Link href={`/stores/${id}/opportunities`}>Opportunities</Link> · <Link href={`/stores/${id}`}>Audit</Link> · <Link href="/rules">Rules</Link></>} />
      {ov.error ? <ErrorBox message={ov.error} onRetry={ov.reload} /> : ov.loading && !ov.data ? <Loading what="Loading" /> : !ov.data?.run_id ? (
        <EmptyViz icon={ICONS.pulse} title="Nothing to score yet" text="Read the store's catalog first. ConvertIQ then checks the catalog and SEO and scores them." href={`/stores/${id}/catalog`} cta="Read the catalog" />
      ) : (
        <>
          <div className="tabs" role="tablist">{(["overview", "seo", "findings"] as const).map((t) => <button key={t} type="button" role="tab" aria-selected={tab === t} className={tab === t ? "on" : ""} onClick={() => setTab(t)}>{t === "seo" ? "SEO" : t[0].toUpperCase() + t.slice(1)}</button>)}</div>
          {tab === "overview" && <Overviewtab o={ov.data} />}
          {tab === "seo" && <SeoTab token={session.token} id={id} />}
          {tab === "findings" && <FindingsTab token={session.token} id={id} />}
        </>)}
    </>
  );
}
