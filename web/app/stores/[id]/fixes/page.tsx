"use client";
import { use, useState } from "react";
import Link from "next/link";
import { useSession } from "@/components/providers";
import { call, useApi, type FixList, type FixT } from "@/lib/api";
import { Chip, EmptyViz, ErrorBox, ICONS, Loading, PageHeader } from "@/components/ui";

const TABS: [string, string][] = [["draft", "Drafts"], ["approved", "Approved"], ["applied", "Applied"], ["verified", "Verified"], ["failed", "Not found"]];
const RESULT: Record<string, string> = { verified: "Verified: the change is live", not_found: "Not found: the page does not show the change yet", regressed: "Regressed: the change was there and is now gone", unreachable: "Could not read the page, so nothing is concluded" };

function Row({ f, token, id, reload }: { f: FixT; token: string; id: string; reload: () => void }) {
  const [busy, setBusy] = useState(false), [text, setText] = useState(f.proposed.text), [err, setErr] = useState("");
  const url = `/v1/stores/${id}/fixes/${f.id}`;
  async function act(path: string, body?: unknown) { setBusy(true); setErr(""); try { await call(token, url + path, { method: "POST", body }); reload(); } catch (e) { setErr(e instanceof Error ? e.message : "Failed"); } finally { setBusy(false); } }
  const cur = typeof f.current.text === "string" ? f.current.text : JSON.stringify(f.current);
  const last = f.verifications?.[f.verifications.length - 1];
  return (
    <article className="card" style={{ marginBottom: 12 }}>
      <h3 style={{ margin: 0 }}>{f.field}</h3>
      <p className="muted"><a href={f.entity_ref} target="_blank" rel="noreferrer">{f.entity_ref.replace(/^https?:\/\/[^/]+/, "")}</a> · <Chip kind="neutral">{f.status === "needs_ai" ? "needs the AI" : f.source === "ai" ? "AI draft, checked" : f.source === "edited" ? "edited by you" : "built from catalog data"}</Chip></p>
      <p className="muted">Now: {cur || "(empty)"}</p>
      {f.status === "needs_ai" ? <p className="muted">{f.note}</p> : f.status === "draft" ? <textarea aria-label="Proposed text" rows={f.kind === "structured_data" ? 5 : 3} value={text} onChange={(e) => setText(e.target.value)} style={{ width: "100%" }} /> : <pre className="plain" style={{ whiteSpace: "pre-wrap" }}>{f.proposed.text}</pre>}
      {f.status !== "needs_ai" && f.note && <p className="muted">{f.note}</p>}
      <p className="muted">Where to change it: {f.proposed.where}</p>
      {last && <p><Chip kind={last.result === "verified" ? "good" : last.result === "unreachable" ? "neutral" : "high"}>{last.result}</Chip> {RESULT[last.result]}</p>}
      {err && <p role="alert" style={{ color: "var(--bad, #b42318)" }}>{err}</p>}
      <div className="row" style={{ marginTop: 8 }}>
        {f.status === "draft" && <><button type="button" className="btn" disabled={busy || text === f.proposed.text} onClick={() => act("/edit", { text })}>Save edit</button><button type="button" className="btn primary" disabled={busy || text !== f.proposed.text} onClick={() => act("/status", { status: "approved" })}>Approve</button></>}
        {f.status === "approved" && <button type="button" className="btn primary" disabled={busy} onClick={() => act("/status", { status: "applied" })}>I made this change</button>}
        {(f.status === "applied" || f.status === "failed" || f.status === "verified") && <button type="button" className="btn primary" disabled={busy} onClick={() => act("/verify")}>{f.status === "applied" ? "Check the page" : "Check again"}</button>}
        {f.status !== "verified" && <button type="button" className="btn" disabled={busy} onClick={() => act("/status", { status: "rejected" })}>Discard</button>}
      </div>
    </article>
  );
}

export default function FixesPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const { session } = useSession();
  const [tab, setTab] = useState("draft"), [busy, setBusy] = useState(false), [msg, setMsg] = useState("");
  const { data, error, loading, reload } = useApi<FixList>(session.token, `/v1/stores/${id}/fixes`);
  async function generate() {
    setBusy(true); setMsg("");
    try { const r = await call<{ created: number }>(session.token, `/v1/stores/${id}/fixes/generate`, { method: "POST", body: { limit: 25 } }); setMsg(r.created ? `${r.created} drafts created.` : "No new drafts: everything found already has one."); reload(); } catch (e) { setMsg(e instanceof Error ? e.message : "Failed"); } finally { setBusy(false); }
  }
  const items = (data?.items ?? []).filter((f) => (tab === "draft" ? f.status === "draft" || f.status === "needs_ai" : f.status === tab));
  const approved = data?.counts?.approved ?? 0;
  return (
    <>
      <PageHeader title="Fixes" lede={<>ConvertIQ drafts the change; you review, edit and approve it, make it in your store, and ConvertIQ checks the page. It never changes your store. <Link href={`/stores/${id}/opportunities`}>Opportunities</Link></>} />
      <div className="row" style={{ marginBottom: 12 }}>
        <button type="button" className="btn primary" disabled={busy} onClick={generate}>{busy ? "Drafting…" : "Draft fixes"}</button>
        {approved > 0 && <a className="btn" href="#" onClick={async (e) => { e.preventDefault(); const r = await fetch(`${process.env.NEXT_PUBLIC_API_URL ?? ""}/v1/stores/${id}/fixes/export.csv`, { headers: { authorization: `Bearer ${session.token}` } }); const u = URL.createObjectURL(await r.blob()); const a = document.createElement("a"); a.href = u; a.download = "convertiq-fixes.csv"; a.click(); URL.revokeObjectURL(u); }}>Export approved ({approved}) as CSV</a>}
        {msg && <span className="muted">{msg}</span>}
      </div>
      <div className="tabs" role="tablist">{TABS.map(([k, l]) => <button key={k} type="button" role="tab" aria-selected={tab === k} className={tab === k ? "on" : ""} onClick={() => setTab(k)}>{l}{data?.counts?.[k] ? ` (${data.counts[k]})` : ""}</button>)}</div>
      {error ? <ErrorBox message={error} onRetry={reload} /> : loading && !data ? <Loading what="Loading fixes" /> : items.length === 0 ? (
        <EmptyViz icon={ICONS.bulb} title="Nothing here yet" text={tab === "draft" ? "Press Draft fixes to prepare titles, descriptions, canonical links and structured data from what ConvertIQ found." : "Fixes move here as you approve, apply and verify them."} href={`/stores/${id}/opportunities`} cta="See opportunities" />
      ) : items.map((f) => <Row key={f.id + f.status + f.proposed.text} f={f} token={session.token} id={id} reload={reload} />)}
    </>
  );
}
