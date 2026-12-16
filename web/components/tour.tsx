"use client";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import { createPortal } from "react-dom";
import type { TourPreview, TourStep } from "@/lib/api";
import { Orb, type OrbState } from "@/components/orb";
import { browserVoice, speechLang, type VoicePrefs } from "@/lib/voice";

type Box = { x: number; y: number; w: number; h: number };
/** Where each element sits in the drawn wireframe, as fractions of the page. Used when there is no screenshot. */
const WIRE: Record<string, Record<string, Box>> = {
  product: { image: { x: .06, y: .14, w: .38, h: .74 }, title: { x: .5, y: .14, w: .42, h: .08 }, price: { x: .5, y: .25, w: .2, h: .07 }, description: { x: .5, y: .36, w: .42, h: .22 }, button: { x: .5, y: .64, w: .42, h: .1 }, reviews: { x: .5, y: .78, w: .42, h: .09 }, trust: { x: .5, y: .88, w: .42, h: .06 }, seo: { x: .3, y: .02, w: .4, h: .06 } },
  site: { header: { x: 0, y: 0, w: 1, h: .1 }, seo: { x: .3, y: .02, w: .4, h: .06 }, page: { x: .05, y: .16, w: .9, h: .66 }, trust: { x: .05, y: .86, w: .9, h: .1 } },
  collection: { collection: { x: .22, y: .16, w: .74, h: .72 }, filters: { x: .03, y: .16, w: .17, h: .72 }, page: { x: .05, y: .16, w: .9, h: .7 } },
};
const FALLBACK: Box = { x: .05, y: .16, w: .9, h: .7 };
const boxFor = (s: TourStep): Box => s.box ?? WIRE[s.page_kind]?.[s.role] ?? WIRE.site[s.role] ?? FALLBACK;

/** The page drawn from the store's own scanned data (real name, photo, price, word count), laid out where the real elements sit, so the ring points at something real. */
function Wire({ kind, preview }: { kind: string; preview?: TourPreview }) {
  const m = WIRE[kind] ?? WIRE.site, pr = preview?.product, money = pr?.price == null ? "No price" : `${pr.currency ?? ""} ${pr.price}`.trim();
  const at = (b: Box): React.CSSProperties => ({ left: `${b.x * 100}%`, top: `${b.y * 100}%`, width: `${b.w * 100}%`, height: `${b.h * 100}%` });
  const lines = (n: number) => Array.from({ length: Math.max(2, Math.min(5, Math.round(n / 12))) }, (_, k) => <i key={k} style={{ width: `${96 - (k % 3) * 14}%` }} />);
  return (
    <div className="mock" aria-hidden="true">
      <div className="mock-bar"><b>{preview?.store || "Your store"}</b><span>{preview?.host}</span><em>Shop</em><em>Sale</em><em>About</em><em className="grow">Cart</em></div>
      {kind === "product" && <>
        <div className="mock-img" style={at(m.image)}>{pr?.image ? /* eslint-disable-next-line @next/next/no-img-element */ <img src={pr.image} alt="" /> : <span className="mock-dot" />}</div>
        <div className="mock-title" style={at(m.title)}>{pr?.title ?? "Product"}</div>
        <div className="mock-price" style={at(m.price)}>{money}{pr?.in_stock === false ? <small>Sold out</small> : null}</div>
        <div className="mock-desc" style={at(m.description)}>{lines(pr?.words ?? 20)}</div>
        <div className="mock-btn" style={at(m.button)}>Add to cart</div>
        <div className="mock-rev" style={at(m.reviews)}>Reviews</div>
        <div className="mock-trust" style={at(m.trust)}>Shipping and returns</div>
      </>}
      {kind === "collection" && <>
        <div className="mock-filters" style={at(m.filters)}><i /><i /><i /><i /></div>
        <div className="mock-grid" style={at(m.collection)}>{(preview?.grid ?? []).slice(0, 6).map((g, k) => <div key={k}>{g.image ? /* eslint-disable-next-line @next/next/no-img-element */ <img src={g.image} alt="" /> : <span />}<small>{g.title}</small></div>)}</div>
      </>}
      {kind === "site" && <>
        <div className="mock-hero" style={at(m.page)}><h4>{preview?.store || "Your store"}</h4><div className="mock-row">{(preview?.grid ?? []).slice(0, 4).map((g, k) => <div key={k}>{g.image ? /* eslint-disable-next-line @next/next/no-img-element */ <img src={g.image} alt="" /> : <span />}<small>{g.title}</small></div>)}</div></div>
        <div className="mock-trust" style={at(m.trust)}>Shipping, returns and contact</div>
      </>}
    </div>
  );
}

