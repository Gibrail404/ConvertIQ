"use client";
import { use } from "react";
import Link from "next/link";
import { useSession } from "@/components/providers";
import { call, fmtWhen, useApi, type SignalRow, type SignalsT } from "@/lib/api";
import { Photo } from "@/components/anatomy";
import { EmptyViz, ErrorBox, ICONS, Loading, PageHeader } from "@/components/ui";

const KINDS: { key: keyof NonNullable<SignalsT["counts"]>; label: string; tone: string; note: string }[] = [
  { key: "sold_out", label: "Sold out", tone: "warn", note: "In stock before, sold out now. Could mean it is selling well, or that stock ran out." },
  { key: "back_in_stock", label: "Back in stock", tone: "good", note: "Sold out before, available now." },
  { key: "price_down", label: "Price cut", tone: "good", note: "Price is lower than the last read." },
  { key: "price_up", label: "Price up", tone: "warn", note: "Price is higher than the last read." },
  { key: "new", label: "New products", tone: "open", note: "Not in the last read." },
  { key: "removed", label: "Removed", tone: "neutral", note: "In the last read, gone now." },
];

const money = (v: number | null | undefined, c: string | null) => { if (v == null) return ""; try { return new Intl.NumberFormat(undefined, { style: "currency", currency: c || "USD", maximumFractionDigits: 2 }).format(v); } catch { return String(v); } };

function Spark({ values, label, fmt }: { values: (number | null)[]; label: string; fmt: (v: number) => string }) {
  const pts = values.filter((v): v is number => v != null);
  if (pts.length < 2) return <div className="sig-spark"><span className="muted small">{label}</span><b>{pts.length ? fmt(pts[0]) : "–"}</b></div>;
  const lo = Math.min(...pts), hi = Math.max(...pts), r = hi - lo || 1;
  const d = pts.map((v, i) => `${i ? "L" : "M"}${(i / (pts.length - 1)) * 100} ${28 - ((v - lo) / r) * 24}`).join(" ");
  return <div className="sig-spark"><span className="muted small">{label}</span><b>{fmt(pts[pts.length - 1])}</b><svg viewBox="0 0 100 30" preserveAspectRatio="none" aria-hidden="true"><path d={d} vectorEffect="non-scaling-stroke" /></svg></div>;
}

function Tile({ r, kind }: { r: SignalRow; kind: string }) {
  const sub = kind.startsWith("price") ? `${money(r.was, r.currency)} → ${money(r.now, r.currency)}` : money(r.price, r.currency);
  return <a className="mini-card" href={r.url} target="_blank" rel="noreferrer"><div className="mini-img"><Photo src={r.image} alt="" /></div><span className="mini-title">{r.title}</span><span className="muted small">{sub}</span></a>;
}

export default function SignalsPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const { session } = useSession();
  const { data, error, loading, reload } = useApi<SignalsT>(session.token, `/v1/stores/${id}/signals`);
  async function rescan() { await call(session.token, `/v1/stores/${id}/crawl`, { method: "POST" }); reload(); }
  if (error) return <ErrorBox message={error} onRetry={reload} />;
  if (loading && !data) return <Loading what="Loading" />;
  const d = data!;
  return (
    <>
      <PageHeader title="Signals" lede="What changed on your public site between two reads. These are observed facts, not visits or sales."
        action={<button type="button" className="btn primary" onClick={rescan}>Read the store again</button>} />
      {!d.has_data ? (
        <EmptyViz icon={ICONS.pulse} title={d.reads === 0 ? "No read yet" : "One read so far"} text="Signals compare two reads of your store. Read it again later, or turn on a weekly read in Monitoring, and the changes show up here." cta="Read the store again" onClick={rescan} />
      ) : (
        <>
          <p className="muted small">Compared {fmtWhen(d.since!)} with {fmtWhen(d.until!)}, {d.compared} products in both.{!d.complete && " One of the reads stopped at its time limit, so new and removed products are not reported."}</p>
          <div className="sig-tiles">{KINDS.map((k) => <div key={k.key} className={`sig-tile ${k.tone}`}><b>{d.counts![k.key]}</b><span>{k.label}</span></div>)}</div>
          <section className="card sig-trend"><Spark label="Products" values={d.trend.map((t) => t.products)} fmt={(v) => String(v)} /><Spark label="In stock" values={d.trend.map((t) => t.in_stock_share)} fmt={(v) => `${Math.round(v * 100)}%`} /><Spark label="Median price" values={d.trend.map((t) => t.price_median)} fmt={(v) => v.toLocaleString(undefined, { maximumFractionDigits: 0 })} /></section>
          {KINDS.filter((k) => (d.counts![k.key] ?? 0) > 0).map((k) => (
            <section key={k.key} className="card"><h3>{k.label} <span className="muted small">({d.counts![k.key]})</span></h3><p className="muted small">{k.note}</p>
              <div className="mini-grid">{(d.items![k.key] ?? []).map((r) => <Tile key={r.url} r={r} kind={k.key} />)}</div>
              {d.counts![k.key] > (d.items![k.key] ?? []).length && <p className="muted small">Showing the first {(d.items![k.key] ?? []).length}.</p>}</section>))}
          <p className="disclaimer">Signals come from public pages read politely. A sold-out item is a hint about demand or supply, not a sales number. For real visits and sales, <Link href={`/stores/${id}/setup`}>set up tracking</Link>.</p>
        </>)}
    </>
  );
}
