"use client";
import { useEffect, useRef, useState } from "react";
import { SERVER, useApi } from "@/lib/api";
import { browserVoice, loadPrefs, speechLang, DEFAULT_PREFS, type VoicePrefs } from "@/lib/voice";

type Weekly = { has_data: boolean; headline: string; say: string; items: { kind: string; text: string }[]; as_of?: string };

/** What changed since the last read, in a few sentences, with a play button. No model call: it is built from stored scans. */
export function WeeklyBriefing({ storeId, token }: { storeId: string; token: string }) {
  const [prefs, setPrefs] = useState<VoicePrefs>(DEFAULT_PREFS);
  useEffect(() => { setPrefs(loadPrefs()); }, []);
  const usage = useApi<{ has_key?: boolean }>(token, "/v1/usage");
  const w = useApi<Weekly>(token, `/v1/stores/${storeId}/briefing/weekly?lang=${prefs.lang}`);
  const [playing, setPlaying] = useState(false);
  const audio = useRef<HTMLAudioElement | null>(null);
  const stop = () => { window.speechSynthesis?.cancel(); audio.current?.pause(); audio.current = null; setPlaying(false); };
  useEffect(() => stop, []);
  async function play() {
    if (playing) return stop();
    const d = w.data; if (!d?.has_data) return;
    setPlaying(true);
    if (prefs.engine === "neural" && usage.data?.has_key) {
      try {
        const r = await fetch(`${SERVER}/v1/stores/${storeId}/briefing/weekly/audio`, { method: "POST", headers: { Authorization: "Bearer " + token, "Content-Type": "application/json" }, body: JSON.stringify({ lang: prefs.lang, voice: prefs.voice }) });
        if (r.ok) { const a = new Audio(URL.createObjectURL(await r.blob())); audio.current = a; a.onended = () => setPlaying(false); await a.play(); return; }
      } catch { /* fall back to the browser voice */ }
    }
    if (prefs.engine !== "off" && window.speechSynthesis) {
      const u = new SpeechSynthesisUtterance(d.say); u.lang = speechLang(prefs.lang); const v = browserVoice(prefs.lang); if (v) u.voice = v;
      u.onend = () => setPlaying(false); u.onerror = () => setPlaying(false);
      window.speechSynthesis.cancel(); window.speechSynthesis.speak(u); return;
    }
    setPlaying(false);
  }
  const d = w.data;
  if (!d || !d.has_data) return null;
  return (
    <section className="ov-weekly" aria-label="This week">
      <header><h2>This week</h2><button type="button" className="btn" onClick={play} aria-pressed={playing}>{playing ? "Stop" : "Play briefing"}</button></header>
      <ul>{d.items.map((i) => <li key={i.kind}>{i.text}</li>)}</ul>
    </section>
  );
}
