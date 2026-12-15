"use client";
import { useEffect, useMemo, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { useApi, type Store } from "@/lib/api";
import { STORE_TABS } from "@/lib/nav";

type Item = { group: string; label: string; hint?: string; href: string };

/** Ctrl or Cmd + K: jump to any page, store, or a tab of the store you are in. */
export function Palette({ token, path, open, onClose }: { token: string; path: string; open: boolean; onClose: () => void }) {
  const router = useRouter();
  const stores = useApi<Store[]>(token, "/v1/stores");
  const [q, setQ] = useState(""), [sel, setSel] = useState(0);
  const input = useRef<HTMLInputElement>(null);
  const current = /^\/stores\/([^/]+)/.exec(path)?.[1];
  const items = useMemo<Item[]>(() => {
    const base: Item[] = [
      { group: "Go to", label: "Home", href: "/dashboard" }, { group: "Go to", label: "Stores", href: "/stores" }, { group: "Go to", label: "Compare stores", href: "/portfolio" },
      { group: "Go to", label: "A/B tests", href: "/experiments" }, { group: "Go to", label: "Test ideas", href: "/recommendations" }, { group: "Go to", label: "How scores work", href: "/rules" }, { group: "Go to", label: "Settings", href: "/settings" },
    ];
    const tabs: Item[] = current ? STORE_TABS.map((t) => ({ group: "This store", label: t.label, hint: t.hint, href: `/stores/${current}${t.path}` })) : [];
    const st: Item[] = (stores.data ?? []).map((s) => ({ group: "Stores", label: s.name || s.host, hint: s.host, href: `/stores/${s.id}` }));
    return [...tabs, ...base, ...st];
  }, [current, stores.data]);
  const shown = items.filter((i) => `${i.label} ${i.hint ?? ""}`.toLowerCase().includes(q.toLowerCase())).slice(0, 30);
  useEffect(() => { if (open) { setQ(""); setSel(0); setTimeout(() => input.current?.focus(), 30); } }, [open]);
  useEffect(() => setSel(0), [q]);
  if (!open) return null;
  const go = (i?: Item) => { if (i) { router.push(i.href); onClose(); } };
  return (
    <div className="pal-back" onMouseDown={onClose} role="presentation">
      <div className="pal" role="dialog" aria-label="Quick search" onMouseDown={(e) => e.stopPropagation()}>
        <input ref={input} value={q} onChange={(e) => setQ(e.target.value)} placeholder="Jump to a page or store" aria-label="Search"
          onKeyDown={(e) => { if (e.key === "ArrowDown") { e.preventDefault(); setSel((s) => Math.min(shown.length - 1, s + 1)); } else if (e.key === "ArrowUp") { e.preventDefault(); setSel((s) => Math.max(0, s - 1)); } else if (e.key === "Enter") go(shown[sel]); else if (e.key === "Escape") onClose(); }} />
        <ul role="listbox">
          {shown.length === 0 && <li className="grp">Nothing matches</li>}
          {shown.map((i, n) => (
            <li key={i.group + i.href + i.label} role="option" aria-selected={n === sel} className={n === sel ? "sel" : ""} onMouseEnter={() => setSel(n)} onClick={() => go(i)}>
              {i.label}<small>{i.hint ?? i.group}</small>
            </li>))}
        </ul>
      </div>
    </div>
  );
}
