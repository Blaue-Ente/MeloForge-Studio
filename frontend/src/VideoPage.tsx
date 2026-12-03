import { useEffect, useRef, useState } from "react";
import { Clapperboard, Cloud, Layers3, ShieldCheck, Trash2, Wand2, WandSparkles } from "lucide-react";
import { AtelierClipResult, AtelierOffline, useAtelierClip, type AtelierBody, type SingMode } from "./AtelierClip";
import { ModelSelect, useEngines } from "./Engines";
import { JobProgress, type Progress } from "./JobProgress";
import { useVideoModels } from "./videoModels";
import { PublishPanel } from "./PublishPanel";

type Check = { id: string; ok: boolean };
type Song = { id: string; status: string; payload: { title: string; prompt: string; duration_seconds: number }; result?: { audio_url?: string; files?: Record<string, string> } | null };
type VideoJob = { id: string; kind: string; status: string; quote_usd: number; payload: { prompt: string; duration: number; size: string; resolution?: string; video_model_name?: string }; provider_task_id?: string | null; result?: { video_urls?: string[] } | null; error?: string | null; estimate_note?: string };
type MediaJob = { id: string; kind: string; status: string; progress?: Progress; payload: { song_job_id: string; video_job_id: string }; result?: { formats?: string[]; duration_seconds?: number; lyrics_available?: boolean } | null; error?: string | null };
type Kind = "lyrics" | "visualizer" | "loop" | "atelier";
type Aspect = "16x9" | "9x16";
type Singer = { id: string; name: string; voice: string; has_refs: boolean };
type LipModel = { id: string; name: string; available: boolean; example_5s_usd: number; why_not?: string | null };
type ClipModel = { provider: string; model: string; label: string; usd_per_second: number | null; default: boolean; note: string };

const KINDS: [Kind, string][] = [["lyrics", "Текстов клип (безплатно)"], ["visualizer", "Визуализация (безплатно)"], ["loop", "Кратка сцена в цикъл"], ["atelier", "Клип в Atelier"]];
const ACTIVE = ["queued", "running"];
const errorOf = (caught: unknown, fallback: string) => (caught instanceof Error ? caught.message : fallback);
const detail = (data: { detail?: unknown }, fallback: string) => (typeof data.detail === "string" ? data.detail : fallback);

// "Бележки към режисьора" plus "Напиши с AI": a text model reads the song's lyrics and writes a short note
// fitting the clip kind and mode (one cheap text call, only on click; the person can edit the result).
function DirectorNotes({ songId, kind, mode, notes, setNotes }: { songId: string; kind: "lyrics" | "atelier"; mode: "stills" | "mixed" | "video"; notes: string; setNotes: (value: string) => void }) {
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [failed, setFailed] = useState(false);
  async function write() {
    setBusy(true); setMessage(""); setFailed(false);
    try {
      const response = await fetch("/api/v1/music/director-note", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ song_job_id: songId, kind, mode }) });
      const data = await response.json().catch(() => ({}));
      if (!response.ok) {
        const info = (data as { detail?: unknown }).detail;
        throw new Error(typeof info === "string" ? info : (info as { message?: string } | undefined)?.message || "Бележката не беше написана.");
      }
      setNotes(data.notes);
      const cost = Number(data.estimated_cost_usd) || 0;
      setMessage(`Написано от ${data.model}${cost ? ` · ~$${cost.toFixed(4)}` : " · безплатно"}. Можеш да я промениш.`);
    } catch (caught) { setFailed(true); setMessage(caught instanceof Error ? caught.message : "Бележката не беше написана."); }
    finally { setBusy(false); }
  }
  return <div className="director-notes">
    <div className="director-notes-head"><span>Бележки към режисьора <em>по желание</em></span><button type="button" className="secondary-button compact" disabled={busy || !songId} onClick={() => void write()}><Wand2 size={14} />{busy ? "Пиша…" : "Напиши с AI"}</button></div>
    <textarea value={notes} onChange={(event) => setNotes(event.target.value)} maxLength={1000} aria-label="Бележки към режисьора" placeholder="напр. селска кръчма, зимна вечер, топла жълта светлина" />
    {message && <p className={failed ? "inline-notice error-text" : "inline-notice"} role={failed ? "alert" : "status"}>{message}</p>}
  </div>;
}

