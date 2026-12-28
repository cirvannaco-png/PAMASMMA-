"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import type { FormEvent } from "react";
import { useRouter } from "next/navigation";
import toast from "react-hot-toast";
import { useAuth } from "@/hooks/useAuth";
import {
  contacts,
  communications,
  offlineSync,
  type PrimeContact,
  type PrimeConversation,
  type PrimeCommunicationMessage,
} from "@/lib/api";
import { flushOfflineQueue, getQueuedOfflineOperations, queueOfflineOperation, readOfflineCache, saveOfflineCache } from "@/lib/offline";

type View = "contacts" | "inbox";

export default function ContactsPage() {
  const router = useRouter();
  const { isAuthenticated, isRestoring, userId } = useAuth();
  const [view, setView] = useState<View>("contacts");
  const [items, setItems] = useState<PrimeContact[]>([]);
  const [threads, setThreads] = useState<PrimeConversation[]>([]);
  const [selectedThread, setSelectedThread] = useState<string | null>(null);
  const [messages, setMessages] = useState<PrimeCommunicationMessage[]>([]);
  const [query, setQuery] = useState("");
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [phone, setPhone] = useState("");
  const [organization, setOrganization] = useState("");
  const [notes, setNotes] = useState("");
  const [saving, setSaving] = useState(false);
  const [loading, setLoading] = useState(true);
  const [online, setOnline] = useState(true);

  const loadContacts = useCallback(async () => {
    if (!navigator.onLine) {
      const cached = await readOfflineCache<{ contacts: PrimeContact[] }>("contacts:all", userId ?? "");
      const queued = await getQueuedOfflineOperations(userId ?? "");
      const localContacts: PrimeContact[] = queued
        .filter((operation) => operation.kind === "contact_create")
        .map((operation) => {
          const payload = operation.payload;
          const now = new Date().toISOString();
          return {
            id: `local-${operation.operation_id}`,
            display_name: String(payload.display_name ?? "Offline contact"),
            email: typeof payload.email === "string" ? payload.email : null,
            phone: typeof payload.phone === "string" ? payload.phone : null,
            organization: typeof payload.organization === "string" ? payload.organization : null,
            notes: typeof payload.notes === "string" ? payload.notes : "",
            tags: [],
            created_at: now,
            updated_at: now,
          };
        });
      const combined = [...(cached?.contacts ?? []).filter((contact) => !contact.id.startsWith("local-")), ...localContacts];
      const all = combined.filter((contact, index) => combined.findIndex((item) => item.id === contact.id) === index);
      setItems(query.trim() ? all.filter((contact) =>
        [contact.display_name, contact.email, contact.phone, contact.organization]
          .some((value) => value?.toLowerCase().includes(query.trim().toLowerCase())),
      ) : all);
      return;
    }
    const result = await contacts.list();
    setItems(query.trim() ? result.contacts.filter((contact) =>
      [contact.display_name, contact.email, contact.phone, contact.organization]
        .some((value) => value?.toLowerCase().includes(query.trim().toLowerCase())),
    ) : result.contacts);
    await saveOfflineCache("contacts:all", result, userId ?? "");
  }, [query, userId]);

  const loadInbox = useCallback(async () => {
    if (!navigator.onLine) {
      const cached = await readOfflineCache<{ conversations: PrimeConversation[] }>("communications:inbox", userId ?? "");
      setThreads(cached?.conversations ?? []);
      return;
    }
    const result = await communications.inbox();
    setThreads(result.conversations);
    await saveOfflineCache("communications:inbox", result, userId ?? "");
  }, [userId]);

  useEffect(() => {
    if (!isRestoring && !isAuthenticated) router.replace("/auth");
  }, [isAuthenticated, isRestoring, router]);

  useEffect(() => {
    if (!isAuthenticated) return;
    let active = true;
    const onOffline = () => setOnline(false);
    const onOnline = async () => {
      try {
        const result = await flushOfflineQueue(offlineSync.apply, userId ?? '');
        await loadContacts();
        if (result.applied > 0) toast.success(`Synced ${result.applied} offline change(s).`);
        if (result.conflicts > 0) toast.error(`${result.conflicts} offline change(s) need conflict review.`);
      } catch (error) {
        toast.error(error instanceof Error ? error.message : "Offline changes could not sync.");
      }
    };
    const handleOnline = () => {
      setOnline(true);
      void onOnline();
    };
    window.addEventListener("offline", onOffline);
    window.addEventListener("online", handleOnline);
    if (navigator.onLine) void onOnline();
    else queueMicrotask(onOffline);
    queueMicrotask(() => {
      Promise.all([
        navigator.onLine ? Promise.resolve() : loadContacts(),
        loadInbox(),
      ])
        .catch((error) => toast.error(error instanceof Error ? error.message : "Unable to load workspace."))
        .finally(() => { if (active) setLoading(false); });
    });
    return () => {
      active = false;
      window.removeEventListener("offline", onOffline);
      window.removeEventListener("online", handleOnline);
    };
  }, [isAuthenticated, userId, loadContacts, loadInbox]);

  async function createContact(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!name.trim()) return;
    setSaving(true);
    try {
      const payload = {
        display_name: name.trim(),
        email: email.trim() || undefined,
        phone: phone.trim() || undefined,
        organization: organization.trim() || undefined,
        notes: notes.trim(),
      };
      if (!navigator.onLine) {
        const operationId = await queueOfflineOperation("contact_create", payload, userId ?? "");
        const now = new Date().toISOString();
        const localContact: PrimeContact = {
          id: `local-${operationId}`,
          display_name: payload.display_name,
          email: payload.email ?? null,
          phone: payload.phone ?? null,
          organization: payload.organization ?? null,
          notes: payload.notes,
          tags: [],
          created_at: now,
          updated_at: now,
        };
        const nextItems = [...items.filter((item) => !item.id.startsWith("local-")), localContact]
          .sort((a, b) => a.display_name.localeCompare(b.display_name));
        setItems(nextItems);
        await saveOfflineCache("contacts:all", { contacts: nextItems }, userId ?? "");
        setName(""); setEmail(""); setPhone(""); setOrganization(""); setNotes("");
        toast.success("Saved securely on this device. It will sync when you reconnect.");
        return;
      }
      const result = await contacts.create(payload);
      setItems((current) => [...current, result.contact].sort((a, b) => a.display_name.localeCompare(b.display_name)));
      setName(""); setEmail(""); setPhone(""); setOrganization(""); setNotes("");
      toast.success("Contact saved.");
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "Could not save contact.");
    } finally {
      setSaving(false);
    }
  }

  async function openThread(thread: PrimeConversation) {
    setSelectedThread(thread.id);
    try {
      const result = await communications.messages(thread.id);
      setMessages(result.messages);
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "Could not load conversation.");
    }
  }

  if (isRestoring || !isAuthenticated) return null;

  return (
    <main className="pamasmma-page min-h-[100dvh] px-4 py-7 text-[var(--pm-text)] sm:px-8">
      <div className="mx-auto max-w-6xl">
        <header className="mb-7 flex flex-wrap items-center justify-between gap-4">
          <div className="flex items-center gap-3">
            <img src="/brand/pamasmma-mark.webp" alt="PAMASMMA" className="h-10 w-10 rounded-xl object-contain" />
            <div>
              <p className="font-mono text-[9px] tracking-[.2em] text-[var(--pm-gold)]">PRIME / RELATIONSHIPS</p>
              <h1 className="text-2xl font-semibold">Contacts & communications</h1>
              <p className="mt-1 text-[10px] text-[var(--pm-subtle)]">{online ? "Online · sync ready" : "Offline · encrypted changes queued locally"}</p>
            </div>
          </div>
          <Link href="/jarvis" className="rounded-lg border border-white/10 px-3 py-2 text-xs text-[var(--pm-muted)]">← Command centre</Link>
        </header>

        <p className="mb-6 max-w-3xl text-sm leading-6 text-[var(--pm-muted)]">
          A private contact book and a normalized inbox for supported messaging providers. Provider identities stay linked to your contacts; drafts are not sent without a connected, authorised delivery adapter.
        </p>

        <div className="mb-5 flex gap-2 border-b border-white/10 pb-3">
          <button type="button" onClick={() => setView("contacts")} className={`rounded-lg px-4 py-2 text-xs ${view === "contacts" ? "bg-[var(--pm-accent-soft)] text-[var(--pm-text)]" : "text-[var(--pm-muted)]"}`}>Contacts · {items.length}</button>
          <button type="button" onClick={() => setView("inbox")} className={`rounded-lg px-4 py-2 text-xs ${view === "inbox" ? "bg-[var(--pm-accent-soft)] text-[var(--pm-text)]" : "text-[var(--pm-muted)]"}`}>Unified inbox · {threads.length}</button>
        </div>

        {view === "contacts" ? (
          <div className="grid gap-5 lg:grid-cols-[minmax(260px,.8fr)_minmax(0,1.4fr)]">
            <section className="rounded-2xl border border-white/10 bg-[var(--pm-surface)] p-5">
              <h2 className="mb-4 text-sm font-semibold">Add a contact</h2>
              <form onSubmit={createContact} className="space-y-3">
                <input value={name} onChange={(event) => setName(event.target.value)} required maxLength={180} placeholder="Full name" className="w-full rounded-xl border border-white/10 bg-black/20 px-3 py-3 text-sm" />
                <input value={email} onChange={(event) => setEmail(event.target.value)} type="email" maxLength={320} placeholder="Email address" className="w-full rounded-xl border border-white/10 bg-black/20 px-3 py-3 text-sm" />
                <input value={phone} onChange={(event) => setPhone(event.target.value)} maxLength={40} placeholder="Phone number" className="w-full rounded-xl border border-white/10 bg-black/20 px-3 py-3 text-sm" />
                <input value={organization} onChange={(event) => setOrganization(event.target.value)} maxLength={180} placeholder="Company / organisation" className="w-full rounded-xl border border-white/10 bg-black/20 px-3 py-3 text-sm" />
                <textarea value={notes} onChange={(event) => setNotes(event.target.value)} maxLength={5000} rows={3} placeholder="Relationship notes" className="w-full rounded-xl border border-white/10 bg-black/20 px-3 py-3 text-sm" />
                <button disabled={saving} className="w-full rounded-xl bg-[var(--pm-accent-strong)] px-4 py-3 text-xs font-semibold text-[#15201b] disabled:opacity-50">{saving ? "Saving…" : "Save contact"}</button>
              </form>
            </section>

            <section className="rounded-2xl border border-white/10 bg-[var(--pm-surface)] p-5">
              <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
                <h2 className="text-sm font-semibold">Your contacts</h2>
                <input value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Search name, email or company" className="w-full max-w-xs rounded-lg border border-white/10 bg-black/20 px-3 py-2 text-xs" />
              </div>
              {loading ? <p className="py-8 text-center text-xs text-[var(--pm-muted)]">Loading contacts…</p> : items.length === 0 ? (
                <div className="rounded-xl border border-dashed border-white/10 p-8 text-center">
                  <p className="text-sm">No contacts yet</p>
                  <p className="mt-2 text-xs text-[var(--pm-muted)]">Add a person to begin building your private relationship directory.</p>
                </div>
              ) : (
                <div className="divide-y divide-white/[.06]">
                  {items.map((contact) => (
                    <article key={contact.id} className="flex items-start justify-between gap-3 py-4">
                      <div className="min-w-0">
                        <h3 className="truncate text-sm font-medium">{contact.display_name}</h3>
                        <p className="mt-1 text-xs text-[var(--pm-muted)]">{contact.organization || "No organisation added"}</p>
                        <p className="mt-1 truncate text-[11px] text-[var(--pm-subtle)]">{contact.email || contact.phone || "No contact channel yet"}</p>
                        {contact.notes && <p className="mt-2 line-clamp-2 text-xs leading-5 text-[var(--pm-muted)]">{contact.notes}</p>}
                      </div>
                      <span className="shrink-0 rounded-full border border-white/10 px-2 py-1 font-mono text-[8px] text-[var(--pm-subtle)]">{contact.tags?.length || 0} tags</span>
                    </article>
                  ))}
                </div>
              )}
            </section>
          </div>
        ) : (
          <div className="grid gap-5 lg:grid-cols-[minmax(260px,.8fr)_minmax(0,1.4fr)]">
            <section className="rounded-2xl border border-white/10 bg-[var(--pm-surface)] p-4">
              <h2 className="mb-3 px-1 text-sm font-semibold">All conversations</h2>
              {threads.length === 0 ? (
                <div className="rounded-xl border border-dashed border-white/10 p-7 text-center">
                  <p className="text-sm">Inbox is waiting for connected channels</p>
                  <p className="mt-2 text-xs leading-5 text-[var(--pm-muted)]">Connect a supported messaging provider. This inbox stores normalized conversations; it does not fabricate messages or claim a channel is connected.</p>
                  <Link href="/integrations" className="mt-4 inline-flex rounded-lg border border-white/10 px-3 py-2 text-xs text-[var(--pm-accent-strong)]">Open integrations</Link>
                </div>
              ) : threads.map((thread) => (
                <button key={thread.id} type="button" onClick={() => void openThread(thread)} className={`mb-1 w-full rounded-xl border p-3 text-left ${selectedThread === thread.id ? "border-[var(--pm-accent)] bg-[var(--pm-accent-soft)]" : "border-transparent hover:bg-white/[.03]"}`}>
                  <div className="flex items-center justify-between gap-2">
                    <span className="truncate text-xs font-semibold">{thread.contact_name || thread.title || thread.provider}</span>
                    <span className="font-mono text-[8px] uppercase text-[var(--pm-subtle)]">{thread.provider}</span>
                  </div>
                  <p className="mt-2 truncate text-[11px] text-[var(--pm-muted)]">{thread.last_message || "No messages"}</p>
                  {thread.unread_count > 0 && <span className="mt-2 inline-flex rounded-full bg-[var(--pm-accent-soft)] px-2 py-1 text-[9px]">{thread.unread_count} unread</span>}
                </button>
              ))}
            </section>
            <section className="rounded-2xl border border-white/10 bg-[var(--pm-surface)] p-5">
              <h2 className="mb-4 text-sm font-semibold">Conversation</h2>
              {!selectedThread ? <p className="py-12 text-center text-xs text-[var(--pm-muted)]">Choose a conversation to inspect its history.</p> : messages.length === 0 ? <p className="py-12 text-center text-xs text-[var(--pm-muted)]">No messages in this conversation yet.</p> : (
                <div className="space-y-3">
                  {messages.map((message) => <div key={message.id} className={`max-w-[88%] rounded-2xl border p-3 text-xs leading-5 ${message.direction === "outbound" ? "ml-auto border-[var(--pm-accent)]/20 bg-[var(--pm-accent-soft)]" : "border-white/10 bg-black/10"}`}>
                    <p>{message.body}</p>
                    <p className="mt-2 font-mono text-[8px] uppercase text-[var(--pm-subtle)]">{message.direction} · {message.delivery_status}</p>
                  </div>)}
                </div>
              )}
              <p className="mt-5 border-t border-white/[.07] pt-4 text-[10px] leading-5 text-[var(--pm-subtle)]">Message delivery will be enabled only through a verified provider adapter with the correct account permissions and platform policy checks.</p>
            </section>
          </div>
        )}
      </div>
    </main>
  );
}
