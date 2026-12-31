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
  integrations,
  prime,
  type PrimeContact,
  type PrimeConversation,
  type PrimeCommunicationMessage,
} from "@/lib/api";
import { acknowledgeEncryptedMutations, queueEncryptedMutation, readEncryptedMutations, readEncryptedSnapshot, writeEncryptedSnapshot } from "@/lib/offline-vault";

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
  const [isOnline, setIsOnline] = useState(true);
  const [syncingOffline, setSyncingOffline] = useState(false);
  const [googleAccounts, setGoogleAccounts] = useState<Array<{ id: string; display_name: string }>>([]);
  const [syncingAccount, setSyncingAccount] = useState<string | null>(null);
  const [outboundBody, setOutboundBody] = useState("");
  const [outboundSubject, setOutboundSubject] = useState("");
  const [confirmOutbound, setConfirmOutbound] = useState(false);
  const [sendingMessage, setSendingMessage] = useState(false);
  const [sendRequestId, setSendRequestId] = useState("");

  const loadContacts = useCallback(async () => {
    if (userId && !navigator.onLine) {
      const [snapshot, queued] = await Promise.all([
        readEncryptedSnapshot<{ contacts?: PrimeContact[] }>(userId),
        readEncryptedMutations(userId),
      ]);
      const pending = queued
        .filter((item) => item.entity_type === "contact" && item.operation === "create")
        .map((item): PrimeContact => ({
          id: item.entity_id,
          display_name: String(item.payload.display_name ?? "Pending contact"),
          email: typeof item.payload.email === "string" ? item.payload.email : null,
          phone: typeof item.payload.phone === "string" ? item.payload.phone : null,
          organization: typeof item.payload.organization === "string" ? item.payload.organization : null,
          notes: typeof item.payload.notes === "string" ? item.payload.notes : "",
          tags: Array.isArray(item.payload.tags) ? item.payload.tags.map(String) : [],
          created_at: new Date().toISOString(),
          updated_at: new Date().toISOString(),
        }));
      const cached = snapshot?.contacts ?? [];
      const merged = [...cached, ...pending.filter((item) => !cached.some((cachedItem) => cachedItem.id === item.id))];
      const needle = query.trim().toLowerCase();
      setItems(needle ? merged.filter((item) => [item.display_name, item.email, item.phone, item.organization].some((value) => value?.toLowerCase().includes(needle))) : merged);
      return;
    }
    const result = await contacts.list();
    if (userId) await writeEncryptedSnapshot(userId, { contacts: result.contacts });
    const needle = query.trim().toLowerCase();
    setItems(needle ? result.contacts.filter((item) => [item.display_name, item.email, item.phone, item.organization].some((value) => value?.toLowerCase().includes(needle))) : result.contacts);
  }, [query, userId]);

  const loadInbox = useCallback(async () => {
    const [result, connected] = await Promise.all([communications.inbox(), integrations.list()]);
    setThreads(result.conversations);
    setGoogleAccounts(connected.integrations.filter((item) => item.provider === "google" && item.status === "active").map((item) => ({ id: String(item.id), display_name: String(item.display_name || "Google account") })));
  }, []);

  async function syncGmail(accountId: string) {
    setSyncingAccount(accountId);
    try {
      const result = await prime.syncGmail(accountId);
      await loadInbox();
      toast.success("Gmail sync: " + result.inserted + " new messages from " + result.fetched + " fetched.");
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "Gmail synchronisation failed.");
    } finally { setSyncingAccount(null); }
  }


  useEffect(() => {
    if (!isRestoring && !isAuthenticated) router.replace("/auth");
  }, [isAuthenticated, isRestoring, router]);

  useEffect(() => {
    const updateOnline = () => setIsOnline(navigator.onLine);
    updateOnline();
    window.addEventListener("online", updateOnline);
    window.addEventListener("offline", updateOnline);
    return () => {
      window.removeEventListener("online", updateOnline);
      window.removeEventListener("offline", updateOnline);
    };
  }, []);

  const syncContactsOffline = useCallback(async () => {
    if (!userId || !navigator.onLine || syncingOffline) return;
    setSyncingOffline(true);
    try {
      const queued = await readEncryptedMutations(userId);
      const contactMutations = queued.filter((item) => item.entity_type === "contact");
      if (!contactMutations.length) return;
      const result = await prime.syncOffline(contactMutations);
      const applied = result.results.filter((item) => item.status === "applied").map((item) => item.idempotency_key);
      await acknowledgeEncryptedMutations(userId, applied);
      if (result.conflicts) toast.error(`${result.conflicts} offline contact change(s) need review.`);
      const remaining = (await readEncryptedMutations(userId)).filter((item) => item.entity_type === "contact");
      if (remaining.length && !result.conflicts) toast.error("Some offline contact changes were rejected and remain queued.");
      await loadContacts();
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "Offline contact synchronisation failed.");
    } finally {
      setSyncingOffline(false);
    }
  }, [userId, syncingOffline, loadContacts]);

  useEffect(() => {
    if (!isAuthenticated) return;
    let active = true;
    queueMicrotask(() => {
      Promise.all([loadContacts(), isOnline ? loadInbox() : Promise.resolve()])
        .catch((error) => toast.error(error instanceof Error ? error.message : "Unable to load workspace."))
        .finally(() => { if (active) setLoading(false); });
    });
    return () => { active = false; };
  }, [isAuthenticated, isOnline, loadContacts, loadInbox]);

  useEffect(() => {
    if (!isAuthenticated || !isOnline || !userId) return;
    let active = true;
    queueMicrotask(() => {
      if (active) void syncContactsOffline();
    });
    return () => { active = false; };
  }, [isAuthenticated, isOnline, userId, syncContactsOffline]);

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
        if (!userId) throw new Error("Sign in again before queuing offline contact changes.");
        const localId = crypto.randomUUID();
        await queueEncryptedMutation(userId, {
          entity_type: "contact",
          entity_id: localId,
          operation: "create",
          base_version: 0,
          payload,
        });
        const now = new Date().toISOString();
        const localContact: PrimeContact = {
          id: localId,
          display_name: payload.display_name,
          email: payload.email ?? null,
          phone: payload.phone ?? null,
          organization: payload.organization ?? null,
          notes: payload.notes,
          tags: [],
          created_at: now,
          updated_at: now,
        };
        const next = [...items, localContact].sort((a, b) => a.display_name.localeCompare(b.display_name));
        setItems(next);
        await writeEncryptedSnapshot(userId, { contacts: next });
        setName(""); setEmail(""); setPhone(""); setOrganization(""); setNotes("");
        toast.success("Contact encrypted on this device and queued for synchronisation.");
        return;
      }
      const result = await contacts.create(payload);
      const next = [...items, result.contact].sort((a, b) => a.display_name.localeCompare(b.display_name));
      setItems(next);
      if (userId) await writeEncryptedSnapshot(userId, { contacts: next });
      setName(""); setEmail(""); setPhone(""); setOrganization(""); setNotes("");
      toast.success("Contact saved.");
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "Could not save contact.");
    } finally {
      setSaving(false);
    }
  }

  async function openThread(thread: PrimeConversation) {
    if (selectedThread !== thread.id) {
      setOutboundBody("");
      setOutboundSubject("");
      setConfirmOutbound(false);
      setSendRequestId("");
    }
    setSelectedThread(thread.id);
    try {
      const result = await communications.messages(thread.id);
      setMessages(result.messages);
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "Could not load conversation.");
    }
  }

  async function reconcileMessage(messageId: string) {
    const thread = threads.find((item) => item.id === selectedThread);
    if (!thread) return;
    const confirmed = window.confirm("Have you checked the connected provider and confirmed this message was NOT delivered? PAMASMMA will only clear the uncertain state after your confirmation.");
    if (!confirmed) return;
    try {
      await communications.reconcile(thread.id, messageId);
      setSendRequestId("");
      const [result] = await Promise.all([communications.messages(thread.id), loadInbox()]);
      setMessages(result.messages);
      toast.success("Uncertain send reconciled as not delivered. You may now create a new send request.");
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "Message could not be reconciled.");
    }
  }

  async function sendMessage(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const thread = threads.find((item) => item.id === selectedThread);
    if (!thread || !outboundBody.trim() || !confirmOutbound) return;
    const requestId = sendRequestId || crypto.randomUUID();
    if (!sendRequestId) setSendRequestId(requestId);
    setSendingMessage(true);
    try {
      await communications.send(thread.id, {
        body: outboundBody.trim(),
        subject: thread.provider === "gmail" ? outboundSubject.trim() || thread.title || "Message from PAMASMMA" : undefined,
        confirm_send: true,
        idempotency_key: requestId,
      });
      setOutboundBody("");
      setOutboundSubject("");
      setConfirmOutbound(false);
      setSendRequestId("");
      const [messageResult] = await Promise.all([communications.messages(thread.id), loadInbox()]);
      setMessages(messageResult.messages);
      toast.success("Message accepted by " + thread.provider + ".");
    } catch (error) {
      const errorMessage = error instanceof Error ? error.message : "Message delivery could not be confirmed.";
      toast.error(errorMessage);
      if (errorMessage.toLowerCase().includes("provider rejected")) setSendRequestId("");
      // Keep the same request key after uncertain errors. The server blocks duplicate
      // delivery if the provider outcome was uncertain.
      try {
        const result = await communications.messages(thread.id);
        setMessages(result.messages);
        await loadInbox();
      } catch { /* keep the original delivery error visible */ }
    } finally {
      setSendingMessage(false);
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
            </div>
          </div>
          <Link href="/pamasmma" className="rounded-lg border border-white/10 px-3 py-2 text-xs text-[var(--pm-muted)]">← Command centre</Link>
        </header>

        <p className="mb-6 max-w-3xl text-sm leading-6 text-[var(--pm-muted)]">
          A private contact book and a normalized inbox for supported messaging providers. Provider identities stay linked to your contacts; drafts are not sent without a connected, authorised delivery adapter.
        </p>

        <div className="mb-5 flex gap-2 border-b border-white/10 pb-3">
          <button type="button" onClick={() => setView("contacts")} className={`rounded-lg px-4 py-2 text-xs ${view === "contacts" ? "bg-[var(--pm-accent-soft)] text-[var(--pm-text)]" : "text-[var(--pm-muted)]"}`}>Contacts · {items.length}</button>
          <button type="button" onClick={() => setView("inbox")} className={`rounded-lg px-4 py-2 text-xs ${view === "inbox" ? "bg-[var(--pm-accent-soft)] text-[var(--pm-text)]" : "text-[var(--pm-muted)]"}`}>Unified inbox · {threads.length}</button>
        </div>

        {view === "inbox" && googleAccounts.length > 0 && (
          <div className="mb-4 flex flex-wrap gap-2">
            {googleAccounts.map((account) => (
              <button key={account.id} type="button" disabled={syncingAccount === account.id} onClick={() => void syncGmail(account.id)} className="rounded-lg border border-[var(--pm-accent)]/30 px-3 py-2 text-[10px] text-[var(--pm-accent-strong)] disabled:opacity-50">
                {syncingAccount === account.id ? "Syncing Gmail…" : "Sync Gmail · " + account.display_name}
              </button>
            ))}
          </div>
        )}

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
                  <p className="mt-1 truncate text-[9px] text-[var(--pm-subtle)]">{thread.provider === "gmail" ? (thread.contact_email || thread.sender_email || "Email recipient not linked") : thread.provider === "whatsapp" ? (thread.contact_phone || "WhatsApp recipient not linked") : ""}</p>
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
                    <p className="mt-2 font-mono text-[8px] uppercase text-[var(--pm-subtle)]">{message.direction} · {message.delivery_status}{typeof message.metadata?.delivery_state === "string" ? " · " + message.metadata.delivery_state : ""}</p>
                    {message.direction === "outbound" && message.delivery_status === "queued" && ["sending", "outcome_unknown"].includes(String(message.metadata?.delivery_state || "")) && selectedThread && <button type="button" onClick={() => void reconcileMessage(message.id)} className="mt-2 rounded-lg border border-amber-500/30 px-2 py-1 text-[9px] text-amber-300">I checked provider: not delivered</button>}
                  </div>)}
                </div>
              )}
              {(() => {
                const activeThread = threads.find((thread) => thread.id === selectedThread);
                if (!activeThread) return null;
                if (!["gmail", "whatsapp"].includes(activeThread.provider)) {
                  return <p className="mt-5 border-t border-white/[.07] pt-4 text-[10px] leading-5 text-[var(--pm-subtle)]">Outbound delivery is not enabled for {activeThread.provider}. You can inspect history, but no message will be sent.</p>;
                }
                return (
                  <form onSubmit={sendMessage} className="mt-5 space-y-3 border-t border-white/[.07] pt-4">
                    <p className="text-[10px] text-[var(--pm-muted)]">Recipient: <span className="font-medium text-[var(--pm-text)]">{activeThread.provider === "gmail" ? (activeThread.contact_email || activeThread.sender_email || "not linked") : (activeThread.contact_phone || "not linked")}</span></p>
                    {activeThread.provider === "gmail" && <input value={outboundSubject} onChange={(event) => setOutboundSubject(event.target.value)} maxLength={998} placeholder={"Subject · " + (activeThread.title || "New message")} className="w-full rounded-xl border border-white/10 bg-black/20 px-3 py-2 text-xs" />}
                    <textarea value={outboundBody} onChange={(event) => setOutboundBody(event.target.value)} required maxLength={activeThread.provider === "whatsapp" ? 4096 : 10000} rows={4} placeholder={activeThread.provider === "whatsapp" ? "Write a WhatsApp message…" : "Write an email…"} className="w-full rounded-xl border border-white/10 bg-black/20 px-3 py-3 text-xs leading-5" />
                    <label className="flex items-start gap-2 text-[10px] leading-5 text-[var(--pm-muted)]"><input type="checkbox" checked={confirmOutbound} onChange={(event) => setConfirmOutbound(event.target.checked)} className="mt-1" /><span>I confirm that PAMASMMA should send this message to the external recipient shown by this conversation. This action cannot be recalled.</span></label>
                    <button type="submit" disabled={sendingMessage || !confirmOutbound || !outboundBody.trim() || (activeThread.provider === "gmail" && !(outboundSubject.trim() || activeThread.title?.trim()))} className="rounded-xl bg-[var(--pm-accent-strong)] px-4 py-3 text-xs font-semibold text-[#15201b] disabled:opacity-40">{sendingMessage ? "Sending…" : "Confirm & send via " + activeThread.provider}</button>
                    <p className="text-[9px] leading-4 text-[var(--pm-subtle)]">Delivery is recorded only after provider acceptance. If a network failure leaves the result uncertain, PAMASMMA will block automatic resend to prevent duplicate messages.</p>
                  </form>
                );
              })()}
            </section>
          </div>
        )}
      </div>
    </main>
  );
}
