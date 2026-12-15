"use client";
import { createContext, useContext, useEffect, useState, type ReactNode } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { SIGNED_OUT_EVENT, STORAGE_KEY, authenticate, call, useApi, fmtTokens, fmtWhen, type Session, type Usage } from "@/lib/api";
import { ICONS, Icon, Logo } from "@/components/ui";
import { Palette } from "@/components/palette";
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
        <h1>See what costs your store sales. <span className="grad">Prove the fix.</span></h1>
        <p className="lede">Paste a store link. ConvertIQ scans it, ranks what to fix first, drafts the changes for you to approve, and checks they really went live.</p>
        <ul className="points">
          <li><Icon d={ICONS.store} /><span><b>Any store, no install.</b> Works on {PLATFORMS.length}+ platforms and custom-built shops. The first scan needs only the link.</span></li>
          <li><Icon d={ICONS.flask} /><span><b>Real A/B tests.</b> Add one line to your theme and run approved tests on your live store.</span></li>
          <li><Icon d={ICONS.check} /><span><b>No invented numbers.</b> Every figure comes from tested code. AI text is checked against the evidence before you see it.</span></li>
        </ul>
        <div className="plat-marquee" aria-label="Platforms we serve">
          <p className="plat-title">Works with</p>
          {[0, 1].map((row) => (
            <div key={row} className={`marq-row ${row ? "rev" : ""}`}>
              <div className="marq-track">{[0, 1].map((dup) => <ul key={dup} aria-hidden={dup === 1}>{(row ? [...MARQUEE].reverse() : MARQUEE).map((p) => <li key={p.name} className="plat-chip"><img src={`/platforms/${p.logo}.svg`} alt="" width={30} height={30} loading="lazy" />{p.name}</li>)}</ul>)}</div>
            </div>
          ))}
          <p className="plat-note">Detected from the page and the public catalog. Custom-built stores are scanned too.</p>
        </div>
      </section>
      <form className="card form auth-card" onSubmit={submit}>
        <h2>{signup ? "Create your account" : "Welcome back"}</h2>
        {signup && <label>Your name<input value={name} onChange={(e) => setName(e.target.value)} required maxLength={64} autoComplete="name" /></label>}
        <label>Email<input value={email} onChange={(e) => setEmail(e.target.value)} required type="email" autoComplete="email" /></label>
        <label>Password{signup && " (at least 8 characters)"}<input value={password} onChange={(e) => setPassword(e.target.value)} required type="password" minLength={signup ? 8 : undefined} maxLength={128} autoComplete={signup ? "new-password" : "current-password"} /></label>
        {error && <p role="alert" className="error-text">{error}</p>}
        <button className="btn primary" type="submit" disabled={busy}>{busy ? "Please wait" : signup ? "Create my account" : "Sign in"}</button>
        <p className="muted">{signup ? "Already have an account?" : "New here?"} <button type="button" className="linklike" onClick={() => { setMode(signup ? "login" : "signup"); setError(null); }}>{signup ? "Sign in" : "Create an account"}</button></p>
      </form>
    </div>
  );
}

const NAV: [string, string, string][] = [
  ["/dashboard", "Home", ICONS.grid],
  ["/stores", "Stores", ICONS.store],
  ["/experiments", "A/B tests", ICONS.flask],
  ["/recommendations", "Test ideas", ICONS.bulb],
  ["/settings", "Settings", ICONS.gear],
];

export function Providers({ children }: { children: ReactNode }) {
  const [session, setSession] = useState<Session | null>(null);
  const [ready, setReady] = useState(false);
  const path = usePathname();
  const [palette, setPalette] = useState(false);
  const [theme, setTheme] = useState<"dark" | "light">("dark");
  const save = (s: Session | null) => { setSession(s); try { s ? localStorage.setItem(STORAGE_KEY, JSON.stringify(s)) : localStorage.removeItem(STORAGE_KEY); } catch { /* storage unavailable */ } };
  useEffect(() => {
    try { const raw = localStorage.getItem(STORAGE_KEY); if (raw) setSession(JSON.parse(raw)); } catch { /* ignore */ }
    setReady(true);
    setTheme(document.documentElement.dataset.theme === "light" ? "light" : "dark");
    const key = (e: KeyboardEvent) => { if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") { e.preventDefault(); setPalette((o) => !o); } };
    window.addEventListener("keydown", key);
    const out = () => save(null);
    window.addEventListener(SIGNED_OUT_EVENT, out);
    return () => { window.removeEventListener(SIGNED_OUT_EVENT, out); window.removeEventListener("keydown", key); };
  }, []);
  if (path.startsWith("/share/")) return <>{children}</>;          // a shared tour is public and read-only
  if (!ready) return <div className="boot"><span className="spinner" aria-hidden="true" /></div>;
  if (!session) return <Welcome onSave={save} />;
  return (
    <Ctx.Provider value={{ session, signOut: () => { call(session.token, "/v1/auth/logout", { method: "POST" }).catch(() => undefined); save(null); } }}>
      <div className="app">
        <aside className="sidebar">
          <div className="brand-row"><Logo size={36} /><div><strong className="brand">ConvertIQ</strong><div className="brand-sub">Store growth, verified</div></div></div>
          <button type="button" className="search-btn" onClick={() => setPalette(true)} aria-label="Quick search"><Icon d="M11 4a7 7 0 100 14 7 7 0 000-14zM21 21l-4.3-4.3" /><span>Search</span><span className="kbd">Ctrl K</span></button>
          <nav aria-label="Main">
            <div className="nav-group">
              {NAV.map(([href, label, icon]) => (
                <Link key={href} href={href} className={path.startsWith(href) || (href === "/stores" && path.startsWith("/portfolio")) ? "active" : ""}>
                  <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d={icon} /></svg>
                  <span className="nav-text">{label}</span>
                </Link>))}
            </div>
          </nav>
          <CreditMeter token={session.token} path={path} />
          <div className="who"><span title={session.email}>{session.name}</span><button type="button" className="theme-btn" aria-label={theme === "dark" ? "Switch to light theme" : "Switch to dark theme"} onClick={() => { const t = theme === "dark" ? "light" : "dark"; setTheme(t); document.documentElement.dataset.theme = t; try { localStorage.setItem("convertiq-theme", t); } catch { /* ignore */ } }}><Icon d={theme === "dark" ? "M12 3v2M12 19v2M5 5l1.4 1.4M17.6 17.6L19 19M3 12h2M19 12h2M5 19l1.4-1.4M17.6 6.4L19 5M12 8a4 4 0 100 8 4 4 0 000-8z" : "M20 14a8 8 0 01-10-10 8 8 0 1010 10z"} /></button><button type="button" className="linklike" onClick={() => { call(session.token, "/v1/auth/logout", { method: "POST" }).catch(() => undefined); save(null); }}>Sign out</button></div>
        </aside>
        <main><div className="routebar" key={"r" + path} aria-hidden="true" /><div className="page" key={path.split("/").slice(0, 4).join("/")}>{children}</div></main>
        <Palette token={session.token} path={path} open={palette} onClose={() => setPalette(false)} />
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
