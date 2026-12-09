"use client";
import { use, useState } from "react";
import { useSession } from "@/components/providers";
import { call, useApi, type Experiment } from "@/lib/api";
import { Chip, DECISION, ErrorBox, Loading, PageHeader, fmtPct } from "@/components/ui";

const GOAL: Record<string, string> = { add_to_cart: "add to cart", begin_checkout: "begin checkout", purchase: "purchase", product_view: "product view" };

export default function ExperimentPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const { session } = useSession();
  const { data: e, error, loading, reload } = useApi<Experiment>(session.token, `/v1/experiments/${id}`, { pollMs: 8000, poll: (x) => x.status === "running" });
  const [err, setErr] = useState<string | null>(null);
  if (loading && !e) return <><PageHeader title="Experiment" lede="Loading." /><Loading what="Loading the experiment" /></>;
  if (error || !e) return <ErrorBox message={error ?? "Not found."} onRetry={reload} />;
  const v = e.verdict, d = v ? DECISION[v.decision] : null;
  async function act(a: "start" | "pause" | "stop") { setErr(null); try { await call(session.token, `/v1/experiments/${id}/${a}`, { method: "POST" }); reload(); } catch (x) { setErr((x as Error).message); } }
  const rc = e.visitors.control ? e.conversions.control / e.visitors.control : null, rv = e.visitors.variant ? e.conversions.variant / e.visitors.variant : null;
  const needed = e.planned_n_per_arm ?? (v?.facts.needed_n_per_arm as number | undefined) ?? null;
  const have = Math.min(e.visitors.control, e.visitors.variant);
  return (
    <>
      <PageHeader title={e.name} lede={<>{e.hypothesis || "No hypothesis written."} Goal: <b>{GOAL[e.primary_event] ?? e.primary_event}</b>. Runs on pages starting with <code>{e.path_match}</code>.</>}
        action={<div className="row" style={{ marginTop: 0 }}>
          <Chip kind={e.status === "running" ? "open" : "neutral"}>{e.status}</Chip>
          {(e.status === "draft" || e.status === "paused") && <button className="btn primary" type="button" onClick={() => act("start")}>Start test</button>}
          {e.status === "running" && <><button className="btn" type="button" onClick={() => act("pause")}>Pause</button><button className="btn danger" type="button" onClick={() => act("stop")}>End test</button></>}
        </div>} />
      {err && <ErrorBox message={err} />}
      {e.status === "draft" && <p className="callout">This test is a draft. It changes nothing on the store until you press Start test, and the snippet must be installed on the store for it to run.</p>}
      <section className="panel">
        <header className="panel-head"><div><h2>Result so far</h2><p className="panel-hint">Visitors are counted once, from their first exposure. A conversion counts only if it happened after exposure.</p></div></header>
        <div className="ab">
          <div className="arm"><div className="sm">Control (your store as is)</div><div className="big">{fmtPct(rc)}</div><div className="sm">{e.conversions.control} of {e.visitors.control} visitors</div></div>
          <div className={`arm ${v?.decision === "ship" ? "win" : ""}`}><div className="sm">Variant (with the change)</div><div className="big">{fmtPct(rv)}</div><div className="sm">{e.conversions.variant} of {e.visitors.variant} visitors</div></div>
        </div>
        {needed ? <><div className="bar" style={{ marginTop: 14 }}><i className="pass" style={{ width: `${Math.min(100, (100 * have) / needed)}%` }} /></div><p className="muted small">Visitors per group: {have} of about {needed} needed to detect a {fmtPct(e.rel_mde, 0)} change.</p></> : null}
      </section>
      <div style={{ height: 14 }} />
      {v ? (
        <section className="panel">
          <header className="panel-head"><div><h2>Verdict</h2></div><div className="chips">{d && <Chip kind={d.kind}>{d.label}</Chip>}{v.numbers_verified && <span className="guard" title="Every number in this text was checked against the statistics output">✓ numbers verified</span>}</div></header>
          <div className="verdict"><p>{v.text}</p></div>
          <h3>Referee checks</h3>
          {v.checks.map((c) => <div key={c.id} className="check-row" style={{ gridTemplateColumns: "auto 1fr" }}><Chip kind={c.status === "ok" ? "good" : c.status === "warn" ? "warn" : "high"}>{c.status === "ok" ? "OK" : c.status === "warn" ? "Watch" : "Fail"}</Chip><div><div className="t">{c.title}</div><div className="w">{c.detail}</div></div></div>)}
          <p className="disclaimer">All figures come from tested statistics code. The text is a template filled from those figures, and a guard rejects any number that does not match.</p>
        </section>
      ) : <section className="panel"><p className="muted">No visitors have been counted yet. Start the test and make sure the snippet is installed on the store.</p></section>}
      <div style={{ height: 14 }} />
      <section className="panel"><header className="panel-head"><div><h2>What the variant changes</h2></div></header>
        <ul className="plain">{e.changes.length ? e.changes.map((c, i) => <li key={i}><code>{c.selector}</code> <Chip kind="neutral">{c.action}</Chip> {c.value && <span className="muted">{c.value}</span>}</li>) : <li className="muted">No changes defined yet.</li>}</ul></section>
    </>
  );
}
