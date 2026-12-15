"use client";
import { use, useState } from "react";
import Link from "next/link";
import { useSession } from "@/components/providers";
import { call, fmtWhen, useApi, type AlertList, type CompetitorT, type ScheduleT } from "@/lib/api";
import { Card, Chip, ErrorBox, Loading, PageHeader } from "@/components/ui";

const SEV: Record<string, "high" | "warn" | "neutral"> = { high: "high", medium: "warn", low: "neutral" };
const fmt = (v: number | null | undefined, share = false) => (v == null ? "unknown" : share ? `${Math.round(v * 100)}%` : v.toLocaleString());

export default function MonitorPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const { session } = useSession();
  const sched = useApi<ScheduleT>(session.token, `/v1/stores/${id}/schedule`);
  const alerts = useApi<AlertList>(session.token, `/v1/alerts?store_id=${id}`);
  const comps = useApi<{ items: CompetitorT[] }>(session.token, `/v1/stores/${id}/competitors`);
  const [url, setUrl] = useState(""), [consent, setConsent] = useState(false), [msg, setMsg] = useState("");
  async function setSchedule(hours: number | null) { await call(session.token, `/v1/stores/${id}/schedule`, { method: "PUT", body: hours ? { enabled: true, interval_hours: hours } : { enabled: false } }); sched.reload(); }
  async function read(a: string) { await call(session.token, `/v1/alerts/${a}/read`, { method: "POST" }); alerts.reload(); }
  async function addComp(e: React.FormEvent) {
    e.preventDefault(); setMsg("");
    try { await call(session.token, `/v1/stores/${id}/competitors`, { method: "POST", body: { url, consent } }); setUrl(""); setConsent(false); setMsg("Added. The first read takes a minute."); setTimeout(comps.reload, 4000); comps.reload(); } catch (err) { setMsg((err as Error).message); }
  }
  const s = sched.data;
  return (
    <>
      <PageHeader title="Monitoring" lede="Rescan on a schedule and get told when something gets worse. Compare against stores you choose." />
      <Card title="Automatic rescans" hint="Each rescan is polite (robots.txt honoured) and compared with the previous one.">
        {sched.error ? <ErrorBox message={sched.error} onRetry={sched.reload} /> : !s ? <Loading what="Loading schedule" /> : (
          <div className="row" style={{ alignItems: "center", gap: 8 }}>
            <button type="button" className={`btn ${s.enabled && s.interval_hours === 24 ? "primary" : ""}`} onClick={() => setSchedule(24)}>Daily</button>
            <button type="button" className={`btn ${s.enabled && s.interval_hours === 168 ? "primary" : ""}`} onClick={() => setSchedule(168)}>Weekly</button>
            <button type="button" className={`btn ${!s.enabled ? "primary" : ""}`} onClick={() => setSchedule(null)}>Off</button>
            <span className="muted">{s.enabled && s.next_run ? `Next rescan ${fmtWhen(s.next_run)}` : "No automatic rescans"}</span>
          </div>)}
      </Card>
      <Card title={`Alerts${alerts.data?.unread ? ` (${alerts.data.unread} new)` : ""}`} hint="Alerts show up here. Email alerts are not available yet.">
        {alerts.error ? <ErrorBox message={alerts.error} onRetry={alerts.reload} /> : !alerts.data ? <Loading what="Loading alerts" /> : alerts.data.items.length === 0 ? <p className="muted">No alerts. They appear when a scheduled read finds a score drop, a smaller catalog, new noindex pages, or a fix you made that has been undone.</p> : (
          <ul className="plain">{alerts.data.items.map((a) => <li key={a.id} style={{ opacity: a.read ? 0.6 : 1, marginBottom: 8 }}><Chip kind={SEV[a.severity]}>{a.severity}</Chip> <b>{a.title}</b> <span className="muted">{fmtWhen(a.created)}</span><br /><span className="muted">{a.detail}</span> {!a.read && <button type="button" className="btn" onClick={() => read(a.id)}>Mark read</button>}</li>)}</ul>)}
      </Card>
      <Card title="Competitors" hint="Compares public catalog numbers only: product count, median price, share in stock.">
        <form onSubmit={addComp} className="row" style={{ gap: 8, flexWrap: "wrap" }}>
          <input aria-label="Competitor store address" placeholder="https://their-store.com" value={url} onChange={(e) => setUrl(e.target.value)} />
          <label className="muted"><input type="checkbox" checked={consent} onChange={(e) => setConsent(e.target.checked)} /> This is a public store and I may compare its public catalog and prices.</label>
          <button className="btn primary" type="submit" disabled={!url || !consent}>Add</button>
        </form>
        {msg && <p className="muted" role="status">{msg}</p>}
        {comps.data?.items.map((c) => (
          <div key={c.id} style={{ marginTop: 12 }}>
            <h3 style={{ margin: 0 }}>{c.host} <Chip kind={c.last_status === "done" ? "good" : "neutral"}>{c.last_status}</Chip></h3>
            {c.note && <p className="muted">{c.note}</p>}
            {c.comparison && <table className="table"><thead><tr><th>Metric</th><th>You</th><th>{c.host}</th></tr></thead><tbody>{c.comparison.map((m) => <tr key={m.metric}><td>{m.label}</td><td>{fmt(m.yours, m.metric === "in_stock_share")}</td><td>{fmt(m.theirs, m.metric === "in_stock_share")}</td></tr>)}</tbody></table>}
            {c.caveat && <p className="muted">{c.caveat}</p>}
            <button type="button" className="btn" onClick={async () => { await call(session.token, `/v1/stores/${id}/competitors/${c.id}/refresh`, { method: "POST" }); setTimeout(comps.reload, 4000); }}>Read again</button>{" "}
            <button type="button" className="btn" onClick={async () => { await call(session.token, `/v1/stores/${id}/competitors/${c.id}`, { method: "DELETE" }); comps.reload(); }}>Remove</button>
          </div>))}
      </Card>
    </>
  );
}
