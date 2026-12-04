import { useEffect, useState } from "react";
import { JobProgress, type Progress } from "./JobProgress";
import { DEFAULT_MIX, StyleMixControls, type StyleMixValue, blendBpm, fallbackVocalTags, useStyleMix, withVoices } from "./StyleMix";
import { SONG_LANGUAGES, type SongLanguage, duetLanguageFields } from "./languages";
import { ArrowLeft, ArrowRight, Check, Clapperboard, Download, FolderOpen, Mic, Music2, Pencil, RefreshCw, Sparkles, Trash2, Wand2 } from "lucide-react";

type Genre = { id: string; label: string; caption: string; bpm: [number, number]; mood: string };
type Voice = { id: string; name: string };
type TextAi = { ready: boolean; local: { running: boolean; enabled: boolean; model: string; models: string[]; suggested: string | null }; cloud_configured: boolean };
type Job = { id: string; kind: string; status: string; quote_usd: number; progress?: Progress; error?: string | null; payload: { title?: string; duration_seconds?: number }; result?: { files?: Record<string, string>; library_dir?: string; formats?: string[] } | null };

const QUICK_GENRES = ["pop", "balkan", "folk", "rock", "hiphop", "dance"];
const LENGTHS = [{ id: 60, label: "Кратка", hint: "~1 мин." }, { id: 150, label: "Песен", hint: "~2:30 мин." }, { id: 210, label: "Дълга", hint: "~3:30 мин." }];
const STEPS = ["Идея", "Текст", "Глас", "Създаване", "Клип"];
const ACTIVE = ["queued", "running", "mastering", "awaiting_confirmation"];

async function api<T>(url: string, init?: RequestInit): Promise<T> {
  const response = await fetch(url, init);
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    const detail = (data as { detail?: unknown }).detail;
    const message = typeof detail === "string" ? detail : (detail as { message?: string } | undefined)?.message;
    throw new Error(message || "Нещо не се получи. Опитай пак.");
  }
  return data as T;
}
const post = <T,>(url: string, body?: unknown) => api<T>(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: body === undefined ? undefined : JSON.stringify(body) });

