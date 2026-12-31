"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { readEncryptedSnapshot, queueEncryptedMutation, readEncryptedMutations, writeEncryptedSnapshot } from "@/lib/offline-vault";
import type { PrimeProject, PrimeProjectRecord, PrimeTask } from "@/lib/api";

interface OfflineWorkspaceSnapshot {
  projects?: PrimeProject[];
  selected_project_id?: string;
  tasks?: PrimeTask[];
  records?: PrimeProjectRecord[];
  cached_at?: string;
}

export default function OfflineWorkspacePage() {
  const [snapshot, setSnapshot] = useState<OfflineWorkspaceSnapshot | null>(null);
  const [message, setMessage] = useState("Opening encrypted workspace…");
  const [pending, setPending] = useState(0);

  useEffect(() => {
    let active = true;
    const id = localStorage.getItem("pamasmma_offline_user");
    if (!id) {
      Promise.resolve().then(() => {
        if (active) setMessage("No offline workspace has been prepared on this device. Open Projects while online first.");
      });
      return;
    }
    readEncryptedMutations(id).then((items) => { if (active) setPending(items.length); }).catch(() => undefined);
    readEncryptedSnapshot<OfflineWorkspaceSnapshot>(id)
      .then(async (cached) => {
        if (!active) return;
        if (!cached?.projects?.length) {
          setMessage("No project snapshot is available yet. Open Projects while online to prepare this workspace.");
          return;
        }
        setSnapshot(cached);
        setMessage("");
      })
      .catch(() => { if (active) setMessage("The encrypted workspace could not be unlocked on this device."); });
    return () => { active = false; };
  }, []);

  const selectedProject = snapshot?.projects?.find((project) => project.id === snapshot.selected_project_id)
    ?? snapshot?.projects?.[0] ?? null;

  async function updateTask(task: PrimeTask, status: PrimeTask["status"]) {
    const ownerId = localStorage.getItem("pamasmma_offline_user");
    if (!ownerId || !snapshot || !selectedProject || !task.updated_at) return;
    try {
      await queueEncryptedMutation(ownerId, {
        entity_type: "project_task",
        entity_id: task.id,
        operation: "update",
        base_version: 0,
        payload: { project_id: selectedProject.id, status, base_updated_at: task.updated_at },
      });
      const tasks = (snapshot.tasks ?? []).map((item) => item.id === task.id ? { ...item, status } : item);
      const next = { ...snapshot, selected_project_id: selectedProject.id, tasks };
      setSnapshot(next);
      await writeEncryptedSnapshot(ownerId, next as unknown as Record<string, unknown>);
      setPending((count) => count + 1);
      setMessage("Task change encrypted locally. Reconnect and open Projects to synchronise it.");
    } catch {
      setMessage("Could not securely queue this task change.");
    }
  }

  return (
    <main className="min-h-screen bg-[#09090F] px-4 py-8 text-[#F5F0E8] sm:px-8">
      <div className="mx-auto max-w-3xl">
        <header className="flex items-center justify-between gap-3">
          <div><p className="font-mono text-[10px] tracking-[.22em] text-[#D8B76A]">PAMASMMA PRIME</p><h1 className="mt-2 text-2xl font-semibold">Offline workspace</h1></div>
          <span className="rounded-full border border-[#D8B76A]/30 px-3 py-1 text-[10px] text-[#D8B76A]">LOCAL VAULT</span>
        </header>
        <p className="mt-3 text-sm leading-6 text-[#A9A1B2]">A read-only snapshot of your last synced projects, with encrypted task-status changes queued on this device.</p>
        {message && <p role="status" className="mt-5 rounded-xl border border-[#D8B76A]/20 bg-[#D8B76A]/[.05] p-4 text-sm text-[#D8B76A]">{message}</p>}
        {selectedProject && snapshot && <section className="mt-6 rounded-2xl border border-white/10 bg-[#14121B] p-5">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div><p className="font-mono text-[9px] tracking-[.2em] text-[#BCA8FF]">CACHED PROJECT</p><h2 className="mt-2 text-xl font-semibold">{selectedProject.name}</h2><p className="mt-2 text-sm text-[#A9A1B2]">{selectedProject.description || "No description."}</p></div>
            <span className="text-[10px] text-[#91899D]">{pending} new local change(s)</span>
          </div>
          <div className="mt-6 flex items-center justify-between"><h3 className="text-sm font-semibold">Tasks</h3><span className="text-[10px] text-[#91899D]">{(snapshot.tasks ?? []).filter((task) => task.status === "done").length}/{(snapshot.tasks ?? []).length} complete</span></div>
          <div className="mt-3 space-y-2">
            {(snapshot.tasks ?? []).map((task) => <div key={task.id} className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-white/[.07] bg-[#0D0C13] p-3">
              <div><p className="text-sm">{task.title}</p><p className="mt-1 text-[10px] text-[#91899D]">{task.priority.toUpperCase()} · {task.status.replace("_", " ").toUpperCase()}</p></div>
              <select aria-label={`Offline status for ${task.title}`} value={task.status} onChange={(event) => void updateTask(task, event.target.value as PrimeTask["status"])} className="rounded-lg border border-white/10 bg-[#15131D] px-2 py-2 text-xs text-[#F5F0E8]">
                <option value="todo">To do</option><option value="in_progress">In progress</option><option value="done">Done</option>
              </select>
            </div>)}
            {!(snapshot.tasks ?? []).length && <p className="text-sm text-[#91899D]">No tasks in the cached snapshot.</p>}
          </div>
          <p className="mt-5 text-[10px] text-[#91899D]">Last cached: {snapshot.cached_at ? new Date(snapshot.cached_at).toLocaleString() : "time not recorded"}</p>
          <Link href="/projects" className="mt-5 inline-flex rounded-xl border border-[#D8B76A]/30 px-4 py-2.5 text-xs text-[#D8B76A]">Return to Projects when online</Link>
        </section>}
        <p className="mt-6 text-xs leading-5 text-[#777080]">Private conversations, credentials and API responses are never stored in the service-worker cache. This page reads only the AES-GCM encrypted workspace snapshot in this browser profile.</p>
      </div>
    </main>
  );
}
