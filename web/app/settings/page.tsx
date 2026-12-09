"use client";
import { useState } from "react";
import { useSession } from "@/components/providers";
import { SERVER, call, fmtTokens, fmtWhen, useApi, type KeyCheck, type Usage } from "@/lib/api";
import { Card, PageHeader } from "@/components/ui";

export default function Settings() {
  const { session, signOut } = useSession();
  const usage = useApi<Usage>(session.token, "/v1/usage");
  const [key, setKey] = useState(""), [busy, setBusy] = useState(false), [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [checkMsg, setCheckMsg] = useState<{ ok: boolean; text: string } | null>(null);
  async function saveKey(e: React.FormEvent) {
    e.preventDefault(); setBusy(true); setMsg(null); setCheckMsg(null);
    try { await call(session.token, "/v1/settings/llm-key", { method: "PUT", body: { api_key: key.trim() } }); setKey(""); setMsg({ ok: true, text: "Key saved and accepted by Google. New audits use it." }); usage.reload(); }
    catch (err) { setMsg({ ok: false, text: (err as Error).message }); } finally { setBusy(false); }
  }
  async function removeKey() { setBusy(true); setMsg(null); setCheckMsg(null); try { await call(session.token, "/v1/settings/llm-key", { method: "DELETE" }); setMsg({ ok: true, text: "Key removed. The AI agent is off until you add one." }); usage.reload(); } catch (err) { setMsg({ ok: false, text: (err as Error).message }); } finally { setBusy(false); } }
  async function checkNow() {
    setBusy(true); setCheckMsg(null);
    try {
      const r = await call<KeyCheck>(session.token, "/v1/settings/llm-key/check", { method: "POST" });
      setCheckMsg(r.check.ok ? { ok: true, text: `Google accepted the key. Model ${r.check.model} takes up to ${r.check.input_token_limit?.toLocaleString() ?? "?"} input and ${r.check.output_token_limit?.toLocaleString() ?? "?"} output tokens per request.` } : { ok: false, text: r.check.reason ?? "Google did not accept the key." });
      usage.reload();
    } catch (err) { setCheckMsg({ ok: false, text: (err as Error).message }); } finally { setBusy(false); }
  }
  const u = usage.data;
  const status = !u ? "…" : u.state === "no_key" ? "No key. The AI agent is off, so suggestions come from the built-in checks" : u.state === "ok" ? "Active" : u.state === "limited" ? `Rate limited by Google. Retry after ${fmtWhen(u.retry_at)}` : u.state === "quota" ? `Daily quota used. Google resets it ${fmtWhen(u.retry_at)}` : "Google rejected the key. Replace it below";
  const meta = useApi<{ version: string; llm_configured: boolean }>(session.token, "/v1/meta");
  return (
    <>
      <PageHeader title="Settings" lede="Your account and how ConvertIQ is connected." />
      <Card title="Account"><ul className="plain"><li><b>Name</b> {session.name}</li><li><b>Email</b> {session.email}</li></ul><div className="row"><button className="btn" type="button" onClick={signOut}>Sign out</button></div></Card>
      <Card title="Gemini API key" hint="ConvertIQ's AI agent runs on Google Gemini. Paste your key from Google AI Studio and the agent writes your recommendations on your own Gemini quota.">
        <ul className="plain">
          <li><b>Status</b> {status}</li>
          {u?.has_key && <>
            <li><b>Key</b> ends in {u.key_last4}</li>
            <li><b>Model</b> {u.model}</li>
            <li><b>This month</b> {u.total_tokens.toLocaleString()} tokens ({u.prompt_tokens.toLocaleString()} in, {u.output_tokens.toLocaleString()} out) over {u.calls} calls</li>
            <li><b>Last call</b> {u.last_call ? `${fmtWhen(u.last_call)}, Google answered ${u.last_status}` : "None yet. Run an audit"}</li>
          </>}
        </ul>
        {u?.has_key && <div className="row"><button className="btn" type="button" disabled={busy} onClick={checkNow}>Check with Google now</button></div>}
        {checkMsg && <p role={checkMsg.ok ? "status" : "alert"} className={checkMsg.ok ? "ok-text" : "error-text"}>{checkMsg.text}</p>}
        <form className="form" onSubmit={saveKey}>
          <label>Gemini API key <span className="tag">Gemini only</span>
            <input type="password" value={key} onChange={(e) => setKey(e.target.value)} placeholder="AIza…" autoComplete="off" spellCheck={false} required pattern="AIza[0-9A-Za-z_\-]{35}" title="A Gemini API key from Google AI Studio, 39 characters starting with AIza" />
          </label>
          <p className="muted small">Only Gemini keys from <a href="https://aistudio.google.com/apikey" target="_blank" rel="noreferrer">Google AI Studio</a> work. They start with AIza. Keys from OpenAI, Anthropic or any other provider are not supported. The key is checked with Google, stored encrypted and never shown again, and it is used only to write your recommendations.</p>
          {msg && <p role={msg.ok ? "status" : "alert"} className={msg.ok ? "ok-text" : "error-text"}>{msg.text}</p>}
          <div className="row"><button className="btn primary" type="submit" disabled={busy || !/^AIza[0-9A-Za-z_-]{35}$/.test(key.trim())}>{busy ? "Please wait" : u?.has_key ? "Replace key" : "Save key"}</button>{u?.has_key && <button className="btn" type="button" disabled={busy} onClick={removeKey}>Remove key</button>}</div>
        </form>
        <p className="muted small">About remaining credit: Google does not let an API key read its remaining quota or billing balance. Everything above is measured from Google's own responses to calls made through ConvertIQ, and a limit or reset time shows only when Google reports one. Your full balance is in <a href="https://aistudio.google.com/usage" target="_blank" rel="noreferrer">Google AI Studio usage</a>.</p>
      </Card>
      <Card title="Service" hint="Read-only information about the backend this page talks to.">
        <ul className="plain"><li><b>API</b> <code>{SERVER}</code></li><li><b>Version</b> {meta.data?.version ?? "…"}</li></ul>
      </Card>
      <Card title="How your data is handled"><ul className="plain"><li>Audits read public pages only, one request at a time.</li><li>The snippet sends an anonymous visitor id and page, add-to-cart and purchase events. No names, emails or card data.</li><li>You can delete a store and all its data from its page at any time.</li></ul></Card>
    </>
  );
}
