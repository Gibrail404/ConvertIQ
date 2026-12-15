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
  const brand = useApi<{ text: string }>(session.token, "/v1/brand-guidelines");
  const [voice, setVoice] = useState<string | null>(null), [voiceMsg, setVoiceMsg] = useState("");
  async function saveVoice() { try { await call(session.token, "/v1/brand-guidelines", { method: "PUT", body: { text: voice ?? brand.data?.text ?? "" } }); setVoiceMsg("Saved. New product descriptions follow it."); brand.reload(); } catch (err) { setVoiceMsg((err as Error).message); } }
  const u = usage.data;
  const status = !u ? "…" : u.state === "no_key" ? "No key. The AI agent is off, so suggestions come from the built-in checks" : u.state === "ok" ? "Active" : u.state === "limited" ? `Rate limited by Google. Retry after ${fmtWhen(u.retry_at)}` : u.state === "quota" ? `Daily quota used. Google resets it ${fmtWhen(u.retry_at)}` : "Google rejected the key. Replace it below";
  const meta = useApi<{ version: string; llm_configured: boolean }>(session.token, "/v1/meta");
  return (
    <>
      <PageHeader title="Settings" lede="Your account and how ConvertIQ is connected." />
      <Card title="Account"><ul className="plain"><li><b>Name</b> {session.name}</li><li><b>Email</b> {session.email}</li></ul><div className="row"><button className="btn" type="button" onClick={signOut}>Sign out</button></div></Card>
      <Card title="Brand guidelines" hint="A few lines about your voice. They are given to the AI that drafts product descriptions. Every check still applies: no invented facts, numbers or claims.">
        <textarea aria-label="Brand guidelines" rows={4} maxLength={1200} style={{ width: "100%" }} value={voice ?? brand.data?.text ?? ""} onChange={(e) => setVoice(e.target.value)} placeholder="Warm and plain. Short sentences. No exclamation marks." />
        <div className="row"><button type="button" className="btn primary" onClick={saveVoice}>Save</button>{voiceMsg && <span className="muted" role="status">{voiceMsg}</span>}</div>
      </Card>
      <Card title="Gemini API key" hint="The AI agent that writes your recommendations runs on your own key from Google AI Studio. Without a key it stays off and the built-in checks are used.">
        <dl className="keyfacts">
          <div><dt>Status</dt><dd className={`st-${u?.state ?? "none"}`}>{status}</dd></div>
          {u?.has_key && <>
            <div><dt>Key</dt><dd>Ends in {u.key_last4}</dd></div>
            <div><dt>Model</dt><dd>{u.model}</dd></div>
            <div><dt>This month</dt><dd>{u.total_tokens.toLocaleString()} tokens ({u.prompt_tokens.toLocaleString()} in, {u.output_tokens.toLocaleString()} out) over {u.calls} calls</dd></div>
            <div><dt>Last call</dt><dd>{u.last_call ? `${fmtWhen(u.last_call)}, Google answered ${u.last_status}` : "None yet. Run an audit."}</dd></div>
          </>}
        </dl>
        {u?.has_key && <div className="keyactions"><button className="btn" type="button" disabled={busy} onClick={checkNow}>Check with Google now</button></div>}
        {checkMsg && <p role={checkMsg.ok ? "status" : "alert"} className={checkMsg.ok ? "ok-text" : "error-text"}>{checkMsg.text}</p>}
        <form className="keyform" onSubmit={saveKey}>
          <label htmlFor="gemini-key">{u?.has_key ? "Replace with a new key" : "Paste your key"}</label>
          <input id="gemini-key" type="password" value={key} onChange={(e) => setKey(e.target.value)} placeholder="Key from Google AI Studio" autoComplete="off" spellCheck={false} />
          <p className="keyhelp">Get a free key at <a href="https://aistudio.google.com/apikey" target="_blank" rel="noreferrer">Google AI Studio</a>. Only Gemini keys work. Google checks the key when you save it. It is stored encrypted, never shown again, and used only to write your recommendations.</p>
          {msg && <p role={msg.ok ? "status" : "alert"} className={msg.ok ? "ok-text" : "error-text"}>{msg.text}</p>}
          <div className="keyactions"><button className="btn primary" type="submit" disabled={busy || key.trim().length < 20}>{busy ? "Please wait" : u?.has_key ? "Replace key" : "Save key"}</button>{u?.has_key && <button className="btn" type="button" disabled={busy} onClick={removeKey}>Remove key</button>}</div>
        </form>
        <p className="keyhelp keynote">Remaining credit: Google gives no way to read a key's balance, so it is not shown. The numbers above are what Google reported for calls made through ConvertIQ. For your full balance, open <a href="https://aistudio.google.com/usage" target="_blank" rel="noreferrer">Google AI Studio usage</a>.</p>
      </Card>
      <Card title="Service" hint="Read-only information about the backend this page talks to.">
        <ul className="plain"><li><b>API</b> <code>{SERVER}</code></li><li><b>Version</b> {meta.data?.version ?? "…"}</li></ul>
      </Card>
      <Card title="How your data is handled"><ul className="plain"><li>Audits read public pages only, one request at a time.</li><li>The snippet sends an anonymous visitor id and page, add-to-cart and purchase events. No names, emails or card data.</li><li>You can delete a store and all its data from its page at any time.</li></ul></Card>
    </>
  );
}
