"use client";
import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import type { CatalogProduct } from "@/lib/api";

type Note = { side: "l" | "r"; y: number; title: string; text: string; tone: "ok" | "warn" | "bad" };

/** Turns one product's data into hand-written style notes, each pointing at the photo. Everything shown is a value read from the store. */
export function notesFor(p: CatalogProduct): Note[] {
  const money = p.price == null ? null : `${p.currency ?? ""} ${p.price}`.trim();
  return [
    { side: "r", y: 16, title: "Price", text: money ?? "no price found", tone: money ? "ok" : "bad" },
    { side: "l", y: 30, title: "Brand", text: p.vendor || "no brand set", tone: p.vendor ? "ok" : "warn" },
    { side: "r", y: 44, title: "Photos", text: `${p.images} ${p.images === 1 ? "photo" : "photos"}${p.images < 3 ? ", aim for 3+" : ""}`, tone: p.images >= 3 ? "ok" : p.images === 0 ? "bad" : "warn" },
    { side: "l", y: 60, title: "Description", text: `${p.description_words} words${p.description_words < 30 ? ", too thin" : ""}`, tone: p.description_words >= 30 ? "ok" : p.description_words === 0 ? "bad" : "warn" },
    { side: "r", y: 76, title: "Stock", text: p.in_stock == null ? "not reported" : p.in_stock ? "in stock" : "sold out", tone: p.in_stock === false ? "warn" : "ok" },
    { side: "l", y: 88, title: "Variants", text: `${p.variants} ${p.variants === 1 ? "option" : "options"}`, tone: "ok" },
  ];
}

export function Photo({ src, alt }: { src: string | null; alt: string }) {
  const [bad, setBad] = useState(false);
  if (!src || bad) return <div className="photo ph" aria-hidden="true"><span>No photo</span></div>;
  // eslint-disable-next-line @next/next/no-img-element
  return <img className="photo" src={src} alt={alt} loading="lazy" referrerPolicy="no-referrer" onError={() => setBad(true)} />;
}

/** The product in the middle, notes on both sides, curved arrows that draw themselves one after another. */
export function ProductAnatomy({ p, stagger = 0.35 }: { p: CatalogProduct; stagger?: number }) {
  const notes = notesFor(p);
  return (
    <figure className="anat" aria-label={`Anatomy of ${p.title}`}>
      <figcaption className="anat-title">{p.title}</figcaption>
      <div className="anat-grid">
        <div className="anat-col l">{notes.filter((n) => n.side === "l").map((n, i) => <Callout key={n.title} n={n} delay={(i * 2 + 1) * stagger} />)}</div>
        <div className="anat-photo"><Photo src={p.image} alt={p.title} /><span className="scanline" aria-hidden="true" /></div>
        <div className="anat-col r">{notes.filter((n) => n.side === "r").map((n, i) => <Callout key={n.title} n={n} delay={(i * 2 + 2) * stagger} />)}</div>
        <svg className="anat-arrows" viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">
          {notes.map((n, i) => {
            const idx = notes.filter((m) => m.side === n.side).indexOf(n);
            const y0 = n.side === "l" ? [27, 55, 83][idx] ?? 50 : [14, 41, 68][idx] ?? 50;
            const x0 = n.side === "l" ? 30 : 70, x1 = n.side === "l" ? 40 : 60, y1 = 20 + n.y * 0.6;
            return <path key={n.title} className={`arrow ${n.tone}`} d={`M${x0} ${y0} C ${x0 + (n.side === "l" ? 6 : -6)} ${y0 - 10}, ${x1 + (n.side === "l" ? -4 : 4)} ${y1 + 8}, ${x1} ${y1}`} style={{ animationDelay: `${(i + 1) * stagger}s` }} vectorEffect="non-scaling-stroke" />;
          })}
        </svg>
      </div>
    </figure>
  );
}
function Callout({ n, delay }: { n: Note; delay: number }) {
  return <div className={`callout-note ${n.tone}`} style={{ animationDelay: `${delay}s` }}><b>{n.title}</b><span>{n.text}</span></div>;
}

