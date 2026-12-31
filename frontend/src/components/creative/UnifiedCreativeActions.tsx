"use client";

import { useEffect, useState } from "react";
import toast from "react-hot-toast";
import { creativeWorkspace, imageStudio, projects, videoStudio, type VideoGenerationJob } from "@/lib/api";
import VideoGenerationPanel from "@/app/media/VideoGenerationPanel";

type Mode = "image" | "video" | "edit-image" | "edit-video" | "studio";
type Asset = Record<string, unknown>;

export function UnifiedCreativeActions() {
  const [mode, setMode] = useState<Mode | null>(null);
  const [prompt, setPrompt] = useState("");
  const [projectId, setProjectId] = useState("");
  const [projectsList, setProjectsList] = useState<Array<{id:string;name:string}>>([]);
  const [images, setImages] = useState<Asset[]>([]);
  const [videos, setVideos] = useState<VideoGenerationJob[]>([]);
  const [sourceId, setSourceId] = useState("");
  const [cost, setCost] = useState("0.25");
  const [confirmed, setConfirmed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [resolution, setResolution] = useState<"360p"|"540p"|"720p"|"1080p">("720p");
  const [duration, setDuration] = useState(5);

  useEffect(() => {
    let active = true;
    void Promise.all([projects.list(), imageStudio.assets(), videoStudio.listJobs()])
      .then(([p, i, v]) => {
        if (!active) return;
        setProjectsList(p.projects.map((x) => ({id:x.id,name:x.name})));
        setImages(i.assets);
        setVideos(v.jobs.filter((x) => x.status === "completed"));
      })
      .catch(() => { /* Creative actions remain usable; source lists can be refreshed by reopening. */ });
    return () => { active = false; };
  }, []);

  const refreshSources = async () => {
    const [i,v] = await Promise.all([imageStudio.assets(),videoStudio.listJobs()]);
    setImages(i.assets);
    setVideos(v.jobs.filter((x) => x.status === "completed"));
  };

  const attach = async (type:"image"|"video", id:string) => {
    if (!projectId) return;
    await creativeWorkspace.createLink({source_type:type,source_id:id,project_id:projectId,role:"draft",brief:prompt});
  };

  const run = async () => {
    if (!mode || mode === "studio" || prompt.trim().length < 3) return;
    if (!confirmed) { toast.error("Confirm the estimated generation spend first."); return; }
    const ceiling = Number(cost);
    if (!Number.isFinite(ceiling) || ceiling <= 0) { toast.error("Enter a valid positive USD spending ceiling."); return; }
    setBusy(true);
    try {
      if (mode === "image" || mode === "edit-image") {
        if (mode === "edit-image" && !sourceId) throw new Error("Choose an image to edit.");
        const approval = await imageStudio.requestApproval({
          action:"paid_generation",
          purpose: mode === "image" ? "Image generation from the PAMASMMA command composer" : "Image editing from the PAMASMMA command composer",
          estimated_cost:ceiling,
          currency:"USD",
        });
        const approvalId = String(approval.approval.id ?? "");
        if (!approvalId) throw new Error("Approval request was created but returned no approval identifier.");
        await imageStudio.decideApproval(approvalId,"approved");
        const result = mode === "image"
          ? await imageStudio.generateImage({prompt:prompt.trim(),approval_id:approvalId})
          : await imageStudio.editImage({prompt:prompt.trim(),approval_id:approvalId,source_asset_id:sourceId});
        const id = String(result.asset.id ?? "");
        if (!id) throw new Error("Image provider returned no saved asset identifier.");
        if (projectId) await attach("image",id);
        toast.success(projectId ? "Image created and attached to the selected project." : "Image created and saved to your PAMASMMA asset library.");
      } else if (mode === "video") {
        const providers = await videoStudio.providers();
        if (!providers.providers.some((x) => x.id === "fal" && x.configured === true)) {
          throw new Error("fal.ai is not configured on the PAMASMMA API service.");
        }
        const estimate = duration * (resolution === "1080p" ? 0.09 : resolution === "720p" ? 0.045 : resolution === "540p" ? 0.035 : 0.025);
        if (ceiling < estimate) throw new Error("The spending ceiling is below the current video estimate.");
        const response = await videoStudio.createJob({
          model_id:"fal-ai/pixverse/v6/text-to-video",
          prompt:prompt.trim(),
          duration_seconds:duration,
          resolution,
          aspect_ratio:"16:9",
          generate_audio:false,
          max_cost_usd:cost,
          confirmed:true,
          idempotency_key:crypto.randomUUID(),
        });
        if (projectId) await attach("video",response.job.id);
        toast.success(projectId ? "Video job submitted and linked to the selected project." : "Video job submitted. Track its progress in PAMASMMA.");
      } else {
        if (!sourceId) throw new Error("Choose a completed video to edit.");
        const source = videos.find((x) => x.id === sourceId);
        if (!source) throw new Error("The selected source video is no longer available.");
        const estimate = Number(source.duration_seconds ?? 0) * 0.1;
        if (ceiling < estimate) throw new Error("The spending ceiling is below the estimated video-edit cost.");
        const response = await videoStudio.editJob(sourceId,{prompt:prompt.trim(),max_cost_usd:cost,confirmed:true,idempotency_key:crypto.randomUUID()});
        if (projectId) await attach("video",response.job.id);
        toast.success(projectId ? "Video edit submitted and linked to the selected project." : "Video edit submitted.");
      }
      setPrompt("");
      setConfirmed(false);
      await refreshSources();
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "Creative action failed.");
    } finally {
      setBusy(false);
    }
  };

  const modes: Array<{id:Mode;label:string}> = [
    {id:"image",label:"Create image"},
    {id:"video",label:"Create video"},
    {id:"edit-image",label:"Edit image"},
    {id:"edit-video",label:"Edit video"},
    {id:"studio",label:"Full Media Studio"},
  ];

  return (
    <section className="mx-auto mb-3 w-full max-w-5xl rounded-2xl border border-[#b99a58]/20 bg-[#100e18] p-3 sm:p-4" aria-label="PAMASMMA native creative actions">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <div className="font-mono text-[9px] font-bold tracking-[.2em] text-[#dfbd78]">PAMASMMA CREATIVE INTELLIGENCE</div>
          <p className="mt-1 text-[11px] text-[#91899e]">Generate and edit media from the same command workspace.</p>
        </div>
        <div className="flex flex-wrap gap-1.5">
          {modes.map((item) => <button key={item.id} type="button" aria-pressed={mode===item.id} onClick={() => {setMode(mode===item.id?null:item.id);setConfirmed(false);setSourceId("");}} className={`rounded-lg border px-2.5 py-2 text-[10px] font-semibold transition ${mode===item.id?"border-[#d8b76a]/60 bg-[#d8b76a]/15 text-[#f0d79c]":"border-white/10 text-[#aaa2b5] hover:border-[#d8b76a]/40"}`}>{item.label}</button>)}
        </div>
      </div>
      {mode === "studio" && <div className="mt-3 overflow-hidden rounded-xl border border-[#b99a58]/15 bg-[#090810]">
        <VideoGenerationPanel />
      </div>}
      {mode && mode !== "studio" && <div className="mt-3 grid gap-3">
        {(mode==="edit-image" || mode==="edit-video") && <label className="grid gap-1 text-[10px] text-[#aaa2b5]">Source {mode==="edit-image"?"image":"video"}
          <select value={sourceId} onChange={(e)=>setSourceId(e.target.value)} className="rounded-lg border border-white/10 bg-[#090810] p-2.5 text-xs text-white">
            <option value="">Choose a saved {mode==="edit-image"?"image":"completed video"}</option>
            {(mode==="edit-image"?images.map((x)=>({id:String(x.id),name:String(x.filename??"Image asset")})):videos.map((x)=>({id:x.id,name:x.model_id+" · "+x.id.slice(0,8)}))).map((x)=><option key={x.id} value={x.id}>{x.name}</option>)}
          </select>
        </label>}
        <label className="grid gap-1 text-[10px] text-[#aaa2b5]">Creative direction
          <textarea rows={2} value={prompt} onChange={(e)=>setPrompt(e.target.value)} maxLength={4000} placeholder="Describe the image/video, style, subject, motion, audience and intended use…" className="rounded-lg border border-white/10 bg-[#090810] p-3 text-xs text-white outline-none focus:border-[#d8b76a]/50"/>
        </label>
        {mode==="video" && <div className="grid grid-cols-2 gap-2">
          <label className="grid gap-1 text-[10px] text-[#aaa2b5]">Duration
            <select value={duration} onChange={(e)=>setDuration(Number(e.target.value))} className="rounded-lg border border-white/10 bg-[#090810] p-2 text-xs text-white">{[5,6,7,8,9,10].map((n)=><option key={n} value={n}>{n} seconds</option>)}</select>
          </label>
          <label className="grid gap-1 text-[10px] text-[#aaa2b5]">Resolution
            <select value={resolution} onChange={(e)=>setResolution(e.target.value as typeof resolution)} className="rounded-lg border border-white/10 bg-[#090810] p-2 text-xs text-white">{(["360p","540p","720p","1080p"] as const).map((n)=><option key={n}>{n}</option>)}</select>
          </label>
        </div>}
        <div className="grid gap-2 sm:grid-cols-2">
          <label className="grid gap-1 text-[10px] text-[#aaa2b5]">Attach to project (optional)
            <select value={projectId} onChange={(e)=>setProjectId(e.target.value)} className="rounded-lg border border-white/10 bg-[#090810] p-2.5 text-xs text-white"><option value="">Keep in shared media library</option>{projectsList.map((p)=><option key={p.id} value={p.id}>{p.name}</option>)}</select>
          </label>
          <label className="grid gap-1 text-[10px] text-[#aaa2b5]">Maximum approved spend (USD)
            <input type="number" min="0.01" step="0.01" value={cost} onChange={(e)=>setCost(e.target.value)} className="rounded-lg border border-white/10 bg-[#090810] p-2.5 text-xs text-white"/>
          </label>
        </div>
        <div className="flex flex-wrap items-center justify-between gap-2">
          <label className="flex items-center gap-2 text-[10px] text-[#b9b1c6]"><input type="checkbox" checked={confirmed} onChange={(e)=>setConfirmed(e.target.checked)}/> I approve this generation/edit request and its maximum spend.</label>
          <button type="button" disabled={busy||!confirmed||prompt.trim().length<3} onClick={()=>void run()} className="rounded-lg bg-[#d8b76a] px-4 py-2.5 text-xs font-bold text-[#17130b] disabled:cursor-not-allowed disabled:opacity-40">{busy?"Working…":"Run in PAMASMMA →"}</button>
        </div>
      </div>}
    </section>
  );
}
