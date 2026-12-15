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
export function AskDock({ token, storeId, open, prefs, hasKey = false, onClose }: { token: string; storeId: string; open: boolean; prefs: VoicePrefs; hasKey?: boolean; onClose: () => void }) {
  const [msgs, setMsgs] = useState<Msg[]>([]), [text, setText] = useState(""), [state, setState] = useState<OrbState>("idle"), [interim, setInterim] = useState(""), [note, setNote] = useState<string | null>(null);
  const [voice, setVoice] = useState<"browser" | "neural" | "off">("browser"), [opened, setOpened] = useState<CatalogProduct | null>(null);
  const level = useRef(0), stopRef = useRef<(() => void) | null>(null), rec = useRef<Rec | null>(null), ctxRef = useRef<{ intent?: string }>({}), endRef = useRef<HTMLDivElement>(null), audio = useRef<HTMLAudioElement | null>(null);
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
    if (state === "listening") { rec.current?.stop(); stopRef.current?.(); return; }
    setInterim(""); setNote(null);
    const sim = () => { level.current = 0.2 + Math.random() * 0.35; raf.current = window.setTimeout(sim, 140) as unknown as number; };
    // With a Gemini key: record the question and transcribe it on the server. Works in any browser, including ones without speech recognition.
    if (hasKey && navigator.mediaDevices?.getUserMedia && typeof MediaRecorder !== "undefined") {
      let stream: MediaStream;
      try { stream = await navigator.mediaDevices.getUserMedia({ audio: true }); } catch { setNote("Microphone access was blocked. Allow it in the browser, or type your question."); return; }
      micStream.current = stream; setState("listening");
      const chunks: Blob[] = [], mr = new MediaRecorder(stream), ctx = new AudioContext(), an = ctx.createAnalyser(); an.fftSize = 256; ctx.createMediaStreamSource(stream).connect(an);
      const buf = new Uint8Array(an.frequencyBinCount); let heard = false, lastVoice = 0, t0 = performance.now(), done = false;
      const finish = () => { if (done) return; done = true; cancelAnimationFrame(raf.current); stopRef.current = null; if (mr.state !== "inactive") mr.stop(); };
      stopRef.current = finish;
      const tick = () => {
        an.getByteFrequencyData(buf); const v = Math.min(1, buf.reduce((a, b) => a + b, 0) / buf.length / 60); level.current = v;
        const now = performance.now();
        if (v > 0.14) { heard = true; lastVoice = now; }
        if (heard && now - lastVoice > 1500) return finish();          // waits for you to finish: 1.5 s of quiet after speech
        if (!heard && now - t0 > 7000) return finish();                 // or gives up after 7 s of silence
        if (now - t0 > 15000) return finish();
        raf.current = requestAnimationFrame(tick);
      };
      mr.ondataavailable = (e) => { if (e.data.size) chunks.push(e.data); };
      mr.onstop = async () => {
        stopMic(); void ctx.close().catch(() => undefined); level.current = 0;
        if (!heard) { setState("idle"); setNote("I did not hear anything. Tap the mic and speak, then pause when you are done."); return; }
        setState("thinking"); setInterim("");
        try {
          const blob = new Blob(chunks, { type: mr.mimeType || "audio/webm" });
          const b64 = await new Promise<string>((ok) => { const fr = new FileReader(); fr.onload = () => ok(String(fr.result).split(",")[1] ?? ""); fr.readAsDataURL(blob); });
          const r = await call<{ text: string }>(token, `/v1/stores/${storeId}/ask/transcribe`, { method: "POST", body: { audio: b64, mime: blob.type || "audio/webm", lang } });
          if (!r.text.trim()) { setState("idle"); setNote("I could not make out the words. Try again a little closer to the mic."); return; }
          void ask(r.text);
        } catch (e) { setState("idle"); setNote((e as Error).message); }
      };
      mr.start(250); tick();
      return;
    }
    // Without a key: the browser's own speech recognition, where it exists.
    const r = recognition();
    if (!r) { setNote("This browser has no speech recognition. Add your Gemini key in Settings to ask by voice here, or type your question."); return; }
    r.lang = speechLang(lang); r.continuous = true; rec.current = r; setState("listening"); sim();
    let finalText = "", failed = false, quiet: ReturnType<typeof setTimeout> | null = null;
    const bump = (ms: number) => { if (quiet) clearTimeout(quiet); quiet = setTimeout(() => r.stop(), ms); };
    bump(7000);                                                              // gives up after 7 s if nothing is said
    r.onresult = (e) => { let t = ""; for (let k = 0; k < e.results.length; k++) { t += e.results[k][0].transcript; if (e.results[k].isFinal) finalText = t; } setInterim(t); finalText = finalText || ""; bump(1800); if (t) finalText = t; };
    r.onerror = (e) => {
      failed = true; clearTimeout(raf.current);
      const m: Record<string, string> = { "not-allowed": "Microphone access was blocked. Allow it in the browser, or type your question.", "service-not-allowed": "Speech recognition is turned off in this browser. Type your question, or add your Gemini key in Settings.", network: "Speech recognition needs an internet connection to the browser's speech service, which is not reachable here. Add your Gemini key in Settings to ask by voice, or type.", "no-speech": "I did not hear anything. Tap the mic and speak.", "audio-capture": "No microphone was found." };
      setNote(m[e.error] ?? "Voice input did not work here. Type your question, or add your Gemini key in Settings."); setState("idle");
    };
    r.onend = () => { if (quiet) clearTimeout(quiet); clearTimeout(raf.current); level.current = 0; if (failed) return; if (finalText.trim()) void ask(finalText); else { setState("idle"); setNote("I did not hear anything. Tap the mic and speak."); } };
    try { r.start(); } catch { clearTimeout(raf.current); setState("idle"); setNote("Voice input could not start. Type your question."); }
  }, [state, hush, stopMic, ask, lang, hasKey, token, storeId]);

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