const SELECTORS: Record<string, string> = {
  price: "[itemprop=price], [class*=price]", button: "button[name=add], [type=submit][class*=add], [class*=add-to-cart], [class*=add_to_cart], button[type=submit]", title: "h1", image: "[class*=product] img, main img",
  description: "[class*=description], [itemprop=description]", reviews: "[class*=review], [class*=rating]", trust: "[class*=shipping], [class*=return], [class*=policy], footer", header: "header",
  collection: "[class*=collection] , [class*=grid], main", filters: "[class*=filter], [class*=facet]", seo: "h1", page: "main",
};
const VW = 1280, VH = 800;

/** The store's real page in a sandboxed frame. It scrolls to the problem like a screen recording, then reports where the element ended up. */
function LiveFrame({ html, role, onBox }: { html: string; role: string; onBox: (b: Box | null) => void }) {
  const box = useRef<HTMLDivElement>(null), fr = useRef<HTMLIFrameElement>(null), [k, setK] = useState(0.5);
  useEffect(() => { const el = box.current; if (!el) return; const ro = new ResizeObserver(() => setK(el.clientWidth / VW)); ro.observe(el); setK(el.clientWidth / VW); return () => ro.disconnect(); }, []);
  const found = () => {
    const d = fr.current?.contentDocument, w = fr.current?.contentWindow; if (!d || !w) return onBox(null);
    let el: Element | null = null;
    for (const sel of [SELECTORS[role], SELECTORS.page]) { if (!sel) continue; try { const ok = Array.from(d.querySelectorAll(sel)).filter((e) => { const r = e.getBoundingClientRect(); return r.width > 24 && r.height > 12 && r.width <= VW + 8; }); const area = (e: Element) => { const r = e.getBoundingClientRect(); return Math.min(r.width, VW) * Math.min(r.height, VH * 1.5); }; el = (role === "collection" || role === "page" || role === "description" || role === "trust" ? ok.sort((a, b) => area(b) - area(a))[0] : ok[0]) ?? null; } catch { el = null; } if (el) break; }
    if (!el) return onBox(null);
    const top = el.getBoundingClientRect().top + w.scrollY;
    w.scrollTo({ top: Math.max(0, top - VH * 0.28), behavior: "smooth" });
    setTimeout(() => {
      const r = (el as Element).getBoundingClientRect();
      if (r.bottom < 0 || r.top > VH) return onBox(null);
      const x = Math.max(0, r.left), y = Math.max(0, r.top);
      onBox({ x: x / VW, y: y / VH, w: Math.min(r.width, VW - x) / VW, h: Math.min(r.height, VH - y) / VH });
    }, 1100);
  };
  return (
    <div ref={box} className="live-box" aria-hidden="true">
      <iframe ref={fr} title="Store page" srcDoc={html} sandbox="allow-same-origin" className="live-frame" style={{ width: VW, height: VH, transform: `scale(${k})` }} onLoad={() => setTimeout(found, 350)} tabIndex={-1} />
    </div>
  );
}

type Voice = "browser" | "neural" | "off";
const SPEEDS = [1, 1.25, 1.5];

