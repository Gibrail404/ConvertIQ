"use client";
import { createContext, useContext, useEffect, useState, type ReactNode } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { SIGNED_OUT_EVENT, STORAGE_KEY, authenticate, call, useApi, fmtTokens, fmtWhen, type Session, type Usage } from "@/lib/api";
import { ICONS, Icon, Logo } from "@/components/ui";
import { PLATFORMS } from "@/lib/platforms";

const MARQUEE = PLATFORMS.filter((p) => p.logo);

const Ctx = createContext<{ session: Session; signOut: () => void } | null>(null);
export function useSession() { const v = useContext(Ctx); if (!v) throw new Error("outside provider"); return v; }

function Welcome({ onSave }: { onSave: (s: Session) => void }) {
  const [mode, setMode] = useState<"login" | "signup">("signup");
  const [email, setEmail] = useState(""); const [password, setPassword] = useState(""); const [name, setName] = useState("");
  const [error, setError] = useState<string | null>(null); const [busy, setBusy] = useState(false);
  const signup = mode === "signup";
  async function submit(e: React.FormEvent) {
    e.preventDefault(); setBusy(true); setError(null);
    try { onSave(await authenticate(mode, { email: email.trim(), password, ...(signup ? { name: name.trim() } : {}) })); }
    catch (err) { setError((err as Error).message); } finally { setBusy(false); }
  }
  return (
    <div className="welcome">
      <section className="hero">
        <div className="brand-row"><Logo size={44} /><strong className="brand big">ConvertIQ</strong></div>
        <h1>Find what is costing your store sales, then prove the fix.</h1>
        <p className="lede">Paste any store link. ConvertIQ reads it, finds the problems that hurt conversion, and lets you test fixes with honest statistics.</p>
        <ul className="points">
          <li><Icon d={ICONS.store} /><span><b>Works on any store.</b> {PLATFORMS.length}+ platforms named, and custom-built stores too, with no install for the first audit.</span></li>
          <li><Icon d={ICONS.flask} /><span><b>Real A/B tests.</b> One snippet runs approved tests on your live store.</span></li>
          <li><Icon d={ICONS.check} /><span><b>No made-up numbers.</b> Every figure comes from tested code, and AI text is checked against it.</span></li>
        </ul>
        <div className="plat-marquee" aria-label="Platforms we serve">
          <p className="plat-title">Platforms we serve</p>
          {[0, 1].map((row) => (
            <div key={row} className={`marq-row ${row ? "rev" : ""}`}>
              <div className="marq-track">{[0, 1].map((dup) => <ul key={dup} aria-hidden={dup === 1}>{(row ? [...MARQUEE].reverse() : MARQUEE).map((p) => <li key={p.name} className="plat-chip"><img src={`/platforms/${p.logo}.svg`} alt="" width={30} height={30} loading="lazy" />{p.name}</li>)}</ul>)}</div>
            </div>
          ))}
          <p className="plat-note">Detected from the page and the public catalog. A store built from scratch is audited too.</p>
        </div>
      </section>
      <form className="card form auth-card" onSubmit={submit}>
        <h2>{signup ? "Create your account" : "Welcome back"}</h2>
        {signup && <label>Your name<input value={name} onChange={(e) => setName(e.target.value)} required maxLength={64} autoComplete="name" /></label>}
        <label>Email<input value={email} onChange={(e) => setEmail(e.target.value)} required type="email" autoComplete="email" /></label>
        <label>Password{signup && " (at least 8 characters)"}<input value={password} onChange={(e) => setPassword(e.target.value)} required type="password" minLength={signup ? 8 : undefined} maxLength={128} autoComplete={signup ? "new-password" : "current-password"} /></label>
        {error && <p role="alert" className="error-text">{error}</p>}
        <button className="btn primary" type="submit" disabled={busy}>{busy ? "Please wait" : signup ? "Create account" : "Sign in"}</button>
        <p className="muted">{signup ? "Already have an account?" : "New here?"} <button type="button" className="linklike" onClick={() => { setMode(signup ? "login" : "signup"); setError(null); }}>{signup ? "Sign in" : "Create an account"}</button></p>
      </form>
    </div>
  );
}

const NAV: [string, string, string, string][] = [
  ["/dashboard", "Dashboard", "Numbers at a glance", ICONS.grid],
  ["/stores", "Stores", "Add a store, run an audit", ICONS.store],
  ["/portfolio", "All stores", "Scores and alerts side by side", ICONS.grid],
  ["/experiments", "Experiments", "A/B tests and verdicts", ICONS.flask],
  ["/recommendations", "Recommendations", "Suggested tests to approve", ICONS.bulb],
  ["/settings", "Settings", "Account and install help", ICONS.gear],
];

