"use client";

import { useRef, useState, type CSSProperties } from "react";
import toast from "react-hot-toast";
import { assetMemory } from "@/lib/api";

const DEFAULT_SCENES = "A bold opening statement for your story.\n---\nThe core idea, expressed with clarity and movement.\n---\nA memorable closing line and call to action.";

export default function OpenMontageBrowserRuntime() {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const [title, setTitle] = useState("A story worth telling");
  const [scenes, setScenes] = useState(DEFAULT_SCENES);
  const [format, setFormat] = useState<"portrait" | "landscape">("portrait");
  const [busy, setBusy] = useState(false);
  const [previewUrl, setPreviewUrl] = useState("");
  const [savedAssetId, setSavedAssetId] = useState("");

  const render = async () => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const cards = scenes.split(/\n\s*---\s*\n/).map((item) => item.trim()).filter(Boolean);
    if (!cards.length || cards.length > 12) {
      toast.error("Provide between 1 and 12 scenes, separated by a line containing ---.");
      return;
    }
    if (!("MediaRecorder" in window) || !canvas.captureStream) {
      toast.error("This browser does not support device-local video recording.");
      return;
    }
    setBusy(true);
    setSavedAssetId("");
    const width = format === "portrait" ? 720 : 1280;
    const height = format === "portrait" ? 1280 : 720;
    canvas.width = width;
    canvas.height = height;
    const context = canvas.getContext("2d");
    if (!context) {
      setBusy(false);
      toast.error("Canvas rendering is unavailable on this device.");
      return;
    }
    const stream = canvas.captureStream(30);
    const mimeType = MediaRecorder.isTypeSupported("video/webm;codecs=vp9")
      ? "video/webm;codecs=vp9"
      : "video/webm";
    const chunks: BlobPart[] = [];
    let recorder: MediaRecorder;
    try {
      recorder = new MediaRecorder(stream, { mimeType, videoBitsPerSecond: 3_000_000 });
    } catch {
      stream.getTracks().forEach((track) => track.stop());
      setBusy(false);
      toast.error("The browser could not initialise a WebM encoder.");
      return;
    }
    recorder.ondataavailable = (event) => { if (event.data.size) chunks.push(event.data); };
    recorder.onerror = () => {
      stream.getTracks().forEach((track) => track.stop());
      setBusy(false);
      toast.error("Device-local rendering failed.");
    };
    recorder.onstop = async () => {
      stream.getTracks().forEach((track) => track.stop());
      const blob = new Blob(chunks, { type: "video/webm" });
      if (!blob.size) {
        setBusy(false);
        toast.error("The browser produced an empty render.");
        return;
      }
      const localUrl = URL.createObjectURL(blob);
      setPreviewUrl((old) => { if (old) URL.revokeObjectURL(old); return localUrl; });
      try {
        const file = new File([blob], "openmontage-device-render.webm", { type: "video/webm" });
        const saved = await assetMemory.uploadDeviceRender(file, title);
        setSavedAssetId(String(saved.asset.id));
        toast.success("OpenMontage render saved to PAMASMMA private asset memory.");
      } catch (error) {
        toast.error(error instanceof Error ? error.message : "Render completed but could not be archived.");
      } finally {
        setBusy(false);
      }
    };

    const sceneDuration = 3600;
    const totalDuration = sceneDuration * cards.length;
    const started = performance.now();
    const draw = (now: number) => {
      const elapsed = now - started;
      const sceneIndex = Math.min(cards.length - 1, Math.floor(elapsed / sceneDuration));
      const local = elapsed - sceneIndex * sceneDuration;
      const fade = Math.min(1, local / 550, (sceneDuration - local) / 550);
      const alpha = Math.max(0, Math.min(1, fade));
      const gradient = context.createLinearGradient(0, 0, width, height);
      gradient.addColorStop(0, "#090811");
      gradient.addColorStop(0.55, "#171126");
      gradient.addColorStop(1, "#08080D");
      context.fillStyle = gradient;
      context.fillRect(0, 0, width, height);
      context.globalAlpha = 1;
      context.fillStyle = "#C7A96B";
      context.font = "700 20px sans-serif";
      context.textAlign = "center";
      context.fillText("PAMASMMA  /  OPENMONTAGE", width / 2, height * 0.12);
      context.fillStyle = "#F0E7D5";
      context.font = "700 " + Math.round(width * 0.055) + "px sans-serif";
      wrapText(context, title, width * 0.16, height * 0.25, width * 0.68, Math.round(width * 0.07));
      context.globalAlpha = alpha;
      context.fillStyle = "#FFFFFF";
      context.font = "600 " + Math.round(width * 0.047) + "px sans-serif";
      wrapText(context, cards[sceneIndex], width * 0.14, height * 0.47, width * 0.72, Math.round(width * 0.075));
      context.globalAlpha = 1;
      context.fillStyle = "#B99A58";
      context.fillRect(width * 0.18, height * 0.86, width * 0.64, 3);
      context.fillStyle = "#A9A2B8";
      context.font = "400 17px sans-serif";
      context.fillText("SCENE " + (sceneIndex + 1) + " / " + cards.length, width / 2, height * 0.9);
      if (elapsed < totalDuration) requestAnimationFrame(draw);
      else recorder.stop();
    };

    recorder.start(500);
    requestAnimationFrame(draw);
  };

  return (
    <section style={{ margin: "18px 0", border: "1px solid #39304F", borderRadius: 14, padding: 18, background: "#090811" }}>
      <div style={{ color: "#B99A58", fontSize: 10, letterSpacing: 2, fontWeight: 800 }}>OPENMONTAGE · DEVICE-LOCAL RENDERER</div>
      <h3 style={{ color: "#EEEAF8", fontSize: 17, margin: "7px 0" }}>Build a storyboard and render on this device</h3>
      <p style={{ color: "#8D89A6", fontSize: 11, lineHeight: 1.6 }}>This lightweight browser runtime creates animated title and scene cards without a paid render server. It exports WebM from your browser and saves the result to your private PAMASMMA asset memory. It is a device-local composition path, not the full upstream OpenMontage toolkit.</p>
      <label style={{ display: "grid", gap: 6, color: "#AAA5C1", fontSize: 11, marginTop: 12 }}>Project title
        <input value={title} onChange={(event) => setTitle(event.target.value)} maxLength={120} style={fieldStyle} />
      </label>
      <label style={{ display: "grid", gap: 6, color: "#AAA5C1", fontSize: 11, marginTop: 12 }}>Storyboard scenes (separate scenes with ---)
        <textarea value={scenes} onChange={(event) => setScenes(event.target.value)} rows={6} maxLength={6000} style={{ ...fieldStyle, resize: "vertical", lineHeight: 1.6 }} />
      </label>
      <label style={{ display: "grid", gap: 6, color: "#AAA5C1", fontSize: 11, marginTop: 12 }}>Output format
        <select value={format} onChange={(event) => setFormat(event.target.value as typeof format)} style={fieldStyle}>
          <option value="portrait">Portrait · 9:16</option>
          <option value="landscape">Landscape · 16:9</option>
        </select>
      </label>
      <button disabled={busy || !title.trim() || !scenes.trim()} onClick={() => void render()} style={{ marginTop: 14, width: "100%", border: 0, borderRadius: 9, padding: "12px 16px", background: "#B99A58", color: "#15111A", fontWeight: 800, opacity: busy ? .6 : 1 }}>
        {busy ? "Rendering / archiving…" : "Render on this device & save to PAMASMMA"}
      </button>
      {previewUrl && <div style={{ marginTop: 14 }}>
        <video controls src={previewUrl} style={{ width: "100%", maxHeight: 360, borderRadius: 9, background: "#000" }} />
        {savedAssetId && <p style={{ color: "#8BE0B4", fontSize: 11, marginTop: 7 }}>Saved in Asset Memory · {savedAssetId}</p>}
      </div>}
      <canvas ref={canvasRef} style={{ display: "none" }} />
    </section>
  );
}

function wrapText(context: CanvasRenderingContext2D, value: string, x: number, y: number, maxWidth: number, lineHeight: number) {
  const words = value.split(/\s+/);
  const lines: string[] = [];
  let line = "";
  for (const word of words) {
    const test = line ? line + " " + word : word;
    if (context.measureText(test).width > maxWidth && line) {
      lines.push(line);
      line = word;
    } else line = test;
  }
  if (line) lines.push(line);
  const visible = lines.slice(0, 5);
  visible.forEach((item, index) => context.fillText(item, x, y + index * lineHeight, maxWidth));
}

const fieldStyle: CSSProperties = {
  width: "100%", boxSizing: "border-box", border: "1px solid #39334D",
  borderRadius: 8, padding: "10px 11px", background: "#060610",
  color: "#E8E3F4", fontSize: 12, outline: "none",
};
