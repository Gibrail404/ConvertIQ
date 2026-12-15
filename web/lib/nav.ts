/** One place for every name shown in navigation, so the same thing is never called two different things. */
export const STORE_TABS: { path: string; label: string; hint: string }[] = [
  { path: "", label: "Overview", hint: "Score and what the scan found" },
  { path: "/catalog", label: "Catalog", hint: "Products and collections read" },
  { path: "/health", label: "Health", hint: "Scores and findings" },
  { path: "/opportunities", label: "Priorities", hint: "What to fix first" },
  { path: "/fixes", label: "Fixes", hint: "Drafts to approve and check" },
  { path: "/merch", label: "Collections", hint: "Collections and duplicate products" },
  { path: "/monitor", label: "Monitoring", hint: "Schedule, alerts, competitors" },
];
