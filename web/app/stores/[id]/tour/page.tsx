"use client";
import { use, useCallback, useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { useSession } from "@/components/providers";
import { SERVER, call, type Tour, type TourStep } from "@/lib/api";
import { TourPlayer } from "@/components/tour";
import { ErrorBox, Loading } from "@/components/ui";

export default function TourPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const { session } = useSession();
  const router = useRouter();
  const [tour, setTour] = useState<Tour | null>(null), [err, setErr] = useState<string | null>(null), [hasKey, setHasKey] = useState(false);
  useEffect(() => {
    let live = true;
    (async () => {
      try {
        const t = await call<Tour>(session.token, `/v1/stores/${id}/walkthrough`, { method: "POST" });      // built from stored findings: no model call, instant
        if (!live) return; setTour(t);
        if (t.capture_available) {                                                                           // screenshots arrive in the background; the tour starts without waiting
          await call(session.token, `/v1/stores/${id}/walkthrough/capture`, { method: "POST" }).catch(() => undefined);
          setTimeout(async () => { const t2 = await call<Tour>(session.token, `/v1/stores/${id}/walkthrough`).catch(() => null); if (live && t2) setTour(t2); }, 6000);
        }
      } catch (e) { if (live) setErr((e as Error).message); }
    })();
    call<{ has_key?: boolean }>(session.token, "/v1/usage").then((k) => live && setHasKey(!!k.has_key)).catch(() => undefined);
    return () => { live = false; };
  }, [id, session.token]);
  const imageUrl = useCallback(async (s: TourStep) => {
    if (!s.capture_id) return null;
    const r = await fetch(`${SERVER}/v1/stores/${id}/walkthrough/image/${s.capture_id}`, { headers: { Authorization: "Bearer " + session.token } });
    return r.ok ? URL.createObjectURL(await r.blob()) : null;
  }, [id, session.token]);
  const audioFor = useCallback(async (n: number) => {
    const r = await fetch(`${SERVER}/v1/stores/${id}/walkthrough/audio`, { method: "POST", headers: { Authorization: "Bearer " + session.token, "Content-Type": "application/json" }, body: JSON.stringify({ n }) });
    return r.ok ? URL.createObjectURL(await r.blob()) : null;
  }, [id, session.token]);
  const share = useCallback(async () => { const r = await call<{ token: string }>(session.token, `/v1/stores/${id}/walkthrough/share`, { method: "POST" }); return `${window.location.origin}/share/${r.token}`; }, [id, session.token]);
  if (err) return <ErrorBox message={err.includes("Scan") ? "Scan the store first, then the walkthrough is ready." : err} onRetry={() => router.refresh()} />;
  if (!tour) return <Loading what="Preparing your walkthrough" />;
  return <TourPlayer steps={tour.steps} imageUrl={imageUrl} audioFor={audioFor} neuralAvailable={hasKey} fixHref={(s) => (s.fix ? `/stores/${id}/opportunities` : null)} onShare={share} onClose={() => router.push(`/stores/${id}`)} />;
}
