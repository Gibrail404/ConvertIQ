"use client";
import { useSession } from "@/components/providers";
import { SERVER, useApi } from "@/lib/api";
import { Card, PageHeader } from "@/components/ui";

export default function Settings() {
  const { session, signOut } = useSession();
  const meta = useApi<{ version: string; llm_configured: boolean }>(session.token, "/v1/meta");
  return (
    <>
      <PageHeader title="Settings" lede="Your account and how ConvertIQ is connected." />
      <Card title="Account"><ul className="plain"><li><b>Name</b> {session.name}</li><li><b>Email</b> {session.email}</li></ul><div className="row"><button className="btn" type="button" onClick={signOut}>Sign out</button></div></Card>
      <Card title="Service" hint="Read-only information about the backend this page talks to.">
        <ul className="plain"><li><b>API</b> <code>{SERVER}</code></li><li><b>Version</b> {meta.data?.version ?? "…"}</li><li><b>AI explanations</b> {meta.data ? (meta.data.llm_configured ? "On (every number is checked against the statistics)" : "Off. Verdicts use fixed templates") : "…"}</li></ul>
      </Card>
      <Card title="How your data is handled"><ul className="plain"><li>Audits read public pages only, one request at a time.</li><li>The snippet sends an anonymous visitor id and page, add-to-cart and purchase events. No names, emails or card data.</li><li>You can delete a store and all its data from its page at any time.</li></ul></Card>
    </>
  );
}
