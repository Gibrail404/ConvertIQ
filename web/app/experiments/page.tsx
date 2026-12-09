"use client";
import Link from "next/link";
import { useSession } from "@/components/providers";
import { BrandFilter, inBrand, useBrandFilter } from "@/components/brand-filter";
import { useApi, type Experiment } from "@/lib/api";
import { Chip, DECISION, EmptyViz, ErrorBox, ICONS, Loading, PageHeader, fmtPct } from "@/components/ui";

export default function Experiments() {
  const { session } = useSession();
  const { data, error, loading, reload } = useApi<Experiment[]>(session.token, "/v1/experiments", { pollMs: 10000, poll: (d) => d.some((e) => e.status === "running") });
  const [brand, setBrand] = useBrandFilter();
  const shown = (data ?? []).filter((e) => inBrand(e, brand, data ?? []));
  return (
    <>
      <PageHeader title="Experiments" lede="Every A/B test across your stores, with the verdict from the referee: ship, keep running, stop, or invalid." action={<BrandFilter items={data ?? []} value={brand} onChange={setBrand} />} />
      {loading && !data ? <Loading what="Loading experiments" /> : error ? <ErrorBox message={error} onRetry={reload} /> : !data || data.length === 0 ? (
        <section className="panel"><EmptyViz icon={ICONS.flask} title="No experiments yet" text="Approve a suggested test, or create your own from a store page." href="/recommendations" cta="See suggestions" /></section>
      ) : (
        <section className="panel"><div className="table-wrap"><table className="etable">
          <thead><tr><th>Experiment</th><th>Store</th><th>Status</th><th>Visitors</th><th>Control</th><th>Variant</th><th>Verdict</th></tr></thead>
          <tbody>{shown.map((e) => (
            <tr key={e.id}>
              <td><Link href={`/experiments/${e.id}`}>{e.name}</Link></td><td>{e.store_name}</td>
              <td><Chip kind={e.status === "running" ? "open" : e.status === "draft" ? "neutral" : "done"}>{e.status}</Chip></td>
              <td>{e.visitors.control + e.visitors.variant}</td>
              <td>{e.visitors.control ? fmtPct(e.conversions.control / e.visitors.control) : "–"}</td><td>{e.visitors.variant ? fmtPct(e.conversions.variant / e.visitors.variant) : "–"}</td>
              <td>{e.verdict ? <Chip kind={DECISION[e.verdict.decision]?.kind ?? "neutral"}>{DECISION[e.verdict.decision]?.label}</Chip> : <span className="muted">Not started</span>}</td>
            </tr>))}</tbody></table></div></section>)}
    </>
  );
}
