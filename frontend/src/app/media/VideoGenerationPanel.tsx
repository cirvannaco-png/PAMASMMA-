"use client";

import { useCallback, useEffect, useMemo, useRef, useState, type CSSProperties } from "react";
import toast from "react-hot-toast";
import { videoStudio, type MediaCompositionJob, type VideoGenerationJob } from "@/lib/api";
import OpenMontageBrowserRuntime from "@/components/creative/OpenMontageBrowserRuntime";

type ModelId = "fal-ai/pixverse/v6/text-to-video" | "fal-ai/veo3.1/fast";

const rates: Record<string, number> = {
  "360p:false": 0.025, "360p:true": 0.035,
  "540p:false": 0.035, "540p:true": 0.045,
  "720p:false": 0.045, "720p:true": 0.060,
  "1080p:false": 0.090, "1080p:true": 0.115,
};

function statusLabel(status: VideoGenerationJob["status"]) {
  return status.replaceAll("_", " ");
}

export default function VideoGenerationPanel() {
  const [model, setModel] = useState<ModelId>("fal-ai/pixverse/v6/text-to-video");
  const [prompt, setPrompt] = useState("");
  const [duration, setDuration] = useState(5);
  const [resolution, setResolution] = useState<"360p" | "540p" | "720p" | "1080p">("720p");
  const [aspect, setAspect] = useState<"16:9" | "9:16" | "1:1" | "4:3" | "3:4" | "21:9" | "2:3" | "3:2">("16:9");
  const [audio, setAudio] = useState(false);
  const [ceilingOverride, setCeilingOverride] = useState<string | null>(null);
  const [confirmed, setConfirmed] = useState(false);
  const [configured, setConfigured] = useState(false);
  const [jobs, setJobs] = useState<VideoGenerationJob[]>([]);
  const [compositionProviders, setCompositionProviders] = useState<Array<{ id: string; name: string; configured?: boolean }>>([]);
  const [compositionProvider, setCompositionProvider] = useState<"json2video" | "shotstack" | "creatomate">("json2video");
  const [compositionPayload, setCompositionPayload] = useState("");
  const [compositionEstimate, setCompositionEstimate] = useState("");
  const [compositionCeiling, setCompositionCeiling] = useState("");
  const [compositionConfirmed, setCompositionConfirmed] = useState(false);
  const [compositionBusy, setCompositionBusy] = useState(false);
  const [compositionJobs, setCompositionJobs] = useState<MediaCompositionJob[]>([]);
  const [busy, setBusy] = useState(false);
  const [editSourceId, setEditSourceId] = useState("");
  const [editPrompt, setEditPrompt] = useState("");
  const [editConfirmed, setEditConfirmed] = useState(false);
  const [editBusy, setEditBusy] = useState(false);
  const refreshing = useRef(false);

  const estimate = useMemo(() => model === "fal-ai/veo3.1/fast"
    ? (audio ? 1.2 : 0.8)
    : (rates[resolution + ":" + String(audio)] ?? 0.045) * duration, [model, resolution, audio, duration]);
  const ceiling = ceilingOverride ?? estimate.toFixed(4);

  const refresh = useCallback(async () => {
    if (refreshing.current) return;
    refreshing.current = true;
    try {
      const [providers, data, compositionData] = await Promise.all([
        videoStudio.providers(), videoStudio.listJobs(), videoStudio.listCompositions(),
      ]);
      const fal = providers.providers.find((item) => item.id === "fal") as { configured?: boolean } | undefined;
      setConfigured(Boolean(fal?.configured));
      setCompositionProviders(providers.providers.filter((item) =>
        ["json2video", "shotstack", "creatomate"].includes(String(item.id))
      ) as Array<{ id: string; name: string; configured?: boolean }>);
      const refreshedCompositionJobs = await Promise.all(compositionData.jobs.map(async (job) => {
        if (job.status !== "queued" && job.status !== "in_progress") return job;
        try { return (await videoStudio.getComposition(job.id)).job; } catch { return job; }
      }));
      setCompositionJobs(refreshedCompositionJobs);
      const refreshedJobs = await Promise.all(data.jobs.map(async (job) => {
        if (job.status !== "queued" && job.status !== "in_progress") return job;
        try {
          const refreshed = await videoStudio.getJob(job.id);
          return refreshed.job;
        } catch {
          return job;
        }
      }));
      setJobs(refreshedJobs);
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "Could not load video generation status.");
    } finally {
      refreshing.current = false;
    }
  }, []);

  useEffect(() => {
    const initial = window.setTimeout(() => { void refresh(); }, 0);
    const timer = window.setInterval(() => { void refresh(); }, 7000);
    return () => {
      window.clearTimeout(initial);
      window.clearInterval(timer);
    };
  }, [refresh]);

  const submit = async () => {
    if (!configured) {
      toast.error("fal.ai is not configured on the PAMASMMA API service.");
      return;
    }
    if (!confirmed) {
      toast.error("Approve the estimated spend before submitting.");
      return;
    }
    if (Number(ceiling) < estimate) {
      toast.error("Your approved cost ceiling is below the estimate.");
      return;
    }
    setBusy(true);
    try {
      const response = await videoStudio.createJob({
        model_id: model,
        prompt,
        duration_seconds: model === "fal-ai/veo3.1/fast" ? 8 : duration,
        resolution,
        aspect_ratio: model === "fal-ai/veo3.1/fast" && aspect !== "16:9" && aspect !== "9:16" ? "16:9" : aspect,
        generate_audio: audio,
        max_cost_usd: ceiling,
        confirmed: true,
        idempotency_key: crypto.randomUUID(),
      });
      setJobs((current) => [response.job, ...current.filter((job) => job.id !== response.job.id)]);
      toast.success("Video generation submitted. You can leave this screen while it processes.");
      setPrompt("");
      setConfirmed(false);
      await refresh();
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "Video generation could not be submitted.");
    } finally {
      setBusy(false);
    }
  };

  const submitComposition = async () => {
    const provider = compositionProviders.find((item) => item.id === compositionProvider);
    if (!provider?.configured) {
      toast.error("Connect this composition provider in the PAMASMMA API environment first.");
      return;
    }
    let payload: Record<string, unknown>;
    try {
      const parsed: unknown = JSON.parse(compositionPayload);
      if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) throw new Error("The payload must be a JSON object.");
      payload = parsed as Record<string, unknown>;
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "Invalid composition JSON.");
      return;
    }
    const estimate = Number(compositionEstimate);
    const ceiling = Number(compositionCeiling);
    if (!Number.isFinite(estimate) || estimate < 0 || !Number.isFinite(ceiling) || ceiling <= 0 || ceiling < estimate) {
      toast.error("Enter a valid estimate and an approved maximum spend at least as high as the estimate.");
      return;
    }
    if (!compositionConfirmed) {
      toast.error("Approve the provider spend before submitting.");
      return;
    }
    setCompositionBusy(true);
    try {
      const result = await videoStudio.createComposition({
        provider: compositionProvider, payload,
        estimated_cost_usd: estimate.toFixed(4), max_cost_usd: ceiling.toFixed(4),
        confirmed: true, idempotency_key: crypto.randomUUID(),
      });
      setCompositionJobs((current) => [result.job, ...current.filter((job) => job.id !== result.job.id)]);
      setCompositionConfirmed(false);
      toast.success("Composition job accepted. PAMASMMA will archive the completed result in private R2 storage.");
      await refresh();
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "Composition job could not be submitted.");
    } finally {
      setCompositionBusy(false);
    }
  };

  const editableJobs = jobs.filter((job) =>
    job.status === "completed" && Boolean(job.output_url) &&
    typeof job.duration_seconds === "number" &&
    job.duration_seconds >= 2 && job.duration_seconds <= 10
  );
  const selectedEditSource = editableJobs.find((job) => job.id === editSourceId);
  const editEstimate = selectedEditSource
    ? (selectedEditSource.duration_seconds! * 0.1).toFixed(4)
    : "0.0000";

  const submitEdit = async () => {
    if (!selectedEditSource || editPrompt.trim().length < 3) {
      toast.error("Choose a completed 2–10 second video and describe the edit.");
      return;
    }
    if (!editConfirmed) {
      toast.error("Confirm the estimated editing charge before submitting.");
      return;
    }
    setEditBusy(true);
    try {
      const result = await videoStudio.editJob(selectedEditSource.id, {
        prompt: editPrompt.trim(),
        max_cost_usd: editEstimate,
        confirmed: true,
        idempotency_key: crypto.randomUUID(),
      });
      setJobs((current) => [result.job, ...current.filter((job) => job.id !== result.job.id)]);
      setEditPrompt("");
      setEditConfirmed(false);
      toast.success("AI video edit submitted. The original remains unchanged.");
      await refresh();
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "Video edit could not be submitted.");
    } finally {
      setEditBusy(false);
    }
  };

  return (
    <section style={{ margin: "20px 0 26px", border: "1px solid #39304F", borderRadius: 14, padding: 18, background: "linear-gradient(145deg,#0D0B18,#080812)", boxShadow: "0 18px 60px rgba(0,0,0,.18)" }}>
      <div style={{ display: "flex", justifyContent: "space-between", gap: 12, alignItems: "start", flexWrap: "wrap" }}>
        <div>
          <div style={{ color: "#B99A58", fontSize: 10, letterSpacing: 2, fontWeight: 800 }}>HOSTED VIDEO INFERENCE</div>
          <h2 style={{ fontSize: 19, color: "#EEEAF8", margin: "7px 0" }}>Video production & editing</h2>
          <p style={{ color: "#8D89A6", fontSize: 12, lineHeight: 1.6, maxWidth: 650 }}>Create social clips or cinematic shots through hosted APIs. PAMASMMA keeps provider keys server-side and records each approved generation job.</p>
        </div>
        <span style={{ border: "1px solid " + (configured ? "#28634E" : "#6B4E31"), borderRadius: 20, padding: "6px 10px", color: configured ? "#8BE0B4" : "#E5BC83", fontSize: 11 }}>{configured ? "fal.ai connected" : "fal.ai key not configured"}</span>
      </div>

      {!configured && <div style={{ marginTop: 14, padding: 12, borderRadius: 9, background: "#21180F", color: "#E5BC83", fontSize: 12, lineHeight: 1.6 }}>The API integration is present, but a server-side FAL_API_KEY must be added to the staging API secret store before generation can run. Do not paste the key into this page or chat.</div>}

      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit,minmax(220px,1fr))", gap: 12, marginTop: 16 }}>
        <label style={{ display: "grid", gap: 6, color: "#AAA5C1", fontSize: 11 }}>Model
          <select value={model} onChange={(e) => setModel(e.target.value as ModelId)} style={fieldStyle}>
            <option value="fal-ai/pixverse/v6/text-to-video">PixVerse V6 · Social + cinematic</option>
            <option value="fal-ai/veo3.1/fast">Veo 3.1 Fast · Cinematic</option>
          </select>
        </label>
        <label style={{ display: "grid", gap: 6, color: "#AAA5C1", fontSize: 11 }}>Aspect ratio
          <select value={model === "fal-ai/veo3.1/fast" && aspect !== "16:9" && aspect !== "9:16" ? "16:9" : aspect} onChange={(e) => setAspect(e.target.value as typeof aspect)} style={fieldStyle}>
            {(model === "fal-ai/veo3.1/fast" ? ["16:9", "9:16"] : ["16:9","9:16","1:1","4:3","3:4","21:9","2:3","3:2"]).map((value) => <option key={value}>{value}</option>)}
          </select>
        </label>
        {model === "fal-ai/pixverse/v6/text-to-video" && <>
          <label style={{ display: "grid", gap: 6, color: "#AAA5C1", fontSize: 11 }}>Duration
            <select value={duration} onChange={(e) => setDuration(Number(e.target.value))} style={fieldStyle}>
              {[5,8,10,12,15].map((value) => <option key={value} value={value}>{value} seconds</option>)}
            </select>
          </label>
          <label style={{ display: "grid", gap: 6, color: "#AAA5C1", fontSize: 11 }}>Resolution
            <select value={resolution} onChange={(e) => setResolution(e.target.value as typeof resolution)} style={fieldStyle}>
              {["360p","540p","720p","1080p"].map((value) => <option key={value}>{value}</option>)}
            </select>
          </label>
        </>}
      </div>

      <label style={{ display: "grid", gap: 7, color: "#AAA5C1", fontSize: 11, marginTop: 14 }}>Creative direction / prompt
        <textarea value={prompt} onChange={(e) => setPrompt(e.target.value)} maxLength={1800} rows={4} placeholder="Describe the scene, subject, movement, camera language, lighting, mood and visual style…" style={{ ...fieldStyle, resize: "vertical", lineHeight: 1.6 }} />
      </label>

      <label style={{ display: "flex", alignItems: "center", gap: 8, color: "#AAA5C1", fontSize: 12, marginTop: 12 }}>
        <input type="checkbox" checked={audio} onChange={(e) => setAudio(e.target.checked)} /> Generate audio (additional cost)
      </label>

      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit,minmax(190px,1fr))", gap: 12, marginTop: 14 }}>
        <div style={{ border: "1px solid #302A43", borderRadius: 9, padding: 12 }}>
          <div style={{ color: "#817B99", fontSize: 10, letterSpacing: 1 }}>ESTIMATED COST</div>
          <div style={{ color: "#F1E8D2", fontSize: 22, fontWeight: 700, marginTop: 4 }}>USD {estimate.toFixed(4)}</div>
          <div style={{ color: "#817B99", fontSize: 10, marginTop: 3 }}>Estimate only. Provider pricing can change; this is not a provider-enforced billing cap.</div>
        </div>
        <label style={{ display: "grid", gap: 6, color: "#AAA5C1", fontSize: 11 }}>Maximum approved spend (USD)
          <input type="number" min={estimate} step="0.0001" value={ceiling} onChange={(e) => setCeilingOverride(e.target.value)} style={fieldStyle} />
        </label>
      </div>

      <label style={{ display: "flex", gap: 9, alignItems: "start", color: "#AAA5C1", fontSize: 11, lineHeight: 1.5, marginTop: 14 }}>
        <input type="checkbox" checked={confirmed} onChange={(e) => setConfirmed(e.target.checked)} style={{ marginTop: 2 }} />
        I approve this estimated spend and the resulting provider charge. This is a PAMASMMA approval ceiling, not a hard provider-side billing cap; actual charges follow the provider&apos;s current pricing.
      </label>
      <button disabled={busy || !configured || !confirmed || prompt.trim().length < 10 || Number(ceiling) < estimate} onClick={() => void submit()} style={{ marginTop: 14, width: "100%", border: 0, borderRadius: 9, padding: "12px 16px", background: busy ? "#39334A" : "#B99A58", color: "#15111A", fontWeight: 800, cursor: busy ? "wait" : "pointer", opacity: !configured || !confirmed ? .55 : 1 }}>
        {busy ? "Submitting…" : "Approve & generate video"}
      </button>

      <div style={{ borderTop: "1px solid #302A43", marginTop: 20, paddingTop: 18 }}>
        <div style={{ color: "#B99A58", fontSize: 10, letterSpacing: 1.5, fontWeight: 800 }}>AI VIDEO EDITING · WAN 2.7</div>
        <p style={{ color: "#8D89A6", fontSize: 12, lineHeight: 1.6, marginTop: 6 }}>Select a completed PAMASMMA video and describe a transformation. The source remains unchanged; the edited result is saved as a new job and can be attached to the same project or campaign.</p>
        <label style={{ display: "grid", gap: 6, color: "#AAA5C1", fontSize: 11, marginTop: 12 }}>Source video
          <select value={editSourceId} onChange={(event) => { setEditSourceId(event.target.value); setEditConfirmed(false); }} style={fieldStyle}>
            <option value="">Choose an eligible completed video</option>
            {editableJobs.map((job) => <option key={job.id} value={job.id}>{job.model_id.includes("wan/v2.7") ? "Wan 2.7 edit" : job.model_id.includes("pixverse") ? "PixVerse V6" : "Veo 3.1 Fast"} · {job.duration_seconds}s · {new Date(job.created_at).toLocaleString()}</option>)}
          </select>
        </label>
        {editableJobs.length === 0 ? <p style={{ color: "#817B99", fontSize: 11, marginTop: 7 }}>No eligible completed videos yet. Wan 2.7 accepts 2–10 second source clips.</p> : null}
        <label style={{ display: "grid", gap: 6, color: "#AAA5C1", fontSize: 11, marginTop: 12 }}>Editing instruction
          <textarea value={editPrompt} onChange={(event) => setEditPrompt(event.target.value)} maxLength={1800} rows={3} placeholder="e.g. Change the environment to a rainy neon-lit Nairobi street while preserving the subject and camera movement…" style={{ ...fieldStyle, resize: "vertical", lineHeight: 1.6 }} />
        </label>
        <div style={{ border: "1px solid #302A43", borderRadius: 9, padding: 12, marginTop: 12 }}>
          <div style={{ color: "#817B99", fontSize: 10, letterSpacing: 1 }}>ESTIMATED EDIT COST</div>
          <div style={{ color: "#F1E8D2", fontSize: 20, fontWeight: 700, marginTop: 4 }}>USD {editEstimate}</div>
          <div style={{ color: "#817B99", fontSize: 10, marginTop: 3 }}>Wan 2.7: USD 0.10 per output second at 720p. Estimate uses the source duration; actual provider billing may vary.</div>
        </div>
        <label style={{ display: "flex", gap: 9, alignItems: "start", color: "#AAA5C1", fontSize: 11, lineHeight: 1.5, marginTop: 12 }}>
          <input type="checkbox" checked={editConfirmed} onChange={(event) => setEditConfirmed(event.target.checked)} style={{ marginTop: 2 }} />
          I approve this video edit and its estimated provider charge. The original video will not be overwritten.
        </label>
        <button disabled={!configured || !selectedEditSource || editPrompt.trim().length < 3 || !editConfirmed || editBusy} onClick={() => void submitEdit()} style={{ marginTop: 12, width: "100%", border: 0, borderRadius: 9, padding: "11px 16px", background: "#8E7BC5", color: "#100D18", fontWeight: 800, cursor: editBusy ? "wait" : "pointer", opacity: !configured || !selectedEditSource || !editConfirmed ? .5 : 1 }}>
          {editBusy ? "Submitting edit…" : "Approve & edit selected video"}
        </button>
      </div>

      <div style={{ display: "flex", gap: 16, flexWrap: "wrap", marginTop: 14, fontSize: 11 }}>
        <a href="/integrations" style={{ color: "#B7A7F1" }}>Connect Open Generative AI / MuAPI ↗</a>
        <a href="https://github.com/OpenMontageInc/OpenMontage" target="_blank" rel="noreferrer" style={{ color: "#B7A7F1" }}>OpenMontage production toolkit ↗</a>
      </div>

      <OpenMontageBrowserRuntime />

      <div style={{ borderTop: "1px solid #302A43", marginTop: 20, paddingTop: 18 }}>
        <div style={{ color: "#B99A58", fontSize: 10, letterSpacing: 1.5, fontWeight: 800 }}>MULTI-PROVIDER COMPOSITION</div>
        <h3 style={{ color: "#EEEAF8", fontSize: 16, margin: "7px 0" }}>Render with JSON2Video, Shotstack or Creatomate</h3>
        <p style={{ color: "#8D89A6", fontSize: 11, lineHeight: 1.6 }}>Submit native Movie JSON, Edit JSON or RenderScript/template payloads. Credentials stay server-side. Check provider pricing and enter an estimate and approved ceiling before submission.</p>
        <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit,minmax(220px,1fr))", gap: 12, marginTop: 12 }}>
          <label style={{ display: "grid", gap: 6, color: "#AAA5C1", fontSize: 11 }}>Composition provider
            <select value={compositionProvider} onChange={(event) => { setCompositionProvider(event.target.value as typeof compositionProvider); setCompositionConfirmed(false); }} style={fieldStyle}>
              {(["json2video", "shotstack", "creatomate"] as const).map((id) => {
                const item = compositionProviders.find((entry) => entry.id === id);
                return <option key={id} value={id} disabled={!item?.configured}>{item?.name || id} · {item?.configured ? "connected" : "not configured"}</option>;
              })}
            </select>
          </label>
          <label style={{ display: "grid", gap: 6, color: "#AAA5C1", fontSize: 11 }}>Estimated provider cost (USD)
            <input type="number" min="0" step="0.0001" value={compositionEstimate} onChange={(event) => setCompositionEstimate(event.target.value)} placeholder="Current provider estimate" style={fieldStyle} />
          </label>
          <label style={{ display: "grid", gap: 6, color: "#AAA5C1", fontSize: 11 }}>Maximum approved spend (USD)
            <input type="number" min="0.01" step="0.0001" value={compositionCeiling} onChange={(event) => setCompositionCeiling(event.target.value)} placeholder="Your approved ceiling" style={fieldStyle} />
          </label>
        </div>
        <label style={{ display: "grid", gap: 7, color: "#AAA5C1", fontSize: 11, marginTop: 12 }}>Native provider payload (JSON)
          <textarea value={compositionPayload} onChange={(event) => setCompositionPayload(event.target.value)} rows={7} maxLength={1024 * 1024} spellCheck={false} placeholder={compositionProvider === "json2video" ? '{"resolution":"full-hd","scenes":[{"duration":5,"elements":[{"type":"text","text":"PAMASMMA","style":"001"}]}]}' : compositionProvider === "shotstack" ? '{"timeline":{"tracks":[]},"output":{"format":"mp4","resolution":"preview"}}' : '{"template_id":"YOUR_TEMPLATE_ID","modifications":{},"output_format":"mp4"}'} style={{ ...fieldStyle, resize: "vertical", lineHeight: 1.55, fontFamily: "monospace" }} />
        </label>
        <label style={{ display: "flex", gap: 9, alignItems: "start", color: "#AAA5C1", fontSize: 11, lineHeight: 1.5, marginTop: 12 }}>
          <input type="checkbox" checked={compositionConfirmed} onChange={(event) => setCompositionConfirmed(event.target.checked)} style={{ marginTop: 2 }} />
          I checked the provider&apos;s current pricing and approve the estimate and maximum spend above. PAMASMMA records the ceiling; it is not a vendor-side billing cap.
        </label>
        <button disabled={compositionBusy || !compositionConfirmed || !compositionPayload.trim() || !compositionProviders.find((item) => item.id === compositionProvider)?.configured} onClick={() => void submitComposition()} style={{ marginTop: 12, width: "100%", border: 0, borderRadius: 9, padding: "11px 16px", background: "#B99A58", color: "#15111A", fontWeight: 800, cursor: compositionBusy ? "wait" : "pointer", opacity: compositionConfirmed ? 1 : .55 }}>
          {compositionBusy ? "Submitting composition…" : "Approve & submit composition"}
        </button>
        {compositionJobs.length > 0 && <div style={{ display: "grid", gap: 9, marginTop: 14 }}>
          {compositionJobs.map((job) => <div key={job.id} style={{ border: "1px solid #302A43", borderRadius: 9, padding: 11, background: "#0A0913" }}>
            <div style={{ display: "flex", justifyContent: "space-between", gap: 8, flexWrap: "wrap" }}>
              <strong style={{ color: "#E7E1F2", fontSize: 12 }}>{job.provider}</strong>
              <span style={{ color: job.status === "completed" ? "#8BE0B4" : job.status === "failed" ? "#F2A4A4" : "#D7C28C", fontSize: 11 }}>{statusLabel(job.status)}</span>
            </div>
            <div style={{ color: "#817B99", fontSize: 10, marginTop: 5 }}>Estimate USD {job.estimated_cost_usd} · approved ceiling USD {job.approved_max_cost_usd}</div>
            {job.output_url && <video controls preload="metadata" src={job.output_url} style={{ width: "100%", maxHeight: 300, marginTop: 9, borderRadius: 8, background: "#000" }} />}
            {job.error_code && <div style={{ color: "#F2A4A4", fontSize: 11, marginTop: 6 }}>Render failed: {job.error_code}</div>}
          </div>)}
        </div>}
      </div>

      <div style={{ borderTop: "1px solid #272239", marginTop: 18, paddingTop: 14 }}>
        <div style={{ color: "#B99A58", fontSize: 10, letterSpacing: 1.5, fontWeight: 800 }}>GENERATION QUEUE</div>
        {jobs.length === 0 ? <p style={{ color: "#817B99", fontSize: 12, marginTop: 8 }}>No video jobs yet.</p> : <div style={{ display: "grid", gap: 10, marginTop: 10 }}>
          {jobs.map((job) => <div key={job.id} style={{ border: "1px solid #302A43", borderRadius: 10, padding: 12, background: "#0A0913" }}>
            <div style={{ display: "flex", justifyContent: "space-between", gap: 10, flexWrap: "wrap" }}>
              <strong style={{ color: "#E7E1F2", fontSize: 12 }}>{job.model_id.includes("pixverse") ? "PixVerse V6" : "Veo 3.1 Fast"}</strong>
              <span style={{ color: job.status === "completed" ? "#8BE0B4" : job.status === "failed" ? "#F2A4A4" : "#D7C28C", fontSize: 11, textTransform: "capitalize" }}>{statusLabel(job.status)}</span>
            </div>
            <div style={{ color: "#817B99", fontSize: 10, marginTop: 5 }}>Estimate USD {job.estimated_cost_usd} · {new Date(job.created_at).toLocaleString()}</div>
            {job.output_url && <div style={{ marginTop: 10 }}>
              <video controls preload="metadata" src={job.output_url} style={{ width: "100%", maxHeight: 340, borderRadius: 8, background: "#000" }} />
              <a href={job.output_url} target="_blank" rel="noreferrer" style={{ display: "inline-block", color: "#B7A7F1", fontSize: 11, marginTop: 6 }}>Open original video ↗</a>
            </div>}
            {job.error_code && <div style={{ color: "#F2A4A4", fontSize: 11, marginTop: 6 }}>Generation failed: {job.error_code}</div>}
          </div>)}
        </div>}
      </div>
    </section>
  );
}

const fieldStyle: CSSProperties = {
  width: "100%", boxSizing: "border-box", border: "1px solid #39334D",
  borderRadius: 8, padding: "10px 11px", background: "#060610",
  color: "#E8E3F4", fontSize: 12, outline: "none",
};