/** The tour player: pans to the problem, rings it, says one sentence. Works muted (captions) and offline (browser voice). */
export function TourPlayer({ steps, imageUrl, pageHtml, audioFor, fixHref, onClose, onShare, neuralAvailable = false, title, prefs, captionsDefault = false }: {
  steps: TourStep[]; imageUrl: (s: TourStep) => Promise<string | null>; pageHtml?: (s: TourStep) => Promise<string | null>; audioFor?: (n: number) => Promise<string | null>; fixHref?: (s: TourStep) => string | null; onClose: () => void; onShare?: () => Promise<string | null>; neuralAvailable?: boolean; title?: string; prefs?: VoicePrefs; captionsDefault?: boolean;
}) {
  const [i, setI] = useState(0), [playing, setPlaying] = useState(true), [speed, setSpeed] = useState(1), [done, setDone] = useState(false);
  const [voice, setVoice] = useState<Voice>("browser"), [orb, setOrb] = useState<OrbState>("idle"), [htmls, setHtmls] = useState<Record<string, string | null>>({}), [lbox, setLbox] = useState<Record<number, Box | null>>({}), [cc, setCc] = useState(captionsDefault), [imgs, setImgs] = useState<Record<number, string | null>>({}), [shareUrl, setShareUrl] = useState<string | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null), audio = useRef<HTMLAudioElement | null>(null);
  const step = steps[Math.min(i, steps.length - 1)];
  const level = useRef(0), cache = useRef<Record<number, Promise<string | null>>>({}), ac = useRef<{ ctx: AudioContext; an: AnalyserNode } | null>(null), lang = prefs?.lang ?? "en";
  useEffect(() => { const e = prefs?.engine ?? "neural"; setVoice(e === "neural" && !neuralAvailable ? "browser" : e); }, [neuralAvailable, prefs?.engine]);
  const clip = useCallback((n: number) => { if (!audioFor) return Promise.resolve(null); if (!cache.current[n]) cache.current[n] = audioFor(n).catch(() => null); return cache.current[n]; }, [audioFor]);
  useEffect(() => { let live = true; if (step && step.image && !(step.n in imgs)) imageUrl(step).then((u) => { if (live) setImgs((m) => ({ ...m, [step.n]: u })); }); return () => { live = false; }; }, [step, imgs, imageUrl]);
  const asked = useRef<Set<string>>(new Set());
  useEffect(() => {                                     // the store's real page for this step (and the next, ahead of time); each page is asked for once
    if (!pageHtml) return;
    for (const st of [step, steps[(step?.n ?? 0) + 1]]) if (st && !asked.current.has(st.page_url)) { asked.current.add(st.page_url); pageHtml(st).then((h) => setHtmls((m) => ({ ...m, [st.page_url]: h }))).catch(() => setHtmls((m) => ({ ...m, [st.page_url]: null }))); }
  }, [step, steps, pageHtml]);
  const stop = useCallback(() => { if (timer.current) clearTimeout(timer.current); if (typeof window !== "undefined") window.speechSynthesis?.cancel(); audio.current?.pause(); audio.current = null; level.current = 0; setOrb("idle"); }, []);
  const next = useCallback(() => { stop(); setI((k) => { if (k + 1 >= steps.length) { setDone(true); return k; } return k + 1; }); }, [steps.length, stop]);
  // speak (or wait out reading time), then move on
  useEffect(() => {
    if (done || !playing || !step) return;
    const words = step.say.split(/\s+/).length, readMs = Math.max(3500, words * 380 / speed);
    let cancelled = false, raf = 0;
    const after = (ms: number) => { setOrb("idle"); timer.current = setTimeout(() => { if (!cancelled) next(); }, ms); };
    const browserSay = () => {
      if (voice !== "off" && typeof window !== "undefined" && window.speechSynthesis) {
        const u = new SpeechSynthesisUtterance(step.say); u.rate = speed; u.lang = speechLang(lang); const bv = browserVoice(lang); if (bv) u.voice = bv;
        u.onstart = () => setOrb("speaking"); u.onboundary = () => { level.current = 0.45 + Math.random() * 0.45; setTimeout(() => { level.current *= 0.4; }, 110); };
        let began = false, over = false;
        const finish = (ms: number) => { if (over || cancelled) return; over = true; clearTimeout(w1); clearTimeout(w2); after(ms); };
        const w1 = setTimeout(() => { if (!began && !cancelled) { window.speechSynthesis.cancel(); finish(readMs); } }, 3500);               // no voice installed or blocked: read it silently
        const w2 = setTimeout(() => { if (cancelled) return; window.speechSynthesis.cancel(); finish(0); }, readMs * 2 + 6000);                      // a voice that never says it is done
        u.onstart = () => { began = true; clearTimeout(w1); setOrb("speaking"); };
        u.onend = () => finish(600); u.onerror = () => finish(readMs);
        window.speechSynthesis.cancel(); window.speechSynthesis.speak(u); return;
      }
      setOrb("speaking"); after(readMs + 600);
    };
    (async () => {
      if (voice === "neural" && audioFor) {
        setOrb("thinking");
        // never wait forever for the neural voice: after 15s the browser voice takes over
        const url = await Promise.race([clip(step.n), new Promise<null>((r) => setTimeout(() => r(null), 15000))]);
        if (cancelled) return;
        if (url) {
          const a = new Audio(url); a.playbackRate = speed; audio.current = a;
          let routed = false;
          try {                                                       // the orb follows the real loudness of the voice
            if (!ac.current) { const ctx = new AudioContext(); const an = ctx.createAnalyser(); an.fftSize = 256; an.connect(ctx.destination); ac.current = { ctx, an }; }
            await Promise.race([ac.current.ctx.resume(), new Promise((r) => setTimeout(r, 800))]);
            if (cancelled) return;
            if (ac.current.ctx.state === "running") {                 // a suspended context would mute the clip and stall it
              const src = ac.current.ctx.createMediaElementSource(a); src.connect(ac.current.an);
              const buf = new Uint8Array(ac.current.an.frequencyBinCount);
              const tick = () => { ac.current?.an.getByteFrequencyData(buf); level.current = Math.min(1, buf.reduce((x, y) => x + y, 0) / buf.length / 70); raf = requestAnimationFrame(tick); };
              tick(); routed = true;
            }
          } catch { /* fall through to the simulated level */ }
          if (!routed) { const sim = () => { level.current = 0.3 + Math.random() * 0.4; raf = window.setTimeout(sim, 120) as unknown as number; }; sim(); }
          a.onended = () => { cancelAnimationFrame(raf); level.current = 0; after(450); };
          let started = false;
          const guard = setTimeout(() => { if (!started && !cancelled) { cancelAnimationFrame(raf); clearTimeout(raf); a.pause(); audio.current = null; browserSay(); } }, 6000);
          a.play().then(() => { started = true; clearTimeout(guard); setOrb("speaking"); }).catch(() => { clearTimeout(guard); started = true; after(readMs); });
          void clip(step.n + 1);                                      // fetch the next sentence while this one plays
          return;
        }
      }
      browserSay();
    })();
    return () => { cancelled = true; cancelAnimationFrame(raf); stop(); };
  }, [i, playing, voice, speed, done, step, audioFor, next, stop, clip, lang]);
  useEffect(() => () => stop(), [stop]);
  useEffect(() => {
    const k = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); else if (e.key === "ArrowRight") next(); else if (e.key === "ArrowLeft") { stop(); setDone(false); setI((n) => Math.max(0, n - 1)); } else if (e.key === " ") { e.preventDefault(); setPlaying((p) => !p); } };
    window.addEventListener("keydown", k); return () => window.removeEventListener("keydown", k);
  }, [next, onClose, stop]);
  const html = step ? htmls[step.page_url] : null, waiting = !!html && !(step.n in lbox), lastBox = useRef<Box>(FALLBACK);
  const b = step ? (html ? (lbox[step.n] ?? lastBox.current) : boxFor(step)) : FALLBACK;
  useEffect(() => { if (html && lbox[step?.n ?? -1]) lastBox.current = lbox[step.n] as Box; }, [html, lbox, step]);
  const s = Math.min(2.2, Math.max(1, 0.5 / Math.max(b.w, b.h)));
  const cam = useMemo(() => { const cx = b.x + b.w / 2, cy = b.y + b.h / 2; const clamp = (v: number) => Math.min(0, Math.max(1 - s, v)); return { transform: `translate(${clamp(.5 - cx * s) * 100}%, ${clamp(.5 - cy * s) * 100}%) scale(${s})` }; }, [b.x, b.y, b.w, b.h, s]);
  const cycle = () => { const order: Voice[] = neuralAvailable ? ["neural", "browser", "off"] : ["browser", "off"]; setVoice(order[(order.indexOf(voice) + 1) % order.length]); };
  const href = step && fixHref ? fixHref(step) : null;
  if (!step || typeof document === "undefined") return null;
  return createPortal(
    <div className="tour" role="dialog" aria-label="Store walkthrough">
      <header className="tour-top"><span className="eyebrow">{title ?? "Store walkthrough"}</span><button type="button" className="btn" onClick={() => { stop(); onClose(); }}>Close</button></header>
      {!done ? (
        <div className="tour-stage">
          <div className="tour-view">
            <div className="tour-cam" style={cam}>
              {html ? <LiveFrame key={step.n} html={html} role={step.role} onBox={(bx) => setLbox((m) => ({ ...m, [step.n]: bx }))} /> : imgs[step.n] ? /* eslint-disable-next-line @next/next/no-img-element */ <img src={imgs[step.n] as string} alt="" className="tour-shot" /> : <Wire kind={step.page_kind} preview={step.preview} />}
              <span key={`c${step.n}${waiting}`} className="tour-click" hidden={waiting} style={{ left: `${(b.x + b.w * 0.55) * 100}%`, top: `${(b.y + b.h * 0.55) * 100}%`, ["--z" as string]: 1 / s }} />
              <span className="tour-cursor" aria-hidden="true" style={{ left: `${(b.x + b.w * 0.55) * 100}%`, top: `${(b.y + b.h * 0.55) * 100}%`, transform: `scale(${1 / s})` }}>
                <svg viewBox="0 0 24 24" width="26" height="26"><path d="M4 2l15 9-6.5 1.6L9.2 19z" fill="#fff" stroke="#0b0f17" strokeWidth="1.6" strokeLinejoin="round" /></svg>
              </span>
              <span key={step.n} className="tour-ring" hidden={waiting || (!!html && lbox[step.n] === null)} style={{ left: `${b.x * 100}%`, top: `${b.y * 100}%`, width: `${b.w * 100}%`, height: `${b.h * 100}%` }} />
            </div>
            <span className="tour-scan" aria-hidden="true" />
            {!html && !imgs[step.n] && <span className="tour-note">Drawn from your scanned data</span>}{html && <span className="tour-note live">Live page</span>}
          </div>
          <aside className="tour-say" key={step.n}>
            <div className={`tour-orb ${orb}`}><Orb state={orb} level={level} size={250} /></div>
            <div className="tour-agent"><span className="tour-count">{step.n + 1} of {steps.length}</span>
              <p className="tour-who" aria-live="polite">{orb === "thinking" ? "Getting ready…" : `${step.agent ?? "Your team"} ${step.n === 0 ? "is opening the briefing" : "reports"}`}</p></div>
            <div className="tour-team" aria-label="Agents reporting">{Array.from(new Set(steps.map((x) => x.agent).filter(Boolean))).map((a) => <span key={a} className={a === step.agent ? "on" : ""}>{a}</span>)}</div>
            {cc && <p className="tour-line">{step.say}</p>}
            {!cc && <span className="sr-only" aria-live="polite">{step.say}</span>}
            {step.fix && href && <Link href={href} className="btn primary" onClick={stop}>Draft the fix</Link>}
          </aside>
        </div>
      ) : (
        <div className="tour-end">
          <h2>That is the picture.</h2>
          <ol>{steps.filter((x) => x.fix).map((x) => <li key={x.n}>{x.fix?.title}</li>)}</ol>
          <div className="row"><Link href={steps.find((x) => x.fix) && fixHref ? (fixHref(steps.find((x) => x.fix) as TourStep) ?? "#") : "#"} className="btn primary" onClick={stop}>Open priorities</Link>
            <button type="button" className="btn" onClick={() => { setDone(false); setI(0); setPlaying(true); }}>Replay</button>
            {onShare && <button type="button" className="btn" onClick={async () => { const u = await onShare(); setShareUrl(u); if (u) navigator.clipboard?.writeText(u); }}>{shareUrl ? "Link copied" : "Share link"}</button>}</div>
          {shareUrl && <p className="muted small">Anyone with this link can watch for 7 days. It shows the words and pictures only.</p>}
        </div>
      )}
      <footer className="tour-bar">
        <button type="button" className="btn" onClick={() => { stop(); setDone(false); setI((n) => Math.max(0, n - 1)); }} aria-label="Previous">Back</button>
        <button type="button" className="btn primary" onClick={() => setPlaying((p) => !p)}>{playing ? "Pause" : "Play"}</button>
        <button type="button" className="btn" onClick={next} aria-label="Next">Next</button>
        <div className="tour-dots" role="tablist">{steps.map((x) => <button key={x.n} type="button" role="tab" aria-selected={x.n === i && !done} className={x.n < i || done ? "d done" : x.n === i ? "d on" : "d"} onClick={() => { stop(); setDone(false); setI(x.n); }} aria-label={`Step ${x.n + 1}`} />)}</div>
        <button type="button" className="btn" onClick={() => setSpeed(SPEEDS[(SPEEDS.indexOf(speed) + 1) % SPEEDS.length])}>{speed}x</button>
        <button type="button" className="btn" onClick={cycle}>{voice === "browser" ? "Voice: browser" : voice === "neural" ? `Voice: ${prefs?.voice ?? "Aoede"}` : "Voice off"}</button>
        <button type="button" className={`btn ${cc ? "primary" : ""}`} onClick={() => setCc((c) => !c)} aria-pressed={cc}>Captions</button>
      </footer>
    </div>,
    document.body,
  );
}
