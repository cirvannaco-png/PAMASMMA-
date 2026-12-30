"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import type { FormEvent } from "react";
import { useRouter } from "next/navigation";
import toast from "react-hot-toast";
import { useAuth } from "@/hooks/useAuth";
import { backgroundJobs, prime, projects, type PrimeBackgroundJob, type PrimeProject, type PrimeProjectRecord, type PrimeTask } from "@/lib/api";
import { acknowledgeEncryptedMutations, queueEncryptedMutation, readEncryptedMutations, readEncryptedSnapshot, writeEncryptedSnapshot } from "@/lib/offline-vault";

const statusLabel: Record<PrimeProject["status"], string> = { active: "Active", paused: "Paused", completed: "Completed", archived: "Archived" };

export default function ProjectsPage() {
  const router = useRouter();
  const { isAuthenticated, isRestoring, userId } = useAuth();
  const [items, setItems] = useState<PrimeProject[]>([]);
  const [selected, setSelected] = useState<string | null>(null);
  const [tasks, setTasks] = useState<PrimeTask[]>([]);
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [taskTitle, setTaskTitle] = useState("");
  const [taskDescription, setTaskDescription] = useState("");
  const [taskPriority, setTaskPriority] = useState<PrimeTask["priority"]>("medium");
  const [taskDueAt, setTaskDueAt] = useState("");
  const [projectDraftName, setProjectDraftName] = useState("");
  const [projectDraftDescription, setProjectDraftDescription] = useState("");
  const [projectDraftColor, setProjectDraftColor] = useState<PrimeProject["color"]>("gold");
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [snapshotJob, setSnapshotJob] = useState<PrimeBackgroundJob | null>(null);
  const [snapshotLoading, setSnapshotLoading] = useState(false);
  const [records, setRecords] = useState<PrimeProjectRecord[]>([]);
  const [recordKind, setRecordKind] = useState<PrimeProjectRecord["kind"]>("goal");
  const [recordTitle, setRecordTitle] = useState("");
  const [recordDescription, setRecordDescription] = useState("");
  const [recordAmount, setRecordAmount] = useState("");
  const [recordCurrency, setRecordCurrency] = useState("KES");
  const [recordDependsOn, setRecordDependsOn] = useState("");
  const [recordTargetDate, setRecordTargetDate] = useState("");
  const [offlineCount, setOfflineCount] = useState(0);
  const [offlineConflicts, setOfflineConflicts] = useState<Array<{ idempotency_key: string; result: unknown }>>([]);
  const [syncingOffline, setSyncingOffline] = useState(false);
  const [isOnline, setIsOnline] = useState(true);

  const openProject = useCallback(async (id: string) => {
    setSelected(id);
    const project = items.find((item) => item.id === id);
    if (project) { setProjectDraftName(project.name); setProjectDraftDescription(project.description); setProjectDraftColor(project.color); }
    try {
      const result = await projects.get(id);
      setTasks(result.tasks);
      if (userId) void writeEncryptedSnapshot(userId, { projects: items, selected_project_id: id, tasks: result.tasks });
    } catch (error) {
      if (!navigator.onLine && userId) {
        try {
          const snapshot = await readEncryptedSnapshot<{ selected_project_id?: string; tasks?: PrimeTask[]; records?: PrimeProjectRecord[] }>(userId);
          if (snapshot?.selected_project_id === id) {
            setTasks(snapshot.tasks ?? []);
            setRecords(snapshot.records ?? []);
            toast("Opened the last encrypted project snapshot.");
            return;
          }
        } catch {
          toast.error("Could not decrypt the cached project snapshot.");
          return;
        }
      }
      toast.error(error instanceof Error ? error.message : "Unable to open project.");
    }
  }, [items, userId]);

  useEffect(() => {
    if (!isRestoring && !isAuthenticated) router.replace("/auth");
  }, [isAuthenticated, isRestoring, router]);

  useEffect(() => {
    const updateOnline = () => setIsOnline(navigator.onLine);
    updateOnline();
    window.addEventListener("online", updateOnline);
    window.addEventListener("offline", updateOnline);
    if (userId) localStorage.setItem("pamasmma_offline_user", userId);
    return () => {
      window.removeEventListener("online", updateOnline);
      window.removeEventListener("offline", updateOnline);
    };
  }, [userId]);

  useEffect(() => {
    if (!isAuthenticated) return;
    let alive = true;
    projects.list().then((result) => {
      if (alive) {
        setItems(result.projects);
        if (userId) void writeEncryptedSnapshot(userId, { projects: result.projects });
      }
    })
      .catch(async (error) => {
        if (!alive) return;
        if (!navigator.onLine && userId) {
          try {
            const snapshot = await readEncryptedSnapshot<{ projects?: PrimeProject[]; selected_project_id?: string; tasks?: PrimeTask[]; records?: PrimeProjectRecord[] }>(userId);
            if (snapshot?.projects) {
              setItems(snapshot.projects);
              if (snapshot.selected_project_id) setSelected(snapshot.selected_project_id);
              if (snapshot.tasks) setTasks(snapshot.tasks);
              if (snapshot.records) setRecords(snapshot.records);
              toast("Showing your encrypted offline workspace snapshot.");
              return;
            }
          } catch {
            toast.error("Your encrypted offline workspace could not be opened on this device.");
            return;
          }
        }
        toast.error(error instanceof Error ? error.message : "Could not load projects.");
      })
      .finally(() => { if (alive) setLoading(false); });
    return () => { alive = false; };
  }, [isAuthenticated, userId]);

  async function createProject(event: FormEvent) {
    event.preventDefault();
    if (!name.trim()) return;
    setSaving(true);
    try {
      const result = await projects.create({ name: name.trim(), description: description.trim() });
      setItems((current) => [result.project, ...current]);
      setName(""); setDescription(""); setSelected(result.project.id); setTasks([]);
      setProjectDraftName(result.project.name); setProjectDraftDescription(result.project.description); setProjectDraftColor(result.project.color);
      toast.success("Project created.");
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "Project creation failed.");
    } finally { setSaving(false); }
  }

  async function generateProjectSnapshot() {
    if (!selectedProject) return;
    setSnapshotLoading(true);
    try {
      const result = await backgroundJobs.enqueue({
        kind: "project_snapshot",
        objective: `Generate a current progress and risk snapshot for project: ${selectedProject.name}`,
        payload: { project_id: selectedProject.id },
        priority: 30,
      });
      setSnapshotJob(result.job);
      toast.success("Project intelligence job queued.");
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "Could not queue project snapshot.");
    } finally {
      setSnapshotLoading(false);
    }
  }

  useEffect(() => {
    if (!selected || !isAuthenticated) return;
    let active = true;
    prime.projectRecords(selected).then((result) => {
      if (active) {
        setRecords(result.records);
        if (userId) void writeEncryptedSnapshot(userId, { selected_project_id: selected, records: result.records });
      }
    })
      .catch((error) => toast.error(error instanceof Error ? error.message : "Could not load project intelligence."));
    return () => { active = false; };
  }, [selected, isAuthenticated, userId]);

  useEffect(() => {
    if (!userId) return;
    let active = true;
    readEncryptedMutations(userId).then((items) => { if (active) setOfflineCount(items.length); })
      .catch(() => undefined);
    return () => { active = false; };
  }, [userId]);

  useEffect(() => {
    if (!userId) return;
    const resumeSync = () => { void syncOfflineQueue(); };
    window.addEventListener("online", resumeSync);
    return () => window.removeEventListener("online", resumeSync);
  }, [userId]);

  async function saveProjectRecord(event: FormEvent) {
    event.preventDefault();
    if (!selectedProject || !recordTitle.trim()) return;
    const payload: Record<string, unknown> = {
      project_id: selectedProject.id, kind: recordKind, title: recordTitle.trim(),
      description: recordDescription.trim(), status: "open",
      amount: recordKind === "budget" ? recordAmount : null,
      currency: recordKind === "budget" ? recordCurrency : null,
      depends_on_id: recordKind === "dependency" && recordDependsOn ? recordDependsOn : null,
      target_date: recordTargetDate ? new Date(recordTargetDate).toISOString() : null,
      metadata: {},
    };
    if (recordKind === "budget" && !recordAmount) {
      toast.error("Enter a budget amount.");
      return;
    }
    try {
      if (!navigator.onLine) throw new Error("offline");
      const result = await prime.createProjectRecord(selectedProject.id, payload as Parameters<typeof prime.createProjectRecord>[1]);
      setRecords((current) => [result.record, ...current]);
      toast.success("Project intelligence saved.");
    } catch (error) {
      if (!navigator.onLine && userId) {
        try {
          const id = crypto.randomUUID();
          await queueEncryptedMutation(userId, {
            entity_type: "project_record", entity_id: id, operation: "create",
            base_version: 0, payload,
          });
          setOfflineCount((count) => count + 1);
          toast.success("Encrypted locally. It will sync when you reconnect.");
        } catch (queueError) {
          toast.error(queueError instanceof Error ? queueError.message : "Could not encrypt offline action.");
          return;
        }
      } else {
        toast.error(error instanceof Error ? error.message : "Could not save project intelligence.");
        return;
      }
    }
    setRecordTitle(""); setRecordDescription(""); setRecordAmount(""); setRecordDependsOn(""); setRecordTargetDate("");
  }

  async function syncOfflineQueue() {
    if (!userId || syncingOffline || !navigator.onLine) return;
    setSyncingOffline(true);
    try {
      const queued = await readEncryptedMutations(userId);
      if (!queued.length) { setOfflineCount(0); return; }
      const result = await prime.syncOffline(queued);
      const applied = result.results.filter((item) => item.status === "applied").map((item) => item.idempotency_key);
      await acknowledgeEncryptedMutations(userId, applied);
      setOfflineConflicts(result.results.filter((item) => item.status === "conflict").map((item) => ({ idempotency_key: item.idempotency_key, result: item.result })));
      const remaining = await readEncryptedMutations(userId);
      setOfflineCount(remaining.length);
      if (selected) {
        const [refreshed, projectRecords] = await Promise.all([
          projects.get(selected),
          prime.projectRecords(selected),
        ]);
        setTasks(refreshed.tasks);
        setRecords(projectRecords.records);
        await writeEncryptedSnapshot(userId, {
          projects: items, selected_project_id: selected, tasks: refreshed.tasks, records: projectRecords.records,
        });
      }
      if (result.conflicts) toast.error(`${result.conflicts} offline change(s) need conflict resolution.`);
      else toast.success(`${result.applied} offline change(s) synchronised.`);
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "Offline synchronisation failed.");
    } finally { setSyncingOffline(false); }
  }

  useEffect(() => {
    if (isOnline && isAuthenticated && offlineCount > 0 && !syncingOffline) {
      void syncOfflineQueue();
    }
  }, [isOnline, isAuthenticated, offlineCount, userId]);

  async function resolveOfflineConflict(idempotencyKey: string, retry: boolean) {
    if (!userId) return;
    try {
      const queued = await readEncryptedMutations(userId);
      const local = queued.find((item) => item.idempotency_key === idempotencyKey);
      if (!local) return;
      if (retry) {
        const conflict = offlineConflicts.find((item) => item.idempotency_key === idempotencyKey);
        const detail = conflict?.result as { current?: { version?: number; updated_at?: string } } | undefined;
        if (local.entity_type === "project_task") {
          const updatedAt = detail?.current?.updated_at;
          if (!updatedAt) {
            toast.error("The server did not return the current task version. Inspect this change manually.");
            return;
          }
          await queueEncryptedMutation(userId, {
            entity_type: local.entity_type, entity_id: local.entity_id,
            operation: "update", base_version: 0,
            payload: { ...local.payload, base_updated_at: updatedAt },
          });
        } else {
          const version = detail?.current?.version;
          if (typeof version !== "number") {
            toast.error("The server did not return a current version. Inspect this change manually.");
            return;
          }
          await queueEncryptedMutation(userId, {
            entity_type: local.entity_type, entity_id: local.entity_id,
            operation: local.operation, base_version: version, payload: local.payload,
          });
        }
      }
      await acknowledgeEncryptedMutations(userId, [idempotencyKey]);
      const remaining = await readEncryptedMutations(userId);
      setOfflineCount(remaining.length);
      setOfflineConflicts((items) => items.filter((item) => item.idempotency_key !== idempotencyKey));
      toast.success(retry ? "Local change queued against the latest server version." : "Local change discarded.");
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "Could not resolve offline conflict.");
    }
  }

  const snapshotJobId = snapshotJob?.id;
  const snapshotJobStatus = snapshotJob?.status;

  useEffect(() => {
    if (!snapshotJobId || !snapshotJobStatus || ["completed", "failed", "cancelled"].includes(snapshotJobStatus)) return;
    const timer = window.setInterval(() => {
      backgroundJobs.get(snapshotJobId)
        .then((result) => setSnapshotJob(result.job))
        .catch(() => undefined);
    }, 5000);
    return () => window.clearInterval(timer);
  }, [snapshotJobId, snapshotJobStatus]);

  async function createTask(event: FormEvent) {
    event.preventDefault();
    if (!selected || !taskTitle.trim()) return;
    setSaving(true);
    try {
      const result = await projects.createTask(selected, { title: taskTitle.trim(), description: taskDescription.trim(), priority: taskPriority, due_at: taskDueAt ? new Date(taskDueAt).toISOString() : undefined });
      setTasks((current) => [...current, result.task]);
      setItems((current) => current.map((p) => p.id === selected ? { ...p, task_count: p.task_count + 1 } : p));
      setTaskTitle(""); setTaskDescription(""); setTaskPriority("medium"); setTaskDueAt("");
    } catch (error) { toast.error(error instanceof Error ? error.message : "Task creation failed."); }
    finally { setSaving(false); }
  }

  async function updateTask(task: PrimeTask, status: PrimeTask["status"]) {
    if (!selected) return;
    if (!navigator.onLine) {
      if (!userId || !task.updated_at) {
        toast.error("This task has no cached version to safely update offline.");
        return;
      }
      try {
        await queueEncryptedMutation(userId, {
          entity_type: "project_task", entity_id: task.id, operation: "update",
          base_version: 0,
          payload: { project_id: selected, status, base_updated_at: task.updated_at },
        });
        const updated = tasks.map((item) => item.id === task.id ? { ...item, status } : item);
        setTasks(updated);
        setOfflineCount((count) => count + 1);
        void writeEncryptedSnapshot(userId, { projects: items, selected_project_id: selected, tasks: updated, records });
        toast.success("Task change encrypted on this device. It will sync when you reconnect.");
      } catch (error) {
        toast.error(error instanceof Error ? error.message : "Could not queue offline task change.");
      }
      return;
    }
    try {
      const result = await projects.updateTask(selected, task.id, { status });
      const updated = tasks.map((item) => item.id === task.id ? result.task : item);
      setTasks(updated);
      if (userId) void writeEncryptedSnapshot(userId, { projects: items, selected_project_id: selected, tasks: updated, records });
    } catch (error) { toast.error(error instanceof Error ? error.message : "Task update failed."); }
  }

  async function removeTask(task: PrimeTask) {
    if (!selected) return;
    try {
      await projects.removeTask(selected, task.id);
      setTasks((current) => current.filter((item) => item.id !== task.id));
      setItems((current) => current.map((p) => p.id === selected ? { ...p, task_count: Math.max(0, p.task_count - 1) } : p));
    } catch (error) { toast.error(error instanceof Error ? error.message : "Task deletion failed."); }
  }

  async function updateProjectDetails(event: FormEvent) {
    event.preventDefault();
    if (!selectedProject || !projectDraftName.trim()) return;
    setSaving(true);
    try {
      const result = await projects.update(selectedProject.id, { name: projectDraftName.trim(), description: projectDraftDescription.trim(), color: projectDraftColor });
      setItems((current) => current.map((item) => item.id === selectedProject.id ? result.project : item));
      toast.success("Project details saved.");
    } catch (error) { toast.error(error instanceof Error ? error.message : "Project update failed."); }
    finally { setSaving(false); }
  }

  async function updateTaskPriority(task: PrimeTask, priority: PrimeTask["priority"]) {
    if (!selected) return;
    try {
      const result = await projects.updateTask(selected, task.id, { priority });
      setTasks((current) => current.map((item) => item.id === task.id ? result.task : item));
    } catch (error) { toast.error(error instanceof Error ? error.message : "Task priority update failed."); }
  }

  async function updateStatus(project: PrimeProject, status: PrimeProject["status"]) {
    try {
      const result = await projects.update(project.id, { status });
      setItems((current) => current.map((item) => item.id === project.id ? result.project : item));
    } catch (error) { toast.error(error instanceof Error ? error.message : "Project update failed."); }
  }

  async function removeProject(project: PrimeProject) {
    if (!window.confirm(`Delete "${project.name}" and all its tasks?`)) return;
    try {
      await projects.remove(project.id);
      setItems((current) => current.filter((item) => item.id !== project.id));
      if (selected === project.id) { setSelected(null); setTasks([]); }
      toast.success("Project deleted.");
    } catch (error) { toast.error(error instanceof Error ? error.message : "Project deletion failed."); }
  }

  if (isRestoring || !isAuthenticated) return null;
  const selectedProject = items.find((p) => p.id === selected) ?? null;
  return (
    <main className="min-h-[100dvh] bg-[#09090F] px-4 py-7 text-[#F5F0E8] sm:px-8">
      <div className="mx-auto max-w-6xl">
        <header className="mb-8 flex flex-wrap items-center justify-between gap-4">
          <div className="flex items-center gap-3"><img src="/brand/pamasmma-mark.webp" alt="PAMASMMA" className="h-11 w-11 rounded-xl"/><div><p className="font-mono text-[9px] tracking-[.2em] text-[#D8B76A]">PAMASMMA PRIME / WORKSPACE</p><h1 className="text-2xl font-semibold">Projects</h1></div></div>
          <div className="flex gap-2"><Link href="/communications" className="rounded-lg border border-white/10 px-3 py-2 text-xs text-[#C4B5FD]">Contacts & inbox</Link><Link href="/health" className="rounded-lg border border-white/10 px-3 py-2 text-xs text-[#C4B5FD]">System health</Link><Link href="/jarvis" className="rounded-lg border border-white/10 px-3 py-2 text-xs text-[#D8B76A]">← Command centre</Link></div>
        </header>
        <p className="mb-7 max-w-2xl text-sm leading-6 text-[#A9A1B2]">A durable workspace for your initiatives. Projects and tasks are stored in PostgreSQL and scoped to the authenticated founder account.</p>
        <div className="mb-5 flex items-center justify-between rounded-xl border border-white/[.07] bg-[#0D0C13] px-4 py-3 text-[10px]">
          <span className="text-[#A9A1B2]">{isOnline ? "ONLINE · changes synchronise automatically" : "OFFLINE · task status changes are encrypted locally"}</span>
          <span className={isOnline ? "text-[#75D7B0]" : "text-[#D8B76A]"}>{isOnline ? "CONNECTED" : "DEVICE ONLY"}</span>
        </div>
        <div className="grid gap-6 lg:grid-cols-[minmax(260px,.8fr)_minmax(0,1.4fr)]">
          <section className="rounded-2xl border border-white/[.08] bg-[#14121B] p-5">
            <h2 className="mb-4 text-sm font-semibold">Create a project</h2>
            <form onSubmit={createProject} className="space-y-3">
              <input value={name} onChange={(e)=>setName(e.target.value)} maxLength={120} required placeholder="Project name" className="w-full rounded-xl border border-white/10 bg-[#0B0A11] px-3 py-3 text-sm outline-none focus:border-[#D8B76A]/60"/>
              <textarea value={description} onChange={(e)=>setDescription(e.target.value)} maxLength={4000} rows={3} placeholder="What are you building?" className="w-full resize-y rounded-xl border border-white/10 bg-[#0B0A11] px-3 py-3 text-sm outline-none focus:border-[#D8B76A]/60"/>
              <button disabled={saving} className="w-full rounded-xl bg-[#D8B76A] px-4 py-3 text-xs font-semibold text-[#17130B] disabled:opacity-50">{saving ? "Saving…" : "Create project +"}</button>
            </form>
            <div className="mt-7 flex items-center justify-between"><h2 className="text-sm font-semibold">Your projects</h2><span className="font-mono text-[10px] text-[#91899D]">{items.length} TOTAL</span></div>
            <div className="mt-3 space-y-2">
              {loading ? <p className="py-5 text-sm text-[#91899D]">Loading projects…</p> : items.length === 0 ? <p className="rounded-xl border border-dashed border-white/10 p-5 text-sm leading-6 text-[#91899D]">No projects yet. Create your first project to give your work a permanent home.</p> : items.map((project) => <button key={project.id} onClick={()=>openProject(project.id)} className={`w-full rounded-xl border p-3 text-left transition ${selected===project.id ? "border-[#D8B76A]/50 bg-[#D8B76A]/[.07]" : "border-white/[.07] bg-[#0D0C13] hover:border-white/20"}`}><div className="flex items-center justify-between gap-3"><span className="truncate text-sm font-medium">{project.name}</span><span className="text-[10px] text-[#91899D]">{project.task_count} tasks</span></div><div className="mt-2 flex items-center justify-between"><span className="text-[10px] text-[#A9A1B2]">{statusLabel[project.status]}</span><span className="text-[9px] tracking-widest text-[#D8B76A]">OPEN →</span></div></button>)}
            </div>
          </section>
          <section className="rounded-2xl border border-white/[.08] bg-[#14121B] p-5">
            {!selectedProject ? <div className="grid min-h-[360px] place-items-center text-center"><div><p className="font-mono text-[9px] tracking-[.2em] text-[#BCA8FF]">PROJECT CONTROL</p><h2 className="mt-3 text-xl font-semibold">Select a project</h2><p className="mt-2 max-w-sm text-sm leading-6 text-[#91899D]">Tasks, progress and project controls will appear here.</p></div></div> : <>
              <div className="flex flex-wrap items-start justify-between gap-3"><div><p className="font-mono text-[9px] tracking-[.2em] text-[#D8B76A]">PROJECT / {selectedProject.status.toUpperCase()}</p><h2 className="mt-2 text-xl font-semibold">{selectedProject.name}</h2><p className="mt-2 text-sm leading-6 text-[#A9A1B2]">{selectedProject.description || "No description added."}</p></div><button onClick={()=>removeProject(selectedProject)} className="rounded-lg border border-red-400/20 px-3 py-2 text-[10px] text-red-300">Delete project</button></div>
              <form onSubmit={updateProjectDetails} className="mt-5 grid gap-2 rounded-xl border border-white/[.07] bg-[#0D0C13] p-3 sm:grid-cols-2">
                <input value={projectDraftName} onChange={(e)=>setProjectDraftName(e.target.value)} maxLength={120} required aria-label="Project name" className="rounded-lg border border-white/10 bg-[#15131D] px-3 py-2 text-xs outline-none focus:border-[#D8B76A]/60"/>
                <select value={projectDraftColor} onChange={(e)=>setProjectDraftColor(e.target.value as PrimeProject["color"])} aria-label="Project colour" className="rounded-lg border border-white/10 bg-[#15131D] px-3 py-2 text-xs"><option value="gold">Gold</option><option value="violet">Violet</option><option value="blue">Blue</option><option value="green">Green</option></select>
                <textarea value={projectDraftDescription} onChange={(e)=>setProjectDraftDescription(e.target.value)} maxLength={4000} rows={2} aria-label="Project description" placeholder="Project description" className="sm:col-span-2 rounded-lg border border-white/10 bg-[#15131D] px-3 py-2 text-xs outline-none focus:border-[#D8B76A]/60"/>
                <button disabled={saving} className="sm:col-span-2 rounded-lg border border-[#D8B76A]/30 px-3 py-2 text-xs text-[#D8B76A] disabled:opacity-50">{saving ? "Saving…" : "Save project details"}</button>
              </form>
              <div className="mt-5 flex flex-wrap gap-2">{(["active","paused","completed","archived"] as const).map((s)=><button key={s} onClick={()=>updateStatus(selectedProject,s)} className={`rounded-lg border px-3 py-2 text-[10px] ${selectedProject.status===s?"border-[#D8B76A]/50 bg-[#D8B76A]/10 text-[#E7CB8F]":"border-white/10 text-[#A9A1B2]"}`}>{statusLabel[s]}</button>)}</div>
              <div className="my-6 h-px bg-white/[.07]"/>
              <section className="mt-5 rounded-xl border border-white/[.07] bg-[#0D0C13] p-4">
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <div>
                    <h3 className="text-sm font-semibold">Project intelligence</h3>
                    <p className="mt-1 text-[10px] leading-5 text-[#91899D]">Queue a durable snapshot of task progress and overdue work.</p>
                  </div>
                  <button type="button" onClick={() => void generateProjectSnapshot()} disabled={snapshotLoading} className="rounded-lg border border-[#D8B76A]/30 px-3 py-2 text-[10px] text-[#D8B76A] disabled:opacity-50">{snapshotLoading ? "Queueing…" : "Analyse project"}</button>
                </div>
                {snapshotJob && <div className="mt-3 rounded-lg border border-white/[.06] bg-black/10 p-3">
                  <p className="font-mono text-[9px] uppercase tracking-wider text-[#D8B76A]">{snapshotJob.status.replaceAll("_", " ")}</p>
                  {snapshotJob.status === "completed" && snapshotJob.result && <pre className="mt-2 max-h-64 overflow-auto whitespace-pre-wrap break-words text-[10px] leading-5 text-[#A9A1B2]">{JSON.stringify(snapshotJob.result, null, 2)}</pre>}
                  {snapshotJob.error_code && <p className="mt-2 text-[10px] text-red-300">{snapshotJob.error_code}</p>}
                  {["queued", "running", "retrying"].includes(snapshotJob.status) && <p className="mt-2 text-[10px] text-[#91899D]">Waiting for the configured background dispatcher or worker.</p>}
                </div>}
              </section>
              <section className="mb-6 rounded-xl border border-white/[.07] bg-[#0D0C13] p-4">
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <div><h3 className="text-sm font-semibold">Project intelligence</h3><p className="mt-1 text-[10px] text-[#91899D]">Goals, milestones, budgets, dependencies, decisions and risks.</p></div>
                  <button type="button" onClick={() => void syncOfflineQueue()} disabled={!offlineCount || syncingOffline || !isOnline} className="rounded-lg border border-[#BCA8FF]/30 px-3 py-2 text-[10px] text-[#C4B5FD] disabled:opacity-40">{syncingOffline ? "Syncing…" : `Sync encrypted queue (${offlineCount})`}</button>
                </div>
                <form onSubmit={saveProjectRecord} className="mt-4 grid gap-2 sm:grid-cols-2">
                  <select value={recordKind} onChange={(e)=>setRecordKind(e.target.value as PrimeProjectRecord["kind"])} aria-label="Record type" className="rounded-lg border border-white/10 bg-[#15131D] px-3 py-2 text-xs">
                    <option value="goal">Goal</option><option value="milestone">Milestone</option><option value="budget">Budget</option><option value="dependency">Dependency</option><option value="decision">Decision</option><option value="risk">Risk</option>
                  </select>
                  <input value={recordTitle} onChange={(e)=>setRecordTitle(e.target.value)} required maxLength={180} placeholder="Title" className="rounded-lg border border-white/10 bg-[#15131D] px-3 py-2 text-xs"/>
                  <textarea value={recordDescription} onChange={(e)=>setRecordDescription(e.target.value)} rows={2} maxLength={8000} placeholder="Details, rationale or success criteria" className="rounded-lg border border-white/10 bg-[#15131D] px-3 py-2 text-xs sm:col-span-2"/>
                  {recordKind === "budget" && <><input value={recordAmount} onChange={(e)=>setRecordAmount(e.target.value)} type="number" min="0" step="0.01" placeholder="Amount" className="rounded-lg border border-white/10 bg-[#15131D] px-3 py-2 text-xs"/><select value={recordCurrency} onChange={(e)=>setRecordCurrency(e.target.value)} className="rounded-lg border border-white/10 bg-[#15131D] px-3 py-2 text-xs"><option value="KES">KES</option><option value="USD">USD</option><option value="EUR">EUR</option><option value="GBP">GBP</option></select></>}
                  <label className="flex items-center gap-2 rounded-lg border border-white/10 bg-[#15131D] px-3 py-2 text-[10px] text-[#A9A1B2]">Target date <input type="date" value={recordTargetDate} onChange={(e)=>setRecordTargetDate(e.target.value)} className="min-w-0 flex-1 bg-transparent text-xs text-[#F5F0E8]"/></label>
                  {recordKind === "dependency" && <select value={recordDependsOn} onChange={(e)=>setRecordDependsOn(e.target.value)} aria-label="Depends on record" className="rounded-lg border border-white/10 bg-[#15131D] px-3 py-2 text-xs"><option value="">Select prerequisite</option>{records.map((record)=><option key={record.id} value={record.id}>{record.kind}: {record.title}</option>)}</select>}
                  <button className="rounded-lg border border-[#D8B76A]/30 px-3 py-2 text-xs text-[#D8B76A] sm:col-span-2">Add {recordKind}</button>
                </form>
                <div className="mt-4 grid gap-2 sm:grid-cols-2">
                  {records.map((record) => <article key={record.id} className="rounded-lg border border-white/[.06] bg-[#15131D] p-3"><div className="flex items-center justify-between gap-2"><span className="font-mono text-[9px] uppercase tracking-wider text-[#BCA8FF]">{record.kind}</span><span className="text-[9px] text-[#91899D]">v{record.version}</span></div><p className="mt-2 text-xs font-medium">{record.title}</p>{record.description && <p className="mt-1 text-[10px] leading-5 text-[#91899D]">{record.description}</p>}{record.amount && <p className="mt-2 text-[10px] text-[#D8B76A]">{record.currency} {record.amount}</p>}</article>)}
                  {!records.length && <p className="text-[10px] text-[#91899D]">No intelligence records yet.</p>}
                </div>
                {offlineCount > 0 && <p className="mt-3 text-[10px] text-[#C4B5FD]">{offlineCount} encrypted offline change(s) waiting to sync. Conflicts are retained locally.</p>}
                {offlineConflicts.length > 0 && <div className="mt-3 space-y-2 rounded-xl border border-[#D8B76A]/20 bg-[#D8B76A]/[.04] p-3"><p className="text-[10px] font-semibold text-[#D8B76A]">Conflict review</p>{offlineConflicts.map((conflict) => { const detail = conflict.result as { code?: string; current?: { version?: number; title?: string } }; return <div key={conflict.idempotency_key} className="rounded-lg border border-white/[.06] p-3"><p className="text-[10px] text-[#A9A1B2]">{detail?.code || "version_conflict"}{detail?.current?.version ? " · server version " + detail.current.version : ""}</p>{detail?.current?.title && <p className="mt-1 text-xs">{detail.current.title}</p>}<div className="mt-2 flex flex-wrap gap-2"><button type="button" onClick={() => void resolveOfflineConflict(conflict.idempotency_key, false)} className="rounded-md border border-white/10 px-2 py-1 text-[10px]">Discard local</button>{typeof detail?.current?.version === "number" && <button type="button" onClick={() => void resolveOfflineConflict(conflict.idempotency_key, true)} className="rounded-md border border-[#D8B76A]/30 px-2 py-1 text-[10px] text-[#D8B76A]">Retry my change against v{detail.current.version}</button>}</div></div>; })}</div>}
              </section>
              <div className="mb-4 flex items-center justify-between"><h3 className="text-sm font-semibold">Tasks</h3><span className="font-mono text-[10px] text-[#91899D]">{tasks.filter(t=>t.status==="done").length}/{tasks.length} COMPLETE</span></div>
              <form onSubmit={createTask} className="mb-4 grid gap-2 rounded-xl border border-white/[.07] bg-[#0D0C13] p-3 sm:grid-cols-2"><input value={taskTitle} onChange={(e)=>setTaskTitle(e.target.value)} required maxLength={180} placeholder="Task title" className="rounded-lg border border-white/10 bg-[#15131D] px-3 py-2 text-xs outline-none focus:border-[#D8B76A]/60"/><select value={taskPriority} onChange={(e)=>setTaskPriority(e.target.value as PrimeTask["priority"])} aria-label="Task priority" className="rounded-lg border border-white/10 bg-[#15131D] px-3 py-2 text-xs"><option value="low">Low priority</option><option value="medium">Medium priority</option><option value="high">High priority</option></select><textarea value={taskDescription} onChange={(e)=>setTaskDescription(e.target.value)} rows={2} maxLength={4000} placeholder="Task details (optional)" className="rounded-lg border border-white/10 bg-[#15131D] px-3 py-2 text-xs outline-none focus:border-[#D8B76A]/60"/><label className="flex items-center gap-2 rounded-lg border border-white/10 bg-[#15131D] px-3 py-2 text-[10px] text-[#A9A1B2]">Due date <input type="date" value={taskDueAt} onChange={(e)=>setTaskDueAt(e.target.value)} className="min-w-0 flex-1 bg-transparent text-xs text-[#F5F0E8]"/></label><button disabled={saving} className="sm:col-span-2 rounded-lg border border-[#D8B76A]/30 px-4 py-2 text-xs text-[#D8B76A] disabled:opacity-50">{saving ? "Saving…" : "Add task +"}</button></form>
              {tasks.length===0 ? <p className="rounded-xl border border-dashed border-white/10 p-5 text-sm text-[#91899D]">No tasks yet. Add the next concrete action.</p> : <div className="space-y-2">{tasks.map((task)=><div key={task.id} className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-white/[.07] bg-[#0D0C13] p-3"><div className="min-w-0"><p className={`text-sm ${task.status==="done"?"text-[#777080] line-through":"text-[#F5F0E8]"}`}>{task.title}</p><p className="mt-1 text-[10px] text-[#91899D]">{task.priority.toUpperCase()} PRIORITY{task.due_at ? ` · DUE ${new Date(task.due_at).toLocaleDateString()}` : ""}</p>{task.description && <p className="mt-1 max-w-xl text-xs leading-5 text-[#91899D]">{task.description}</p>}</div><div className="flex items-center gap-2"><select aria-label={`Priority for ${task.title}`} value={task.priority} onChange={(e)=>updateTaskPriority(task,e.target.value as PrimeTask["priority"])} className="rounded-lg border border-white/10 bg-[#15131D] px-2 py-2 text-[10px] text-[#D9D2E3]"><option value="low">Low</option><option value="medium">Medium</option><option value="high">High</option></select><select value={task.status} onChange={(e)=>updateTask(task,e.target.value as PrimeTask["status"])} className="rounded-lg border border-white/10 bg-[#15131D] px-2 py-2 text-[10px] text-[#D9D2E3]"><option value="todo">To do</option><option value="in_progress">In progress</option><option value="done">Done</option></select><button type="button" onClick={()=>removeTask(task)} aria-label={`Delete task ${task.title}`} className="rounded-lg border border-red-400/15 px-2 py-2 text-[10px] text-red-300">×</button></div></div>)}</div>}
            </>}
          </section>
        </div>
      </div>
    </main>
  );
}
