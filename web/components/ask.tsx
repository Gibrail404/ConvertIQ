"use client";
import { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { createPortal } from "react-dom";
import { SERVER, call, type AskAnswerT, type CatalogProduct } from "@/lib/api";
import { Orb, type OrbState } from "@/components/orb";
import { AnatomyModal, ProductCard } from "@/components/anatomy";
import { browserVoice, speechLang, type VoicePrefs } from "@/lib/voice";

type Msg = { role: "user" | "agent"; text: string; res?: AskAnswerT };
type Rec = { start: () => void; stop: () => void; abort: () => void; onresult: ((e: { results: ArrayLike<ArrayLike<{ transcript: string }> & { isFinal: boolean }> }) => void) | null; onerror: ((e: { error: string }) => void) | null; onend: (() => void) | null; continuous: boolean; interimResults: boolean; lang: string };
const SUGGEST_HI = ["कौन से प्रोडक्ट स्टॉक में नहीं हैं?", "सबसे पहले क्या ठीक करूँ?", "पूरी रिपोर्ट सुनाओ", "कितने प्रोडक्ट हैं?"];
const SUGGEST = ["Give me the full report", "Which products are out of stock?", "What should I fix first?", "Which products have no price?", "What is my cheapest product?", "How many products do I have?"];

function recognition(): Rec | null {
  if (typeof window === "undefined") return null;
  const w = window as unknown as { SpeechRecognition?: new () => Rec; webkitSpeechRecognition?: new () => Rec };
  const C = w.SpeechRecognition || w.webkitSpeechRecognition;
  if (!C) return null;
  const r = new C(); r.continuous = false; r.interimResults = true; r.lang = navigator.language || "en-US"; return r;
}

/** Side panel: talk or type to the store. The orb shows listening, thinking and speaking; answers come from stored data and are spoken aloud. */
export function AskDock({ token, storeId, open, prefs, onClose }: { token: string; storeId: string; open: boolean; prefs: VoicePrefs; onClose: () => void }) {
  const [msgs, setMsgs] = useState<Msg[]>([]), [text, setText] = useState(""), [state, setState] = useState<OrbState>("idle"), [interim, setInterim] = useState(""), [note, setNote] = useState<string | null>(null);
  const [voice, setVoice] = useState<"browser" | "neural" | "off">("browser"), [opened, setOpened] = useState<CatalogProduct | null>(null);
  const level = useRef(0), rec = useRef<Rec | null>(null), ctxRef = useRef<{ intent?: string }>({}), endRef = useRef<HTMLDivElement>(null), audio = useRef<HTMLAudioElement | null>(null);
  const micStream = useRef<MediaStream | null>(null), raf = useRef(0), canListen = typeof window !== "undefined" && !!((window as unknown as { SpeechRecognition?: unknown; webkitSpeechRecognition?: unknown }).SpeechRecognition || (window as unknown as { webkitSpeechRecognition?: unknown }).webkitSpeechRecognition);
  useEffect(() => { setVoice(prefs.engine); }, [prefs.engine]);
  const lang = prefs.lang;
  useEffect(() => { endRef.current?.scrollIntoView({ behavior: "smooth", block: "end" }); }, [msgs, state]);
  const stopMic = useCallback(() => { cancelAnimationFrame(raf.current); micStream.current?.getTracks().forEach((t) => t.stop()); micStream.current = null; level.current = 0; }, []);
  const hush = useCallback(() => { window.speechSynthesis?.cancel(); audio.current?.pause(); audio.current = null; }, []);
  useEffect(() => { if (!open) { hush(); rec.current?.abort(); stopMic(); setState("idle"); } }, [open, hush, stopMic]);
  useEffect(() => { if (!open) return; const k = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); }; window.addEventListener("keydown", k); return () => window.removeEventListener("keydown", k); }, [open, onClose]);

  const speak = useCallback(async (a: AskAnswerT) => {
    if (voice === "off") { setState("idle"); return; }
    setState("speaking");
    const done = () => { level.current = 0; setState("idle"); };
    if (voice === "neural") {
      try {
        const r = await fetch(`${SERVER}/v1/stores/${storeId}/ask/audio`, { method: "POST", headers: { Authorization: "Bearer " + token, "Content-Type": "application/json" }, body: JSON.stringify({ id: a.id, voice: prefs.voice, lang: a.lang }) });
        if (r.ok) { const el = new Audio(URL.createObjectURL(await r.blob())); audio.current = el; el.onended = done; const pulse = () => { level.current = 0.35 + Math.random() * 0.4; if (audio.current === el && !el.ended) setTimeout(pulse, 120); }; pulse(); await el.play(); return; }
      } catch { /* fall back to the browser voice */ }
    }
    if (!window.speechSynthesis) { done(); return; }
    const u = new SpeechSynthesisUtterance(a.say); u.lang = speechLang(a.lang === "hi" ? "hi" : "en"); const bv = browserVoice(a.lang === "hi" ? "hi" : "en"); if (bv) u.voice = bv; u.onboundary = () => { level.current = 0.45 + Math.random() * 0.45; setTimeout(() => { level.current *= 0.4; }, 110); }; u.onend = done; u.onerror = done;
    window.speechSynthesis.cancel(); window.speechSynthesis.speak(u);
  }, [voice, storeId, token, prefs.voice]);

  const ask = useCallback(async (q: string) => {
    const t = q.trim(); if (!t) return;
    hush(); setText(""); setInterim(""); setNote(null);
    setMsgs((m) => [...m, { role: "user", text: t }]); setState("thinking");
    try {
      const a = await call<AskAnswerT>(token, `/v1/stores/${storeId}/ask`, { method: "POST", body: { q: t, context: ctxRef.current, lang } });
      ctxRef.current = { intent: a.intent ?? undefined };
      setMsgs((m) => [...m, { role: "agent", text: a.answer, res: a }]);
      void speak(a);
    } catch (e) { setMsgs((m) => [...m, { role: "agent", text: (e as Error).message }]); setState("idle"); }
  }, [token, storeId, speak, hush, lang]);

  const listen = useCallback(async () => {
    hush();
    if (state === "listening") { rec.current?.stop(); return; }
    const r = recognition(); if (r) r.lang = speechLang(lang);
    if (!r) { setNote("Voice input is not available in this browser. Type your question instead."); return; }
    rec.current = r; setState("listening"); setInterim(""); setNote(null);
    try {                                                                    // mic level for the orb; if the browser will not share the mic twice, the orb simulates it
      const s = await navigator.mediaDevices.getUserMedia({ audio: true }); micStream.current = s;
      const ac = new AudioContext(), an = ac.createAnalyser(); an.fftSize = 256; ac.createMediaStreamSource(s).connect(an);
      const buf = new Uint8Array(an.frequencyBinCount);
      const tick = () => { an.getByteFrequencyData(buf); level.current = Math.min(1, buf.reduce((a, b) => a + b, 0) / buf.length / 90); raf.current = requestAnimationFrame(tick); };
      tick();
    } catch { const sim = () => { level.current = 0.25 + Math.random() * 0.4; raf.current = window.setTimeout(sim, 140) as unknown as number; }; sim(); }
    let finalText = "";
    r.onresult = (e) => { let t = ""; for (let i = 0; i < e.results.length; i++) { t += e.results[i][0].transcript; if (e.results[i].isFinal) finalText = t; } setInterim(t); };
    r.onerror = (e) => { stopMic(); setState("idle"); setNote(e.error === "not-allowed" ? "Microphone access was blocked. Allow it in the browser, or type instead." : "I could not hear that. Try again."); };
    r.onend = () => { stopMic(); clearTimeout(raf.current); if (finalText) void ask(finalText); else setState((s) => (s === "listening" ? "idle" : s)); };
    try { r.start(); } catch { setState("idle"); }
  }, [state, hush, stopMic, ask, lang]);

  const cycleVoice = () => { const o: ("browser" | "neural" | "off")[] = ["neural", "browser", "off"]; const n = o[(o.indexOf(voice) + 1) % 3]; setVoice(n); if (n === "off") hush(); };
  if (typeof document === "undefined") return null;
  return createPortal(
    <>
      <aside className={`ask-dock ${open ? "open" : ""}`} aria-hidden={!open} aria-label="Ask about your store">
        <header className="ask-top"><b>Ask</b><span className="ask-sub">about this store</span><button type="button" className="btn" onClick={cycleVoice}>{voice === "browser" ? "Voice: browser" : voice === "neural" ? `Voice: ${prefs.voice}` : "Voice off"}</button><button type="button" className="btn" onClick={onClose} aria-label="Close">Close</button></header>
        <div className={`ask-orbwrap ${state}`}>
          <Orb state={state} level={level} />
          <p className="ask-status" aria-live="polite">{state === "listening" ? (interim || "Listening…") : state === "thinking" ? "Looking at your store…" : state === "speaking" ? "Speaking" : msgs.length ? "Ask another" : "Tap the mic and ask anything"}</p>
          <button type="button" className={`ask-mic ${state === "listening" ? "on" : ""}`} onClick={listen} aria-label={state === "listening" ? "Stop listening" : "Start listening"} aria-pressed={state === "listening"} disabled={!canListen && false}>
            <svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round"><rect x="9" y="3" width="6" height="11" rx="3" /><path d="M5 11a7 7 0 0014 0M12 18v3" /></svg>
          </button>
          {note && <p className="ask-note" role="status">{note}</p>}
        </div>
        <div className="ask-feed">
          {msgs.length === 0 && <div className="ask-chips">{(lang === "hi" ? SUGGEST_HI : SUGGEST).map((s) => <button key={s} type="button" onClick={() => ask(s)}>{s}</button>)}</div>}
          {msgs.map((m, i) => m.role === "user" ? <p key={i} className="ask-q">{m.text}</p> : (
            <div key={i} className="ask-a">
              <p>{m.text}</p>
              {m.res?.cards.map((c, k) => c.type === "products" ? <div key={k} className="ask-strip">{c.items.map((p, j) => <ProductCard key={p.id} p={p} i={j} onOpen={setOpened} />)}</div> : (
                <ol key={k} className="ask-prio">{c.items.map((o) => <li key={o.id}><Link href={`/stores/${storeId}/opportunities`} onClick={onClose}>{o.title}</Link><small>{o.affected} of {o.of_total} · {["", "low", "medium", "high"][o.effort]} effort</small></li>)}</ol>))}
              {m.res && m.res.actions.length > 0 && <div className="ask-actions">{m.res.actions.map((a) => <Link key={a.label} href={a.href} className="btn" onClick={onClose}>{a.label}</Link>)}</div>}
              {m.res && <details className="ask-how"><summary>How I got this <span className={`src ${m.res.source}`}>{m.res.source === "rules" ? "no AI used" : m.res.source === "cache" ? "saved answer" : m.res.source === "ai" ? "AI, checked" : "not sure"}</span></summary>
                <ul>{m.res.tools.map((t, k) => <li key={k}><code>{t.name}</code> {Object.keys(t.args).length ? JSON.stringify(t.args) : ""}</li>)}{m.res.tools.length === 0 && <li>Answered directly.</li>}<li>{m.res.ms} ms{m.res.ai.calls ? ` · ${m.res.ai.calls} model call(s), ${(m.res.ai.prompt_tokens ?? 0) + (m.res.ai.output_tokens ?? 0)} tokens` : " · 0 tokens"}</li></ul></details>}
            </div>))}
          <div ref={endRef} />
        </div>
        <form className="ask-input" onSubmit={(e) => { e.preventDefault(); void ask(text); }}>
          <input value={text} onChange={(e) => setText(e.target.value)} placeholder="Ask about your store" aria-label="Your question" maxLength={400} />
          <button type="submit" className="btn primary" disabled={!text.trim() || state === "thinking"}>Ask</button>
        </form>
      </aside>
      {open && <div className="ask-scrim" onClick={onClose} aria-hidden="true" />}
      {opened && <AnatomyModal p={opened} onClose={() => setOpened(null)} />}
    </>,
    document.body,
  );
}
