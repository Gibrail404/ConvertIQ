"use client";
import { useSession } from "@/components/providers";
import { SERVER, type RuleDoc } from "@/lib/api";
import { useEffect, useState } from "react";
import { Chip, ErrorBox, Loading, PageHeader } from "@/components/ui";

export default function RulesPage() {
  useSession();
  const [d, setD] = useState<{ rules: RuleDoc[]; score_formula: string } | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => { fetch(SERVER + "/v1/rules").then((r) => r.json()).then(setD).catch(() => setErr("Cannot load the rules.")); }, []);
  if (err) return <><PageHeader title="Rules" lede="" /><ErrorBox message={err} /></>;
  if (!d) return <><PageHeader title="Rules" lede="" /><Loading what="Loading rules" /></>;
  return (
    <>
      <PageHeader title="How scores work" lede={d.score_formula} />
      {["catalog", "seo", "conversion", "merch"].map((m) => (
        <section key={m} className="card" style={{ marginBottom: 14 }}><h3 style={{ textTransform: "capitalize" }}>{m}</h3>
          <div className="table-wrap"><table className="table"><thead><tr><th>Rule</th><th>Why it matters</th><th className="num">Weight</th><th>Severity</th><th className="num">Version</th></tr></thead><tbody>
            {d.rules.filter((r) => r.module === m).map((r) => <tr key={r.id}><td><strong>{r.title}</strong><div className="muted"><code>{r.id}</code></div></td><td>{r.why}</td><td className="num">{r.weight}</td><td><Chip kind={r.severity === "high" ? "high" : r.severity === "medium" ? "warn" : "neutral"}>{r.severity}</Chip></td><td className="num">{r.version}</td></tr>)}</tbody></table></div></section>))}
    </>
  );
}
