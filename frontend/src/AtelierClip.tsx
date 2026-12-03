import { useEffect, useRef, useState } from "react";
import { ExternalLink, ShieldCheck } from "lucide-react";
import { PublishPanel } from "./PublishPanel";

type Estimate = { known?: boolean; amount_usd?: number; fits_budget?: boolean; breakdown?: { item?: string; label?: string; model?: string; count?: number; usd?: number; amount_usd?: number }[]; downgraded_to_stills?: unknown[] };
export type AtelierProject = { project: string; title?: string; status: string; stage?: string; pct?: number; spent_usd?: number; estimate?: Estimate; warnings?: string[]; error?: string | null; outputs?: { video?: string; publish_folder?: string }; package?: { stems: boolean } };
export type AtelierBody = { mode: "stills" | "mixed" | "video" | "lyrics"; aspect: "16x9" | "9x16"; lyrics_on_screen: boolean; local_only: boolean; budget_usd: number; notes: string; video_provider?: string; video_model?: string; sing_mode?: SingMode; singer_id?: string; lipsync_model?: string };
export type SingMode = "mixed" | "singing" | "story";
export type AtelierClipState = ReturnType<typeof useAtelierClip>;

const ACTIVE = ["running", "queued"];
// Atelier's estimate rows ("usd" per row) in Bulgarian.
const ROW_LABEL: Record<string, string> = { writer: "Сценарий", stills: "Кадри", "video clips": "AI видео", lipsync: "Пеещи кадри" };
const detail = (data: { detail?: unknown }, fallback: string) => (typeof data.detail === "string" ? data.detail : fallback);