export function Providers({ children }: { children: ReactNode }) {
  const [session, setSession] = useState<Session | null>(null);
  const [ready, setReady] = useState(false);
  const path = usePathname();
  const save = (s: Session | null) => { setSession(s); try { s ? localStorage.setItem(STORAGE_KEY, JSON.stringify(s)) : localStorage.removeItem(STORAGE_KEY); } catch { /* storage unavailable */ } };
  useEffect(() => {
    try { const raw = localStorage.getItem(STORAGE_KEY); if (raw) setSession(JSON.parse(raw)); } catch { /* ignore */ }
    setReady(true);
    const out = () => save(null);
    window.addEventListener(SIGNED_OUT_EVENT, out);
    return () => window.removeEventListener(SIGNED_OUT_EVENT, out);
  }, []);
  if (!ready) return <div className="boot"><span className="spinner" aria-hidden="true" /></div>;
  if (!session) return <Welcome onSave={save} />;
  return (
    <Ctx.Provider value={{ session, signOut: () => { call(session.token, "/v1/auth/logout", { method: "POST" }).catch(() => undefined); save(null); } }}>
      <div className="app">
        <aside className="sidebar">
          <div className="brand-row"><Logo size={36} /><div><strong className="brand">ConvertIQ</strong><div className="brand-sub">Conversion intelligence</div></div></div>
          <nav aria-label="Main">
            <div className="nav-group">
              {NAV.map(([href, label, hint, icon]) => (
                <Link key={href} href={href} className={path.startsWith(href) ? "active" : ""}>
                  <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d={icon} /></svg>
                  <span className="nav-text">{label}<span className="nav-hint" aria-hidden="true">{hint}</span></span>
                </Link>))}
            </div>
          </nav>
          <CreditMeter token={session.token} path={path} />
          <div className="who"><span title={session.email}>{session.name}</span><button type="button" className="linklike" onClick={() => { call(session.token, "/v1/auth/logout", { method: "POST" }).catch(() => undefined); save(null); }}>Sign out</button></div>
        </aside>
        <main>{children}</main>
      </div>
    </Ctx.Provider>
  );
}

/** Small ring in the sidebar. Everything shown is measured: tokens come from Google's own responses, and limits are only shown when Google reported one. */
function CreditMeter({ token, path }: { token: string; path: string }) {
  const { data: u } = useApi<Usage>(token, `/v1/usage?p=${encodeURIComponent(path)}`, { pollMs: 30000 });
  if (!u) return null;
  const level = { no_key: "off", ok: "ok", limited: "yellow", quota: "red", invalid: "red" }[u.state];
  const color = { ok: "#34d3b4", yellow: "#f5b942", red: "#ef5b5b", off: "#8a96ad" }[level];
  const C = 2 * Math.PI * 14, center = u.state === "no_key" ? "+" : u.state === "ok" ? fmtTokens(u.total_tokens) : "!";
  return (
    <Link href="/settings" className={`credit ${level}`} title={u.has_key ? "Real usage of your Gemini key through ConvertIQ, as reported by Google. Click for details." : "Add your Gemini API key to turn on the AI agent."}>
      <svg viewBox="0 0 36 36" width="40" height="40" aria-hidden="true"><circle cx="18" cy="18" r="14" fill="none" stroke={color} strokeWidth="4" strokeLinecap="round" strokeDasharray={u.state === "no_key" ? "3 5" : undefined} opacity={u.state === "ok" ? 0.9 : 1} /><text x="18" y="21.5" textAnchor="middle" fontSize={center.length > 3 ? 8.5 : 10.5} fontWeight="700" fill={color}>{center}</text></svg>
      <span className="credit-text">
        <b>{u.has_key ? "Gemini key" : "Add your Gemini key"}</b>
        <small>{u.has_key ? `${fmtTokens(u.total_tokens)} tokens this month, ${u.calls} calls` : "The AI agent is off"}</small>
        {u.state === "limited" && <em className="credit-warn y">Rate limited, retry after {new Date(u.retry_at ?? "").toLocaleTimeString(undefined, { timeStyle: "short" })}</em>}
        {u.state === "quota" && <em className="credit-warn r">Daily quota used, resets {fmtWhen(u.retry_at)}</em>}
        {u.state === "invalid" && <em className="credit-warn r">Google rejected the key</em>}
      </span>
    </Link>
  );
}
