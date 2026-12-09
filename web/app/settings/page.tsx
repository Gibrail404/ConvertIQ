"use client";
import { useState } from "react";
import { useSession } from "@/components/providers";
import { SERVER, call, useApi, type Usage } from "@/lib/api";
import { Card, PageHeader } from "@/components/ui";

export default function Settings() {
  const { session, signOut } = useSession();
  const usage = useApi<Usage>(session.token, "/v1/usage");
  const [key, setKey] = useState(""), [busy, setBusy] = useState(false), [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  async function saveKey(e: React.FormEvent) {
    e.preventDefault(); setBusy(true); setMsg(null);
    try { await call(session.token, "/v1/settings/llm-key", { method: "PUT", body: { api_key: key.trim() } }); setKey(""); setMsg({ ok: true, text: "Key saved. New audits now use your own key." }); usage.reload(); }
    catch (err) { setMsg({ ok: false, text: (err as Error).message }); } finally { setBusy(false); }
  }
  async function removeKey() { setBusy(true); setMsg(null); try { await call(session.token, "/v1/settings/llm-key", { method: "DELETE" }); setMsg({ ok: true, text: "Key removed. Audits use the shared allowance again." }); usage.reload(); } catch (err) { setMsg({ ok: false, text: (err as Error).message }); } finally { setBusy(false); } }
  const u = usage.data;
  const meta = useApi<{ version: string; llm_configured: boolean }>(session.token, "/v1/meta");
  return (
    <>
      <PageHeader title="Settings" lede="Your account and how ConvertIQ is connected." />
      <Card title="Account"><ul className="plain"><li><b>Name</b> {session.name}</li><li><b>Email</b> {session.email}</li></ul><div className="row"><button className="btn" type="button" onClick={signOut}>Sign out</button></div></Card>
      <Card title="AI agent key" hint="The AI agent writes the recommendations. By default it uses a shared allowance. Add your own Gemini key to run it without a limit from ConvertIQ.">
        <ul className="plain">
          <li><b>Now using</b> {u ? (u.mode === "own" ? `Your own key, ending ${u.key_last4}` : u.agent_available ? `Shared allowance: ${u.remaining} of ${u.limit} runs left, resets ${u.resets}` : "Nothing. The AI agent is off, so rule-based suggestions are used") : "…"}</li>
          {u?.mode === "own" && <li><b>Runs this month</b> {u.own_key_runs}. Google bills usage on your key, and ConvertIQ cannot see your remaining balance there. Check it in <a href="https://aistudio.google.com/usage" target="_blank" rel="noreferrer">Google AI Studio</a>.</li>}
        </ul>
        <form className="form" onSubmit={saveKey}>
          <label>Gemini API key<input type="password" value={key} onChange={(e) => setKey(e.target.value)} placeholder="AIza…" autoComplete="off" spellCheck={false} required minLength={20} maxLength={200} /></label>
          <p className="muted small">Get one free at <a href="https://aistudio.google.com/apikey" target="_blank" rel="noreferrer">Google AI Studio</a>. We check it with Google, store it encrypted, never show it again, and use it only to write your recommendations. Only a summary of your audit and the store pages it opens are sent.</p>
          {msg && <p role={msg.ok ? "status" : "alert"} className={msg.ok ? "ok-text" : "error-text"}>{msg.text}</p>}
          <div className="row"><button className="btn primary" type="submit" disabled={busy || key.trim().length < 20}>{busy ? "Please wait" : u?.mode === "own" ? "Replace key" : "Save key"}</button>{u?.mode === "own" && <button className="btn" type="button" disabled={busy} onClick={removeKey}>Remove key</button>}</div>
        </form>
      </Card>
      <Card title="Service" hint="Read-only information about the backend this page talks to.">
        <ul className="plain"><li><b>API</b> <code>{SERVER}</code></li><li><b>Version</b> {meta.data?.version ?? "…"}</li><li><b>AI explanations</b> {meta.data ? (meta.data.llm_configured ? "On (every number is checked against the statistics)" : "Off. Verdicts use fixed templates") : "…"}</li></ul>
      </Card>
      <Card title="How your data is handled"><ul className="plain"><li>Audits read public pages only, one request at a time.</li><li>The snippet sends an anonymous visitor id and page, add-to-cart and purchase events. No names, emails or card data.</li><li>You can delete a store and all its data from its page at any time.</li></ul></Card>
    </>
  );
}
