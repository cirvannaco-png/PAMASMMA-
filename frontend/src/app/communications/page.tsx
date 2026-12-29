"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import type { FormEvent } from "react";
import toast from "react-hot-toast";
import { useRouter } from "next/navigation";
import { integrations, prime } from "@/lib/api";
import { useAuth } from "@/hooks/useAuth";

type Contact = { id: string; display_name: string; email?: string | null; phone?: string | null; organisation?: string | null };
type InboxMessage = { id: string; provider: string; direction: string; subject?: string | null; body: string; status: string; received_at: string; contact_name?: string | null };

export default function CommunicationsPage() {
  const router = useRouter();
  const { isAuthenticated, isRestoring } = useAuth();
  const [contacts, setContacts] = useState<Contact[]>([]);
  const [messages, setMessages] = useState<InboxMessage[]>([]);
  const [googleAccounts, setGoogleAccounts] = useState<Array<{ id: string; display_name?: string | null }>>([]);
  const [syncingAccount, setSyncingAccount] = useState<string | null>(null);
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [phone, setPhone] = useState("");
  const [organisation, setOrganisation] = useState("");
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);

  const refresh = useCallback(async () => {
    const [contactResult, inboxResult, integrationResult] = await Promise.all([prime.contacts(), prime.inbox(), integrations.list()]);
    setContacts(contactResult.contacts as Contact[]);
    setMessages(inboxResult.messages as InboxMessage[]);
    setGoogleAccounts(integrationResult.integrations.filter((item) => item.provider === "google" && item.status === "active").map((item) => ({ id: String(item.id), display_name: item.display_name ? String(item.display_name) : null })));
  }, []);

  useEffect(() => {
    if (!isRestoring && !isAuthenticated) router.replace("/auth");
  }, [isAuthenticated, isRestoring, router]);

  useEffect(() => {
    if (!isAuthenticated) return;
    let active = true;
    void refresh().catch((error) => toast.error(error instanceof Error ? error.message : "Could not load communications."))
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [isAuthenticated, refresh]);

  async function syncGmail(accountId: string) {
    setSyncingAccount(accountId);
    try {
      const result = await prime.syncGmail(accountId);
      await refresh();
      toast.success("Gmail sync: " + result.inserted + " new messages from " + result.fetched + " fetched.");
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "Gmail sync failed.");
    } finally { setSyncingAccount(null); }
  }

  async function addContact(event: FormEvent) {
    event.preventDefault();
    if (!name.trim()) return;
    setSaving(true);
    try {
      await prime.createContact({ display_name: name.trim(), email: email.trim() || undefined, phone: phone.trim() || undefined, organisation: organisation.trim() || undefined });
      setName(""); setEmail(""); setPhone(""); setOrganisation("");
      await refresh();
      toast.success("Contact saved.");
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "Contact could not be saved.");
    } finally { setSaving(false); }
  }

  if (isRestoring || !isAuthenticated) return null;
  return (
    <main className="min-h-[100dvh] bg-[#09090F] px-4 py-7 text-[#F5F0E8] sm:px-8">
      <div className="mx-auto max-w-6xl">
        <header className="mb-8 flex flex-wrap items-center justify-between gap-4">
          <div className="flex items-center gap-3"><img src="/brand/pamasmma-mark.webp" alt="PAMASMMA" className="h-11 w-11 rounded-xl"/><div><p className="font-mono text-[9px] tracking-[.2em] text-[#D8B76A]">PAMASMMA PRIME / RELATIONSHIPS</p><h1 className="text-2xl font-semibold">Contacts & communications</h1></div></div>
          <div className="flex gap-2"><button onClick={() => void refresh()} className="rounded-lg border border-white/10 px-3 py-2 text-xs text-[#C4B5FD]">Refresh</button><Link href="/projects" className="rounded-lg border border-white/10 px-3 py-2 text-xs text-[#D8B76A]">Projects</Link><Link href="/jarvis" className="rounded-lg border border-white/10 px-3 py-2 text-xs">Command centre</Link></div>
        </header>
        <p className="mb-7 max-w-3xl text-sm leading-6 text-[#A9A1B2]">A private contact directory and a provider-neutral message timeline. Messages appear here when a connected adapter ingests them; this screen does not imply that every platform is connected or authorised.</p>
        <div className="grid gap-6 lg:grid-cols-[minmax(260px,.75fr)_minmax(0,1.4fr)]">
          <section className="rounded-2xl border border-white/[.08] bg-[#14121B] p-5">
            <h2 className="mb-4 text-sm font-semibold">Add a contact</h2>
            <form onSubmit={addContact} className="space-y-3">
              <input value={name} onChange={(e)=>setName(e.target.value)} required maxLength={180} placeholder="Full name" className="w-full rounded-xl border border-white/10 bg-[#0B0A11] px-3 py-3 text-sm"/>
              <input value={email} onChange={(e)=>setEmail(e.target.value)} type="email" maxLength={320} placeholder="Email address" className="w-full rounded-xl border border-white/10 bg-[#0B0A11] px-3 py-3 text-sm"/>
              <input value={phone} onChange={(e)=>setPhone(e.target.value)} maxLength={40} placeholder="Phone number" className="w-full rounded-xl border border-white/10 bg-[#0B0A11] px-3 py-3 text-sm"/>
              <input value={organisation} onChange={(e)=>setOrganisation(e.target.value)} maxLength={180} placeholder="Organisation" className="w-full rounded-xl border border-white/10 bg-[#0B0A11] px-3 py-3 text-sm"/>
              <button disabled={saving} className="w-full rounded-xl bg-[#D8B76A] px-4 py-3 text-xs font-semibold text-[#17130B] disabled:opacity-50">{saving ? "Saving…" : "Save contact +"}</button>
            </form>
            <div className="mt-7 flex items-center justify-between"><h2 className="text-sm font-semibold">Directory</h2><span className="font-mono text-[10px] text-[#91899D]">{contacts.length} CONTACTS</span></div>
            <div className="mt-3 space-y-2">
              {loading ? <p className="text-xs text-[#91899D]">Loading…</p> : contacts.length === 0 ? <p className="rounded-xl border border-dashed border-white/10 p-4 text-xs leading-5 text-[#91899D]">No contacts yet.</p> : contacts.map((contact) => <article key={contact.id} className="rounded-xl border border-white/[.07] bg-[#0D0C13] p-3"><p className="text-sm font-medium">{contact.display_name}</p>{contact.organisation && <p className="mt-1 text-[10px] text-[#D8B76A]">{contact.organisation}</p>}{contact.email && <p className="mt-1 break-all text-[10px] text-[#A9A1B2]">{contact.email}</p>}{contact.phone && <p className="mt-1 text-[10px] text-[#A9A1B2]">{contact.phone}</p>}</article>)}
            </div>
          </section>
          <section className="rounded-2xl border border-white/[.08] bg-[#14121B] p-5">
            <div className="flex flex-wrap items-center justify-between gap-3"><div><h2 className="text-sm font-semibold">Unified inbox</h2><p className="mt-1 text-[10px] text-[#91899D]">Normalised messages from connected providers</p></div><span className="font-mono text-[10px] text-[#91899D]">{messages.length} ITEMS</span></div>
            {googleAccounts.length > 0 && <div className="mt-3 flex flex-wrap gap-2">{googleAccounts.map((account) => <button key={account.id} type="button" disabled={syncingAccount === account.id} onClick={() => void syncGmail(account.id)} className="rounded-lg border border-[#D8B76A]/25 px-3 py-2 text-[10px] text-[#D8B76A] disabled:opacity-50">{syncingAccount === account.id ? "Syncing Gmail…" : "Sync Gmail · " + (account.display_name || "Google account")}</button>)}</div>}
            <div className="mt-4 space-y-2">
              {loading ? <p className="py-5 text-xs text-[#91899D]">Loading inbox…</p> : messages.length === 0 ? <div className="rounded-xl border border-dashed border-white/10 p-6"><p className="text-sm font-medium">Your inbox is empty.</p><p className="mt-2 text-xs leading-5 text-[#91899D]">The shared message schema and authenticated ingestion boundary are ready. Provider-specific OAuth, polling/webhooks and send/reply adapters still need to be connected before messages arrive automatically.</p></div> : messages.map((message) => <article key={message.id} className="rounded-xl border border-white/[.07] bg-[#0D0C13] p-4"><div className="flex flex-wrap items-center justify-between gap-2"><div className="flex items-center gap-2"><span className="rounded-md border border-[#D8B76A]/20 px-2 py-1 font-mono text-[9px] uppercase text-[#D8B76A]">{message.provider}</span><span className="text-xs font-medium">{message.contact_name || "Unknown contact"}</span></div><span className="text-[9px] text-[#91899D]">{new Date(message.received_at).toLocaleString()}</span></div>{message.subject && <h3 className="mt-3 text-sm font-semibold">{message.subject}</h3>}<p className="mt-2 whitespace-pre-wrap break-words text-xs leading-6 text-[#B8B1C0]">{message.body}</p><p className="mt-3 text-[9px] uppercase tracking-wider text-[#91899D]">{message.direction} · {message.status}</p></article>)}
            </div>
          </section>
        </div>
      </div>
    </main>
  );
}
