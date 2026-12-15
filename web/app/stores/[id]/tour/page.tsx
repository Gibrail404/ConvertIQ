"use client";
import { use, useCallback, useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { useSession } from "@/components/providers";
import { SERVER, call, type Tour, type TourStep } from "@/lib/api";
import { TourPlayer } from "@/components/tour";
import { loadPrefs, DEFAULT_PREFS, type VoicePrefs } from "@/lib/voice";
import { ErrorBox, Loading } from "@/components/ui";

export default function TourPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const { session } = useSession();
  const router = useRouter();
  const [prefs, setPrefs] = useState<VoicePrefs | null>(null), [tour, setTour] = useState<Tour | null>(null), [err, setErr] = useState<string | null>(null), [hasKey, setHasKey] = useState(false);
  useEffect(() => { setPrefs(loadPrefs()); }, []);
  useEffect(() => {
    if (!prefs) return;
    let live = true;
    (async () => {
      try {
        const key = await call<{ has_key?: boolean }>(session.token, "/v1/usage").then((k) => !!k.has_key).catch(() => false);
        setHasKey(key);
        // the playable tour is built from stored findings at once; with a key, one narrator call (cached per scan and language) rewrites it using every agent's report
        const t = await call<Tour>(session.token, `/v1/stores/${id}/walkthrough?lang=${prefs.lang}${key ? "&polish=true" : ""}`, { method: "POST" });
        if (!live) return; setTour(t);
        if (key && !t.polished) for (let k = 0; k < 8 && live; k++) { await new Promise((r) => setTimeout(r, 1500)); const t2 = await call<Tour>(session.token, `/v1/stores/${id}/walkthrough`).catch(() => null); if (t2?.polished) { if (live) setTour(t2); break; } }
        if (t.capture_available) {                                                                           // screenshots arrive in the background; the tour starts without waiting
          await call(session.token, `/v1/stores/${id}/walkthrough/capture`, { method: "POST" }).catch(() => undefined);
          for (let k = 0; k < 8 && live; k++) { await new Promise((r) => setTimeout(r, 4000)); const t2 = await call<Tour>(session.token, `/v1/stores/${id}/walkthrough`).catch(() => null); if (live && t2) { setTour(t2); if (t2.steps.every((x) => x.image)) break; } }
        }
      } catch (e) { if (live) setErr((e as Error).message); }
    })();
    return () => { live = false; };
  }, [id, session.token, prefs]);
  const imageUrl = useCallback(async (s: TourStep) => {
    if (!s.capture_id) return null;
    const r = await fetch(`${SERVER}/v1/stores/${id}/walkthrough/image/${s.capture_id}`, { headers: { Authorization: "Bearer " + session.token } });
    return r.ok ? URL.createObjectURL(await r.blob()) : null;
  }, [id, session.token]);
  const pageHtml = useCallback(async (st: TourStep) => {
    try { const r = await call<{ html: string; usable: boolean }>(session.token, `/v1/stores/${id}/walkthrough/page?url=${encodeURIComponent(st.page_url)}`); return r.usable ? r.html : null; } catch { return null; }
  }, [id, session.token]);
  const audioFor = useCallback(async (n: number) => {
    const r = await fetch(`${SERVER}/v1/stores/${id}/walkthrough/audio`, { method: "POST", headers: { Authorization: "Bearer " + session.token, "Content-Type": "application/json" }, body: JSON.stringify({ n, voice: (prefs ?? DEFAULT_PREFS).voice, lang: (prefs ?? DEFAULT_PREFS).lang }) });
    return r.ok ? URL.createObjectURL(await r.blob()) : null;
  }, [id, session.token, prefs]);
  const share = useCallback(async () => { const r = await call<{ token: string }>(session.token, `/v1/stores/${id}/walkthrough/share`, { method: "POST" }); return `${window.location.origin}/share/${r.token}`; }, [id, session.token]);
  if (err) return <ErrorBox message={err.includes("Scan") ? "Scan the store first, then the walkthrough is ready." : err} onRetry={() => router.refresh()} />;
  if (!tour) return <Loading what="Preparing your walkthrough" />;
  return <TourPlayer prefs={prefs ?? DEFAULT_PREFS} steps={tour.steps} imageUrl={imageUrl} pageHtml={pageHtml} audioFor={audioFor} neuralAvailable={hasKey} fixHref={(s) => (s.fix ? `/stores/${id}/opportunities` : null)} onShare={share} onClose={() => router.push(`/stores/${id}`)} />;
}
