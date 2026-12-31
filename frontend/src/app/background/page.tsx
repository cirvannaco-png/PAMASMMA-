"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import type { FormEvent } from "react";
import { useRouter } from "next/navigation";
import toast from "react-hot-toast";
import { useAuth } from "@/hooks/useAuth";
import {
  backgroundJobs,
  executionApprovals,
  type PrimeBackgroundJob,
  type PrimeExecutionApproval,
} from "@/lib/api";

export default function BackgroundWorkPage() {
  const router = useRouter();
  const { isAuthenticated, isRestoring } = useAuth();
  const [jobs, setJobs] = useState<PrimeBackgroundJob[]>([]);
  const [approvals, setApprovals] = useState<PrimeExecutionApproval[]>([]);
  const [loading, setLoading] = useState(true);
  const [busyApproval, setBusyApproval] = useState<string | null>(null);
  const [metrics, setMetrics] = useState<{ counts: Record<string, number>; leases: { active: number; expired: number }; observed_at: string } | null>(null);
  const [workflowObjective, setWorkflowObjective] = useState("");
  const [workflowScheduledAt, setWorkflowScheduledAt] = useState("");
  const [workflowJson, setWorkflowJson] = useState('[{"key":"contacts","agent":"researcher","description":"Search my contacts","action_class":"read","tool_name":"pamasmma.contacts.search","arguments":{"query":"Cirvanna"}}]');
  const [workflowBusy, setWorkflowBusy] = useState(false);
  const [nativeTools, setNativeTools] = useState<Array<{ name: string; action_class: string; description: string }>>([]);

  const refresh = useCallback(async () => {
    const [jobResult, approvalResult, metricsResult, nativeToolsResult] = await Promise.all([
      backgroundJobs.list(),
      executionApprovals.pending(),
      backgroundJobs.metrics(),
      backgroundJobs.nativeTools(),
    ]);
    setJobs(jobResult.jobs);
    setApprovals(approvalResult.approvals);
    setMetrics(metricsResult);
    setNativeTools(nativeToolsResult.tools);
  }, []);

  useEffect(() => {
    if (!isRestoring && !isAuthenticated) router.replace("/auth");
  }, [isAuthenticated, isRestoring, router]);

  useEffect(() => {
    if (!isAuthenticated) return;
    let active = true;
    Promise.all([backgroundJobs.list(), executionApprovals.pending(), backgroundJobs.metrics(), backgroundJobs.nativeTools()])
      .then(([jobResult, approvalResult, metricsResult, nativeToolsResult]) => {
        if (!active) return;
        setJobs(jobResult.jobs);
        setApprovals(approvalResult.approvals);
        setMetrics(metricsResult);
        setNativeTools(nativeToolsResult.tools);
      })
      .catch((error) => toast.error(error instanceof Error ? error.message : "Could not load background work."))
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [isAuthenticated]);

  async function createWorkflow(event: FormEvent) {
    event.preventDefault();
    if (!workflowObjective.trim()) return;
    let steps: Array<Record<string, unknown>>;
    try {
      const parsed: unknown = JSON.parse(workflowJson);
      if (!Array.isArray(parsed) || parsed.length < 1 || parsed.length > 30) throw new Error("Enter between 1 and 30 workflow steps.");
      steps = parsed as Array<Record<string, unknown>>;
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "Workflow JSON is invalid.");
      return;
    }
    setWorkflowBusy(true);
    try {
      const result = await backgroundJobs.createWorkflow({ objective: workflowObjective.trim(), steps: steps as never, scheduled_at: workflowScheduledAt ? new Date(workflowScheduledAt).toISOString() : undefined });
      setWorkflowObjective("");
      setWorkflowScheduledAt("");
      toast.success(result.approval_required_before_external_execution ? "Workflow queued for approval." : "Workflow queued.");
      await refresh();
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "Workflow could not be queued.");
    } finally { setWorkflowBusy(false); }
  }

  async function resolveApproval(id: string, decision: "approve" | "reject") {
    setBusyApproval(id);
    try {
      const result = await executionApprovals.resolve(id, decision);
      toast.success(result.notice || `Approval ${result.status}.`);
      await refresh();
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "Approval could not be updated.");
    } finally {
      setBusyApproval(null);
    }
  }

  async function cancelJob(job: PrimeBackgroundJob) {
    try {
      await backgroundJobs.cancel(job.id);
      toast.success("Job cancelled.");
      await refresh();
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "Job could not be cancelled.");
    }
  }

  if (isRestoring || !isAuthenticated) return null;

  return (
    <main className="min-h-[100dvh] bg-[#09090F] px-4 py-7 text-[#F5F0E8] sm:px-8">
      <div className="mx-auto max-w-6xl">
        <header className="mb-7 flex flex-wrap items-center justify-between gap-4">
          <div>
            <p className="font-mono text-[9px] tracking-[.2em] text-[#D8B76A]">PRIME / EXECUTION</p>
            <h1 className="mt-1 text-2xl font-semibold">Background work</h1>
            <p className="mt-2 max-w-2xl text-sm leading-6 text-[#A9A1B2]">Durable jobs, workflow plans and decisions that require elevated authorisation.</p>
          </div>
          <div className="flex gap-2">
            <button type="button" onClick={() => void refresh()} className="rounded-lg border border-white/10 px-3 py-2 text-xs text-[#C8C0D0]">Refresh</button>
            <Link href="/pamasmma" className="rounded-lg border border-white/10 px-3 py-2 text-xs text-[#C8C0D0]">← PAMASMMA</Link>
          </div>
        </header>

        <section className="mb-6 rounded-2xl border border-[#D8B76A]/15 bg-[#14121B] p-4">
          <p className="text-xs font-semibold text-[#E7CB8F]">Autonomy boundary</p>
          <p className="mt-2 text-xs leading-6 text-[#A9A1B2]">The worker executes project snapshots, allowlisted PAMASMMA native tools and explicitly bound MCP workflow steps. Native reads are owner-scoped; native writes and external writes require recorded approval. Remote MCP results are treated as untrusted, and uncertain external outcomes are never replayed automatically.</p>
        </section>

        <section className="mb-6 rounded-2xl border border-white/[.08] bg-[#14121B] p-5">
          <h2 className="text-sm font-semibold">Create an agent workflow</h2>
          <p className="mt-1 text-[10px] leading-5 text-[#91899D]">Use a registered PAMASMMA tool (no connector ID required) or bind a remote step to a connected MCP tool. Native writes and external writes enter the approval queue.</p>
          <form onSubmit={createWorkflow} className="mt-4 space-y-3">
            <input value={workflowObjective} onChange={(e)=>setWorkflowObjective(e.target.value)} required maxLength={2000} placeholder="What should the workflow accomplish?" className="w-full rounded-xl border border-white/10 bg-[#0D0C13] px-3 py-3 text-sm"/>
            <div className="rounded-xl border border-white/[.06] bg-[#0D0C13] p-3 text-[10px] leading-5 text-[#A9A1B2]"><p className="font-semibold text-[#E7CB8F]">Registered native tools</p><p className="mt-1">For native steps, omit connector_id. For remote MCP steps, provide connector_id and tool_name.</p><div className="mt-2 space-y-1">{nativeTools.map((tool) => <p key={tool.name}><span className="font-mono text-[#E7CB8F]">{tool.name}</span> <span className="text-[#91899D]">· {tool.action_class} · {tool.description}</span></p>)}</div></div>
            <textarea value={workflowJson} onChange={(e)=>setWorkflowJson(e.target.value)} rows={8} spellCheck={false} aria-label="Workflow steps JSON" className="w-full rounded-xl border border-white/10 bg-[#0D0C13] px-3 py-3 font-mono text-[10px] leading-5 text-[#CFC6D8]"/>
            <label className="flex flex-wrap items-center gap-3 text-[10px] text-[#91899D]">Schedule for (optional) <input type="datetime-local" value={workflowScheduledAt} onChange={(e)=>setWorkflowScheduledAt(e.target.value)} className="rounded-lg border border-white/10 bg-[#0D0C13] px-3 py-2 text-xs text-[#F5F0E8]"/></label>
            <button disabled={workflowBusy} className="rounded-xl bg-[#D8B76A] px-4 py-3 text-xs font-semibold text-[#17130B] disabled:opacity-50">{workflowBusy ? "Queueing…" : "Validate & queue workflow"}</button>
          </form>
        </section>

        <section className="mb-6 grid gap-3 sm:grid-cols-4">
          {[
            ["Queued", metrics?.counts.queued ?? 0],
            ["Running", metrics?.counts.running ?? 0],
            ["Active leases", metrics?.leases.active ?? 0],
            ["Expired leases", metrics?.leases.expired ?? 0],
          ].map(([label, value]) => <article key={String(label)} className="rounded-xl border border-white/[.07] bg-[#14121B] p-4"><p className="text-[10px] text-[#91899D]">{label}</p><p className="mt-2 font-mono text-xl text-[#E7CB8F]">{value}</p></article>)}
        </section>

        <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_minmax(300px,.75fr)]">
          <section className="rounded-2xl border border-white/[.08] bg-[#14121B] p-5">
            <div className="mb-4 flex items-center justify-between">
              <h2 className="text-sm font-semibold">Job ledger</h2>
              <span className="font-mono text-[9px] text-[#91899D]">{jobs.length} RECORDS</span>
            </div>
            {loading ? <p className="py-8 text-center text-xs text-[#91899D]">Loading jobs…</p> : jobs.length === 0 ? (
              <p className="rounded-xl border border-dashed border-white/10 p-7 text-center text-xs text-[#91899D]">No background jobs yet. Open a project and run its project intelligence snapshot to create the first job.</p>
            ) : (
              <div className="space-y-3">
                {jobs.map((job) => (
                  <article key={job.id} className="rounded-xl border border-white/[.07] bg-[#0D0C13] p-4">
                    <div className="flex flex-wrap items-start justify-between gap-3">
                      <div className="min-w-0">
                        <p className="text-xs font-semibold">{job.objective}</p>
                        <p className="mt-1 font-mono text-[9px] uppercase tracking-wider text-[#D8B76A]">{job.kind.replaceAll("_", " ")} · {job.status.replaceAll("_", " ")}</p>
                      </div>
                      {["queued", "retrying", "waiting_approval"].includes(job.status) && (
                        <button type="button" onClick={() => void cancelJob(job)} className="rounded-lg border border-red-400/20 px-2.5 py-1.5 text-[9px] text-red-300">Cancel</button>
                      )}
                    </div>
                    <div className="mt-3 flex flex-wrap gap-3 text-[9px] text-[#91899D]">
                      <span>Attempts {job.attempts}/{job.max_attempts}</span>
                      <span>Priority {job.priority}</span>
                      <span>{new Date(job.created_at).toLocaleString()}</span>
                    </div>
                    {job.error_code && <p className="mt-2 text-[10px] text-red-300">{job.error_code}</p>}
                    {job.result && <pre className="mt-3 max-h-48 overflow-auto whitespace-pre-wrap break-words rounded-lg bg-black/20 p-3 text-[9px] leading-5 text-[#A9A1B2]">{JSON.stringify(job.result, null, 2)}</pre>}
                  </article>
                ))}
              </div>
            )}
          </section>

          <section className="rounded-2xl border border-white/[.08] bg-[#14121B] p-5">
            <div className="mb-4 flex items-center justify-between">
              <h2 className="text-sm font-semibold">Approval queue</h2>
              <span className="font-mono text-[9px] text-[#91899D]">{approvals.length} PENDING</span>
            </div>
            {approvals.length === 0 ? <p className="rounded-xl border border-dashed border-white/10 p-6 text-center text-xs text-[#91899D]">No elevated actions are waiting for approval.</p> : (
              <div className="space-y-3">
                {approvals.map((approval) => (
                  <article key={approval.id} className="rounded-xl border border-white/[.07] bg-[#0D0C13] p-4">
                    <p className="text-xs font-semibold">{approval.action_summary}</p>
                    <p className="mt-2 font-mono text-[9px] text-[#D8B76A]">{approval.action_type.replaceAll("_", " ")}</p>
                    <p className="mt-2 text-[9px] text-[#91899D]">Expires {new Date(approval.expires_at).toLocaleString()}</p>
                    <div className="mt-4 flex gap-2">
                      <button type="button" disabled={busyApproval === approval.id} onClick={() => void resolveApproval(approval.id, "approve")} className="flex-1 rounded-lg border border-emerald-400/20 px-3 py-2 text-[10px] text-emerald-300 disabled:opacity-50">Approve plan</button>
                      <button type="button" disabled={busyApproval === approval.id} onClick={() => void resolveApproval(approval.id, "reject")} className="flex-1 rounded-lg border border-red-400/20 px-3 py-2 text-[10px] text-red-300 disabled:opacity-50">Reject</button>
                    </div>
                  </article>
                ))}
              </div>
            )}
          </section>
        </div>
      </div>
    </main>
  );
}
