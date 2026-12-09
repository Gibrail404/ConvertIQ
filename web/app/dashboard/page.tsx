"use client";
import { useState } from "react";
import Link from "next/link";
import { useSession } from "@/components/providers";
import { useApi, type Overview } from "@/lib/api";
import { Chip, DECISION, EmptyViz, ErrorBox, ICONS, Kpi, Loading, PageHeader, PlatformBadge, ScoreRing, Spark, fmtPct } from "@/components/ui";

export default function Dashboard() {
  const { session } = useSession();
  const [days, setDays] = useState(30);
  const [storeId, setStoreId] = useState("all");
  const { data, error, loading, reload } = useApi<Overview>(session.token, `/v1/overview?days=${days}`);
  if (loading && !data) return <><PageHeader title="Dashboard" lede="Loading your stores." /><Loading what="Loading the dashboard" /></>;
  if (error || !data) return <><PageHeader title="Dashboard" lede="Your stores at a glance." /><ErrorBox message={error ?? "Nothing to show."} onRetry={reload} /></>;
  const noStores = data.stores === 0;
  const sel = data.by_store.find((b) => b.id === storeId);
  const m = sel ?? { visitors: data.visitors, add_to_cart: data.add_to_cart, purchases: data.purchases, revenue: data.revenue, add_to_cart_rate: data.add_to_cart_rate, conversion_rate: data.conversion_rate };
  const hasTraffic = m.visitors > 0;
  const scope = sel ? sel.name : data.stores > 1 ? `all ${data.stores} stores` : "your store";
  const active = data.experiments.recent.find((e) => e.status === "running") ?? data.experiments.recent[0];
  return (
    <>
      <PageHeader title="Dashboard" lede="What is happening across your stores, what is hurting conversion, and which tests are running."
        action={<div className="row" style={{ marginTop: 0 }}>{data.by_store.length > 1 && <select className="select" aria-label="Store" value={storeId} onChange={(e) => setStoreId(e.target.value)}><option value="all">All stores</option>{data.by_store.map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}</select>}<div className="seg" role="group" aria-label="Period">{[7, 30, 90].map((d) => <button key={d} type="button" className={days === d ? "on" : ""} onClick={() => setDays(d)}>{d} days</button>)}</div></div>} />
      {noStores ? (
        <section className="panel"><EmptyViz icon={ICONS.store} title="Add your first store" text="Paste any store link. The first audit needs no install and takes about 15 seconds." href="/stores" cta="Add a store" /></section>
      ) : (
        <>
          <div className="kpis">
            <Kpi tone="blue" icon={ICONS.users} value={hasTraffic ? m.visitors.toLocaleString() : "–"} label={`Visitors, ${scope}`} sub={hasTraffic ? (sel ? "unique visitors" : <Spark values={data.series.map((s) => s.visitors)} />) : "no tracked visits yet, see the box below"} />
            <Kpi tone="green" icon={ICONS.cart} value={fmtPct(m.add_to_cart_rate)} label="Add-to-cart rate" sub={hasTraffic ? `${m.add_to_cart} visitors added to cart` : "needs the snippet"} />
            <Kpi tone="orange" icon={ICONS.check} value={fmtPct(m.conversion_rate)} label="Conversion rate" sub={hasTraffic ? `${m.purchases} purchases` : "needs the snippet"} />
            <Kpi tone="violet" icon={ICONS.money} value={hasTraffic ? m.revenue.toLocaleString(undefined, { maximumFractionDigits: 0 }) : "–"} label="Revenue seen" sub="from tracked purchases only" />
          </div>
          <section className="panel">
            <header className="panel-head"><div><h2>Traffic by store</h2><p className="panel-hint">Visitors, add-to-cart and purchases are counted by the ConvertIQ tracking snippet installed on each store, so a store shows numbers only after it has the snippet and gets visits. Nothing is estimated or taken from other sources.</p></div></header>
            <div className="table-wrap"><table className="table"><thead><tr><th>Store</th><th>Snippet</th><th className="num">Visitors</th><th className="num">Add-to-cart rate</th><th className="num">Conversion rate</th><th className="num">Revenue</th></tr></thead>
              <tbody>{data.by_store.map((b) => (
                <tr key={b.id}><td><Link href={`/stores/${b.id}`} className="case-title">{b.name}</Link></td>
                  <td>{b.snippet_seen ? <Chip kind="good">Receiving data</Chip> : <Link href={`/stores/${b.id}`}><Chip kind="warn">Not installed</Chip></Link>}</td>
                  <td className="num">{b.visitors ? b.visitors.toLocaleString() : "–"}</td><td className="num">{fmtPct(b.add_to_cart_rate)}</td><td className="num">{fmtPct(b.conversion_rate)}</td><td className="num">{b.revenue ? b.revenue.toLocaleString(undefined, { maximumFractionDigits: 0 }) : "–"}</td></tr>))}</tbody></table></div>
            {!hasTraffic && <p className="disclaimer">To fill these numbers: open a store, expand &quot;Turn on live A/B tests&quot;, and add the one-line snippet to that store. Numbers appear as soon as shoppers visit.</p>}
          </section>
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
