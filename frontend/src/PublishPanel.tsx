import { useEffect, useRef, useState } from "react";
import { FolderOpen, Send } from "lucide-react";

export type PublishJob = { id: string; status: string; pct?: number; stage?: string; folder?: string | null; error?: string | null };
type Target = { kind: "visualizer" | "loop"; jobId: string } | { kind: "atelier"; project: string };

const detail = (data: { detail?: unknown }, fallback: string) => (typeof data.detail === "string" ? data.detail : fallback);
const keyOf = (target: Target) => `meloforge.publish.${target.kind === "atelier" ? target.project : target.jobId}`;

// One Atelier publish job: start it, poll it until it is done, remember the folder per clip.
export function usePublishJob(target: Target | null, initial?: PublishJob | null) {
  const [job, setJob] = useState<PublishJob | null>(initial || null);
  const [folder, setFolder] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const key = target ? keyOf(target) : "";
  const jobRef = useRef<string | null>(null);

  useEffect(() => {
    setJob(initial || null); setError("");
    jobRef.current = initial?.id || null;
    let saved = "";
    try { saved = key ? window.localStorage.getItem(key) || "" : ""; } catch { /* storage may be blocked */ }
    setFolder(saved);
  }, [key]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { if (initial) { jobRef.current = initial.id; setJob(initial); } }, [initial?.id]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    if (!job || job.status !== "running") return;
    const id = job.id;
    const timer = window.setTimeout(async () => {
      try {
        const response = await fetch(`/api/v1/atelier/publish/${id}`);
        const data = await response.json().catch(() => ({}));
        if (jobRef.current !== id) return;
        if (!response.ok) { setJob({ ...job, status: "failed", error: detail(data, "Atelier загуби задачата (рестартиран ли е?).") }); return; }
        setJob(data);
        if (data.status === "done" && data.folder) { setFolder(data.folder); try { window.localStorage.setItem(key, data.folder); } catch { /* fine */ } }
      } catch { /* the next poll can recover */ }
    }, 2000);
    return () => window.clearTimeout(timer);
  }, [job, key]);

  async function start() {
    if (!target) return;
    setBusy(true); setError("");
    try {
      const body = target.kind === "atelier" ? { kind: "atelier", project: target.project } : { kind: target.kind, job_id: target.jobId };
      const response = await fetch("/api/v1/atelier/publish", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
      const data = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(detail(data, "Atelier не прие задачата."));
      jobRef.current = data.id; setJob(data);
    } catch (caught) { setError(caught instanceof Error ? caught.message : "Atelier не прие задачата."); }
    finally { setBusy(false); }
  }

  return { job, folder, busy, error, start, setError };
}

export async function openPublishFolder(folder: string): Promise<string> {
  try {
    const response = await fetch("/api/v1/atelier/publish/open", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ folder }) });
    if (!response.ok) return detail(await response.json().catch(() => ({})), "Папката не се отвори.");
    return "";
  } catch { return "Папката не се отвори."; }
}

// "Подготви за публикуване": Atelier writes the clip into the song's folder under Публикуване
// (both formats, subtitles, captions and a cover), then "Отвори папката".
export function PublishPanel({ target, knownFolder, initial }: { target: Target; knownFolder?: string | null; initial?: PublishJob | null }) {
  const publish = usePublishJob(target, initial);
  const [openError, setOpenError] = useState("");
  const running = publish.job?.status === "running";
  const folder = (publish.job?.status === "done" && publish.job.folder) || publish.folder || knownFolder || "";
  return <div className="publish-panel">
    <div className="job-head"><b>Публикуване</b>{folder && !running && <span className="job-state completed">Папката е готова</span>}</div>
    {running && <><p className="inline-notice">{publish.job?.stage || "работи"} · {publish.job?.pct ?? 0}%</p><progress className="progress" max={100} value={publish.job?.pct ?? 0} /></>}
    {publish.job?.status === "failed" && <p className="inline-notice error-text">{publish.job.error || "Подготовката спря."}</p>}
    {folder && !running && <p className="inline-notice"><small>{folder}</small></p>}
    <div className="assembly-links">
      <button className={folder ? "secondary-button" : "primary-button"} disabled={publish.busy || running} onClick={() => void publish.start()}><Send size={15} />{running ? "Подготвям…" : folder ? "Подготви отново" : "Подготви за публикуване"}</button>
      {folder && !running && <button className="secondary-button" onClick={() => void openPublishFolder(folder).then(setOpenError)}><FolderOpen size={15} />Отвори папката</button>}
    </div>
    {!folder && !running && <p className="inline-notice">Двата формата, субтитри, текстове за постовете и корица в една папка. Нищо не се публикува само.</p>}
    {(publish.error || openError) && <p className="inline-notice error-text" role="alert">{publish.error || openError}</p>}
  </div>;
}

type Clip = { project: string; mode?: string; aspect?: string };
const MODES: Record<string, string> = { stills: "кадри", mixed: "смесен", video: "видео", lyrics: "текстов" };

// After a voice swap: put the new voice into a finished Atelier clip of the original song (same length, no new pictures).
export function VoiceIntoClip({ sourceSongId, swapJobId }: { sourceSongId: string; swapJobId: string }) {
  const [clips, setClips] = useState<Clip[] | null>(null);
  const [project, setProject] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [started, setStarted] = useState<PublishJob | null>(null);
  const [doneFor, setDoneFor] = useState("");

  useEffect(() => {
    let alive = true;
    void fetch(`/api/v1/atelier/clips?song_job_id=${encodeURIComponent(sourceSongId)}`).then((response) => response.ok ? response.json() : { clips: [] }).then((data) => {
      if (!alive) return;
      const list: Clip[] = data.clips || [];
      setClips(list); setProject((current) => current || list[0]?.project || "");
    }).catch(() => { if (alive) setClips([]); });
    return () => { alive = false; };
  }, [sourceSongId]);

  async function apply() {
    if (!project) return;
    setBusy(true); setError(""); setStarted(null);
    try {
      const response = await fetch(`/api/v1/atelier/musicvideo/${encodeURIComponent(project)}/audio`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ song_job_id: swapJobId }) });
      const data = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(detail(data, "Atelier не смени звука."));
      setDoneFor(project);
      if (data.publish_job) setStarted(data.publish_job);
    } catch (caught) { setError(caught instanceof Error ? caught.message : "Atelier не смени звука."); }
    finally { setBusy(false); }
  }

  if (!clips || clips.length === 0) return null;
  return <div className="job-card voice-into-clip"><div className="job-head"><b>Новият глас в клипа</b></div>
    <p>Същите картини и текст, само звукът се сменя. Безплатно, отнема секунди.</p>
    <label>Клип<select value={project} onChange={(event) => { setProject(event.target.value); setStarted(null); setDoneFor(""); }}>{clips.map((clip) => <option key={clip.project} value={clip.project}>{`клип ${MODES[clip.mode || ""] || ""} ${clip.aspect || ""} · ${clip.project.slice(-15)}`}</option>)}</select></label>
    <button className="primary-button" disabled={busy || !project} onClick={() => void apply()}>{busy ? "Сменям звука…" : "Сложи новия глас в клипа"}</button>
    {doneFor === project && <p className="inline-notice">✓ Клипът е с новия глас. Подготвям папката за публикуване наново.</p>}
    {doneFor === project && started && <PublishPanel target={{ kind: "atelier", project }} initial={started} />}
    {error && <p className="inline-notice error-text" role="alert">{error}</p>}
  </div>;
}
