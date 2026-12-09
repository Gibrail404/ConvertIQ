"use client";
import { useState } from "react";
import Link from "next/link";
import { useSession } from "@/components/providers";
import { useApi, type Overview } from "@/lib/api";
import { Chip, DECISION, EmptyViz, ErrorBox, ICONS, Kpi, Loading, PageHeader, PlatformBadge, ScoreRing, Spark, fmtPct } from "@/components/ui";

export default function Dashboard() {
  const { session } = useSession();
  const [days, setDays] = useState(30);
  const { data, error, loading, reload } = useApi<Overview>(session.token, `/v1/overview?days=${days}`);
  if (loading && !data) return <><PageHeader title="Dashboard" lede="Loading your stores." /><Loading what="Loading the dashboard" /></>;
  if (error || !data) return <><PageHeader title="Dashboard" lede="Your stores at a glance." /><ErrorBox message={error ?? "Nothing to show."} onRetry={reload} /></>;
  const noStores = data.stores === 0;
  const hasTraffic = data.visitors > 0;
  const active = data.experiments.recent.find((e) => e.status === "running") ?? data.experiments.recent[0];
  return (
    <>
      <PageHeader title="Dashboard" lede="What is happening across your stores, what is hurting conversion, and which tests are running."
        action={<div className="seg" role="group" aria-label="Period">{[7, 30, 90].map((d) => <button key={d} type="button" className={days === d ? "on" : ""} onClick={() => setDays(d)}>{d} days</button>)}</div>} />
      {noStores ? (
        <section className="panel"><EmptyViz icon={ICONS.store} title="Add your first store" text="Paste any store link. The first audit needs no install and takes about 15 seconds." href="/stores" cta="Add a store" /></section>
      ) : (
        <>
          <div className="kpis">
            <Kpi tone="blue" icon={ICONS.users} value={hasTraffic ? data.visitors.toLocaleString() : "–"} label="Visitors" sub={hasTraffic ? <Spark values={data.series.map((s) => s.visitors)} /> : "install the snippet to measure"} />
            <Kpi tone="green" icon={ICONS.cart} value={fmtPct(data.add_to_cart_rate)} label="Add-to-cart rate" sub={hasTraffic ? `${data.add_to_cart} visitors added to cart` : "needs the snippet"} />
            <Kpi tone="orange" icon={ICONS.check} value={fmtPct(data.conversion_rate)} label="Conversion rate" sub={hasTraffic ? `${data.purchases} purchases` : "needs the snippet"} />
            <Kpi tone="violet" icon={ICONS.money} value={hasTraffic ? data.revenue.toLocaleString(undefined, { maximumFractionDigits: 0 }) : "–"} label="Revenue seen" sub="from tracked purchases only" />
          </div>
          <div className="dash-grid">
            <section className="panel">
              <header className="panel-head"><div><h2>Store health</h2><p className="panel-hint">Audit score and the biggest issues found by reading the public pages.</p></div><Link href="/stores" className="link-more">All stores →</Link></header>
              <ul className="case-list">{data.audits.map((a) => (
                <li key={a.store_id}>
                  <div className="case-main"><Link href={`/stores/${a.store_id}`} className="case-title">{a.name}</Link>
                    <span className="case-meta"><PlatformBadge platform={a.platform} />{a.top_issues[0] && <span>{a.top_issues[0].title}</span>}</span></div>
                  <ScoreRing score={a.score} size={56} />
                </li>))}</ul>
            </section>
            <section className="panel">
              <header className="panel-head"><div><h2>Experiments</h2><p className="panel-hint">{data.experiments.running} running, {data.experiments.total} in total.</p></div><Link href="/experiments" className="link-more">All →</Link></header>
              {!active ? <EmptyViz icon={ICONS.flask} title="No experiments yet" text={data.pending_recommendations ? `${data.pending_recommendations} suggested tests are waiting for your approval.` : "Run an audit to get suggested tests."} href="/recommendations" cta="See suggestions" /> : (
                <div>
                  <Link href={`/experiments/${active.id}`} className="case-title">{active.name}</Link>
                  <p className="muted small">{active.status === "running" ? "Running now" : active.status}. {active.visitors.control + active.visitors.variant} visitors so far.</p>
                  {active.planned_n_per_arm ? <><div className="bar"><i className="pass" style={{ width: `${Math.min(100, (100 * Math.min(active.visitors.control, active.visitors.variant)) / active.planned_n_per_arm)}%` }} /></div><p className="muted small">Collected vs needed per group: {Math.min(active.visitors.control, active.visitors.variant)} of {active.planned_n_per_arm}</p></> : null}
                  {active.verdict && <p><Chip kind={DECISION[active.verdict.decision]?.kind ?? "neutral"}>{DECISION[active.verdict.decision]?.label}</Chip></p>}
                </div>)}
            </section>
          </div>
          {data.pending_recommendations > 0 && <p className="callout"><b>{data.pending_recommendations} suggested tests</b> are waiting. <Link href="/recommendations">Review them</Link>. Nothing runs on your store until you approve and start it.</p>}
        </>)}
    </>
  );
}
