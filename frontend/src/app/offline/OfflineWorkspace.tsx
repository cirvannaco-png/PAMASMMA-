"use client";

import { useEffect, useState } from "react";
import type { PrimeProject, PrimeTask } from "@/lib/api";
import { queueEncryptedMutation, readEncryptedMutations, readEncryptedSnapshot, writeEncryptedSnapshot } from "@/lib/offline-vault";

interface OfflineWorkspaceSnapshot {
  projects?: PrimeProject[];
  selected_project_id?: string;
  tasks?: PrimeTask[];
  cached_at?: string;
}

export function OfflineWorkspace() {
  const [snapshot, setSnapshot] = useState<OfflineWorkspaceSnapshot | null>(null);
  const [pendingCount, setPendingCount] = useState(0);
  const [pendingTaskIds, setPendingTaskIds] = useState<string[]>([]);
  const [message, setMessage] = useState("Loading encrypted workspace…");

  useEffect(() => {
    let active = true;
    void (async () => {
      const userId = localStorage.getItem("pamasmma_offline_user");
      if (!userId) {
        if (active) setMessage("Open PAMASMMA online once to prepare this device for offline workspace access.");
        return;
      }
      try {
        const [cached, queued] = await Promise.all([
          readEncryptedSnapshot<OfflineWorkspaceSnapshot>(userId),
          readEncryptedMutations(userId),
        ]);
        if (!active) return;
        setSnapshot(cached);
        setPendingCount(queued.length);
        setPendingTaskIds(queued.filter((item) => item.entity_type === "project_task").map((item) => item.entity_id));
        setMessage(cached ? "" : "No workspace snapshot is available yet. Open Projects while online to cache it.");
      } catch {
        if (active) setMessage("The encrypted workspace could not be opened on this browser profile.");
      }
    })();
    return () => { active = false; };
  }, []);

  async function updateTask(task: PrimeTask, status: PrimeTask["status"]) {
    const userId = localStorage.getItem("pamasmma_offline_user");
    const projectId = snapshot?.selected_project_id;
    if (!userId || !projectId || !task.updated_at || pendingTaskIds.includes(task.id)) return;
    try {
      await queueEncryptedMutation(userId, {
        entity_type: "project_task",
        entity_id: task.id,
        operation: "update",
        base_version: 0,
        payload: { project_id: projectId, status, base_updated_at: task.updated_at },
      });
      const updatedTasks = (snapshot?.tasks ?? []).map((item) => item.id === task.id ? { ...item, status } : item);
      const updated = { ...snapshot, tasks: updatedTasks };
      await writeEncryptedSnapshot(userId, updated as Record<string, unknown>);
      setSnapshot(updated);
      setPendingTaskIds((ids) => [...ids, task.id]);
      setPendingCount((count) => count + 1);
    } catch {
      setMessage("Could not encrypt this task change. No change was saved.");
    }
  }

  return (
    <section className="mt-7 w-full max-w-2xl text-left">
      <div className="mb-3 flex items-center justify-between gap-3">
        <h2 className="text-sm font-semibold text-[#ECECF8]">Cached workspace</h2>
        <span className="font-mono text-[10px] text-[#BCA8FF]">{pendingCount} QUEUED</span>
      </div>
      {message && <p className="rounded-xl border border-white/10 bg-black/20 p-4 text-xs leading-6 text-[#A9A1B2]">{message}</p>}
      {snapshot?.projects?.length ? (
        <div className="space-y-3">
          {snapshot.projects.map((project) => (
            <article key={project.id} className="rounded-xl border border-white/10 bg-black/20 p-4">
              <div className="flex items-center justify-between gap-3">
                <h3 className="text-sm font-medium text-[#F5F0E8]">{project.name}</h3>
                <span className="text-[10px] text-[#BCA8FF]">{project.status}</span>
              </div>
              {project.description && <p className="mt-2 text-xs leading-5 text-[#91899D]">{project.description}</p>}
              {snapshot.selected_project_id === project.id && (
                <div className="mt-3 space-y-2">
                  {(snapshot.tasks ?? []).map((task) => (
                    <div key={task.id} className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-white/[.07] p-3">
                      <div className="min-w-0">
                        <p className="text-xs text-[#ECECF8]">{task.title}</p>
                        <p className="mt-1 text-[10px] text-[#91899D]">{task.status.replace("_", " ")} · {task.priority} priority</p>
                      </div>
                      <select
                        aria-label={`Offline status for ${task.title}`}
                        value={task.status}
                        disabled={pendingTaskIds.includes(task.id) || !task.updated_at}
                        onChange={(event) => void updateTask(task, event.target.value as PrimeTask["status"])}
                        className="rounded-lg border border-white/10 bg-[#15131D] px-2 py-2 text-[10px] text-[#D9D2E3] disabled:opacity-50"
                      >
                        <option value="todo">To do</option>
                        <option value="in_progress">In progress</option>
                        <option value="done">Done</option>
                      </select>
                    </div>
                  ))}
                </div>
              )}
            </article>
          ))}
        </div>
      ) : null}
      {snapshot?.cached_at && <p className="mt-3 text-[10px] text-[#716A80]">Last cached: {new Date(snapshot.cached_at).toLocaleString()}</p>}
      <p className="mt-4 text-[10px] leading-5 text-[#8585A8]">Changes are encrypted on this device. Reconnect and reopen PAMASMMA to synchronise them. Private conversations and authentication responses are not cached.</p>
    </section>
  );
}