export function FastMode({ apiOnline, onOpenStudio }: { apiOnline: boolean; onOpenStudio: () => void }) {
  const [step, setStep] = useState(0);
  const [genres, setGenres] = useState<Genre[]>([]);
  const [story, setStory] = useState("");
  const [genreId, setGenreId] = useState("pop");
  const [language, setLanguage] = useState<SongLanguage>("bg");
  const [duetLanguage, setDuetLanguage] = useState<SongLanguage | "">("");
  const [title, setTitle] = useState("");
  const [lyrics, setLyrics] = useState("");
  const [aiLyrics, setAiLyrics] = useState("");
  const [style, setStyle] = useState("");
  const [textAi, setTextAi] = useState<TextAi | null>(null);
  const [voices, setVoices] = useState<Voice[]>([]);
  const [singer, setSinger] = useState("male");
  const [length, setLength] = useState(150);
  const [song, setSong] = useState<Job | null>(null);
  const [voiceJob, setVoiceJob] = useState<Job | null>(null);
  const [clip, setClip] = useState<Job | null>(null);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [note, setNote] = useState("");

  useEffect(() => {
    void api<{ genres: Genre[] }>("/api/v1/music/genres").then((d) => setGenres(d.genres)).catch(() => undefined);
    void api<TextAi>("/api/v1/text-ai/status").then(setTextAi).catch(() => undefined);
    void api<{ voices: Voice[]; engine: { installed: boolean } }>("/api/v1/voices").then((d) => setVoices(d.engine.installed ? d.voices : [])).catch(() => undefined);
  }, []);

  const [mix, setMix] = useState<StyleMixValue>(DEFAULT_MIX);
  const blend = useStyleMix(genreId, mix);
  const genre = genres.find((g) => g.id === genreId);
  const finalJob = voiceJob || song;
  const styleText = blend?.caption || genre?.caption || "";
  const moodText = blend?.mood || genre?.mood || "";

  function changeMix(next: StyleMixValue) {
    // A duet or choir changes how the text is split: an AI draft is dropped (the writer redoes it),
    // but a text the person typed or edited is never thrown away.
    if (next.duet !== mix.duet || next.choir !== mix.choir) {
      if (lyrics.trim() && lyrics === aiLyrics) setLyrics("");
      else if (lyrics.trim()) setNote(next.duet ? "Текстът ти е запазен. За дует отбележи частите, напр. [Verse 1 - male], [Verse 2 - female], [Chorus - duet]." : "Текстът ти е запазен; хорът и гласовете се задават в стила на песента.");
    }
    if (next.duet) setSinger("male");
    if (!next.duet) setDuetLanguage("");
    // The writer's style text was made for the old mix: drop it so the song uses the mix shown on screen.
    if (next.second !== mix.second || next.share !== mix.share) setStyle("");
    setMix(next);
  }

  function chooseGenre(id: string) {
    setGenreId(id); setStyle("");
    if (mix.second === id) setMix({ ...mix, second: "", share: DEFAULT_MIX.share });
  }

  // Poll whichever job is running.
  useEffect(() => {
    const running = [song, voiceJob, clip].find((job) => job && ["queued", "running", "mastering"].includes(job.status));
    if (!running) return;
    const timer = window.setTimeout(async () => {
      try {
        const next = await api<Job>(`/api/v1/jobs/${running.id}`);
        if (running === clip) setClip(next); else if (running === voiceJob) setVoiceJob(next); else setSong(next);
      } catch { /* next poll */ }
    }, 3000);
    return () => window.clearTimeout(timer);
  }, [song, voiceJob, clip]);

  // When the AI song is ready and "my voice" was chosen, re-sing it automatically.
  useEffect(() => {
    if (song?.status !== "completed" || voiceJob || !singer.startsWith("voice:")) return;
    void post<Job>("/api/v1/music/voice-swap", { song_job_id: song.id, voice_id: singer.slice(6), quality: "balanced" })
      .then(setVoiceJob).catch((caught) => setError(caught instanceof Error ? caught.message : String(caught)));
  }, [song, voiceJob, singer]);

  async function writeLyrics() {
    setBusy("lyrics"); setError(""); setNote("");
    try {
      const data = await post<{ lyrics: string; title?: string; style?: string; provider: string; model: string; warnings: string[] }>("/api/v1/music/lyrics", {
        prompt: styleText.trim() || "song", story, genre: genre?.label || "", mood: moodText, language, duration_seconds: length,
        ...duetLanguageFields(mix.duet, duetLanguage), choir: mix.choir,
      });
      setLyrics(data.lyrics); setAiLyrics(data.lyrics);
      if (data.title && !title.trim()) setTitle(data.title);
      setStyle(data.style || "");
      setNote(`${data.warnings?.length ? `⚠ ${data.warnings.join(" ")} ` : ""}Написан от ${data.provider === "ollama" ? `локалния модел ${data.model} (безплатно)` : `${data.provider} · ${data.model}`}. Можеш да го промениш свободно.`);
    } catch (caught) { setError(caught instanceof Error ? caught.message : String(caught)); }
    finally { setBusy(""); }
  }

  async function useLocalAi() {
    setBusy("ai"); setError("");
    try { setTextAi(await post<TextAi>("/api/v1/text-ai/local")); }
    catch (caught) { setError(caught instanceof Error ? caught.message : String(caught)); }
    finally { setBusy(""); }
  }

  async function createSong() {
    setBusy("song"); setError(""); setSong(null); setVoiceJob(null); setClip(null);
    const vocal = singer === "female" ? "female lead vocal" : "male lead vocal";
    const mixVoices = blend?.vocal_tags ?? fallbackVocalTags(mix.duet, mix.choir);
    const voiceTags = mix.duet ? mixVoices : [vocal, ...mixVoices];
    const bpm = mix.second ? blendBpm(blend) : null;
    try {
      const quote = await post<Job>("/api/v1/jobs/song/quote", {
        title: title.trim() || story.split(/[.!?\n]/)[0].split(/\s+/).slice(0, 5).join(" "), prompt: withVoices(style || styleText || "song", voiceTags, mix.duet), genre: genre?.label || "",
        mood: moodText, language, ...duetLanguageFields(mix.duet, duetLanguage), duration_seconds: length, lyrics, instrumental: false, master_preset: "streaming", ...(bpm ? { bpm } : {}),
      });
      if (quote.quote_usd > 0) { setSong(quote); setStep(3); return; }  // paid engine: show the price and wait for a click
      setSong(await post<Job>(`/api/v1/jobs/${quote.id}/confirm`));
      setStep(3);
    } catch (caught) { setError(caught instanceof Error ? caught.message : String(caught)); }
    finally { setBusy(""); }
  }

  async function confirmPaid() {
    if (!song) return;
    setBusy("song");
    try { setSong(await post<Job>(`/api/v1/jobs/${song.id}/confirm`)); }
    catch (caught) { setError(caught instanceof Error ? caught.message : String(caught)); }
    finally { setBusy(""); }
  }

  async function makeClip(style: string) {
    if (!finalJob) return;
    setBusy("clip"); setError("");
    try { setClip(await post<Job>("/api/v1/media/visualizer", { song_job_id: finalJob.id, style, palette: "sunset", show_lyrics: true })); }
    catch (caught) { setError(caught instanceof Error ? caught.message : String(caught)); }
    finally { setBusy(""); }
  }

  async function deleteCurrent() {
    const target = finalJob;
    if (!target || !window.confirm("Да изтрия ли тази песен и папката ѝ в Музика\\MeloForge? Това не може да се върне.")) return;
    const response = await fetch(`/api/v1/jobs/${target.id}/delete?library_copy=true`, { method: "POST" });
    if (!response.ok) { setError("Песента не беше изтрита."); return; }
    if (voiceJob && song && target.id === voiceJob.id) setVoiceJob(null); else { setSong(null); setVoiceJob(null); }
    setClip(null); setStep(2); setNote("Песента е изтрита. Текстът е запазен — можеш да създадеш нова.");
  }

  function openFolder() {
    if (finalJob) void fetch(`/api/v1/library/open?job_id=${finalJob.id}`, { method: "POST" });
  }

  const songDone = finalJob?.status === "completed" && (!singer.startsWith("voice:") || Boolean(voiceJob));
  const working = [song, voiceJob].some((job) => job && ["queued", "running", "mastering"].includes(job.status)) || (singer.startsWith("voice:") && song?.status === "completed" && !voiceJob);
  const failed = [song, voiceJob].find((job) => job?.status === "failed");
  const canNext = [story.trim().length >= 5, lyrics.trim().length >= 20, true, Boolean(songDone), false][step];

  return <section className="fast-mode">
    <div className="fast-steps">{STEPS.map((label, index) => <button key={label} className={index === step ? "active" : index < step ? "done" : ""} disabled={index > step} onClick={() => setStep(index)}><span>{index < step ? <Check size={13} /> : index + 1}</span>{label}</button>)}</div>
    <div className="panel fast-card">
      {!apiOnline && <p className="inline-notice error-text">Приложението още стартира. Изчакай няколко секунди.</p>}

      {step === 0 && <>
        <h2>За какво да е песента?</h2>
        <p className="fast-hint">Напиши с няколко изречения: за кого е, какъв е поводът, какво да се случва в нея, имена и места. Може и кой я пее или представя.</p>
        <textarea className="fast-story" value={story} maxLength={1500} onChange={(event) => setStory(event.target.value)} placeholder="Например: Песен за рождения ден на баба Пенка от Враца. Тя прави най-хубавата баница и обича да танцува хоро. Пее я внукът ѝ Ники." />
        <p className="fast-label">Стил</p>
        <div className="chip-row">{QUICK_GENRES.map((id) => genres.find((g) => g.id === id)).filter(Boolean).map((g) => <button key={g!.id} className={genreId === g!.id ? "chip active" : "chip"} onClick={() => chooseGenre(g!.id)}>{g!.label}</button>)}
          <select className="chip-select" value={QUICK_GENRES.includes(genreId) ? "" : genreId} onChange={(event) => event.target.value && chooseGenre(event.target.value)}><option value="">Друг стил…</option>{genres.filter((g) => !QUICK_GENRES.includes(g.id)).map((g) => <option key={g.id} value={g.id}>{g.label}</option>)}</select></div>
        <StyleMixControls key={genreId} genres={genres} main={genreId} value={mix} onChange={changeMix} />
        {(mix.second || mix.duet || mix.choir !== "none") && styleText && <p className="style-mix-hint">Звучене: {styleText}</p>}
        <p className="fast-label">Дължина</p>
        <div className="chip-row">{LENGTHS.map((item) => <button key={item.id} className={length === item.id ? "chip active" : "chip"} onClick={() => { setLength(item.id); setLyrics(""); }}>{item.label} <small>{item.hint}</small></button>)}</div>
        <p className="fast-label">Език</p>
        <div className="chip-row">{SONG_LANGUAGES.map((item) => <button key={item.id} className={language === item.id ? "chip active" : "chip"} onClick={() => { setLanguage(item.id); if (duetLanguage === item.id) setDuetLanguage(""); setLyrics(""); }}>{item.label}</button>)}</div>
        {mix.duet && <>
          <p className="fast-label">Женският глас пее на <span>мъжкият и припевът са на езика отгоре</span></p>
          <div className="chip-row"><button className={duetLanguage === "" ? "chip active" : "chip"} onClick={() => { setDuetLanguage(""); setLyrics(""); }}>Същия език</button>{SONG_LANGUAGES.filter((item) => item.id !== language).map((item) => <button key={item.id} className={duetLanguage === item.id ? "chip active" : "chip"} onClick={() => { setDuetLanguage(item.id); setLyrics(""); }}>{item.label}</button>)}</div>
        </>}
      </>}

      {step === 1 && <>
        <h2>Текстът на песента</h2>
        {textAi && !textAi.ready ? <div className="fast-callout">
          <b>Няма свързан AI за писане на текстове.</b>
          {textAi.local.running ? <p>На компютъра има Ollama с модел {textAi.local.suggested || textAi.local.models[0]}. Ползвай го безплатно — или добави облачен ключ (OpenRouter, под 1 цент на текст, по-добър български) от Resource Manager.</p>
            : <p>Стартирай Ollama (безплатно, локално) или добави облачен ключ в Resource Manager. Можеш и сам да напишеш текста отдолу.</p>}
          {textAi.local.running && <button className="primary-button" disabled={busy === "ai"} onClick={() => void useLocalAi()}><Sparkles size={15} />Ползвай локалния модел</button>}
        </div> : !lyrics && <p className="fast-hint">AI ще напише текст по твоята идея. Ще можеш да го промениш, преди да стане песен.</p>}
        <div className="fast-actions"><button className="primary-button" disabled={Boolean(busy) || (textAi !== null && !textAi.ready)} onClick={() => void writeLyrics()}>{busy === "lyrics" ? <><RefreshCw size={15} className="spin" />Пиша… (до минута)</> : lyrics ? <><RefreshCw size={15} />Напиши друг вариант</> : <><Wand2 size={15} />Напиши текста</>}</button></div>
        <label className="fast-label">Заглавие <span>по желание</span><input value={title} maxLength={120} onChange={(event) => setTitle(event.target.value)} placeholder="Ще го измисля сам или остави празно" /></label>
        <textarea className="fast-lyrics" value={lyrics} onChange={(event) => setLyrics(event.target.value)} placeholder={"[Verse 1]\nПърви куплет…\n\n[Chorus]\nПрипев…"} />
        {note && <p className="inline-notice">{note}</p>}
      </>}

      {step === 2 && <>
        <h2>Кой да я изпее?</h2>
        {mix.duet ? <div className="fast-callout"><b>Дует: мъжки и женски AI глас{mix.choir !== "none" ? ", с хор" : ""}.</b><p>Куплетите са разделени между двата гласа, припевът е общ. Махни отметката „Дует“ на първата стъпка, за да избереш един глас.</p></div> : <div className="choice-grid">
          <button className={singer === "male" ? "choice active" : "choice"} onClick={() => setSinger("male")}><Music2 size={20} /><b>Мъжки AI глас</b><small>ACE-Step</small></button>
          <button className={singer === "female" ? "choice active" : "choice"} onClick={() => setSinger("female")}><Music2 size={20} /><b>Женски AI глас</b><small>ACE-Step</small></button>
          {voices.map((voice) => <button key={voice.id} className={singer === `voice:${voice.id}` ? "choice active" : "choice"} onClick={() => setSinger(`voice:${voice.id}`)}><Mic size={20} /><b>{voice.name}</b><small>клониран глас · +5–10 мин.</small></button>)}
        </div>}
        {!mix.duet && voices.length === 0 && <p className="fast-hint">Искаш песента с твоя глас? Запиши го веднъж в Music Studio → „Изпей с моя глас“ и ще се появи тук.</p>}
      </>}

      {step === 3 && <>
        <h2>{songDone ? "Песента е готова" : failed ? "Нещо се обърка" : "Създавам песента…"}</h2>
        {song?.status === "awaiting_confirmation" && song.quote_usd > 0 && <div className="fast-callout"><b>Тази генерация струва ${song.quote_usd.toFixed(2)}.</b><button className="primary-button" disabled={busy === "song"} onClick={() => void confirmPaid()}>Потвърди и създай</button></div>}
        {working && <><JobProgress progress={(voiceJob || song)?.progress} fallback={voiceJob ? "Пея песента с избрания глас…" : "ACE-Step композира и пее…"} /><p className="fast-hint">{voiceJob ? "Пея песента с избрания глас." : "ACE-Step композира и пее."} Можеш да оставиш прозореца отворен.</p></>}
        {failed && <p className="inline-notice error-text">{failed.error || "Генерацията не успя."}</p>}
        {songDone && finalJob?.result?.files?.mp3 && <>
          <audio className="generated-audio" controls src={finalJob.result.files.mp3} />
          <div className="fast-actions"><button className="secondary-button" onClick={openFolder}><FolderOpen size={15} />Отвори папката</button><a className="secondary-button" href={finalJob.result.files.mp3} download><Download size={15} />Изтегли MP3</a></div>
          <p className="fast-hint">Песента е записана и в Музика\MeloForge.</p>
          <h2 className="fast-sub">Искаш промяна?</h2>
          <div className="choice-grid">
            <button className="choice" onClick={() => { setStep(1); setNote("Промени думите отдолу и натисни „Напред“ → „Създай песента“. Ще се създаде нова версия; тази остава."); }}><Pencil size={20} /><b>Промени думите</b><small>ръчна редакция на текста и нова версия</small></button>
            <button className="choice" onClick={() => setStep(2)}><Music2 size={20} /><b>Друг глас или дължина</b><small>същия текст, нова версия</small></button>
            <button className="choice" onClick={() => void deleteCurrent()}><Trash2 size={20} /><b>Изтрий тази песен</b><small>и папката ѝ в Музика\MeloForge</small></button>
          </div>
        </>}
      </>}

      {step === 4 && <>
        <h2>Искаш ли видео към песента?</h2>
        <div className="choice-grid">
          <button className="choice" disabled={Boolean(busy) || Boolean(clip && ACTIVE.includes(clip.status))} onClick={() => void makeClip("spectrum")}><Clapperboard size={20} /><b>Безплатен клип</b><small>визуализация + текст · ~2 мин. на минута</small></button>
          <button className="choice" onClick={onOpenStudio}><Clapperboard size={20} /><b>Клип с картини</b><small>през Atelier · в Music Studio</small></button>
          <button className="choice" onClick={() => { setStep(0); setStory(""); setLyrics(""); setTitle(""); setSong(null); setVoiceJob(null); setClip(null); }}><Check size={20} /><b>Готово, нова песен</b><small>започни отначало</small></button>
        </div>
        {clip && ["queued", "running"].includes(clip.status) && <JobProgress progress={clip.progress} fallback="Рендерирам клипа 16:9 и 9:16…" />}
        {clip?.status === "failed" && <p className="inline-notice error-text">{clip.error}</p>}
        {clip?.status === "completed" && <><video className="generated-video" controls src={`/api/v1/media/${clip.id}/16x9`} /><div className="fast-actions"><a className="secondary-button" href={`/api/v1/media/${clip.id}/16x9`} download><Download size={15} />16:9 (YouTube)</a><a className="secondary-button" href={`/api/v1/media/${clip.id}/9x16`} download><Download size={15} />9:16 (Shorts/TikTok)</a><button className="secondary-button" onClick={openFolder}><FolderOpen size={15} />Отвори папката</button></div></>}
      </>}

      {error && <p className="inline-notice error-text" role="alert">{error}</p>}
      <div className="fast-nav">
        <button className="secondary-button" disabled={step === 0 || working} onClick={() => setStep(step - 1)}><ArrowLeft size={15} />Назад</button>
        {step === 2 ? <button className="primary-button large" disabled={!apiOnline || Boolean(busy) || lyrics.trim().length < 20} onClick={() => void createSong()}><Sparkles size={16} />{busy === "song" ? "Стартирам…" : "Създай песента"}</button>
          : step < 4 && <button className="primary-button large" disabled={!canNext} onClick={() => { setError(""); setStep(step + 1); if (step === 0 && !lyrics && textAi?.ready) void writeLyrics(); }}>Напред<ArrowRight size={15} /></button>}
      </div>
    </div>
  </section>;
}
