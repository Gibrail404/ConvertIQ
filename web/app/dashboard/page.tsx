"use client";
import { useState } from "react";
import Link from "next/link";
import { useSession } from "@/components/providers";
import { useApi, type AlertList, type Overview, type PortfolioT } from "@/lib/api";
import { Chip, DECISION, EmptyViz, ErrorBox, ICONS, Kpi, Loading, Num, PageHeader, PlatformBadge, ScoreRing, Spark, fmtPct } from "@/components/ui";

function greeting() { const h = new Date().getHours(); return h < 12 ? "Good morning" : h < 18 ? "Good afternoon" : "Good evening"; }

export default function Dashboard() {
  const { session } = useSession();
  const [days, setDays] = useState(30);
  const [storeId, setStoreId] = useState("all");
  const pf = useApi<PortfolioT>(session.token, "/v1/portfolio");
  const al = useApi<AlertList>(session.token, "/v1/alerts?unread=true");
  const { data, error, loading, reload } = useApi<Overview>(session.token, `/v1/overview?days=${days}${storeId === "all" ? "" : `&store_id=${storeId}`}`);
  if (loading && !data) return <><PageHeader title="Home" lede="Loading your stores." /><Loading what="Loading the dashboard" /></>;
  if (error || !data) return <><PageHeader title="Home" lede="Your stores at a glance." /><ErrorBox message={error ?? "Nothing to show."} onRetry={reload} /></>;
  const noStores = data.stores === 0;
  const stores = pf.data?.stores ?? [];
  const openWork = stores.reduce((n, x) => n + x.open_opportunities, 0);
  const top = stores.find((x) => x.top_opportunity) ?? null;
  const unread = al.data?.unread ?? 0;
  const alertStore = al.data?.items.find((a) => !a.read)?.store_id;
  const sel = data.by_store.find((b) => b.id === storeId);
  const m = data;                                    // the server already returns only the chosen store when one is selected
  const hasTraffic = m.visitors > 0;
  const scope = sel ? sel.name : data.stores > 1 ? `all ${data.stores} stores` : "your store";
  const active = data.experiments.recent.find((e) => e.status === "running") ?? data.experiments.recent[0];
  return (
    <>
      <div className="greet"><PageHeader title={<>{greeting()}, <span className="grad">{session.name.split(" ")[0]}</span></>} lede="Here is what needs you today across your stores."
        action={<div className="row" style={{ marginTop: 0 }}>{data.by_store.length > 1 && <select className="select" aria-label="Store" value={storeId} onChange={(e) => setStoreId(e.target.value)}><option value="all">All stores</option>{data.by_store.map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}</select>}<div className="seg" role="group" aria-label="Period">{[7, 30, 90].map((d) => <button key={d} type="button" className={days === d ? "on" : ""} onClick={() => setDays(d)}>{d} days</button>)}</div></div>} />
      </div>
      {noStores ? (
        <section className="panel"><EmptyViz icon={ICONS.store} title="Add your first store" text="Paste any store link. The first scan needs no install and takes about 15 seconds." href="/stores" cta="Add a store" /></section>
      ) : (
        <>
          <div className="attn">
            <Link href={top ? `/stores/${top.id}/opportunities` : "/stores"} className={top ? "" : ""}><span className="n"><Num value={openWork} /></span><div><b>Priorities to fix</b><span className="t">{top ? `Start with “${top.top_opportunity}” on ${top.name}.` : "Scan a store to get a ranked list."}</span></div></Link>
            <Link href={alertStore ? `/stores/${alertStore}/monitor` : "/stores"} className={unread ? "urgent" : ""}><span className="n"><Num value={unread} /></span><div><b>{unread === 1 ? "New alert" : "New alerts"}</b><span className="t">{unread ? "Something got worse since the last scan." : "Nothing has got worse. Nice."}</span></div></Link>
            <Link href="/recommendations"><span className="n"><Num value={data.pending_recommendations} /></span><div><b>Test ideas to review</b><span className="t">{data.pending_recommendations ? "Approve or discard. Nothing runs until you start it." : "No ideas waiting."}</span></div></Link>
            <Link href="/experiments"><span className="n"><Num value={data.experiments.running} /></span><div><b>{data.experiments.running === 1 ? "A/B test running" : "A/B tests running"}</b><span className="t">{data.experiments.total} in total.</span></div></Link>
          </div>
          <div className="kpis">
            <Kpi tone="blue" icon={ICONS.users} value={hasTraffic ? m.visitors.toLocaleString() : "–"} label={`Visitors, ${scope}`} sub={hasTraffic ? <Spark values={data.series.map((s) => s.visitors)} /> : "no tracked visits yet, see the box below"} />
            <Kpi tone="green" icon={ICONS.cart} value={fmtPct(m.add_to_cart_rate)} label="Add-to-cart rate" sub={hasTraffic ? `${m.add_to_cart} visitors added to cart` : "needs the snippet"} />
            <Kpi tone="orange" icon={ICONS.check} value={fmtPct(m.conversion_rate)} label="Conversion rate" sub={hasTraffic ? `${m.purchases} purchases` : "needs the snippet"} />
            <Kpi tone="violet" icon={ICONS.money} value={hasTraffic ? m.revenue.toLocaleString(undefined, { maximumFractionDigits: 0 }) : "–"} label="Revenue seen" sub="from tracked purchases only" />
          </div>
          <section className="panel">
            <header className="panel-head"><div><h2>Traffic by store</h2><p className="panel-hint">Counted by the tracking snippet on each store, so numbers appear only after the snippet is installed and shoppers visit. Nothing is estimated.</p></div></header>
            <div className="table-wrap"><table className="table"><thead><tr><th>Store</th><th>Snippet</th><th className="num">Visitors</th><th className="num">Add-to-cart rate</th><th className="num">Conversion rate</th><th className="num">Revenue</th></tr></thead>
              <tbody>{data.by_store.map((b) => (
                <tr key={b.id}><td><Link href={`/stores/${b.id}`} className="case-title">{b.name}</Link></td>
                  <td>{b.snippet_seen ? <Chip kind="good">Receiving data</Chip> : <Link href={`/stores/${b.id}`}><Chip kind="warn">Not installed</Chip></Link>}</td>
                  <td className="num">{b.visitors ? b.visitors.toLocaleString() : "–"}</td><td className="num">{fmtPct(b.add_to_cart_rate)}</td><td className="num">{fmtPct(b.conversion_rate)}</td><td className="num">{b.revenue ? b.revenue.toLocaleString(undefined, { maximumFractionDigits: 0 }) : "–"}</td></tr>))}</tbody></table></div>
            {!hasTraffic && <p className="disclaimer">To see numbers here, open a store, expand &quot;Track visitors and run A/B tests&quot; on its Overview, and add the one-line snippet.</p>}
          </section>
          <div className="dash-grid">
            <section className="panel">
              <header className="panel-head"><div><h2>Store scores</h2><p className="panel-hint">Latest storefront health and the biggest issue for each store.</p></div><Link href="/stores" className="link-more">All stores →</Link></header>
              <ul className="case-list">{data.audits.map((a) => (
                <li key={a.store_id}>
                  <div className="case-main"><Link href={`/stores/${a.store_id}`} className="case-title">{a.name}</Link>
                    <span className="case-meta"><PlatformBadge platform={a.platform} />{a.top_issues[0] && <span>{a.top_issues[0].title}</span>}</span></div>
                  <ScoreRing score={a.score} size={56} />
                </li>))}</ul>
            </section>
            <section className="panel">
              <header className="panel-head"><div><h2>Latest A/B test</h2><p className="panel-hint">{data.experiments.running} running, {data.experiments.total} in total.</p></div><Link href="/experiments" className="link-more">All →</Link></header>
              {!active ? <EmptyViz icon={ICONS.flask} title="No A/B tests yet" text={data.pending_recommendations ? `${data.pending_recommendations} test ideas are waiting for you.` : "Scan a store to get test ideas."} href="/recommendations" cta="See test ideas" /> : (
                <div>
                  <Link href={`/experiments/${active.id}`} className="case-title">{active.name}</Link>
                  <p className="muted small">{active.status === "running" ? "Running now" : active.status}. {active.visitors.control + active.visitors.variant} visitors so far.</p>
                  {active.planned_n_per_arm ? <><div className="bar"><i className="pass" style={{ width: `${Math.min(100, (100 * Math.min(active.visitors.control, active.visitors.variant)) / active.planned_n_per_arm)}%` }} /></div><p className="muted small">Collected vs needed per group: {Math.min(active.visitors.control, active.visitors.variant)} of {active.planned_n_per_arm}</p></> : null}
                  {active.verdict && <p><Chip kind={DECISION[active.verdict.decision]?.kind ?? "neutral"}>{DECISION[active.verdict.decision]?.label}</Chip></p>}
                </div>)}
            </section>
          </div>
        </>)}
    </>
  );
}