/** Floating detail card shown beside a product card while hovering. Rendered on <body> so no parent can clip it. */
function HoverDetail({ p, rect }: { p: CatalogProduct; rect: DOMRect }) {
  if (typeof document === "undefined") return null;
  const W = 280, gap = 14;
  const right = rect.right + gap + W < window.innerWidth;
  const left = right ? rect.right + gap : Math.max(8, rect.left - gap - W);
  const top = Math.min(Math.max(8, rect.top - 20), Math.max(8, window.innerHeight - 420));
  const notes = notesFor(p);
  const flags = p.issues.filter((x) => x !== "out_of_stock");
  return createPortal(
    <div className="hover-detail" style={{ left, top, width: W }} role="tooltip">
      <div className="hd-img"><Photo src={p.image} alt="" /></div>
      <div className="hd-body">
        <b className="hd-title">{p.title}</b>
        <span className="hd-price">{p.price == null ? "No price found" : `${p.currency ?? ""} ${p.price}`.trim()}{p.vendor ? ` · ${p.vendor}` : ""}</span>
        <ul className="hd-facts">{notes.filter((n) => ["Photos", "Description", "Stock", "Variants"].includes(n.title)).map((n) => <li key={n.title} className={n.tone}><i />{n.title}<span>{n.text}</span></li>)}</ul>
        <span className={`hd-verdict ${flags.length ? "warn" : "ok"}`}>{flags.length ? `${flags.length} to fix` : "Looks good"}</span>
        <span className="hd-hint">Click for the full breakdown</span>
      </div>
    </div>,
    document.body,
  );
}

/** A product card: photo, name, price. Hover shows the detail card, click opens the annotated view. */
export function ProductCard({ p, i = 0, onOpen }: { p: CatalogProduct; i?: number; onOpen?: (p: CatalogProduct) => void }) {
  const flags = p.issues.filter((x) => x !== "out_of_stock");
  const ref = useRef<HTMLButtonElement>(null);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const [rect, setRect] = useState<DOMRect | null>(null);
  const show = () => { if (timer.current) clearTimeout(timer.current); timer.current = setTimeout(() => { if (ref.current) setRect(ref.current.getBoundingClientRect()); }, 180); };
  const hide = () => { if (timer.current) clearTimeout(timer.current); setRect(null); };
  useEffect(() => { if (!rect) return; const off = () => setRect(null); window.addEventListener("scroll", off, true); return () => window.removeEventListener("scroll", off, true); }, [rect]);   // the card is placed from a measured position, so drop it when the page moves
  return (
    <>
      <button ref={ref} type="button" className="prod-card" style={{ animationDelay: `${Math.min(i, 14) * 70}ms` }} onClick={() => { hide(); onOpen?.(p); }} onMouseEnter={show} onMouseLeave={hide} onFocus={show} onBlur={hide} aria-label={`Open ${p.title}`}>
        <div className="prod-img"><Photo src={p.image} alt="" />{p.in_stock === false && <span className="sold">Sold out</span>}{flags.length > 0 && <span className="flag" title={flags.join(", ")}>{flags.length}</span>}</div>
        <div className="prod-meta"><span className="prod-title">{p.title}</span><span className="prod-price">{p.price == null ? "No price" : `${p.currency ?? ""} ${p.price}`.trim()}</span></div>
      </button>
      {rect && <HoverDetail p={p} rect={rect} />}
    </>
  );
}

export function AnatomyModal({ p, onClose }: { p: CatalogProduct; onClose: () => void }) {
  // rendered on <body>: cards use backdrop-filter, which would otherwise pin a fixed overlay to the card instead of the window
  if (typeof document === "undefined") return null;
  return createPortal(
    <div className="modal-back" onMouseDown={onClose} role="presentation">
      <div className="anat-modal" role="dialog" aria-label="Product anatomy" onMouseDown={(e) => e.stopPropagation()}>
        <button type="button" className="btn anat-x" onClick={onClose} aria-label="Close">Close</button>
        <ProductAnatomy p={p} />
        <p className="muted small" style={{ textAlign: "center" }}><a href={p.url} target="_blank" rel="noreferrer">Open the product page</a>{p.issues.filter((x) => x !== "out_of_stock").length === 0 ? " · nothing obvious to fix" : ""}</p>
      </div>
    </div>,
    document.body,
  );
}
