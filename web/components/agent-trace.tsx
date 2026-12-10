"use client";
import { useApi, type AgentTraceT, type TraceStep } from "@/lib/api";

const LABEL: Record<TraceStep["kind"], string> = { open: "Open", detect: "Detect", page: "Read", score: "Score", plan: "Plan", read: "Tool", observe: "See", draft: "Draft", check: "Verify", repair: "Fix", final: "Done", error: "Stopped" };

/** The audit and the agent, step by step: shown live while they run and kept afterwards. Every step is a real action recorded by the server. */
export function AgentTrace({ token, storeId, running }: { token: string; storeId: string; running: boolean }) {
  const tr = useApi<AgentTraceT>(token, `/v1/stores/${storeId}/audit/trace?live=${running ? 1 : 0}`, { pollMs: 1200, poll: (d) => d.running });
  const steps = tr.data?.steps ?? [];
  if (!running && steps.length === 0) return null;
  const secs = steps.length ? steps[steps.length - 1].t : 0;
  const body = (
    <ol className="trace" aria-live="polite">
      {steps.map((s) => (
        <li key={s.i} className={`step k-${s.kind} ${s.ok === false ? "bad" : s.ok ? "good" : ""}`}>
          <span className="kind">{LABEL[s.kind] ?? s.kind}</span><span className="txt">{s.text}</span><span className="tm">{s.t}s</span>
        </li>))}
      {running && <li className="step working"><span className="kind">...</span><span className="txt">Working</span><span className="dots" aria-hidden="true"><i /><i /><i /></span></li>}
    </ol>);
  if (running) return <section className="panel agent-panel"><header className="panel-head"><div><h2>Agent at work</h2><p className="panel-hint">What it is doing right now. It reads pages, drafts, checks its own work against the real page, and fixes what fails.</p></div></header>{body}</section>;
  return <details className="acc agent-panel"><summary><span>How the agent worked</span><small>{steps.length} steps in {secs}s</small></summary><section className="inner">{body}</section></details>;
}
