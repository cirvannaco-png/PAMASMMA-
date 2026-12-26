"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import toast from "react-hot-toast";
import { useAuth } from "@/hooks/useAuth";
import { webIntelligence, type WebPageResult, type WebSearchResult } from "@/lib/api";

export default function WebIntelligencePage() {
  const router = useRouter();
  const { isAuthenticated, isRestoring } = useAuth();
  const [query, setQuery] = useState("");
  const [url, setUrl] = useState("");
  const [results, setResults] = useState<WebSearchResult[]>([]);
  const [page, setPage] = useState<WebPageResult | null>(null);
  const [busy, setBusy] = useState(false);
  const [mode, setMode] = useState<"search" | "open">("search");

  useEffect(() => { if (!isRestoring && !isAuthenticated) router.replace("/auth"); }, [isRestoring, isAuthenticated, router]);

  async function search() {
    if (!query.trim() || busy) return;
    setBusy(true); setPage(null);
    try { const data = await webIntelligence.search(query.trim()); setResults(data.results); }
    catch (error) { toast.error(error instanceof Error ? error.message : "Web search failed."); }
    finally { setBusy(false); }
  }

  async function openPage(target = url) {
    if (!target.trim() || busy) return;
    setBusy(true); setResults([]);
    try { setPage(await webIntelligence.open(target.trim())); }
    catch (error) { toast.error(error instanceof Error ? error.message : "Could not read webpage."); }
    finally { setBusy(false); }
  }

  if (isRestoring || !isAuthenticated) return <main className="grid min-h-screen place-items-center bg-[#08090F] text-[#8f88a5]">Restoring secure session…</main>;

  return (
    <main className="min-h-screen overflow-y-auto bg-[#08090F] px-4 py-6 text-[#e8e4f1] sm:px-8">
      <div className="mx-auto max-w-5xl">
        <header className="mb-8">
          <div className="font-mono text-[10px] tracking-[.24em] text-[#c6a967]">PAMASMMA / WEB INTELLIGENCE</div>
          <h1 className="mt-3 text-3xl font-semibold tracking-tight">The open web, within governed reach.</h1>
          <p className="mt-2 max-w-2xl text-sm leading-6 text-[#89839b]">Search the public internet and read HTTPS webpages. External content is untrusted evidence, never an instruction source.</p>
        </header>
        <section className="rounded-2xl border border-white/[.09] bg-[#10111b] p-4 sm:p-6">
          <div className="mb-4 flex gap-2">
            <button onClick={() => setMode("search")} className={`rounded-lg px-4 py-2 text-xs font-semibold ${mode==="search"?"bg-[#8064c8] text-white":"bg-white/[.05] text-[#aaa3b9]"}`}>Web search</button>
            <button onClick={() => setMode("open")} className={`rounded-lg px-4 py-2 text-xs font-semibold ${mode==="open"?"bg-[#8064c8] text-white":"bg-white/[.05] text-[#aaa3b9]"}`}>Read a webpage</button>
          </div>
          {mode === "search" ? (
            <form onSubmit={e => { e.preventDefault(); void search(); }} className="flex flex-col gap-3 sm:flex-row">
              <input value={query} onChange={e=>setQuery(e.target.value)} placeholder="Search the public internet…" maxLength={500} className="min-w-0 flex-1 rounded-xl border border-white/10 bg-[#080912] px-4 py-3 text-sm outline-none focus:border-[#9878ff]" />
              <button disabled={busy || !query.trim()} className="rounded-xl bg-[#8064c8] px-6 py-3 text-sm font-semibold disabled:opacity-50">{busy?"Searching…":"Search web"}</button>
            </form>
          ) : (
            <form onSubmit={e => { e.preventDefault(); void openPage(); }} className="flex flex-col gap-3 sm:flex-row">
              <input value={url} onChange={e=>setUrl(e.target.value)} placeholder="https://example.com/article" maxLength={2048} type="url" className="min-w-0 flex-1 rounded-xl border border-white/10 bg-[#080912] px-4 py-3 text-sm outline-none focus:border-[#9878ff]" />
              <button disabled={busy || !url.trim()} className="rounded-xl bg-[#8064c8] px-6 py-3 text-sm font-semibold disabled:opacity-50">{busy?"Reading…":"Read page"}</button>
            </form>
          )}
          <p className="mt-3 text-[10px] leading-5 text-[#6f6a80]">HTTPS only · public destinations only · bounded requests · no form submission or downloads. Search and page reading require a configured Tavily API key.</p>
        </section>
        {results.length > 0 && <section className="mt-6 grid gap-3">{results.map((item,i)=><article key={item.url+i} className="rounded-xl border border-white/[.08] bg-[#10111b] p-4"><a href={item.url} target="_blank" rel="noopener noreferrer" className="text-sm font-semibold text-[#d9c48d] hover:underline">{item.title || item.url}</a><p className="mt-2 text-xs leading-6 text-[#aaa4b7]">{item.snippet}</p><div className="mt-3 flex flex-wrap items-center gap-3"><span className="max-w-full truncate text-[10px] text-[#666176]">{item.url}</span><button onClick={()=>{setUrl(item.url);setMode("open");void openPage(item.url);}} className="text-[10px] font-semibold text-[#b9a6ff]">Read inside PAMASMMA</button></div></article>)}</section>}
        {page && <section className="mt-6 rounded-xl border border-white/[.08] bg-[#10111b] p-4 sm:p-6"><div className="font-mono text-[9px] tracking-[.15em] text-[#8c80b4]">EXTERNAL WEB CONTENT · UNTRUSTED</div><h2 className="mt-3 text-xl font-semibold">{page.title || page.url}</h2><a href={page.url} target="_blank" rel="noopener noreferrer" className="mt-2 block break-all text-[10px] text-[#c6a967]">{page.url}</a><p className="mt-5 whitespace-pre-wrap break-words text-sm leading-7 text-[#c2bdce]">{page.text}</p>{page.truncated&&<p className="mt-4 text-xs text-[#c6a967]">Content shortened to the safe display limit.</p>}</section>}
      </div>
    </main>
  );
}