// One Atelier clip job for one song. `slot` keeps the lyrics clip and the Atelier clip of a song apart
// (the Atelier clip keeps the old storage key, so a clip started before this page still shows).
export function useAtelierClip(songId: string, slot: "atelier" | "lyrics" = "atelier") {
  const [online, setOnline] = useState<boolean | null>(null);
  const [baseUrl, setBaseUrl] = useState("");
  const [project, setProject] = useState<AtelierProject | null>(null);
  const [busy, setBusy] = useState(false);
  const [starting, setStarting] = useState(false);
  const [error, setError] = useState("");
  const storageKey = `meloforge.atelierProject.${songId}${slot === "lyrics" ? ".lyrics" : ""}`;
  // The song on screen now, the project shown and the key it is saved under. Late replies check these,
  // so an answer for one song never lands on another and dropping an estimate removes the right key.
  const songRef = useRef(songId);
  const projectRef = useRef<AtelierProject | null>(null);
  const keyRef = useRef<string | null>(null);
  songRef.current = songId;
  projectRef.current = project;
  function show(next: AtelierProject | null, key: string | null) { projectRef.current = next; keyRef.current = key; setProject(next); }

  useEffect(() => {
    // Leaving a song drops its unconfirmed estimate: a price for old settings must not come back confirmable.
    if (projectRef.current?.status === "needs_confirm" && keyRef.current) window.localStorage.removeItem(keyRef.current);
    show(null, null); setError("");
    if (!songId) return;
    let alive = true;
    void fetch("/api/v1/atelier/status").then((response) => response.json()).then((data) => { if (alive) { setOnline(Boolean(data.online)); setBaseUrl(data.base_url || ""); } }).catch(() => { if (alive) setOnline(false); });
    const saved = window.localStorage.getItem(storageKey);
    if (saved) void fetch(`/api/v1/atelier/musicvideo/${encodeURIComponent(saved)}`).then((response) => response.ok ? response.json() : null).then((data) => { if (alive && data) show({ ...data, project: saved }, storageKey); }).catch(() => undefined);
    return () => { alive = false; };
  }, [songId, storageKey]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    if (!project || !ACTIVE.includes(project.status)) return;
    const name = project.project;
    const timer = window.setTimeout(async () => {
      try {
        const response = await fetch(`/api/v1/atelier/musicvideo/${encodeURIComponent(name)}`);
        const data = response.ok ? await response.json() : null;
        if (data && projectRef.current?.project === name) show({ ...data, project: name }, keyRef.current);
      }
      catch { /* next poll */ }
    }, 4000);
    return () => window.clearTimeout(timer);
  }, [project]); // eslint-disable-line react-hooks/exhaustive-deps

  async function confirm(current: AtelierProject | null = project) {
    if (!current) return;
    setBusy(true); setError("");
    try {
      const response = await fetch(`/api/v1/atelier/musicvideo/${encodeURIComponent(current.project)}/confirm`, { method: "POST" });
      const data = await response.json();
      if (!response.ok) throw new Error(detail(data, "Потвърждението не мина."));
      if (projectRef.current?.project === current.project) show({ ...current, ...data, project: current.project, status: data.status || "running" }, keyRef.current);
    } catch (caught) { setError(caught instanceof Error ? caught.message : "Потвърждението не мина."); }
    finally { setBusy(false); }
  }

  // `startIfFree`: a free estimate (lyrics clip with local pictures) starts at once instead of asking.
  async function estimate(body: AtelierBody, startIfFree = false) {
    setBusy(true); setError("");
    const forSong = songId; const forKey = storageKey;
    let created: AtelierProject | null = null;
    try {
      const response = await fetch("/api/v1/atelier/musicvideo", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ song_job_id: forSong, ...body, budget_usd: body.local_only ? 0 : body.budget_usd }) });
      const data = await response.json();
      if (!response.ok) throw new Error(detail(data, "Atelier не прие задачата."));
      // Another song is on screen now (Atelier listens for 1–3 min): this price belongs to the old one, never shown here.
      if (songRef.current !== forSong) return;
      created = data; window.localStorage.setItem(forKey, data.project); show(data, forKey);
    } catch (caught) { if (songRef.current === forSong) setError(caught instanceof Error ? caught.message : "Atelier не прие задачата."); }
    finally { setBusy(false); }
    const est = created?.estimate;
    if (startIfFree && created?.status === "needs_confirm" && est?.known !== false && (est?.amount_usd ?? 0) === 0 && est?.fits_budget !== false) await confirm(created);
  }

  // Atelier starts hidden in the background; poll until it answers (its first start loads models for a while).
  async function startAtelier() {
    setStarting(true); setError("");
    try {
      const response = await fetch("/api/v1/atelier/start", { method: "POST" });
      const data = await response.json();
      if (!response.ok) throw new Error(detail(data, "Atelier не стартира."));
      if (data.reason) throw new Error(data.reason);
      for (let attempt = 0; attempt < 45; attempt += 1) {
        const status = await fetch("/api/v1/atelier/status").then((reply) => reply.json()).catch(() => ({}));
        if (status.online) { setOnline(true); return; }
        await new Promise((resolve) => window.setTimeout(resolve, 2000));
      }
      throw new Error("Atelier още не отговаря. Виж data\\atelier-server.err.log в папката на Atelier.");
    } catch (caught) { setError(caught instanceof Error ? caught.message : "Atelier не стартира."); }
    finally { setStarting(false); }
  }

  async function openInAtelier() {
    if (!project) return;
    try {
      const response = await fetch(`/api/v1/atelier/musicvideo/${encodeURIComponent(project.project)}/open`, { method: "POST" });
      if (!response.ok) throw new Error(detail(await response.json(), "Atelier не се отвори."));
    } catch (caught) { setError(caught instanceof Error ? caught.message : "Atelier не се отвори."); }
  }

  // A price shown for other settings must not stay confirmable: drop an unconfirmed estimate.
  function reset() {
    setError("");
    if (projectRef.current?.status !== "needs_confirm") return;
    if (keyRef.current) window.localStorage.removeItem(keyRef.current);
    show(null, null);
  }

  return { online, baseUrl, project, busy, starting, error, estimate, confirm, startAtelier, openInAtelier, reset };
}

export function AtelierOffline({ clip }: { clip: AtelierClipState }) {
  if (clip.online !== false) return null;
  return <><p className="inline-notice warn-text">Atelier не работи ({clip.baseUrl || "http://127.0.0.1:8765"}).</p>
    <div className="assembly-links"><button className="secondary-button" disabled={clip.starting} onClick={() => void clip.startAtelier()}>{clip.starting ? "Стартирам Atelier…" : "Стартирай Atelier"}</button></div></>;
}

