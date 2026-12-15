"use client";
import { useEffect, useState } from "react";
import { createPortal } from "react-dom";
import { VOICES, loadPrefs, savePrefs, type VoicePrefs } from "@/lib/voice";

/** Shown when the owner opens the walkthrough or the voice agent: pick the language and the voice, then start. Remembers the choice. */
export function VoicePopup({ mode, hasKey, onStart, onClose }: { mode: "tour" | "ask"; hasKey: boolean; onStart: (p: VoicePrefs) => void; onClose: () => void }) {
  const [p, setP] = useState<VoicePrefs>({ lang: "en", voice: "Aoede", engine: "neural" });
  useEffect(() => { setP(loadPrefs()); }, []);
  useEffect(() => { const k = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); }; window.addEventListener("keydown", k); return () => window.removeEventListener("keydown", k); }, [onClose]);
  const engine = hasKey ? p.engine : "browser";
  const go = () => { const next = { ...p, engine } as VoicePrefs; savePrefs(next); onStart(next); };
  if (typeof document === "undefined") return null;
  return createPortal(
    <div className="vp-scrim" onClick={onClose}>
      <div className="vp" role="dialog" aria-modal="true" aria-label="Choose language and voice" onClick={(e) => e.stopPropagation()}>
        <h2>{mode === "tour" ? "Walk me through my store" : "Talk to your store"}</h2>
        <p className="vp-lede">{mode === "tour" ? "Your team of agents reports what they found, out loud." : "Ask anything about your products. It answers from your scan."}</p>
        <fieldset className="vp-group"><legend>Language</legend>
          <div className="vp-seg">
            <button type="button" className={p.lang === "en" ? "on" : ""} aria-pressed={p.lang === "en"} onClick={() => setP({ ...p, lang: "en" })}>English</button>
            <button type="button" className={p.lang === "hi" ? "on" : ""} aria-pressed={p.lang === "hi"} onClick={() => setP({ ...p, lang: "hi" })}>Hindi · हिन्दी</button>
          </div>
        </fieldset>
        <fieldset className="vp-group"><legend>Voice</legend>
          <div className="vp-voices">{VOICES.map((v) => <button key={v.id} type="button" className={p.voice === v.id ? "on" : ""} aria-pressed={p.voice === v.id} onClick={() => setP({ ...p, voice: v.id })} disabled={!hasKey}><b>{v.id}</b><small>{v.note}</small></button>)}</div>
          {!hasKey && <p className="vp-note">The natural Gemini voices need your Gemini key (Settings). Until then your browser&apos;s own voice speaks.</p>}
        </fieldset>
        <div className="vp-row">
          <button type="button" className="btn" onClick={onClose}>Not now</button>
          <button type="button" className="btn primary" onClick={go} autoFocus>Start</button>
        </div>
      </div>
    </div>,
    document.body,
  );
}
