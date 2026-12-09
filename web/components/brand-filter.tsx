"use client";
import { useEffect, useState } from "react";

const KEY = "convertiq-brand";

/** The brand (store) chosen in the filter. Kept between pages and visits; "all" means no filter. */
export function useBrandFilter(): [string, (v: string) => void] {
  const [brand, setBrand] = useState("all");
  useEffect(() => { try { setBrand(localStorage.getItem(KEY) || "all"); } catch { /* storage blocked: filter just resets */ } }, []);
  return [brand, (v: string) => { setBrand(v); try { localStorage.setItem(KEY, v); } catch { /* ignore */ } }];
}

export function brandsOf(items: { store_id?: string; store_name?: string }[]) {
  const m = new Map<string, { id: string; name: string; n: number }>();
  for (const i of items) if (i.store_id) { const b = m.get(i.store_id) ?? { id: i.store_id, name: i.store_name || i.store_id, n: 0 }; b.n++; m.set(i.store_id, b); }
  return [...m.values()].sort((a, b) => a.name.localeCompare(b.name));
}

export function BrandFilter({ items, value, onChange }: { items: { store_id?: string; store_name?: string }[]; value: string; onChange: (v: string) => void }) {
  const brands = brandsOf(items);
  if (brands.length < 2) return null;
  return (
    <label className="brand-filter">Brand
      <select className="select" value={brands.some((b) => b.id === value) ? value : "all"} onChange={(e) => onChange(e.target.value)} aria-label="Filter by brand">
        <option value="all">All brands ({items.length})</option>
        {brands.map((b) => <option key={b.id} value={b.id}>{b.name} ({b.n})</option>)}
      </select>
    </label>
  );
}

/** True when the item belongs to the chosen brand, or no valid brand is chosen. */
export function inBrand(item: { store_id?: string }, brand: string, all: { store_id?: string }[]) {
  return brand === "all" || !all.some((x) => x.store_id === brand) || item.store_id === brand;
}
