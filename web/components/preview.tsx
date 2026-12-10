"use client";
import { useEffect, useRef, useState } from "react";
import { SERVER } from "@/lib/api";

/** (The API already serves the page with a sandboxing CSP and no scripts, so no sandbox attribute is added here: both together render blank.) Shows a suggested change on the real store page, with Before and After buttons. The page is rendered by the API without scripts. */
export function PreviewModal({ recId, title, example, verified, onClose }: { recId: string; title: string; example?: boolean; verified?: { selector: string; action: string; before: string; after: string }; onClose: () => void }) {
  const [view, setView] = useState<"before" | "after">("after");
  const src = `${SERVER}/v1/preview/${recId}?view=${view}`;
  // Render the store page at a real desktop width (1280px) and scale it down to fit the modal, so desktop-only elements are visible.
  const box = useRef<HTMLDivElement>(null);
  const [fit, setFit] = useState({ scale: 1, h: 600 });
  useEffect(() => {
    const el = box.current; if (!el) return;
    const measure = () => { const sc = Math.min(1, el.clientWidth / 1280); setFit({ scale: sc, h: el.clientHeight / sc }); };
    measure(); const ro = new ResizeObserver(measure); ro.observe(el); return () => ro.disconnect();
  }, []);
  return (
    <div className="modal-back" onClick={onClose}>
      <div className="modal card preview-modal" onClick={(e) => e.stopPropagation()}>
        <div className="preview-bar">
          <div><h2>{title}</h2><p className="muted small">The real store page, read live. Only the highlighted part is changed. Nothing is changed on the store.{example ? " This is an example placement: the wording is a placeholder for you to write." : ""}</p></div>
          <div className="seg" role="group" aria-label="View">
            <button type="button" className={view === "before" ? "on" : ""} onClick={() => setView("before")}>Before</button>
            <button type="button" className={view === "after" ? "on" : ""} onClick={() => setView("after")}>After</button>
          </div>
          <a className="btn" href={src} target="_blank" rel="noreferrer">Open in new tab</a>
          <button type="button" className="btn" onClick={onClose}>Close</button>
        </div>
        {verified && <div className="diff"><div><b>Before</b><span>{verified.before || "(empty)"}</span></div><div><b>After</b><span>{verified.after || "(empty)"}</span></div><code>{verified.selector}</code></div>}
        <div ref={box} className="preview-box">
          <iframe key={view} title={`${view} preview`} src={src} className="preview-frame" style={{ width: 1280, height: fit.h, transform: `scale(${fit.scale})` }} />
        </div>
      </div>
    </div>
  );
}
