"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import Link from "next/link";
import toast from "react-hot-toast";
import { useAuth } from "@/hooks/useAuth";
import { persona, type PersonaProfile } from "@/lib/api";

const emptyProfile: PersonaProfile = {
  preferred_name: "", identity_archetype: "self_described", introduction: "", interests: [], values: [], goals: [],
  working_style: "collaborative", communication_style: "balanced",
  response_detail: "balanced", humour: "subtle", boundaries: [], brands: [],
};

function listValue(value: string): string[] {
  return value.split(",").map((item) => item.trim()).filter(Boolean).slice(0, 30);
}

export default function PersonaPage() {
  const router = useRouter();
  const { isAuthenticated, isRestoring } = useAuth();
  const [profile, setProfile] = useState<PersonaProfile>(emptyProfile);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [theme, setTheme] = useState("obsidian");
  const [accent, setAccent] = useState("#a18aff");
  const [themeReady, setThemeReady] = useState(false);

  useEffect(() => {
    if (!isRestoring && !isAuthenticated) router.replace("/auth");
  }, [isAuthenticated, isRestoring, router]);

  useEffect(() => {
    if (!isAuthenticated) return;
    void persona.get().then((result) => setProfile(result.profile)).catch((error: unknown) => {
      toast.error(error instanceof Error ? error.message : "Could not load persona");
    }).finally(() => setLoading(false));
    const storedTheme = window.localStorage.getItem("pamasmma_theme") || "obsidian";
    const storedAccent = window.localStorage.getItem("pamasmma_accent") || "#a18aff";
    const hydrateTimer = window.setTimeout(() => {
      setTheme(storedTheme);
      setAccent(storedAccent);
      setThemeReady(true);
    }, 0);
    return () => window.clearTimeout(hydrateTimer);
  }, [isAuthenticated]);

  useEffect(() => {
    if (!themeReady) return;
    document.documentElement.dataset.pmTheme = theme;
    document.documentElement.style.colorScheme = theme === "pearl" ? "light" : "dark";
    document.documentElement.style.setProperty("--pm-user-accent", accent);
  }, [theme, accent, themeReady]);

  const update = <K extends keyof PersonaProfile>(key: K, value: PersonaProfile[K]) =>
    setProfile((current) => ({ ...current, [key]: value }));

  async function save() {
    setSaving(true);
    try {
      await persona.save(profile);
      toast.success("Your persona is saved.");
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "Could not save persona");
    } finally {
      setSaving(false);
    }
  }

  function applyTheme(value: string) {
    setTheme(value);
    window.localStorage.setItem("pamasmma_theme", value);
  }

  function applyAccent(value: string) {
    setAccent(value);
    window.localStorage.setItem("pamasmma_accent", value);
  }

  async function resetProfile() {
    if (!window.confirm("Delete your saved persona and brand voice profiles?")) return;
    try {
      await persona.remove();
      setProfile(emptyProfile);
      toast.success("Persona profile deleted.");
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "Could not delete persona");
    }
  }

  if (isRestoring || !isAuthenticated || loading) return <main className="pamasmma-page min-h-screen p-8 text-sm">Loading your persona…</main>;

  return (
    <main className="pamasmma-page min-h-[100dvh] px-4 py-7 sm:px-8">
      <div className="mx-auto max-w-5xl space-y-6">
        <header className="flex flex-wrap items-end justify-between gap-4">
          <div><p className="settings-kicker">PERSONAL INTELLIGENCE</p><h1 className="mt-2 text-3xl font-semibold">Your Persona</h1>
            <p className="mt-2 max-w-2xl text-sm leading-6 text-[var(--pm-muted)]">Shape how PAMASMMA understands, communicates and collaborates with you. You stay in control of every preference.</p></div>
          <Link href="/pamasmma" className="rounded-xl border border-white/10 px-4 py-2 text-xs">← PAMASMMA</Link>
        </header>

        <section className="persona-panel grid gap-5 p-5 sm:grid-cols-2">
          <label className="text-xs text-[var(--pm-muted)]">What should PAMASMMA call you?
            <input className="mt-2 w-full rounded-xl border p-3 text-sm" maxLength={100} value={profile.preferred_name} onChange={(e) => update("preferred_name", e.target.value)} placeholder="Your preferred name" />
          </label>
          <label className="text-xs text-[var(--pm-muted)]">Which identity feels closest?
            <select className="mt-2 w-full rounded-xl border p-3 text-sm" value={profile.identity_archetype} onChange={(e) => update("identity_archetype", e.target.value as PersonaProfile["identity_archetype"])}>
              <option value="self_described">I’ll describe myself</option><option value="builder">Builder</option><option value="creator">Creator</option><option value="strategist">Strategist</option><option value="connector">Connector</option><option value="explorer">Explorer</option><option value="operator">Operator</option><option value="learner">Learner</option>
            </select>
          </label>
          <label className="text-xs text-[var(--pm-muted)]">How do you like to work?
            <select className="mt-2 w-full rounded-xl border p-3 text-sm" value={profile.working_style} onChange={(e) => update("working_style", e.target.value as PersonaProfile["working_style"])}>
              <option value="structured">Structured and methodical</option><option value="collaborative">Collaborative</option><option value="independent">Independent and focused</option><option value="exploratory">Exploratory and creative</option>
            </select>
          </label>
          <label className="text-xs text-[var(--pm-muted)] sm:col-span-2">Introduce yourself
            <textarea className="mt-2 min-h-28 w-full rounded-xl border p-3 text-sm" maxLength={2000} value={profile.introduction} onChange={(e) => update("introduction", e.target.value)} placeholder="Your background, what matters to you, and what you are building…" />
          </label>
          <label className="text-xs text-[var(--pm-muted)]">Interests (comma separated)
            <input className="mt-2 w-full rounded-xl border p-3 text-sm" value={profile.interests.join(", ")} onChange={(e) => update("interests", listValue(e.target.value))} placeholder="Design, technology, learning…" />
          </label>
          <label className="text-xs text-[var(--pm-muted)]">Personal values (comma separated)
            <input className="mt-2 w-full rounded-xl border p-3 text-sm" value={profile.values.join(", ")} onChange={(e) => update("values", listValue(e.target.value))} placeholder="Integrity, curiosity, independence…" />
          </label>
          <label className="text-xs text-[var(--pm-muted)]">Goals (comma separated)
            <input className="mt-2 w-full rounded-xl border p-3 text-sm" value={profile.goals.join(", ")} onChange={(e) => update("goals", listValue(e.target.value))} placeholder="Build a company, learn…" />
          </label>
          <label className="text-xs text-[var(--pm-muted)]">Communication style
            <select className="mt-2 w-full rounded-xl border p-3 text-sm" value={profile.communication_style} onChange={(e) => update("communication_style", e.target.value as PersonaProfile["communication_style"])}>
              <option value="balanced">Balanced</option><option value="direct">Direct</option><option value="warm">Warm</option><option value="analytical">Analytical</option><option value="expressive">Expressive</option>
            </select>
          </label>
          <label className="text-xs text-[var(--pm-muted)]">Response depth
            <select className="mt-2 w-full rounded-xl border p-3 text-sm" value={profile.response_detail} onChange={(e) => update("response_detail", e.target.value as PersonaProfile["response_detail"])}>
              <option value="concise">Concise</option><option value="balanced">Balanced</option><option value="deep">Detailed</option>
            </select>
          </label>
          <label className="text-xs text-[var(--pm-muted)]">Humour
            <select className="mt-2 w-full rounded-xl border p-3 text-sm" value={profile.humour} onChange={(e) => update("humour", e.target.value as PersonaProfile["humour"])}>
              <option value="none">None</option><option value="subtle">Subtle</option><option value="playful">Playful</option>
            </select>
          </label>
          <label className="text-xs text-[var(--pm-muted)]">Boundaries (comma separated)
            <input className="mt-2 w-full rounded-xl border p-3 text-sm" value={profile.boundaries.join(", ")} onChange={(e) => update("boundaries", listValue(e.target.value))} placeholder="Topics or behaviours to avoid…" />
          </label>
        </section>

        <section className="persona-panel space-y-4 p-5">
          <div><p className="settings-kicker">BRAND IDENTITY</p><h2 className="mt-1 text-lg font-semibold">Your business voices</h2><p className="mt-1 text-xs text-[var(--pm-muted)]">Keep each business distinct. These profiles are preferences, not permission to publish or contact anyone.</p></div>
          {profile.brands.map((brand, index) => <div key={index} className="grid gap-3 rounded-xl border border-white/10 p-4 sm:grid-cols-2">
            <label className="text-xs">Brand name<input className="mt-1 w-full rounded-lg border p-2 text-sm" value={brand.name} maxLength={120} onChange={(e) => update("brands", profile.brands.map((b, i) => i === index ? { ...b, name: e.target.value } : b))} /></label>
            <label className="text-xs">Industry<input className="mt-1 w-full rounded-lg border p-2 text-sm" value={brand.industry} maxLength={120} onChange={(e) => update("brands", profile.brands.map((b, i) => i === index ? { ...b, industry: e.target.value } : b))} /></label>
            <label className="text-xs sm:col-span-2">Audience<input className="mt-1 w-full rounded-lg border p-2 text-sm" value={brand.audience} maxLength={500} onChange={(e) => update("brands", profile.brands.map((b, i) => i === index ? { ...b, audience: e.target.value } : b))} /></label>
            <label className="text-xs sm:col-span-2">Brand voice<textarea className="mt-1 min-h-20 w-full rounded-lg border p-2 text-sm" value={brand.voice} maxLength={1000} onChange={(e) => update("brands", profile.brands.map((b, i) => i === index ? { ...b, voice: e.target.value } : b))} placeholder="Tone, vocabulary, style and phrases to prefer or avoid…" /></label>
            <label className="text-xs">Values (comma separated)<input className="mt-1 w-full rounded-lg border p-2 text-sm" value={brand.values.join(", ")} onChange={(e) => update("brands", profile.brands.map((b, i) => i === index ? { ...b, values: listValue(e.target.value).slice(0, 20) } : b))} /></label>
            <label className="text-xs">Platforms (comma separated)<input className="mt-1 w-full rounded-lg border p-2 text-sm" value={brand.platforms.join(", ")} onChange={(e) => update("brands", profile.brands.map((b, i) => i === index ? { ...b, platforms: listValue(e.target.value).slice(0, 12) } : b))} /></label>
            <button type="button" onClick={() => update("brands", profile.brands.filter((_, i) => i !== index))} className="justify-self-start text-xs text-rose-300">Remove brand</button>
          </div>)}
          <button type="button" disabled={profile.brands.length >= 10} onClick={() => update("brands", [...profile.brands, { name: "New brand", industry: "", audience: "", voice: "", values: [], platforms: [] }])} className="rounded-lg border border-white/10 px-3 py-2 text-xs disabled:opacity-40">+ Add brand profile</button>
        </section>

        <section className="persona-panel space-y-4 p-5">
          <div><p className="settings-kicker">APPEARANCE</p><h2 className="mt-1 text-lg font-semibold">Make the workspace yours</h2></div>
          <div className="grid gap-3 sm:grid-cols-3">
            {(["obsidian", "pearl", "studio"] as const).map((value) => <button type="button" key={value} onClick={() => applyTheme(value)} aria-pressed={theme === value} className="rounded-xl border p-4 text-left text-sm capitalize" style={{ borderColor: theme === value ? "var(--pm-user-accent, var(--pm-violet))" : "var(--pm-border)" }}>{value}<span className="mt-2 block text-xs text-[var(--pm-muted)]">{value === "obsidian" ? "Obsidian Sovereign" : value === "pearl" ? "Pearl Light" : "Studio custom"}</span></button>)}
          </div>
          <label className="flex items-center gap-3 text-xs text-[var(--pm-muted)]">Accent colour <input type="color" value={accent} onChange={(e) => applyAccent(e.target.value)} className="h-10 w-16 rounded-lg border-0 bg-transparent" /></label>
          <p className="text-xs text-[var(--pm-subtle)]">Theme and accent are stored on this device. Persona and brand profiles are saved to your PAMASMMA account.</p>
        </section>

        <footer className="flex flex-wrap justify-between gap-3 pb-8">
          <button type="button" onClick={() => void resetProfile()} className="rounded-xl border border-rose-300/20 px-4 py-3 text-xs text-rose-200">Delete persona</button>
          <button type="button" onClick={() => void save()} disabled={saving} className="rounded-xl bg-[var(--pm-user-accent,var(--pm-violet))] px-6 py-3 text-xs font-semibold text-white disabled:opacity-50">{saving ? "Saving…" : "Save persona"}</button>
        </footer>
      </div>
    </main>
  );
}
