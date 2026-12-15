"use client";
import Link from "next/link";
import { useSession } from "@/components/providers";
import { useApi, fmtWhen, type PortfolioT } from "@/lib/api";
import { Chip, EmptyViz, ErrorBox, ICONS, Loading } from "@/components/ui";

const MODS: [string, string][] = [["overall", "Overall"], ["catalog", "Catalog"], ["seo", "SEO"], ["conversion", "Conversion"], ["merch", "Merch"]];

export function CompareTable() {
  const { session } = useSession();
  const { data, error, loading, reload } = useApi<PortfolioT>(session.token, "/v1/portfolio");
  return (
    <>
      {error ? <ErrorBox message={error} onRetry={reload} /> : loading && !data ? <Loading what="Loading stores" /> : !data || data.stores.length === 0 ? <EmptyViz icon={ICONS.store} title="No stores yet" text="Add a store to see it here." href="/stores" cta="Add a store" /> : (
        <div className="panel" style={{ overflowX: "auto" }}>
          <table className="table"><thead><tr><th>Store</th>{MODS.map(([k, l]) => <th key={k}>{l}</th>)}<th>Open work</th><th>Alerts</th><th>Last read</th></tr></thead>
            <tbody>{data.stores.map((s) => (
              <tr key={s.id}><td><Link href={`/stores/${s.id}/opportunities`}>{s.name}</Link><br /><span className="muted">{s.platform}</span></td>
                {MODS.map(([k]) => <td key={k}>{s.scores[k] == null ? "–" : Math.round(s.scores[k] as number)}</td>)}
                <td>{s.open_opportunities}{s.top_opportunity && <><br /><span className="muted">{s.top_opportunity}</span></>}</td>
                <td>{s.unread_alerts ? <Link href={`/stores/${s.id}/monitor`}><Chip kind="high">{s.unread_alerts} new</Chip></Link> : "0"}</td>
                <td>{s.last_read ? fmtWhen(s.last_read) : "never"}</td></tr>))}</tbody></table>
        </div>)}
    </>
  );
}

import { useRouter } from "next/navigation";
import { useEffect } from "react";
/** The old address now lands on the Stores page, compare view. */
export default function Portfolio() { const r = useRouter(); useEffect(() => { r.replace("/stores?view=compare"); }, [r]); return null; }