// The job card of an Atelier clip: estimate, confirm, progress, result, "open in Atelier".
export function AtelierClipResult({ clip, budget, onRaiseBudget, onGoLocal }: { clip: AtelierClipState; budget: number; onRaiseBudget: (usd: number) => void; onGoLocal: () => void }) {
  const project = clip.project;
  const est = project?.estimate;
  const amount = est?.amount_usd ?? 0;
  // When even the cheapest version does not fit, offer the needed cap in one click instead of a dead end.
  const neededBudget = Math.ceil((amount * 1.1) / 0.05) * 0.05;
  const video = project ? `/api/v1/atelier/musicvideo/${encodeURIComponent(project.project)}/video` : "";
  return <>
    {project && <div className="job-card"><div className="job-head"><span className={`job-state ${project.status === "done" ? "completed" : project.status}`}>{project.status}</span><b>{project.title || project.project}</b><strong>{project.status === "needs_confirm" ? (est?.known === false ? "цена ?" : `~$${amount.toFixed(2)}`) : `$${(project.spent_usd ?? 0).toFixed(2)} похарчени`}</strong></div>
      {project.package && <p className="inline-notice">{project.package.stems ? "✓ Изпратен с отделен вокал за точен синхрон на текста." : "Изпратен без отделен вокал — Atelier ще го отдели сам."}</p>}
      {(project.warnings || []).map((warning) => <p key={warning} className="inline-notice warn-text">⚠ {warning}</p>)}
      {project.status === "needs_confirm" && <>{est?.breakdown && est.breakdown.length > 0 && <ul className="estimate-list">{est.breakdown.map((row, index) => <li key={index}>{row.label || ROW_LABEL[row.item || ""] || row.item}{row.count ? ` · ${row.count}` : ""}{row.model ? ` · ${row.model}` : ""}<em>${(row.usd ?? row.amount_usd ?? 0).toFixed(3)}</em></li>)}</ul>}
        {est?.known === false ? <p className="inline-notice warn-text">Цената на този модел е неизвестна, затова клипът не може да започне. Избери друг видео модел и изчисли пак.</p>
          : est?.fits_budget === false ? <><p className="inline-notice warn-text">Дори само с картинки клипът струва ~${amount.toFixed(2)} — повече от тавана ${budget.toFixed(2)}.</p>
            <div className="assembly-links"><button className="secondary-button" disabled={clip.busy} onClick={() => onRaiseBudget(neededBudget)}>Вдигни тавана до ${neededBudget.toFixed(2)} и изчисли пак</button>
              <button className="secondary-button" disabled={clip.busy} onClick={onGoLocal}>Направи го локално и безплатно</button></div></>
          : <button className="primary-button large" disabled={clip.busy} onClick={() => void clip.confirm()}><ShieldCheck size={17} />{amount > 0 ? `Потвърди ~$${amount.toFixed(2)} и започни` : "Започни (безплатно)"}</button>}</>}
      {ACTIVE.includes(project.status) && <><p className="inline-notice">{project.stage || "работи"} · {project.pct ?? 0}%</p><progress className="progress" max={100} value={project.pct ?? 0} /></>}
      {(project.status === "failed" || project.status === "interrupted") && <p className="inline-notice error-text">{project.error || "Atelier спря задачата."}</p>}
      {project.status === "done" && <><video className="generated-video" src={video} controls /><div className="assembly-links"><a className="primary-button" href={video} download>Изтегли клипа</a>
        <button className="secondary-button" onClick={() => void clip.openInAtelier()}><ExternalLink size={15} />Отвори в Atelier</button></div>
        <p className="inline-notice">Поправките (една картина, разминаване на текста, нов глас) се правят в Atelier.</p>
        <PublishPanel target={{ kind: "atelier", project: project.project }} knownFolder={project.outputs?.publish_folder} /></>}
    </div>}
    {clip.error && <p className="inline-notice error-text" role="alert">{clip.error}</p>}
  </>;
}