// One form for every kind of clip: song, kind and format on top, then only the fields of that kind.
export function VideoPage({ apiOnline, checks, initialSongId }: { apiOnline: boolean; checks: Check[]; initialSongId?: string }) {
  const ffmpeg = checks.find((check) => check.id === "ffmpeg");
  const [songs, setSongs] = useState<Song[]>([]);
  const [songId, setSongId] = useState(initialSongId || "");
  const [kind, setKind] = useState<Kind>(() => { const saved = window.localStorage.getItem("meloforge.videoKind"); return KINDS.some(([id]) => id === saved) ? saved as Kind : "lyrics"; });
  const [aspect, setAspect] = useState<Aspect>("16x9");
  const [notes, setNotes] = useState("");
  const [budget, setBudget] = useState(1.05);
  const song = songs.find((item) => item.id === songId);

  // Lyrics clip and Atelier clip: both made by Atelier, each remembered per song.
  const lyricsClip = useAtelierClip(songId, "lyrics");
  const atelierClip = useAtelierClip(songId, "atelier");
  const [lyricsLocal, setLyricsLocal] = useState(true);
  const [mode, setMode] = useState<"stills" | "mixed" | "video">("mixed");
  const [localOnly, setLocalOnly] = useState(false);
  const [onScreen, setOnScreen] = useState(true);
  const [clipModels, setClipModels] = useState<ClipModel[] | null>(null);
  const [clipModelsError, setClipModelsError] = useState("");
  const [clipModel, setClipModel] = useState("");
  // Singing close-ups: Atelier's lip-sync models and its singer library (one face in every singing shot).
  const [lipModels, setLipModels] = useState<LipModel[] | null | undefined>(undefined); // undefined: loading, null: Atelier down
  const [lipModel, setLipModel] = useState("");
  const [singMode, setSingMode] = useState<SingMode>("mixed");
  const [singers, setSingers] = useState<Singer[]>([]);
  const [singerId, setSingerId] = useState("");

  // Visualizer.
  const [vizStyle, setVizStyle] = useState("spectrum"); const [vizPalette, setVizPalette] = useState("neon"); const [vizLyrics, setVizLyrics] = useState(false);
  const [vizJob, setVizJob] = useState<MediaJob | null>(null); const [vizBusy, setVizBusy] = useState(false); const [vizError, setVizError] = useState("");

  // Short AI scene, looped to the song's length.
  const [prompt, setPrompt] = useState("Cinematic night drive through a neon-lit European city, emotional and atmospheric, slow camera movement");
  const [duration, setDuration] = useState(5);
  const [loopLyrics, setLoopLyrics] = useState(true);
  const engines = useEngines(); const videoChoice = engines.status?.video.choice || ""; const usesModal = videoChoice.startsWith("modal|");
  const videoCatalog = useVideoModels();
  const [videoModelId, setVideoModelId] = useState(""); const [resolution, setResolution] = useState("");
  const chosenModel = videoCatalog.models.find((item) => item.id === (videoModelId || (videoChoice.startsWith("novita|") ? videoChoice.split("|")[1] : "") || videoCatalog.default)) || videoCatalog.models[0];
  const durationOptions = [4, 5, 6, 8, 10, 15].filter((value) => value >= chosenModel.min_seconds && value <= Math.min(chosenModel.max_seconds, videoCatalog.max_seconds));
  const chosenResolution = chosenModel.resolutions.includes(resolution) ? resolution : (chosenModel.resolutions.includes("768P") ? "768P" : chosenModel.resolutions[0]);
  const [job, setJob] = useState<VideoJob | null>(null);
  const [mediaJob, setMediaJob] = useState<MediaJob | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => { if (durationOptions.length && !durationOptions.includes(duration)) setDuration(durationOptions.includes(5) ? 5 : durationOptions[0]); }, [chosenModel.id, videoCatalog.max_seconds]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    let alive = true;
    void fetch("/api/v1/jobs?kind=song&limit=30").then((response) => response.json()).then((data) => {
      if (!alive) return;
      const ready: Song[] = (data.jobs || []).filter((item: Song) => item.status === "completed" && item.result?.files?.mp3);
      setSongs(ready);
      setSongId((current) => (ready.some((item) => item.id === current) ? current : ready[0]?.id || ""));
    }).catch(() => undefined);
    const restore = async (key: string, accept: (data: any) => void, wanted: string) => { // eslint-disable-line @typescript-eslint/no-explicit-any
      const id = window.localStorage.getItem(key);
      if (!id) return;
      try { const response = await fetch(`/api/v1/jobs/${id}`); const data = response.ok ? await response.json() : null; if (alive && data?.kind === wanted) accept(data); }
      catch { /* keep the page usable when a saved job cannot be restored */ }
    };
    void Promise.all([restore("meloforge.latestVisualizerJob", setVizJob, "composition"), restore("meloforge.latestVideoJob", setJob, "video"), restore("meloforge.latestCompositionJob", setMediaJob, "composition")]);
    return () => { alive = false; };
  }, []);
  useEffect(() => { if (initialSongId) setSongId(initialSongId); }, [initialSongId]);

  // A different kind or song makes any shown, unconfirmed price stale (Review Focus: never confirm another kind's estimate).
  useEffect(() => {
    lyricsClip.reset(); atelierClip.reset();
    if (job?.status === "awaiting_confirmation") { setJob(null); window.localStorage.removeItem("meloforge.latestVideoJob"); }
  }, [kind, songId]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { window.localStorage.setItem("meloforge.videoKind", kind); }, [kind]);

  // Changing a setting after an estimate makes that price stale too: confirm must never run settings other than
  // the ones on screen. The model picker filling in its default is not a change.
  const lastAtelier = useRef<[string, string] | null>(null);
  useEffect(() => {
    const settings = JSON.stringify([mode, localOnly, onScreen, aspect, budget, notes, lipModel, singMode, singerId]);
    const previous = lastAtelier.current;
    lastAtelier.current = [settings, clipModel];
    if (!previous || (previous[0] === settings && (previous[1] === clipModel || previous[1] === ""))) return;
    atelierClip.reset();
  }, [mode, localOnly, onScreen, aspect, budget, notes, clipModel, lipModel, singMode, singerId]); // eslint-disable-line react-hooks/exhaustive-deps
  const lastLyrics = useRef<string | null>(null);
  useEffect(() => {
    const settings = JSON.stringify([lyricsLocal, aspect, budget, notes]);
    const previous = lastLyrics.current;
    lastLyrics.current = settings;
    if (previous !== null && previous !== settings) lyricsClip.reset();
  }, [lyricsLocal, aspect, budget, notes]); // eslint-disable-line react-hooks/exhaustive-deps

  // Atelier's own list of video models (its keys, its prices); re-read when Atelier comes online.
  useEffect(() => {
    if (kind !== "atelier") return;
    let alive = true;
    setClipModelsError("");
    void fetch("/api/v1/atelier/video-models").then(async (response) => {
      const data = await response.json().catch(() => ({}));
      if (!alive) return;
      if (!response.ok) { setClipModels(null); setClipModelsError(detail(data, "Atelier не работи.")); return; }
      const models: ClipModel[] = data.models || [];
      setClipModels(models);
      setClipModel((current) => (models.some((m) => `${m.provider}|${m.model}` === current) ? current : (() => { const m = models.find((item) => item.default) || models[0]; return m ? `${m.provider}|${m.model}` : ""; })()));
    }).catch(() => { if (alive) { setClipModels(null); setClipModelsError("Atelier не работи."); } });
    void fetch("/api/v1/atelier/lipsync-models").then(async (response) => {
      const data = await response.json().catch(() => ({}));
      if (!alive) return;
      const models: LipModel[] = response.ok ? (data.models || []).filter((m: LipModel) => m.available) : [];
      setLipModels(response.ok ? models : null);
      setLipModel((current) => (models.some((m) => m.id === current) ? current : ""));
    }).catch(() => { if (alive) setLipModels(null); });
    void fetch("/api/v1/atelier/singers").then(async (response) => {
      const data = await response.json().catch(() => ({}));
      if (!alive) return;
      const list: Singer[] = response.ok ? data.singers || [] : [];
      setSingers(list);
      setSingerId((current) => (list.some((s) => s.id === current) ? current : ""));
    }).catch(() => { if (alive) setSingers([]); });
    return () => { alive = false; };
  }, [kind, atelierClip.online]);

  useEffect(() => {
    if (![job?.status, mediaJob?.status, vizJob?.status].some((status) => status && ACTIVE.includes(status))) return;
    const timer = window.setTimeout(async () => {
      const poll = async (id: string, apply: (data: any) => void) => { // eslint-disable-line @typescript-eslint/no-explicit-any
        try { const response = await fetch(`/api/v1/jobs/${id}`); if (response.ok) apply(await response.json()); }
        catch { /* the next poll can recover */ }
      };
      await Promise.all([
        job && ACTIVE.includes(job.status) ? poll(job.id, setJob) : Promise.resolve(),
        mediaJob && ACTIVE.includes(mediaJob.status) ? poll(mediaJob.id, setMediaJob) : Promise.resolve(),
        vizJob && ACTIVE.includes(vizJob.status) ? poll(vizJob.id, setVizJob) : Promise.resolve(),
      ]);
    }, 3000);
    return () => window.clearTimeout(timer);
  }, [job, mediaJob, vizJob]);

  const showClipModel = kind === "atelier" && mode !== "stills" && !localOnly;
  const showSinging = kind === "atelier" && !localOnly;
  function atelierBody(override: Partial<AtelierBody> = {}): AtelierBody {
    const [video_provider, video_model] = clipModel.split("|");
    const singing = showSinging && lipModel ? { lipsync_model: lipModel, sing_mode: singMode, ...(singerId ? { singer_id: singerId } : {}) } : { sing_mode: "story" as SingMode };
    return { mode, aspect, lyrics_on_screen: onScreen, local_only: localOnly, budget_usd: budget, notes, ...(showClipModel && video_model ? { video_provider, video_model } : {}), ...singing, ...override };
  }
  const lyricsBody = (): AtelierBody => ({ mode: "lyrics", aspect, lyrics_on_screen: true, local_only: lyricsLocal, budget_usd: budget, notes });

  async function createVisualizer() {
    setVizBusy(true); setVizError("");
    try {
      const response = await fetch("/api/v1/media/visualizer", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ song_job_id: songId, style: vizStyle, palette: vizPalette, show_lyrics: vizLyrics }) });
      const data = await response.json();
      if (!response.ok) throw new Error(detail(data, "Клипът не можа да започне."));
      setVizJob(data); window.localStorage.setItem("meloforge.latestVisualizerJob", data.id);
    } catch (caught) { setVizError(errorOf(caught, "Клипът не можа да започне.")); }
    finally { setVizBusy(false); }
  }

  async function deleteVisualizer() {
    if (!vizJob || !window.confirm("Да изтрия ли този клип от MeloForge? Копието в Музика\\MeloForge остава.")) return;
    const response = await fetch(`/api/v1/jobs/${vizJob.id}/delete`, { method: "POST" });
    if (response.ok) { setVizJob(null); window.localStorage.removeItem("meloforge.latestVisualizerJob"); }
  }

  async function chooseVideoModel(id: string) { setJob(null); try { await engines.choose("video", id); if (id.startsWith("novita|")) setVideoModelId(id.split("|")[1]); } catch (caught) { setError(errorOf(caught, "Изборът не се записа.")); } }

  async function getQuote() {
    setBusy(true); setError(""); setJob(null);
    const size = aspect === "16x9" ? "1280*720" : "720*1280";
    try {
      const response = await fetch("/api/v1/jobs/video/quote", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(usesModal ? { prompt, duration, size } : { prompt, duration, size, video_model: chosenModel.id, resolution: chosenResolution }) });
      const data = await response.json().catch(() => ({ detail: `Сървърът върна грешка ${response.status}.` }));
      if (!response.ok) throw new Error(detail(data, "Неуспешна ценова оценка."));
      setJob(data); window.localStorage.setItem("meloforge.latestVideoJob", data.id);
      setMediaJob(null); window.localStorage.removeItem("meloforge.latestCompositionJob");
    } catch (caught) { setError(errorOf(caught, "Backend не е достъпен.")); }
    finally { setBusy(false); }
  }

  async function confirmScene() {
    if (!job || job.status !== "awaiting_confirmation") return;
    setBusy(true); setError("");
    try {
      const response = await fetch(`/api/v1/jobs/${job.id}/confirm`, { method: "POST" });
      const data = await response.json();
      if (!response.ok) throw new Error(detail(data, "Видео доставчикът не прие задачата."));
      setJob(data);
    } catch (caught) {
      setError(errorOf(caught, "Неуспешно изпращане към видео доставчика."));
      try { const current = await fetch(`/api/v1/jobs/${job.id}`); if (current.ok) setJob(await current.json()); } catch { /* keep the quoted job visible */ }
    }
    finally { setBusy(false); }
  }

  // The loop is put together with the song chosen at the top of the form.
  async function composeLoop() {
    if (!job || job.status !== "completed" || !song) return;
    setBusy(true); setError("");
    try {
      const response = await fetch("/api/v1/media/compose", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ song_job_id: song.id, video_job_id: job.id, show_lyrics: loopLyrics }) });
      const data = await response.json();
      if (!response.ok) throw new Error(detail(data, "Монтажът не можа да започне."));
      setMediaJob(data); window.localStorage.setItem("meloforge.latestCompositionJob", data.id);
    } catch (caught) { setError(errorOf(caught, "Монтажът не можа да започне.")); }
    finally { setBusy(false); }
  }

  const clip = kind === "lyrics" ? lyricsClip : atelierClip;
  const clipActive = Boolean(clip.project && ACTIVE.includes(clip.project.status));
  const noSong = !song;
  let action: { label: string; icon: JSX.Element; disabled: boolean; run: () => void };
  if (kind === "visualizer") action = { label: vizJob && ACTIVE.includes(vizJob.status) ? "Рендерира се…" : "Създай клип 16:9 и 9:16", icon: <Layers3 size={17} />, disabled: !apiOnline || noSong || vizBusy || !ffmpeg?.ok || Boolean(vizJob && ACTIVE.includes(vizJob.status)), run: () => void createVisualizer() };
  else if (kind === "loop") action = { label: busy ? "Изчисляване…" : "Изчисли цена", icon: <WandSparkles size={17} />, disabled: !apiOnline || noSong || busy || prompt.trim().length < 3, run: () => void getQuote() };
  else if (kind === "lyrics") action = { label: lyricsClip.busy ? "Подготвям пакета…" : lyricsLocal ? "Създай (безплатно)" : "Изчисли цена в Atelier", icon: <Clapperboard size={17} />, disabled: !apiOnline || noSong || lyricsClip.busy || lyricsClip.online === false || clipActive, run: () => void lyricsClip.estimate(lyricsBody(), lyricsLocal) };
  else action = { label: atelierClip.busy ? "Подготвям пакета…" : "Изчисли цена в Atelier", icon: <Clapperboard size={17} />, disabled: !apiOnline || noSong || atelierClip.busy || atelierClip.online === false || clipActive || (showClipModel && !clipModel), run: () => void atelierClip.estimate(atelierBody()) };

  const songReady = song?.status === "completed";
  const videoReady = job?.status === "completed" && Boolean(job.result?.video_urls?.length);
  return <section className="studio-layout"><div className="studio-intro"><small className="eyebrow">MUSIC VIDEO</small><h2>Един клип,<br /><span>четири начина.</span></h2>
    <p>Текстов клип (думите в такт върху картини, безплатно), визуализация на звука (безплатно), кратка AI сцена, която се повтаря по дължината на песента, или пълен клип в Atelier със сценарий и монтаж в ритъма — с избор на видео модела, включително собствения Modal LTX.</p>
    <div className="safety-strip"><Cloud /> Платеното започва само след потвърждение на цената. Поправките на готов клип от Atelier се правят в Atelier.</div>
    <div className="preflight"><b>Локален монтаж</b><span className={ffmpeg?.ok ? "good" : "warn"}>{ffmpeg?.ok ? "FFmpeg готов" : "FFmpeg не е открит"}</span></div></div>
    <div className="panel video-flow"><div className="job-card atelier-card video-form">
      {songs.length === 0 ? <p className="inline-notice">Няма мастерирана песен. Създай песен в Music Studio.</p> : <>
        <label>Песен<select value={songId} onChange={(event) => setSongId(event.target.value)}>{songs.map((item) => <option key={item.id} value={item.id}>{item.payload.title || item.payload.prompt.slice(0, 40)} · {item.payload.duration_seconds}s</option>)}</select></label>
        <div className="form-grid"><label>Вид клип<select value={kind} onChange={(event) => setKind(event.target.value as Kind)}>{KINDS.map(([id, label]) => <option key={id} value={id}>{label}</option>)}</select></label>
          <label>Формат{kind === "visualizer" ? <select disabled><option>16:9 и 9:16 наведнъж</option></select> : <select value={aspect} onChange={(event) => setAspect(event.target.value as Aspect)}><option value="16x9">16:9 · YouTube</option><option value="9x16">9:16 · Shorts/TikTok/Reels</option></select>}</label></div>

        {kind === "lyrics" && <>
          <p>8–12 силуетни картини, думите на песента се появяват в такт (Atelier + Vork, във фонов режим).</p>
          <AtelierOffline clip={lyricsClip} />
          <label>Картини<select value={lyricsLocal ? "local" : "cloud"} onChange={(event) => setLyricsLocal(event.target.value === "local")}><option value="local">Локално (ComfyUI, безплатно)</option><option value="cloud">В облака (по-хубави, платено)</option></select></label>
          {!lyricsLocal && <label>Таван на разхода <span>${budget.toFixed(2)}</span><input className="slider" type="range" min="0.1" max={Math.max(5, budget)} step="0.05" value={budget} onChange={(event) => setBudget(Number(event.target.value))} /></label>}
          <DirectorNotes songId={songId} kind="lyrics" mode="stills" notes={notes} setNotes={setNotes} /></>}

        {kind === "visualizer" && <>
          <p>Анимиран фон, визуализация, която реагира на музиката, заглавие и по желание текст на екрана. Без AI и без разходи.</p>
          <div className="form-grid"><label>Стил<select value={vizStyle} onChange={(event) => setVizStyle(event.target.value)}><option value="spectrum">Спектър</option><option value="wave">Вълна</option><option value="pulse">Пулс (осцилоскоп)</option></select></label><label>Палитра<select value={vizPalette} onChange={(event) => setVizPalette(event.target.value)}><option value="neon">Неон</option><option value="sunset">Залез</option><option value="ocean">Океан</option><option value="mono">Монохром</option></select></label></div>
          <label className="checkline"><input type="checkbox" checked={vizLyrics} onChange={(event) => setVizLyrics(event.target.checked)} /> Текст на екрана (приблизителен тайминг)</label></>}

        {kind === "loop" && <>
          <p>Една AI сцена, повторена до края на песента без видим шев: краят ѝ плавно преминава в началото. {usesModal ? "Modal LTX · собствена видеокарта, месечен лимит." : videoCatalog.configured ? "Платено." : "Платено, изисква Novita ключ в Настройки."}</p>
          <label>Опиши сцената<textarea className="video-prompt" value={prompt} onChange={(event) => setPrompt(event.target.value)} maxLength={800} /></label>
          <div className="form-grid"><label>Модел{engines.status ? <ModelSelect task={engines.status.video} value={videoChoice} onChange={(id) => void chooseVideoModel(id)} /> : <select disabled><option>Зареждане…</option></select>}</label>
            <label>Дължина на сцената<select value={duration} onChange={(event) => setDuration(Number(event.target.value))}>{(usesModal ? [5, 8, 10] : durationOptions).map((value) => <option key={value} value={value}>{value} секунди</option>)}</select></label>
            {!usesModal && <label>Резолюция<select value={chosenResolution} onChange={(event) => setResolution(event.target.value)}>{chosenModel.resolutions.map((item) => <option key={item} value={item}>{item}</option>)}</select></label>}</div>
          <label className="checkline"><input type="checkbox" checked={loopLyrics} onChange={(event) => setLoopLyrics(event.target.checked)} /> Текст на екрана (в такт с пеенето)</label></>}

        {kind === "atelier" && <>
          <p>Atelier прави сценарий по куплетите и припевите, кадри с постоянни герои, монтаж в ритъма и текст на екрана — за цялата песен. Ако бюджетът не стига за AI видео, част от кадрите стават картинки с движение.</p>
          <AtelierOffline clip={atelierClip} />
          <label>Режим<select value={mode} onChange={(event) => setMode(event.target.value as typeof mode)}><option value="stills">Кадри с движение (най-евтино)</option><option value="mixed">Смесен: кадри + AI видео в припевите</option><option value="video">Само AI видео (най-скъпо)</option></select></label>
          {showClipModel && <label>AI видео <span>модел · доставчик · цена</span>{clipModels ? <select value={clipModel} onChange={(event) => setClipModel(event.target.value)}>{clipModels.length === 0 && <option value="">Няма видео модел с ключ в Atelier</option>}{clipModels.map((m) => <option key={`${m.provider}|${m.model}`} value={`${m.provider}|${m.model}`}>{m.label} · {m.usd_per_second == null ? "цена неизвестна" : `~$${(m.usd_per_second * 5).toFixed(2)} за 5 s`}</option>)}</select> : <select disabled><option>{clipModelsError || "Зареждам моделите…"}</option></select>}</label>}
          {showClipModel && clipModels?.find((m) => `${m.provider}|${m.model}` === clipModel)?.note && <p className="inline-notice">{clipModels.find((m) => `${m.provider}|${m.model}` === clipModel)?.note}</p>}
          {showSinging && <label>Пеещи кадри <span>движение на устата · цена за 5 s</span>{lipModels ? <select value={lipModel} onChange={(event) => { const id = event.target.value; setLipModel(id); if (id && singMode === "story") setSingMode("mixed"); }}><option value="">Без пеене</option>{lipModels.map((m) => <option key={m.id} value={m.id}>{m.name} · ~${m.example_5s_usd.toFixed(2)} за 5 s</option>)}</select> : <select disabled><option>{lipModels === null ? "Atelier не работи." : "Зареждам моделите…"}</option></select>}</label>}
          {showSinging && lipModel && <label>Колко пеене<select value={singMode} onChange={(event) => setSingMode(event.target.value as SingMode)}><option value="mixed">Смесено: пеене в част от редовете, останалото история</option><option value="singing">Само пеене: пеещ кадър на всеки изпят ред</option><option value="story">Само история: без пеещи кадри</option></select></label>}
          {showSinging && lipModel && <label>Певец <span>от библиотеката на Atelier</span><select value={singerId} onChange={(event) => setSingerId(event.target.value)}><option value="">Без постоянен певец</option>{singers.map((s) => <option key={s.id} value={s.id}>{s.name} · {s.voice === "male" ? "мъжки глас" : "женски глас"}{s.has_refs ? "" : " · без портрети"}</option>)}</select></label>}
          {showSinging && lipModel && singers.length === 0 && <p className="inline-notice">Няма певци: в Atelier → „Герои“ отбележи герой като певец/певица.</p>}
          <label className="checkline"><input type="checkbox" checked={localOnly} onChange={(event) => setLocalOnly(event.target.checked)} /> Само локално и безплатно (ComfyUI, без облак)</label>
          <label className="checkline"><input type="checkbox" checked={onScreen} onChange={(event) => setOnScreen(event.target.checked)} /> Текст на екрана</label>
          {!localOnly && <label>Таван на разхода <span>${budget.toFixed(2)}</span><input className="slider" type="range" min="0.1" max={Math.max(5, budget)} step="0.05" value={budget} onChange={(event) => setBudget(Number(event.target.value))} /></label>}
          <DirectorNotes songId={songId} kind="atelier" mode={mode} notes={notes} setNotes={setNotes} /></>}

        <button className="primary-button large" disabled={action.disabled} onClick={action.run}>{action.icon}{action.label}</button>
        {!apiOnline && <p className="inline-notice">Backend е офлайн.</p>}</>}
    </div>

    {kind === "lyrics" && <AtelierClipResult clip={lyricsClip} budget={budget} onRaiseBudget={(usd) => { setBudget(usd); void lyricsClip.estimate({ ...lyricsBody(), budget_usd: usd }); }} onGoLocal={() => setLyricsLocal(true)} />}
    {kind === "atelier" && <AtelierClipResult clip={atelierClip} budget={budget} onRaiseBudget={(usd) => { setBudget(usd); void atelierClip.estimate(atelierBody({ budget_usd: usd })); }} onGoLocal={() => setLocalOnly(true)} />}

    {kind === "visualizer" && <>{vizError && <p className="inline-notice error-text">{vizError}</p>}
      {vizJob && <div className="job-card">{ACTIVE.includes(vizJob.status) && <JobProgress progress={vizJob.progress} fallback="Рендерирам локално с FFmpeg…" />}{vizJob.status === "failed" && <p className="inline-notice error-text">{vizJob.error}</p>}
        {vizJob.status === "completed" && <><video className="generated-video" src={`/api/v1/media/${vizJob.id}/16x9`} controls /><div className="assembly-links"><a className="primary-button" href={`/api/v1/media/${vizJob.id}/16x9`} download>Изтегли 16:9 · YouTube</a><a className="primary-button" href={`/api/v1/media/${vizJob.id}/9x16`} download>Изтегли 9:16 · Shorts/TikTok/Reels</a>{vizJob.result?.lyrics_available && <a className="text-download" href={`/api/v1/media/${vizJob.id}/lyrics`} download>Текст · TXT</a>}</div><PublishPanel target={{ kind: "visualizer", jobId: vizJob.id }} /><div className="danger-row"><button className="secondary-button compact danger" onClick={() => void deleteVisualizer()}><Trash2 size={14} />Изтрий клипа</button></div></>}</div>}</>}

    {kind === "loop" && <>{error && <p className="inline-notice error-text" role="alert">{error}</p>}
      {job && <div className="job-card"><div className="job-head"><span className={`job-state ${job.status}`}>{job.status === "awaiting_confirmation" ? "Чака потвърждение" : job.status === "queued" ? "На опашка" : job.status === "running" ? "Генерира се" : job.status === "completed" ? "Готово" : "Неуспешно"}</span><strong>${job.quote_usd.toFixed(4)}</strong></div><p>{job.estimate_note || `${job.payload.video_model_name || "AI видео"} · ${job.payload.resolution || ""} · ${job.payload.duration}s`}</p>
        {job.status === "awaiting_confirmation" && <button className="primary-button large" disabled={busy} onClick={() => void confirmScene()}><ShieldCheck size={17} />Потвърди и генерирай за ${job.quote_usd.toFixed(4)}</button>}
        {job.status === "running" && <p className="inline-notice">Задача {job.provider_task_id || "изпратена"}. Статусът се обновява автоматично.</p>}
        {job.status === "failed" && <p className="inline-notice error-text">{job.error || "Генерацията не беше успешна."}</p>}
        {job.status === "completed" && (job.result?.video_urls?.length ? job.result.video_urls.map((url) => <video key={url} className="generated-video" src={url} controls />) : <p className="inline-notice">Видеото е завършено, но доставчикът не върна preview URL.</p>)}</div>}
      {videoReady && <div className="job-card assembly-card"><div className="job-head"><b>Сцената в цикъл с песента</b><span className="job-state">Локално · без допълнителна такса</span></div><p>Песен: {song?.payload.title || "—"} · {song?.payload.duration_seconds}s</p>
        {songReady && !mediaJob && <button className="primary-button large" disabled={busy || !ffmpeg?.ok} onClick={() => void composeLoop()}><Layers3 size={17} />Сглоби песен и видео</button>}
        {mediaJob && <><div className="job-head"><span className={`job-state ${mediaJob.status}`}>{ACTIVE.includes(mediaJob.status) ? "Обработва се локално" : mediaJob.status === "completed" ? "Монтажът е готов" : "Монтажът не завърши"}</span></div>
          {ACTIVE.includes(mediaJob.status) ? <p className="inline-notice">Повтарям сцената без шев до дължината на песента{loopLyrics ? ", слагам текста в такт" : ""} и създавам 16:9 и 9:16 версии. С текст първият път отнема няколко минути (отделям вокала, за да намеря кога се пее всеки ред).</p> : mediaJob.status === "failed" ? <><p className="inline-notice error-text">{mediaJob.error}</p><button className="primary-button" disabled={busy} onClick={() => void composeLoop()}>Опитай отново</button></> : <div className="assembly-links"><a className="primary-button" href={`/api/v1/media/${mediaJob.id}/16x9`} download>Изтегли 16:9 · 720p</a><a className="primary-button" href={`/api/v1/media/${mediaJob.id}/9x16`} download>Изтегли 9:16 · 720p</a>{mediaJob.result?.lyrics_available && <a className="text-download" href={`/api/v1/media/${mediaJob.id}/lyrics`} download>Изтегли текста · TXT</a>}</div>}
          {mediaJob.status === "completed" && <PublishPanel target={{ kind: "loop", jobId: mediaJob.id }} />}</>}</div>}</>}
    </div></section>;
}
