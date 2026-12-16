"use client";
import { createContext, use, useContext, useEffect, useRef, useState, type ReactNode } from "react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useSession } from "@/components/providers";
import { call, prefetch, useApi, type AlertList, type CrawlRunT, type Store } from "@/lib/api";
import { BrandMark, PlatformBadge } from "@/components/ui";
import { STORE_TABS } from "@/lib/nav";
import { ScanStage } from "@/components/scan-stage";
import { AskDock } from "@/components/ask";
import { VoicePopup } from "@/components/voice-popup";
import { DEFAULT_PREFS, loadPrefs, type VoicePrefs } from "@/lib/voice";

const TAB_DATA: Record<string, (id: string) => string> = {   // the main call each tab makes, warmed on hover
  "/opportunities": (id) => `/v1/stores/${id}/opportunities?view=recommended`, "/fixes": (id) => `/v1/stores/${id}/fixes`, "/health": (id) => `/v1/stores/${id}/overview`,
  "/merch": (id) => `/v1/stores/${id}/merchandising`, "/monitor": (id) => `/v1/stores/${id}/schedule`, "/tests": (id) => `/v1/stores/${id}/experiments`, "/catalog": (id) => `/v1/stores/${id}/collections`,
};
const ScanCtx = createContext<{ scan: () => Promise<void>; scanning: boolean }>({ scan: async () => undefined, scanning: false });
/** Starts one scan: the conversion audit and the full catalog read together. */
export const useScan = () => useContext(ScanCtx);

export default function StoreLayout({ children, params }: { children: ReactNode; params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const { session } = useSession();
  const path = usePathname();
  const router = useRouter();
  const usage = useApi<{ has_key?: boolean }>(session.token, "/v1/usage");
  const store = useApi<Store>(session.token, `/v1/stores/${id}`, { pollMs: 3000, poll: (s) => s.audit?.status === "running" });
  const crawl = useApi<{ run: CrawlRunT | null }>(session.token, `/v1/stores/${id}/crawl`, { pollMs: 2500, poll: (d) => d.run?.status === "queued" || d.run?.status === "running" });
  const alerts = useApi<AlertList>(session.token, `/v1/alerts?store_id=${id}&unread=true`);
  const [starting, setStarting] = useState(false);
  const st = store.data;
  const scanning = starting || st?.audit?.status === "running" || crawl.data?.run?.status === "queued" || crawl.data?.run?.status === "running";
  async function scan() {
    setStarting(true);
    try {
      await Promise.allSettled([call(session.token, `/v1/stores/${id}/audit`, { method: "POST" }), call(session.token, `/v1/stores/${id}/crawl`, { method: "POST" })]);
      store.reload(); crawl.reload();
    } finally { setStarting(false); }
  }
  const [askOpen, setAskOpen] = useState(false), [pop, setPop] = useState<null | "tour" | "ask">(null), [prefs, setPrefs] = useState<VoicePrefs>(DEFAULT_PREFS);
  useEffect(() => { setPrefs(loadPrefs()); }, [askOpen, pop]);
  useEffect(() => { const k = (e: KeyboardEvent) => { const t = e.target as HTMLElement | null; if (e.key === "/" && !e.metaKey && !e.ctrlKey && t && !/^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName) && !t.isContentEditable) { e.preventDefault(); setAskOpen(true); } }; window.addEventListener("keydown", k); return () => window.removeEventListener("keydown", k); }, []);
  const was = useRef(false);
  const [finished, setFinished] = useState(false);
  useEffect(() => {
    if (was.current && !scanning) {
      setFinished(true);
      const run = crawl.data?.run;      // a scan the owner just watched finish opens the spoken briefing by itself, once per scan
      if (run && (run.status === "done" || run.status === "partial") && !path.endsWith("/tour") && typeof window !== "undefined" && !sessionStorage.getItem("tour-auto-" + run.id)) {
        sessionStorage.setItem("tour-auto-" + run.id, "1");
        router.push(`/stores/${id}/tour`);
      }
      const t = setTimeout(() => setFinished(false), 9000); return () => clearTimeout(t);
    }
    was.current = scanning;
  }, [scanning]);   // eslint-disable-line react-hooks/exhaustive-deps
  const score = st?.audit?.score ?? null;
  const tone = score == null ? "" : score >= 80 ? "" : score >= 60 ? "warn" : "bad";
  const unread = alerts.data?.unread ?? 0;
  return (
    <ScanCtx.Provider value={{ scan, scanning }}>
      <div className="store-bar">
        <Link href="/stores" className="crumb">← All stores</Link>
        <div className="store-top" style={{ marginTop: 10 }}>
          <div className="store-id">
            <BrandMark key={st?.logo ?? st?.host} logo={st?.logo} host={st?.host ?? ""} name={st?.name} />
            <div style={{ minWidth: 0 }}>
              <h2>{st?.name || st?.host || "Loading"}</h2>
              <div className="sub">{st && <><a href={st.url} target="_blank" rel="noreferrer">{st.host}</a><PlatformBadge platform={st.platform} /></>}</div>
            </div>
          </div>
          {score != null && <span className={`scorepill ${tone}`} title="Storefront health score out of 100: how many of our public-page checks pass. Not a sales number."><i />{Math.round(score)}<small className="muted">/100</small></span>}
          {scanning && <span className="scanning" role="status"><span className="spinner" aria-hidden="true" />Scanning</span>}
          <button type="button" className="btn ask-btn" onClick={() => setPop("ask")} title="Press / to ask"><svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" aria-hidden="true"><rect x="9" y="3" width="6" height="11" rx="3" /><path d="M5 11a7 7 0 0014 0M12 18v3" /></svg>Ask</button>
          {(score != null || crawl.data?.run?.status === "done" || crawl.data?.run?.status === "partial") && !scanning && <button type="button" className="btn tour-btn" onClick={() => setPop("tour")}>Walk me through it</button>}
          <button type="button" className="btn primary" onClick={scan} disabled={scanning}>{scanning ? "Scanning…" : "Scan store"}</button>
        </div>
        <nav className="storetabs" aria-label="Store sections">
          {STORE_TABS.map((t) => {
            const href = `/stores/${id}${t.path}`;
            const active = t.path === "" ? path === href : path.startsWith(href);
            return <Link key={t.path} href={href} onMouseEnter={() => { const p = TAB_DATA[t.path]; if (p) prefetch(session.token, p(id)); }} className={active ? "active" : ""} title={t.hint} aria-current={active ? "page" : undefined}>{t.label}{t.path === "/monitor" && unread > 0 && <span className="badge-n">{unread}</span>}</Link>;
          })}
        </nav>
      </div>
      {scanning && st && <ScanStage token={session.token} id={id} host={st.host} run={crawl.data?.run ?? null} auditing={st.audit?.status === "running"} />}
      {finished && !scanning && <p className="callout scan-done" role="status">Scan complete. {crawl.data?.run?.stats.products_read ?? 0} products read{score != null ? `, storefront health ${Math.round(score)}` : ""}. Start with <Link href={`/stores/${id}/opportunities`}>Priorities</Link>.</p>}
      <div className="in-store">{children}</div>
      <AskDock token={session.token} storeId={id} open={askOpen} prefs={prefs} hasKey={!!usage.data?.has_key} onClose={() => setAskOpen(false)} />
      {pop && <VoicePopup mode={pop} hasKey={!!usage.data?.has_key} onClose={() => setPop(null)} onStart={(p) => { const m = pop; setPrefs(p); setPop(null); if (m === "tour") router.push(`/stores/${id}/tour`); else setAskOpen(true); }} />}
    </ScanCtx.Provider>
  );
}
