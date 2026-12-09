"use client";
import { useState } from "react";
import { SERVER } from "@/lib/api";

/** (The API already serves the page with a sandboxing CSP and no scripts, so no sandbox attribute is added here: both together render blank.) Shows a suggested change on the real store page, with Before and After buttons. The page is rendered by the API without scripts. */
export function PreviewModal({ recId, title, onClose }: { recId: string; title: string; onClose: () => void }) {
  const [view, setView] = useState<"before" | "after">("after");
  const src = `${SERVER}/v1/preview/${recId}?view=${view}`;
  return (
    <div className="modal-back" onClick={onClose}>
      <div className="modal card preview-modal" onClick={(e) => e.stopPropagation()}>
        <div className="preview-bar">
          <div><h2>{title}</h2><p className="muted small">The real store page, read live. Only the highlighted part is changed. Nothing is changed on the store.</p></div>
          <div className="seg" role="group" aria-label="View">
            <button type="button" className={view === "before" ? "on" : ""} onClick={() => setView("before")}>Before</button>
            <button type="button" className={view === "after" ? "on" : ""} onClick={() => setView("after")}>After</button>
          </div>
          <a className="btn" href={src} target="_blank" rel="noreferrer">Open in new tab</a>
          <button type="button" className="btn" onClick={onClose}>Close</button>
        </div>
        <iframe key={view} title={`${view} preview`} src={src} className="preview-frame" />
      </div>
    </div>
  );
}
