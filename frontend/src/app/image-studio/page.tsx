"use client";

import { useCallback, useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import toast from "react-hot-toast";
import { assetMemory, imageStudio } from "@/lib/api";
import { CreativeWorkspacePanel } from "@/components/creative/CreativeWorkspacePanel";
import VideoGenerationPanel from "@/app/media/VideoGenerationPanel";
import { useAuth } from "@/hooks/useAuth";

type Row = Record<string, unknown>;

export default function ImageStudioPage() {
  const router = useRouter();
  const { isAuthenticated, isRestoring } = useAuth();
  const [assets, setAssets] = useState<Row[]>([]);
  const [memoryAssets, setMemoryAssets] = useState<Row[]>([]);
  const [memoryQuery, setMemoryQuery] = useState("");
  const [memoryLoading, setMemoryLoading] = useState(false);
  const [kits, setKits] = useState<Row[]>([]);
  const [approvals, setApprovals] = useState<Row[]>([]);
  const [loading, setLoading] = useState(true);
  const [uploading, setUploading] = useState(false);
  const [file, setFile] = useState<File | null>(null);
  const [prompt, setPrompt] = useState("");
  const [kitName, setKitName] = useState("");
  const [selectedLogoAsset, setSelectedLogoAsset] = useState("");
  const [colors, setColors] = useState("#0B0B0C, #B99A58, #7656A8");
  const [guidelines, setGuidelines] = useState("");
  const [approvalPurpose, setApprovalPurpose] = useState("");
  const [estimatedCost, setEstimatedCost] = useState("0.05");
  const [imagePrompt, setImagePrompt] = useState("");
  const [selectedBrandKit, setSelectedBrandKit] = useState("");
  const [editPrompt, setEditPrompt] = useState("");
  const [editSourceId, setEditSourceId] = useState("");
  const [generating, setGenerating] = useState(false);
  const [previewAssetId, setPreviewAssetId] = useState("");
  const [previewUrl, setPreviewUrl] = useState("");
  const [previewLabel, setPreviewLabel] = useState("");
  const [previewLoading, setPreviewLoading] = useState(false);

  const refresh = useCallback(async () => {
    try {
      const [a, k, p] = await Promise.all([
        imageStudio.assets(), imageStudio.brandKits(), imageStudio.approvals(),
      ]);
      setAssets(a.assets); setKits(k.brand_kits); setApprovals(p.approvals);
      try { const memory = await assetMemory.list({ limit: 100 }); setMemoryAssets(memory.assets); }
      catch { setMemoryAssets([]); }
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "Image Studio could not load.");
    } finally { setLoading(false); }
  }, []);

  useEffect(() => {
    if (!isRestoring && !isAuthenticated) router.replace("/auth");
    if (isAuthenticated) void Promise.resolve().then(() => refresh());
  }, [isAuthenticated, isRestoring, router, refresh]);

  useEffect(() => {
    return () => {
      if (previewUrl) URL.revokeObjectURL(previewUrl);
    };
  }, [previewUrl]);

  const showPreview = async (assetId: string, label: string) => {
    setPreviewLoading(true);
    try {
      const blob = await imageStudio.assetContent(assetId);
      const nextUrl = URL.createObjectURL(blob);
      setPreviewAssetId(assetId);
      setPreviewLabel(label);
      setPreviewUrl(nextUrl);
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "Image preview could not be loaded.");
    } finally {
      setPreviewLoading(false);
    }
  };

  const openAsset = async (assetId: string, label: string) => {
    await showPreview(assetId, label);
  };

  const retrieveMemoryAsset = async (item: Row) => {
    const sourceType = String(item.source_type) as "image" | "video" | "knowledge";
    const sourceId = String(item.source_id);
    const filename = String(item.filename || "pamasmma-asset");
    try {
      if (sourceType === "image") {
        await showPreview(sourceId, filename);
        return;
      }
      const blob = await assetMemory.content(sourceType, sourceId);
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = filename;
      document.body.appendChild(link);
      link.click();
      link.remove();
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "Saved asset could not be retrieved.");
    }
  };

  const upload = async () => {
    if (!file) return;
    setUploading(true);
    try {
      const result = await imageStudio.uploadAsset(file, prompt);
      setFile(null); setPrompt("");
      await refresh();
      await showPreview(String(result.asset.id), String(result.asset.filename ?? file.name));
      toast.success("Image saved to your private asset library and opened in preview.");
    } catch (error) { toast.error(error instanceof Error ? error.message : "Upload failed."); }
    finally { setUploading(false); }
  };

  const saveKit = async () => {
    if (!kitName.trim()) return;
    try {
      await imageStudio.createBrandKit({
        name: kitName.trim(),
        colors: colors.split(",").map((value) => value.trim()).filter(Boolean),
        typography: {},
        guidelines,
        logo_asset_id: selectedLogoAsset || undefined,
      });
      setKitName(""); setGuidelines(""); setSelectedLogoAsset("");
      await refresh();
      toast.success("Brand kit saved.");
    } catch (error) { toast.error(error instanceof Error ? error.message : "Brand kit could not be saved."); }
  };

  const requestApproval = async () => {
    if (!approvalPurpose.trim()) return;
    try {
      await imageStudio.requestApproval({
        action: "paid_generation",
        purpose: approvalPurpose.trim(),
        estimated_cost: Number(estimatedCost),
        currency: "USD",
      });
      setApprovalPurpose("");
      await refresh();
      toast.success("Approval request recorded.");
    } catch (error) { toast.error(error instanceof Error ? error.message : "Approval request failed."); }
  };

  const runGeneration = async (approvalId: string) => {
    if (!imagePrompt.trim()) return;
    setGenerating(true);
    try {
      const result = await imageStudio.generateImage({ prompt: imagePrompt.trim(), approval_id: approvalId, brand_kit_id: selectedBrandKit || undefined });
      setImagePrompt("");
      await refresh();
      await showPreview(String(result.asset.id), String(result.asset.filename ?? "Generated image"));
      toast.success("Generated image saved to your asset library and opened in preview.");
    }
    catch (error) { toast.error(error instanceof Error ? error.message : "Image generation failed."); }
    finally { setGenerating(false); }
  };

  const runEdit = async (approvalId: string) => {
    if (!editSourceId || !editPrompt.trim()) return;
    setGenerating(true);
    try {
      const result = await imageStudio.editImage({ prompt: editPrompt.trim(), approval_id: approvalId, source_asset_id: editSourceId });
      setEditPrompt("");
      await refresh();
      await showPreview(String(result.asset.id), String(result.asset.filename ?? "Edited image"));
      toast.success("Edited image saved as a new version and opened in preview.");
    }
    catch (error) { toast.error(error instanceof Error ? error.message : "Image editing failed."); }
    finally { setGenerating(false); }
  };

  if (isRestoring || !isAuthenticated) {
    return <main className="pamasmma-page min-h-screen bg-[#08090c] p-8 text-sm text-zinc-400">Restoring secure session…</main>;
  }

  return (
    <main className="min-h-screen bg-[#08090c] px-5 py-8 text-zinc-100 md:px-10">
      <div className="mx-auto max-w-6xl">
        <header className="mb-8 flex flex-wrap items-end justify-between gap-4">
          <div>
            <p className="text-xs tracking-[0.28em] text-[#b99a58]">PAMASMMA / CREATIVE WORKSPACE</p>
            <h1 className="mt-2 text-3xl font-semibold">Image Studio</h1>
            <p className="mt-2 max-w-2xl text-sm text-zinc-400">Create and edit images and videos, then organise every asset around the projects and social campaigns it serves.</p>
          </div>
          <button onClick={() => router.push("/dashboard")} className="rounded-lg border border-zinc-700 px-4 py-2 text-sm text-zinc-300 hover:border-[#b99a58]">Back to dashboard</button>
        </header>

        <CreativeWorkspacePanel />
        <VideoGenerationPanel />

        <section className="my-6 rounded-2xl border border-zinc-800 bg-[#101115] p-5">
          <div className="flex flex-wrap items-end justify-between gap-3">
            <div>
              <p className="text-xs tracking-[0.22em] text-[#b99a58]">PERSISTENT MEMORY</p>
              <h2 className="mt-1 text-lg font-medium">Unified asset memory</h2>
              <p className="mt-1 text-xs text-zinc-500">Search registered images, generated videos and knowledge uploads retained by PAMASMMA.</p>
            </div>
            <div className="flex w-full gap-2 sm:w-auto">
              <input value={memoryQuery} onChange={(event) => setMemoryQuery(event.target.value)} onKeyDown={(event) => { if (event.key === "Enter") void (async () => { setMemoryLoading(true); try { const result = await assetMemory.list({ query: memoryQuery, limit: 100 }); setMemoryAssets(result.assets); } catch (error) { toast.error(error instanceof Error ? error.message : "Asset memory search failed."); } finally { setMemoryLoading(false); } })(); }} placeholder="Search saved assets…" className="min-w-0 flex-1 rounded-lg border border-zinc-800 bg-[#090a0d] px-3 py-2 text-sm outline-none focus:border-[#b99a58] sm:w-64" />
              <button disabled={memoryLoading} onClick={async () => { setMemoryLoading(true); try { const result = await assetMemory.list({ query: memoryQuery, limit: 100 }); setMemoryAssets(result.assets); } catch (error) { toast.error(error instanceof Error ? error.message : "Asset memory search failed."); } finally { setMemoryLoading(false); } }} className="rounded-lg border border-[#b99a58]/50 px-3 py-2 text-xs text-[#d7bd83] disabled:opacity-40">{memoryLoading ? "Searching…" : "Search"}</button>
            </div>
          </div>
          <div className="mt-4">
            {memoryAssets.length === 0 ? <p className="text-sm text-zinc-500">No registered assets match this search yet.</p> : <ul className="divide-y divide-zinc-800">{memoryAssets.map((item) => <li key={String(item.id)} className="flex flex-wrap items-center justify-between gap-3 py-3"><div className="min-w-0"><p className="truncate text-sm">{String(item.filename)}</p><p className="text-xs text-zinc-500">{String(item.source_type)} · {String(item.media_type)} · {item.size_bytes ? Math.ceil(Number(item.size_bytes) / 1024) + " KB" : "size unavailable"}</p></div><div className="flex shrink-0 items-center gap-3"><span className={String(item.storage_state) === "r2" || String(item.storage_state) === "database" ? "rounded-full border border-emerald-900 px-2 py-1 text-[10px] text-emerald-300" : "rounded-full border border-amber-900 px-2 py-1 text-[10px] text-amber-300"}>{String(item.storage_state).replaceAll("_", " ")}</span><button onClick={() => void retrieveMemoryAsset(item)} className="text-xs text-[#d7bd83] hover:text-white">Retrieve</button></div></li>)}</ul>}
          </div>
        </section>

        <section className="grid gap-5 lg:grid-cols-2">
          <div className="rounded-2xl border border-zinc-800 bg-[#101115] p-5">
            <h2 className="text-lg font-medium">Asset library</h2>
            <p className="mt-1 text-xs text-zinc-500">PNG, JPEG, GIF and WebP · 8 MiB maximum per asset</p>
            <input type="file" accept="image/png,image/jpeg,image/gif,image/webp" onChange={(event) => setFile(event.target.files?.[0] ?? null)} className="mt-5 block w-full text-sm text-zinc-400 file:mr-3 file:rounded-lg file:border-0 file:bg-zinc-800 file:px-3 file:py-2 file:text-zinc-200" />
            <textarea value={prompt} onChange={(event) => setPrompt(event.target.value)} placeholder="Optional prompt or asset description" className="mt-3 min-h-20 w-full rounded-lg border border-zinc-800 bg-[#090a0d] p-3 text-sm outline-none focus:border-[#b99a58]" />
            <button disabled={!file || uploading} onClick={() => void upload()} className="mt-3 rounded-lg bg-[#b99a58] px-4 py-2 text-sm font-semibold text-black disabled:opacity-40">{uploading ? "Saving…" : "Save image"}</button>
            <div className="mt-5 border-t border-zinc-800 pt-4">
              {loading ? <p className="text-sm text-zinc-500">Loading assets…</p> : assets.length === 0 ? <p className="text-sm text-zinc-500">No images saved yet.</p> : <ul className="space-y-2">{assets.map((asset) => <li key={String(asset.id)} className="flex items-center justify-between gap-3 rounded-lg bg-[#090a0d] px-3 py-3"><div className="min-w-0"><p className="truncate text-sm">{String(asset.filename)}</p><p className="text-xs text-zinc-500">{String(asset.mime_type)} · {Math.ceil(Number(asset.size_bytes) / 1024)} KB · {String(asset.provider || "upload")}{asset.model ? " / " + String(asset.model) : ""}</p></div><div className="flex shrink-0 gap-3"><button onClick={() => void openAsset(String(asset.id), String(asset.filename))} className="text-xs text-[#d7bd83] hover:text-white">Preview</button><button onClick={() => setEditSourceId(String(asset.id))} className="text-xs text-[#d7bd83] hover:text-white">Edit</button><button onClick={async () => { try { const id = String(asset.id); await imageStudio.deleteAsset(id); if (previewAssetId === id) { setPreviewAssetId(""); setPreviewUrl(""); setPreviewLabel(""); } if (editSourceId === id) setEditSourceId(""); await refresh(); } catch (error) { toast.error(error instanceof Error ? error.message : "Delete failed."); } }} className="text-xs text-red-300 hover:text-red-200">Delete</button></div></li>)}</ul>}
            </div>
          </div>

          <div className="rounded-2xl border border-zinc-800 bg-[#101115] p-5">
            <h2 className="text-lg font-medium">Brand kits</h2>
            <p className="mt-1 text-xs text-zinc-500">Save your colours and creative rules for consistent campaigns.</p>
            <input value={kitName} onChange={(event) => setKitName(event.target.value)} placeholder="Brand kit name" className="mt-5 w-full rounded-lg border border-zinc-800 bg-[#090a0d] p-3 text-sm outline-none focus:border-[#b99a58]" />
            <input value={colors} onChange={(event) => setColors(event.target.value)} placeholder="Comma-separated hex colours" className="mt-3 w-full rounded-lg border border-zinc-800 bg-[#090a0d] p-3 text-sm outline-none focus:border-[#b99a58]" />
            <select value={selectedLogoAsset} onChange={(event) => setSelectedLogoAsset(event.target.value)} className="mt-3 w-full rounded-lg border border-zinc-800 bg-[#090a0d] p-3 text-sm"><option value="">No logo asset selected</option>{assets.map((asset) => <option key={String(asset.id)} value={String(asset.id)}>{String(asset.filename)}</option>)}</select><textarea value={guidelines} onChange={(event) => setGuidelines(event.target.value)} placeholder="Typography, logo usage and visual guidelines" className="mt-3 min-h-20 w-full rounded-lg border border-zinc-800 bg-[#090a0d] p-3 text-sm outline-none focus:border-[#b99a58]" />
            <button onClick={() => void saveKit()} disabled={!kitName.trim()} className="mt-3 rounded-lg border border-[#b99a58] px-4 py-2 text-sm text-[#d7bd83] disabled:opacity-40">Save brand kit</button>
            <div className="mt-5 border-t border-zinc-800 pt-4">
              {kits.length === 0 ? <p className="text-sm text-zinc-500">No brand kits created.</p> : <ul className="space-y-2">{kits.map((kit) => <li key={String(kit.id)} className="rounded-lg bg-[#090a0d] px-3 py-3"><p className="text-sm">{String(kit.name)}</p><p className="mt-1 text-xs text-zinc-500">Version {String(kit.version)} · {Array.isArray(kit.colors) ? kit.colors.join(" / ") : ""}</p></li>)}</ul>}
            </div>
          </div>
        </section>

        <section className="mt-5 rounded-2xl border border-zinc-800 bg-[#101115] p-5">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <h2 className="text-lg font-medium">Canvas preview</h2>
              <p className="mt-1 text-xs text-zinc-500">Private, authenticated preview. Generated and edited images open here automatically.</p>
            </div>
            {previewAssetId && <span className="rounded-full border border-[#806a3b] px-3 py-1 text-[10px] text-[#d7bd83]">Selected asset</span>}
          </div>
          <div className="mt-4 grid min-h-64 place-items-center overflow-hidden rounded-xl border border-zinc-800 bg-[#090a0d] p-3">
            {previewLoading ? <p className="text-sm text-zinc-500">Loading private image…</p> :
              previewUrl ? <img src={previewUrl} alt={previewLabel || "Selected Image Studio asset"} className="max-h-[640px] max-w-full rounded-lg object-contain" /> :
              <p className="text-sm text-zinc-600">Choose Preview on an asset, upload an image, or generate/edit an image to view it here.</p>}
          </div>
          {previewLabel && <p className="mt-2 truncate text-xs text-zinc-500">{previewLabel}</p>}
          {editSourceId && <p className="mt-2 text-xs text-[#d7bd83]">Selected edit source: {String(assets.find((asset) => String(asset.id) === editSourceId)?.filename ?? editSourceId)}</p>}
        </section>

        <section className="mt-5 rounded-2xl border border-zinc-800 bg-[#101115] p-5">
          <h2 className="text-lg font-medium">Approval ledger</h2>
          <p className="mt-1 text-xs text-zinc-500">Paid image generation requires a positive cost estimate and a separate approval click. The estimate is not a hard provider billing cap.</p>
          <div className="mt-4 flex flex-col gap-3 md:flex-row">
            <input value={approvalPurpose} onChange={(event) => setApprovalPurpose(event.target.value)} placeholder="Describe the proposed paid generation or campaign" className="min-w-0 flex-1 rounded-lg border border-zinc-800 bg-[#090a0d] p-3 text-sm outline-none focus:border-[#b99a58]" />
            <input type="number" min="0.01" step="0.01" value={estimatedCost} onChange={(event) => setEstimatedCost(event.target.value)} aria-label="Estimated cost in US dollars" className="w-28 rounded-lg border border-zinc-800 bg-[#090a0d] p-3 text-sm outline-none focus:border-[#b99a58]" />
            <button onClick={() => void requestApproval()} disabled={!approvalPurpose.trim() || !Number.isFinite(Number(estimatedCost)) || Number(estimatedCost) <= 0} className="rounded-lg bg-[#b99a58] px-4 py-2 text-sm font-semibold text-black disabled:opacity-40">Request approval</button>
          </div>
          <div className="mt-5 grid gap-3 md:grid-cols-2"><div><select value={selectedBrandKit} onChange={(event) => setSelectedBrandKit(event.target.value)} className="mb-2 w-full rounded-lg border border-zinc-800 bg-[#090a0d] p-3 text-sm"><option value="">No brand kit selected</option>{kits.map((kit) => <option key={String(kit.id)} value={String(kit.id)}>{String(kit.name)} · v{String(kit.version)}</option>)}</select><textarea value={imagePrompt} onChange={(event) => setImagePrompt(event.target.value)} placeholder="Describe the image you want Gemini to create" className="min-h-24 w-full rounded-lg border border-zinc-800 bg-[#090a0d] p-3 text-sm outline-none focus:border-[#b99a58]" /><p className="mt-1 text-xs text-zinc-600">Generation uses Gemini 3.1 Flash Lite Image. Each image request can incur a charge.</p></div><div><textarea value={editPrompt} onChange={(event) => setEditPrompt(event.target.value)} placeholder="Describe the edits to apply to the selected image" className="min-h-24 w-full rounded-lg border border-zinc-800 bg-[#090a0d] p-3 text-sm outline-none focus:border-[#b99a58]" /><p className="mt-1 text-xs text-zinc-600">{editSourceId ? "An original image is selected for editing." : "Choose Edit on an asset to select its original."}</p></div></div>
          <ul className="mt-4 space-y-2">{approvals.map((approval) => <li key={String(approval.id)} className="flex flex-wrap items-center justify-between gap-3 rounded-lg bg-[#090a0d] px-3 py-3"><div><p className="text-sm">{String(approval.purpose)}</p><p className="text-xs text-zinc-500">{String(approval.action)} · {String(approval.status)} · {String(approval.estimated_cost)} {String(approval.currency)} · expires {approval.expires_at ? new Date(String(approval.expires_at)).toLocaleString() : "not set"}</p></div>{approval.status === "approved" && <div className="flex flex-wrap gap-2"><button disabled={generating || !imagePrompt.trim()} onClick={() => void runGeneration(String(approval.id))} className="rounded border border-[#806a3b] px-3 py-1 text-xs text-[#d7bd83] disabled:opacity-40">{generating ? "Working…" : "Generate"}</button><button disabled={generating || !editSourceId || !editPrompt.trim()} onClick={() => void runEdit(String(approval.id))} className="rounded border border-[#806a3b] px-3 py-1 text-xs text-[#d7bd83] disabled:opacity-40">Edit selected</button></div>}{approval.status === "pending" && <div className="flex gap-2"><button onClick={async () => { await imageStudio.decideApproval(String(approval.id), "approved"); await refresh(); }} className="rounded border border-emerald-800 px-3 py-1 text-xs text-emerald-300">Approve</button><button onClick={async () => { await imageStudio.decideApproval(String(approval.id), "rejected"); await refresh(); }} className="rounded border border-red-900 px-3 py-1 text-xs text-red-300">Reject</button></div>}</li>)}</ul>
          <p className="mt-4 text-xs text-zinc-600">Buffer publishing is still disabled in this milestone. No external post is created or published here.</p>
        </section>
      </div>
    </main>
  );
}
