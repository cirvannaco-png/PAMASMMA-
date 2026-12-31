"use client";

import { useEffect, useState, type CSSProperties } from "react";
import toast from "react-hot-toast";
import { persona, social, type PersonaBrandProfile } from "@/lib/api";

type Channel = { id: string; name: string; identifier: string; disabled: boolean };

const field: CSSProperties = {
  width: "100%",
  boxSizing: "border-box",
  background: "#070711",
  color: "#DDDDF0",
  padding: 11,
  borderRadius: 8,
  border: "1px solid #26263F",
  marginBottom: 10,
  fontSize: 12,
};
const card: CSSProperties = {
  background: "#0A0A18",
  border: "1px solid #1A1A32",
  borderRadius: 14,
  padding: 18,
};

export function PostizContentStudio() {
  const [configured, setConfigured] = useState(false);
  const [connected, setConnected] = useState(false);
  const [channels, setChannels] = useState<Channel[]>([]);
  const [selected, setSelected] = useState<string[]>([]);
  const [loading, setLoading] = useState(false);
  const [content, setContent] = useState("");
  const [generationMode, setGenerationMode] = useState("");
  const [notice, setNotice] = useState("");
  const [brandProfiles, setBrandProfiles] = useState<PersonaBrandProfile[]>([]);
  const [brief, setBrief] = useState({
    brand: "",
    topic: "",
    audience: "",
    objective: "awareness",
    platform: "linkedin",
    tone: "clear, confident and useful",
    call_to_action: "",
    key_points: "",
  });

  useEffect(() => {
    let cancelled = false;
    void persona.get().then(({ profile }) => {
      if (cancelled) return;
      setBrandProfiles(profile.brands);
      const first = profile.brands[0];
      if (first) {
        setBrief((current) => ({
          ...current,
          brand: current.brand || first.name,
          audience: current.audience || first.audience,
          tone: current.tone === "clear, confident and useful" && first.voice ? first.voice : current.tone,
        }));
      }
    }).catch(() => { /* Persona is optional; manual briefs remain available. */ });
    void social.postizStatus().then(async (status) => {
      if (cancelled) return;
      setConfigured(status.configured);
      setConnected(status.connected);
      if (status.connected) {
        const result = await social.postizIntegrations();
        if (!cancelled) setChannels(result.integrations);
      }
    }).catch(() => {
      if (!cancelled) toast.error("Unable to check Postiz connection");
    });
    return () => { cancelled = true; };
  }, []);

  const update = (key: keyof typeof brief, value: string) =>
    setBrief((current) => ({ ...current, [key]: value }));

  const generate = async () => {
    if (!brief.brand.trim() || !brief.topic.trim() || !brief.audience.trim()) {
      toast.error("Brand, topic and target audience are required");
      return;
    }
    setLoading(true);
    try {
      const result = await social.generatePost(brief);
      setContent(result.content);
      setGenerationMode(result.generation_mode);
      setNotice(result.notice ?? "");
      toast.success("Post draft generated");
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "Content generation failed");
    } finally {
      setLoading(false);
    }
  };

  const saveDraft = async () => {
    if (!content.trim() || selected.length === 0) {
      toast.error("Select at least one Postiz channel and generate or write content first");
      return;
    }
    setLoading(true);
    try {
      await social.postizCreateDraft({ integration_ids: selected, content });
      toast.success("Saved to Postiz as a draft — nothing was published");
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "Could not save Postiz draft");
    } finally {
      setLoading(false);
    }
  };

  return (
    <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit,minmax(280px,1fr))", gap: 14 }}>
      <section style={card}>
        <div style={{ color: "#6B3FFB", fontSize: 10, letterSpacing: 2 }}>PAMASMMA / CONTENT ENGINE</div>
        <h2 style={{ margin: "8px 0 5px", fontSize: 20 }}>Create a post</h2>
        <p style={{ color: "#777795", fontSize: 12, lineHeight: 1.6, marginTop: 0 }}>Build channel-ready copy from a real brief. Generated content stays editable until you save it to Postiz.</p>
        {brandProfiles.length > 0 && <select aria-label="Use a saved brand voice" style={field} value={brandProfiles.some((item) => item.name === brief.brand) ? brief.brand : ""} onChange={(e) => {
          const selectedBrand = brandProfiles.find((item) => item.name === e.target.value);
          if (selectedBrand) setBrief((current) => ({ ...current, brand: selectedBrand.name, audience: selectedBrand.audience, tone: selectedBrand.voice || current.tone }));
        }}>
          <option value="">Choose a saved brand voice (optional)</option>
          {brandProfiles.map((item) => <option key={item.name} value={item.name}>{item.name}</option>)}
        </select>}
        <input aria-label="Brand or business" placeholder="Brand or business name" style={field} value={brief.brand} onChange={(e) => update("brand", e.target.value)} />
        <textarea aria-label="Topic or brief" placeholder="What should this post communicate?" style={{ ...field, minHeight: 90 }} value={brief.topic} onChange={(e) => update("topic", e.target.value)} />
        <input aria-label="Target audience" placeholder="Target audience" style={field} value={brief.audience} onChange={(e) => update("audience", e.target.value)} />
        <select aria-label="Objective" style={field} value={brief.objective} onChange={(e) => update("objective", e.target.value)}>
          <option value="awareness">Awareness</option><option value="engagement">Engagement</option><option value="leads">Lead generation</option><option value="sales">Sales</option><option value="community">Community</option>
        </select>
        <select aria-label="Platform" style={field} value={brief.platform} onChange={(e) => update("platform", e.target.value)}>
          <option value="linkedin">LinkedIn</option><option value="instagram">Instagram</option><option value="facebook">Facebook</option><option value="x">X</option><option value="threads">Threads</option><option value="tiktok">TikTok</option><option value="youtube">YouTube</option><option value="reddit">Reddit</option>
        </select>
        <input aria-label="Tone" placeholder="Tone" style={field} value={brief.tone} onChange={(e) => update("tone", e.target.value)} />
        <input aria-label="Call to action" placeholder="Call to action (optional)" style={field} value={brief.call_to_action} onChange={(e) => update("call_to_action", e.target.value)} />
        <textarea aria-label="Key points" placeholder="Facts, offers or points that must appear (optional)" style={{ ...field, minHeight: 70 }} value={brief.key_points} onChange={(e) => update("key_points", e.target.value)} />
        <button type="button" disabled={loading} onClick={() => void generate()} style={{ background: "#6B3FFB", color: "white", border: 0, borderRadius: 9, padding: "11px 15px", width: "100%", fontWeight: 700 }}>{loading ? "Working…" : "Generate post"}</button>
      </section>

      <section style={card}>
        <div style={{ color: "#6B3FFB", fontSize: 10, letterSpacing: 2 }}>EDITABLE DRAFT</div>
        <h2 style={{ margin: "8px 0 12px", fontSize: 20 }}>Review and save</h2>
        <textarea aria-label="Generated post content" placeholder="Your post will appear here. You can edit it before saving." style={{ ...field, minHeight: 260, resize: "vertical" }} value={content} onChange={(e) => setContent(e.target.value)} />
        {generationMode === "template_fallback" && <p style={{ color: "#D5B76A", fontSize: 11, lineHeight: 1.5 }}>{notice}</p>}
        {generationMode === "cognitive_model" && <p style={{ color: "#72D6B7", fontSize: 11 }}>Generated through PAMASMMA&apos;s configured cognitive model.</p>}
        <div style={{ borderTop: "1px solid #24243A", paddingTop: 14, marginTop: 14 }}>
          <div style={{ fontSize: 10, color: "#777795", letterSpacing: 1, marginBottom: 8 }}>POSTIZ CHANNELS</div>
          {!configured && <p style={{ color: "#D5B76A", fontSize: 12 }}>Postiz API key is not configured. Add POSTIZ_API_KEY to the PAMASMMA staging environment, then reconnect.</p>}
          {configured && !connected && <p style={{ color: "#D5B76A", fontSize: 12 }}>Postiz could not authenticate this workspace. Check the API key in the deployment environment.</p>}
          {connected && channels.length === 0 && <p style={{ color: "#777795", fontSize: 12 }}>No channels are connected in Postiz yet.</p>}
          {channels.filter((channel) => !channel.disabled).map((channel) => (
            <label key={channel.id} style={{ display: "flex", alignItems: "center", gap: 8, padding: "7px 0", color: "#D0D0E4", fontSize: 12 }}>
              <input type="checkbox" checked={selected.includes(channel.id)} onChange={(e) => setSelected((current) => e.target.checked ? [...current, channel.id] : current.filter((id) => id !== channel.id))} />
              {channel.name} <span style={{ color: "#696989" }}>({channel.identifier})</span>
            </label>
          ))}
          <button type="button" disabled={loading || !connected || !content.trim() || selected.length === 0} onClick={() => void saveDraft()} style={{ marginTop: 12, background: "#12121F", color: "#D8D8EE", border: "1px solid #39335E", borderRadius: 9, padding: "11px 15px", width: "100%", fontWeight: 700 }}>Save as Postiz draft</button>
          <p style={{ color: "#686886", fontSize: 10, lineHeight: 1.5, marginBottom: 0 }}>Saving creates drafts only. PAMASMMA does not publish or schedule posts automatically.</p>
        </div>
      </section>
    </div>
  );
}
