"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import type { FormEvent } from "react";
import { useRouter } from "next/navigation";
import toast from "react-hot-toast";
import { useAuth } from "@/hooks/useAuth";
import { backgroundJobs, offlineSync, projects, type PrimeBackgroundJob, type PrimeProject, type PrimeTask } from "@/lib/api";
import { flushOfflineQueue, queueOfflineOperation, readOfflineCache, saveOfflineCache } from "@/lib/offline";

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
  const [online, setOnline] = useState(true);

  const openProject = useCallback(async (id: string) => {
    setSelected(id);
    const project = items.find((item) => item.id === id);
    if (project) { setProjectDraftName(project.name); setProjectDraftDescription(project.description); setProjectDraftColor(project.color); }
    try {
      if (!navigator.onLine) {
        const cached = await readOfflineCache<{ project: PrimeProject; tasks: PrimeTask[] }>(`project:${id}`, userId ?? "");
        if (!cached) throw new Error("This project has not been cached on this device yet.");
        setTasks(cached.tasks);
        setProjectDraftName(cached.project.name);
        setProjectDraftDescription(cached.project.description);
        setProjectDraftColor(cached.project.color);
        return;
      }
      const result = await projects.get(id);
      setTasks(result.tasks);
      await saveOfflineCache(`project:${id}`, result, userId ?? "");
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "Unable to open project.");
    }
  }, [items, userId]);

  useEffect(() => {
    if (!isRestoring && !isAuthenticated) router.replace("/auth");
  }, [isAuthenticated, isRestoring, router]);

  useEffect(() => {
    if (!isAuthenticated) return;
    const onOffline = () => setOnline(false);
    const onOnline = async () => {
      try {
        const result = await flushOfflineQueue(offlineSync.apply, userId ?? '');
        if (selected) {
          const refreshed = await projects.get(selected);
          setTasks(refreshed.tasks);
          await saveOfflineCache(`project:${selected}`, refreshed, userId ?? "");
        }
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
    return () => {
      window.removeEventListener("offline", onOffline);
      window.removeEventListener("online", handleOnline);
    };
  }, [isAuthenticated, selected, userId]);

  useEffect(() => {
    if (!isAuthenticated) return;
    let alive = true;
    const load = async () => {
      if (!navigator.onLine) {
        const cached = await readOfflineCache<{ projects: PrimeProject[] }>("projects:list", userId ?? "");
        if (alive) setItems(cached?.projects ?? []);
        return;
      }
      const result = await projects.list();
      if (alive) setItems(result.projects);
      await saveOfflineCache("projects:list", result, userId ?? "");
    };
    load()
      .catch((error) => toast.error(error instanceof Error ? error.message : "Could not load projects."))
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
      const nextTasks = [...tasks, result.task];
      setTasks(nextTasks);
      setItems((current) => current.map((p) => p.id === selected ? { ...p, task_count: p.task_count + 1 } : p));
      if (selectedProject) await saveOfflineCache(`project:${selected}`, { project: selectedProject, tasks: nextTasks }, userId ?? "");
      setTaskTitle(""); setTaskDescription(""); setTaskPriority("medium"); setTaskDueAt("");
    } catch (error) { toast.error(error instanceof Error ? error.message : "Task creation failed."); }
    finally { setSaving(false); }
  }

  async function updateTask(task: PrimeTask, status: PrimeTask["status"]) {
    if (!selected) return;
    try {
      if (!navigator.onLine) {
        if (!task.updated_at) throw new Error("This task has no sync version. Reconnect before changing it.");
        await queueOfflineOperation("project_task_status", {
          task_id: task.id,
          status,
          base_updated_at: task.updated_at,
        }, userId ?? "");
        const nextTasks = tasks.map((item) => item.id === task.id ? { ...item, status } : item);
        setTasks(nextTasks);
        if (selectedProject) await saveOfflineCache(`project:${selected}`, { project: selectedProject, tasks: nextTasks }, userId ?? "");
        toast.success("Task change queued securely for sync.");
        return;
      }
      const result = await projects.updateTask(selected, task.id, { status });
      const nextTasks = tasks.map((item) => item.id === task.id ? result.task : item);
      setTasks(nextTasks);
      if (selectedProject) await saveOfflineCache(`project:${selected}`, { project: selectedProject, tasks: nextTasks }, userId ?? "");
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
          <div className="flex gap-2"><Link href="/health" className="rounded-lg border border-white/10 px-3 py-2 text-xs text-[#C4B5FD]">System health</Link><Link href="/jarvis" className="rounded-lg border border-white/10 px-3 py-2 text-xs text-[#D8B76A]">← Command centre</Link></div>
        </header>
        <p className="mb-7 max-w-2xl text-sm leading-6 text-[#A9A1B2]">A durable workspace for your initiatives. Projects and tasks are stored in PostgreSQL. <span className="text-[#D8B76A]">{online ? "Online · sync ready" : "Offline · task status changes are queued locally"}</span></p>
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
