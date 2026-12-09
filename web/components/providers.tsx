"use client";
import { createContext, useContext, useEffect, useState, type ReactNode } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { SIGNED_OUT_EVENT, STORAGE_KEY, authenticate, call, useApi, type Session, type Usage } from "@/lib/api";
import { ICONS, Icon, Logo } from "@/components/ui";
import { PLATFORMS, type Platform } from "@/lib/platforms";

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
          <li><Icon d={ICONS.store} /><span><b>Works on any store.</b> {PLATFORMS.length - 1}+ platforms named, and any custom-built store, with no install for the first audit.</span></li>
          <li><Icon d={ICONS.flask} /><span><b>Real A/B tests.</b> One snippet runs approved tests on your live store.</span></li>
          <li><Icon d={ICONS.check} /><span><b>No made-up numbers.</b> Every figure comes from tested code, and AI text is checked against it.</span></li>
        </ul>
        <div className="plat-marquee" aria-label="Platforms we serve">
          <p className="plat-title">Platforms we serve</p>
          {[0, 1].map((row) => (
            <div key={row} className={`marq-row ${row ? "rev" : ""}`}>
              <div className="marq-track">{[0, 1].map((dup) => <ul key={dup} aria-hidden={dup === 1}>{(row ? [...PLATFORMS].reverse() : PLATFORMS).map((p) => <li key={p.name} className="plat-chip"><PlatMark p={p} />{p.name}</li>)}</ul>)}</div>
            </div>
          ))}
          <p className="plat-note">Detected from the page and the public catalog. If a store is built from scratch, we say so, and still audit it.</p>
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

function PlatMark({ p }: { p: Platform }) {
  return p.icon
    ? <svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true" style={{ fill: p.color }}><path d={p.icon.path} /></svg>
    : <i className="plat-mono" style={{ background: p.color }} aria-hidden="true">{p.name.replace(/[^A-Za-z]/g, "").slice(0, 1).toUpperCase()}</i>;
}

/** Small ring in the sidebar: AI agent runs left this month (or "own key"). Turns yellow when low and red when almost out or out. */
function CreditMeter({ token, path }: { token: string; path: string }) {
  const { data: u } = useApi<Usage>(token, `/v1/usage?p=${encodeURIComponent(path)}`, { pollMs: 60000 });
  if (!u) return null;
  const own = u.mode === "own", frac = own ? 1 : u.limit ? u.remaining / u.limit : 0;
  const level = own ? "ok" : !u.agent_available ? "off" : u.remaining === 0 || frac <= 0.1 ? "red" : frac <= 0.3 ? "yellow" : "ok";
  const color = { ok: "#34d3b4", yellow: "#f5b942", red: "#ef5b5b", off: "#8a96ad" }[level];
  const C = 2 * Math.PI * 14;
  return (
    <Link href="/settings" className={`credit ${level}`} title={own ? "Using your own Gemini key. Google bills that key, not ConvertIQ." : `AI agent runs left this month. Resets ${u.resets}.`}>
      <svg viewBox="0 0 36 36" width="38" height="38" aria-hidden="true"><circle cx="18" cy="18" r="14" fill="none" stroke="rgba(255,255,255,.12)" strokeWidth="4" /><circle cx="18" cy="18" r="14" fill="none" stroke={color} strokeWidth="4" strokeLinecap="round" strokeDasharray={C} strokeDashoffset={C * (1 - frac)} transform="rotate(-90 18 18)" /><text x="18" y="22" textAnchor="middle" fontSize="11" fontWeight="700" fill={color}>{own ? "\u221e" : u.remaining}</text></svg>
      <span className="credit-text">
        <b>{own ? "Own API key" : u.agent_available ? `${u.remaining} of ${u.limit} runs left` : "AI agent is off"}</b>
        <small>{own ? `ends ${u.key_last4 ?? ""}, ${u.own_key_runs} runs this month` : "AI agent runs this month"}</small>
        {level === "yellow" && <em className="credit-warn y">Running low</em>}
        {level === "red" && <em className="credit-warn r">{u.remaining === 0 ? "Out of runs. Add your key" : "Almost out"}</em>}
      </span>
    </Link>
  );
}
