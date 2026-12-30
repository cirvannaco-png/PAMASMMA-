"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import toast from "react-hot-toast";
import { cognitive, creativeWorkspace, imageStudio, projects, social, videoStudio, type VideoGenerationJob } from "@/lib/api";

type Row = Record<string, unknown>;
type MediaItem = { id: string; type: "image" | "video"; name: string; status?: string };

export function CreativeWorkspacePanel() {
  const [projectRows, setProjectRows] = useState<Awaited<ReturnType<typeof projects.list>>["projects"]>([]);
  const [accountRows, setAccountRows] = useState<Awaited<ReturnType<typeof social.accounts>>["accounts"]>([]);
  const [imageRows, setImageRows] = useState<Row[]>([]);
  const [videoRows, setVideoRows] = useState<VideoGenerationJob[]>([]);
  const [links, setLinks] = useState<Row[]>([]);
  const [selectedProject, setSelectedProject] = useState("");
  const [selectedAccount, setSelectedAccount] = useState("");
  const [campaignName, setCampaignName] = useState("");
  const [role, setRole] = useState<"concept" | "draft" | "approved" | "scheduled" | "published" | "archive">("draft");
  const [brief, setBrief] = useState("");
  const [selectedMedia, setSelectedMedia] = useState("");
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [aiBusy, setAiBusy] = useState(false);
  const [aiPlan, setAiPlan] = useState("");

  const media = useMemo<MediaItem[]>(() => [
    ...imageRows.map((item) => ({ id: String(item.id), type: "image" as const, name: String(item.filename ?? "Image asset") })),
    ...videoRows.map((item) => ({ id: String(item.id), type: "video" as const, name: String(item.model_id ?? "Generated video") + " · " + String(item.status ?? "") , status: String(item.status ?? "") })),
  ], [imageRows, videoRows]);

  const refresh = useCallback(async () => {
    setLoading(true);
    try {
      const [p, a, i, v, l] = await Promise.all([
        projects.list(), social.accounts(), imageStudio.assets(), videoStudio.listJobs(), creativeWorkspace.links(),
      ]);
      setProjectRows(p.projects);
      setAccountRows(a.accounts.filter((item) => item.status === "active"));
      setImageRows(i.assets);
      setVideoRows(v.jobs.filter((item) => item.status === "completed"));
      setLinks(l.links);
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "Creative workspace could not load.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { const timer = window.setTimeout(() => { void refresh(); }, 0); return () => window.clearTimeout(timer); }, [refresh]);

  const askPamasmma = async () => {
    const project = projectRows.find((item) => String(item.id) === selectedProject);
    const account = accountRows.find((item) => String(item.id) === selectedAccount);
    const chosen = media.find((item) => item.id === selectedMedia);
    if (!brief.trim() && !campaignName.trim() && !project && !account && !chosen) {
      toast.error("Add a project, campaign, asset, or creative brief first.");
      return;
    }
    const context = {
      project: project ? { name: project.name, description: project.description, status: project.status } : null,
      social_account: account ? { platform: account.platform, name: account.display_name, capabilities: account.capabilities } : null,
      campaign_name: campaignName.trim() || null,
      selected_asset: chosen ? { type: chosen.type, name: chosen.name, status: chosen.status } : null,
      workflow_stage: role,
      creative_brief: brief,
    };
    setAiBusy(true);
    try {
      const result = await cognitive.invoke("S4", [{
        role: "user",
        content: "Act as PAMASMMA's Creator Economy intelligence system. Coordinate this creative work as one coherent project/social workflow. Return: (1) the creative objective, (2) recommended image/video deliverables and platform variants, (3) concrete editing/generation prompts, (4) a production sequence with dependencies, (5) review and publishing checks. Do not publish or spend money. Respect the attached project and social account context. Context:\n" + JSON.stringify(context, null, 2),
      }]);
      setAiPlan(result.response);
      setBrief((current) => ((current.trim() ? current.trim() + "\\n\\n" : "") + "PAMASMMA AI plan:\\n" + result.response).slice(0, 4000));
      toast.success("PAMASMMA AI prepared the plan. Attach an asset to save it with the project workflow.");
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "PAMASMMA AI could not prepare the workflow.");
    } finally {
      setAiBusy(false);
    }
  };

  const attach = async () => {
    const selected = media.find((item) => item.id === selectedMedia);
    if (!selected) return;
    if (!selectedProject && !selectedAccount && !campaignName.trim()) {
      toast.error("Choose a project, social account, or campaign name.");
      return;
    }
    setSaving(true);
    try {
      await creativeWorkspace.createLink({
        source_type: selected.type,
        source_id: selected.id,
        project_id: selectedProject || undefined,
        social_account_id: selectedAccount || undefined,
        campaign_name: campaignName.trim() || undefined,
        role,
        brief,
      });
      toast.success("Media attached to the shared creative workspace.");
      setSelectedMedia("");
      await refresh();
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "Could not attach this asset.");
    } finally {
      setSaving(false);
    }
  };

  const detach = async (id: string) => {
    try {
      await creativeWorkspace.deleteLink(id);
      await refresh();
      toast.success("Workspace link removed. The original asset remains in your library.");
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "Could not remove workspace link.");
    }
  };

  return (
    <section className="mb-6 rounded-2xl border border-[#3a3150] bg-gradient-to-br from-[#100e19] to-[#090910] p-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <p className="text-[10px] font-bold tracking-[0.24em] text-[#b99a58]">PAMASMMA AI · SHARED CREATIVE CONTEXT</p>
          <h2 className="mt-2 text-xl font-semibold text-zinc-100">Creative workspace</h2>
          <p className="mt-1 max-w-3xl text-xs leading-6 text-zinc-400">Keep generated images and videos attached to the projects and social accounts they serve. One asset can support multiple campaigns without duplicating the original.</p>
        </div>
        <button onClick={() => void refresh()} className="rounded-lg border border-zinc-700 px-3 py-2 text-xs text-zinc-300">Refresh workspace</button>
      </div>

      <div className="mt-5 grid gap-3 md:grid-cols-2">
        <label className="grid gap-1 text-xs text-zinc-400">Project
          <select value={selectedProject} onChange={(e) => setSelectedProject(e.target.value)} className="rounded-lg border border-zinc-700 bg-[#080810] p-3 text-sm text-zinc-100">
            <option value="">No project</option>
            {projectRows.map((item) => <option key={String(item.id)} value={String(item.id)}>{String(item.name)}</option>)}
          </select>
        </label>
        <label className="grid gap-1 text-xs text-zinc-400">Social account
          <select value={selectedAccount} onChange={(e) => setSelectedAccount(e.target.value)} className="rounded-lg border border-zinc-700 bg-[#080810] p-3 text-sm text-zinc-100">
            <option value="">No social account</option>
            {accountRows.map((item) => <option key={String(item.id)} value={String(item.id)}>{String(item.platform)} · {String(item.display_name ?? item.external_account_id)}</option>)}
          </select>
        </label>
        <label className="grid gap-1 text-xs text-zinc-400">Campaign name (optional)
          <input value={campaignName} onChange={(e) => setCampaignName(e.target.value)} maxLength={160} placeholder="e.g. Q1 launch campaign" className="rounded-lg border border-zinc-700 bg-[#080810] p-3 text-sm text-zinc-100" />
        </label>
        <label className="grid gap-1 text-xs text-zinc-400">Asset to attach
          <select value={selectedMedia} onChange={(e) => setSelectedMedia(e.target.value)} className="rounded-lg border border-zinc-700 bg-[#080810] p-3 text-sm text-zinc-100">
            <option value="">Choose an image or completed video</option>
            {media.map((item) => <option key={item.type + ":" + item.id} value={item.id}>{item.type.toUpperCase()} · {item.name}</option>)}
          </select>
        </label>
        <label className="grid gap-1 text-xs text-zinc-400">Workflow stage
          <select value={role} onChange={(e) => setRole(e.target.value as typeof role)} className="rounded-lg border border-zinc-700 bg-[#080810] p-3 text-sm text-zinc-100">
            {["concept","draft","approved","scheduled","published","archive"].map((value) => <option key={value} value={value}>{value}</option>)}
          </select>
        </label>
        <label className="grid gap-1 text-xs text-zinc-400 md:col-span-2">Creative brief / instructions for PAMASMMA AI
          <textarea value={brief} onChange={(e) => setBrief(e.target.value)} rows={2} maxLength={4000} placeholder="Audience, campaign objective, message, platform variants, required edits and next steps…" className="rounded-lg border border-zinc-700 bg-[#080810] p-3 text-sm text-zinc-100" />
        </label>
      </div>
      <button disabled={saving || !selectedMedia || (!selectedProject && !selectedAccount && !campaignName.trim())} onClick={() => void attach()} className="mt-3 rounded-lg bg-[#b99a58] px-4 py-2.5 text-sm font-semibold text-black disabled:opacity-40">{saving ? "Attaching…" : "Add to project / social workflow"}</button>
      <button disabled={aiBusy} onClick={() => void askPamasmma()} className="ml-2 mt-3 rounded-lg border border-[#8b79c6] px-4 py-2.5 text-sm font-semibold text-[#d7cbff] disabled:opacity-40">{aiBusy ? "PAMASMMA AI is working…" : "Ask PAMASMMA AI to organise this work"}</button>
      {aiPlan ? <div className="mt-4 rounded-xl border border-[#4b4167] bg-[#080810] p-4"><div className="mb-2 flex items-center justify-between gap-3"><h3 className="text-sm font-semibold text-[#d7bd83]">PAMASMMA AI · Creative plan</h3><button onClick={() => { void navigator.clipboard.writeText(aiPlan); toast.success("AI plan copied."); }} className="text-xs text-[#c6b9ff]">Copy plan</button></div><pre className="whitespace-pre-wrap break-words text-xs leading-6 text-zinc-300">{aiPlan}</pre></div> : null}

      <div className="mt-5 border-t border-zinc-800 pt-4">
        <div className="flex items-center justify-between gap-2"><h3 className="text-sm font-semibold text-zinc-200">Shared assets</h3><span className="text-xs text-zinc-500">{links.length} links</span></div>
        {loading ? <p className="mt-3 text-xs text-zinc-500">Loading linked assets…</p> : links.length === 0 ? <p className="mt-3 text-xs text-zinc-500">No shared assets yet. Attach an image or completed video above.</p> : <div className="mt-3 grid gap-2 md:grid-cols-2">
          {links.map((item) => <article key={String(item.id)} className="rounded-xl border border-zinc-800 bg-[#080810] p-3">
            <div className="flex items-start justify-between gap-2"><div className="min-w-0"><p className="truncate text-sm text-zinc-100">{String(item.asset_name ?? item.source_type)}</p><p className="mt-1 text-[11px] text-zinc-500">{String(item.project_name ?? "No project")} · {String(item.social_platform ?? "No social account")}{item.campaign_name ? " · " + String(item.campaign_name) : ""}</p></div><span className="shrink-0 rounded-full border border-zinc-700 px-2 py-1 text-[10px] text-[#d7bd83]">{String(item.role)}</span></div>
            {item.brief ? <p className="mt-2 text-xs leading-5 text-zinc-400">{String(item.brief)}</p> : null}
            {item.source_type === "video" && item.video_url ? <video controls preload="metadata" src={String(item.video_url)} className="mt-3 max-h-56 w-full rounded-lg bg-black" /> : null}
            <div className="mt-3 flex items-center justify-between"><span className="text-[10px] uppercase tracking-wider text-zinc-600">{String(item.source_type)} · {String(item.video_status ?? "saved")}</span><button onClick={() => void detach(String(item.id))} className="text-xs text-red-300">Unlink</button></div>
          </article>)}
        </div>}
      </div>
    </section>
  );
}
