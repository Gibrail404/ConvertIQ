"use client";
import { use, useCallback, useEffect, useState } from "react";
import { SERVER, call, type TourStep } from "@/lib/api";
import { TourPlayer } from "@/components/tour";

export default function SharedTour({ params }: { params: Promise<{ token: string }> }) {
  const { token } = use(params);
  const [steps, setSteps] = useState<TourStep[] | null>(null), [gone, setGone] = useState(false);
  useEffect(() => { call<{ steps: TourStep[] }>(null, `/v1/share/walkthrough/${token}`).then((r) => setSteps(r.steps)).catch(() => setGone(true)); }, [token]);
  const imageUrl = useCallback(async (s: TourStep) => { const r = await fetch(`${SERVER}/v1/share/walkthrough/${token}/image/${s.n}`); return r.ok ? URL.createObjectURL(await r.blob()) : null; }, [token]);
  if (gone) return <main className="boot"><p>This walkthrough link has expired or was turned off.</p></main>;
  if (!steps) return <div className="boot"><span className="spinner" aria-hidden="true" /></div>;
  return <TourPlayer steps={steps} imageUrl={imageUrl} fixHref={() => null} onClose={() => { window.location.href = "/"; }} title="Store walkthrough, shared read-only" captionsDefault prefs={{ lang: "en", voice: "Aoede", engine: "browser" }} />;
}
