"use client";
import type { ReactNode } from "react";
import Link from "next/link";

export function Chip({ kind, children, title }: { kind: "good" | "warn" | "high" | "open" | "neutral" | "done"; children: ReactNode; title?: string }) {
  return <span className={`chip chip-${kind}`} title={title}>{children}</span>;
}
export function Loading({ what = "Loading", lines = 3 }: { what?: string; lines?: number }) {
  return (
    <div className="loader" role="status" aria-live="polite">
      <div className="loader-top"><span className="spinner" aria-hidden="true" /><span className="loader-label">{what.replace(/[….]+$/, "")}</span></div>
      <div className="skel" aria-hidden="true">{Array.from({ length: lines }, (_, i) => <span key={i} style={{ width: `${92 - i * 14}%` }} />)}</div>
    </div>
  );
}
export function ErrorBox({ message, onRetry }: { message: string; onRetry?: () => void }) {
  return <div className="state error" role="alert"><p>{message}</p>{onRetry && <button type="button" className="btn" onClick={onRetry}>Try again</button>}</div>;
}
/** A failed audit. A store that blocks automated visitors gets a plain explanation and next steps instead of a bare error line. */
export function AuditError({ message, host, onRetry }: { message: string; host: string; onRetry?: () => void }) {
  const code = /HTTP (\d{3})/.exec(message)?.[1];
  if (!code || !/bot protection|automated visitors/i.test(message)) return <ErrorBox message={message} onRetry={onRetry} />;
  return (
    <section className="state error blocked" role="alert">
      <span className="chip chip-high">HTTP {code}, access denied</span>
      <h2>{host.replace(/^www\./, "")} does not let ConvertIQ read it</h2>
      <p>ConvertIQ reads public pages the way a visitor does. This store&apos;s bot protection refuses automated visitors, and its public product list and sitemap are closed too, so there is nothing to audit. This is the store&apos;s own setting, not a problem with your link.</p>
      <h3>What you can do</h3>
      <ul>
        <li><b>Try another store.</b> Stores on Shopify, WooCommerce and similar platforms usually allow public reads.</li>
        <li><b>If it is your own store,</b> allow the user agent <code>ConvertIQ-Auditor</code> in your firewall or bot protection, then run the audit again.</li>
      </ul>
      {onRetry && <button type="button" className="btn" onClick={onRetry}>Run the audit again</button>}
    </section>
  );
}
export function Card({ title, children, aside, hint }: { title?: string; children: ReactNode; aside?: ReactNode; hint?: string }) {
  return <section className="panel">{(title || aside) && <header className="panel-head"><div>{title && <h2>{title}</h2>}{hint && <p className="panel-hint">{hint}</p>}</div>{aside}</header>}{children}</section>;
}
export function PageHeader({ title, lede, action }: { title: string; lede: ReactNode; action?: ReactNode }) {
  return <header className="page-head head-flex"><div><h1>{title}</h1><p className="lede">{lede}</p></div>{action}</header>;
}
export function Logo({ size = 36 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 64 64" aria-hidden="true" className="logo">
      <defs><linearGradient id="lg" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stopColor="#14b8a6" /><stop offset="1" stopColor="#0ea5e9" /></linearGradient></defs>
      <rect width="64" height="64" rx="15" fill="url(#lg)" />
      <path d="M14 44l12-14 9 8 15-20" fill="none" stroke="#fff" strokeWidth="5" strokeLinecap="round" strokeLinejoin="round" /><circle cx="50" cy="18" r="4.5" fill="#fff" />
    </svg>
  );
}
export const Icon = ({ d }: { d: string }) => <svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d={d} /></svg>;
export const ICONS = {
  store: "M4 9l1-5h14l1 5M4 9v11h16V9M4 9c0 2 4 2 4 0 0 2 4 2 4 0 0 2 4 2 4 0 0 2 4 2 4 0M10 20v-5h4v5",
  flask: "M9 3h6M10 3v6L4.5 19a1.5 1.5 0 001.3 2h12.4a1.5 1.5 0 001.3-2L14 9V3M7.5 15h9",
  bulb: "M9 18h6M10 21h4M12 3a6 6 0 00-3.5 10.9c.6.5 1 1.2 1 2.1h5c0-.9.4-1.6 1-2.1A6 6 0 0012 3z",
  grid: "M4 4h7v7H4zM13 4h7v7h-7zM4 13h7v7H4zM13 13h7v7h-7z",
  gear: "M12 15a3 3 0 100-6 3 3 0 000 6zM19.4 15a1.7 1.7 0 00.3 1.8l.1.1a2 2 0 11-2.8 2.8l-.1-.1a1.7 1.7 0 00-1.8-.3 1.7 1.7 0 00-1 1.5V21a2 2 0 11-4 0v-.1a1.7 1.7 0 00-1.1-1.5 1.7 1.7 0 00-1.8.3l-.1.1a2 2 0 11-2.8-2.8l.1-.1a1.7 1.7 0 00.3-1.8 1.7 1.7 0 00-1.5-1H3a2 2 0 110-4h.1a1.7 1.7 0 001.5-1.1 1.7 1.7 0 00-.3-1.8l-.1-.1a2 2 0 112.8-2.8l.1.1a1.7 1.7 0 001.8.3H9a1.7 1.7 0 001-1.5V3a2 2 0 114 0v.1a1.7 1.7 0 001 1.5 1.7 1.7 0 001.8-.3l.1-.1a2 2 0 112.8 2.8l-.1.1a1.7 1.7 0 00-.3 1.8V9a1.7 1.7 0 001.5 1H21a2 2 0 110 4h-.1a1.7 1.7 0 00-1.5 1z",
  check: "M5 13l4 4L19 7", pulse: "M3 12h4l3-8 4 16 3-8h4", cart: "M3 4h2l2.4 11h10l2-8H7M9 20a1 1 0 100-2 1 1 0 000 2zM17 20a1 1 0 100-2 1 1 0 000 2z", users: "M16 11a4 4 0 10-8 0M4 20a8 8 0 0116 0", money: "M12 3v18M16 7.5C16 6 14.5 5 12 5s-4 1-4 2.5S9.5 10 12 10.5s4 1.5 4 3-1.5 3-4 3-4-1-4-2.5",
};
export function Kpi({ icon, tone, value, label, sub }: { icon: string; tone: "blue" | "green" | "orange" | "violet"; value: ReactNode; label: string; sub?: ReactNode }) {
  return <div className={`kpi kpi-${tone}`}><span className="kpi-icon"><Icon d={icon} /></span><div><div className="kpi-value">{value}</div><div className="kpi-label">{label}</div>{sub && <div className="kpi-sub">{sub}</div>}</div></div>;
}
export function EmptyViz({ icon, title, text, href, cta, onClick }: { icon: string; title: string; text: string; href?: string; cta?: string; onClick?: () => void }) {
  return (
    <div className="empty-viz"><span className="empty-icon"><Icon d={icon} /></span><strong>{title}</strong><p>{text}</p>
      {cta && (href ? <Link href={href} className="btn primary">{cta}</Link> : <button type="button" className="btn primary" onClick={onClick}>{cta}</button>)}
    </div>
  );
}
export function ScoreRing({ score, size = 120 }: { score: number | null; size?: number }) {
  const R = 46, C = 2 * Math.PI * R, v = score ?? 0;
  const color = score === null ? "var(--muted)" : score >= 80 ? "#16a36a" : score >= 60 ? "#e0a02a" : "#e5663d";
  return (
    <svg viewBox="0 0 120 120" width={size} height={size} role="img" aria-label={score === null ? "No score yet" : `Audit score ${score} out of 100`}>
      <circle cx="60" cy="60" r={R} fill="none" stroke="var(--line)" strokeWidth="11" />
      <circle cx="60" cy="60" r={R} fill="none" stroke={color} strokeWidth="11" strokeLinecap="round" strokeDasharray={C} strokeDashoffset={C * (1 - v / 100)} transform="rotate(-90 60 60)" style={{ transition: "stroke-dashoffset .8s ease" }} />
      <text x="60" y="66" textAnchor="middle" fontSize="28" fontWeight="700" fill="var(--text)">{score === null ? "–" : Math.round(score)}</text>
    </svg>
  );
}
export function Spark({ values, color = "var(--accent)" }: { values: number[]; color?: string }) {
  if (values.length < 2) return null;
  const W = 120, H = 34, max = Math.max(1, ...values), pts = values.map((v, i) => `${(i / (values.length - 1)) * W},${H - 3 - (v / max) * (H - 6)}`).join(" ");
  return <svg viewBox={`0 0 ${W} ${H}`} width="100%" height={H} preserveAspectRatio="none" aria-hidden="true"><polyline points={pts} fill="none" stroke={color} strokeWidth="2" strokeLinejoin="round" strokeLinecap="round" /></svg>;
}
export const PLATFORM_TONE: Record<string, string> = { shopify: "#95bf47", woocommerce: "#9b5c8f", bigcommerce: "#34313f", magento: "#f26322", wix: "#0c6efc", squarespace: "#222", unknown: "#8a96ad", wordpress: "#21759b", prestashop: "#df0067" };
export function PlatformBadge({ platform }: { platform: string }) {
  const label = ({ shopify: "Shopify", woocommerce: "WooCommerce", bigcommerce: "BigCommerce", magento: "Magento", wix: "Wix", squarespace: "Squarespace", wordpress: "WordPress", prestashop: "PrestaShop", salesforce: "Salesforce Commerce", sap: "SAP Commerce", vtex: "VTEX", shopware: "Shopware", opencart: "OpenCart", webflow: "Webflow", ecwid: "Ecwid", shoplazza: "Shoplazza", shopline: "Shopline", nopcommerce: "nopCommerce", commercetools: "commercetools", godaddy: "GoDaddy", weebly: "Weebly", drupal: "Drupal", craft: "Craft CMS" } as Record<string, string>)[platform] ?? "Custom store";
  return <span className="plat"><i style={{ background: PLATFORM_TONE[platform] ?? PLATFORM_TONE.unknown }} />{label}</span>;
}
export const DECISION: Record<string, { label: string; kind: "good" | "warn" | "high" | "open" | "neutral" }> = {
  ship: { label: "Ship it", kind: "good" }, keep_running: { label: "Keep running", kind: "open" }, stop: { label: "Stop", kind: "high" }, no_effect: { label: "No difference", kind: "neutral" }, invalid_rerun: { label: "Invalid, rerun", kind: "high" }, not_enough_data: { label: "No data yet", kind: "neutral" },
};
export function fmtPct(x: number | null | undefined, d = 2) { return x == null ? "–" : (x * 100).toFixed(d) + "%"; }
