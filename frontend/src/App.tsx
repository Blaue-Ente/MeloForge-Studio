import { useEffect, useState, type ReactNode } from "react";
import { VoiceStudio } from "./VoiceStudio";
import { FastMode } from "./FastMode";
import { JobProgress, type Progress } from "./JobProgress";
import { AtelierClip } from "./AtelierClip";
import { Pencil, Trash2, Zap } from "lucide-react";
import { Activity, AlertCircle, AudioLines, CheckCircle2, Cloud, Cpu, Gauge, HardDrive, Layers3, Play, RefreshCw, ShieldCheck, SlidersHorizontal, Sparkles, Video, WandSparkles } from "lucide-react";

type View = "fast" | "control" | "music" | "video";
type Mode = "local_first" | "hybrid" | "cloud_quality";
type Provider = { id: string; name: string; description: string; configured: boolean; model: string | null; pricing_configured: boolean; input_usd_per_1m?: number; output_usd_per_1m?: number; video_cost_per_second_usd?: number | null; video_model?: string | null; kind: "local" | "cloud"; ready?: boolean };
type CatalogModel = { id: string; group: string; label: string; input_usd_per_1m: number; output_usd_per_1m: number; usd_per_lyrics: number };
type VideoModel = { id: string; name: string; resolutions: string[]; min_seconds: number; max_seconds: number };
type VideoCatalog = { models: VideoModel[]; default: string; max_seconds: number; configured: boolean };
const FALLBACK_VIDEO: VideoCatalog = { models: [{ id: "MiniMax-H3", name: "MiniMax H3", resolutions: ["768P", "2K"], min_seconds: 4, max_seconds: 15 }], default: "MiniMax-H3", max_seconds: 8, configured: false };
function useVideoModels(): VideoCatalog {
  const [catalog, setCatalog] = useState<VideoCatalog>(FALLBACK_VIDEO);
  useEffect(() => { void fetch("/api/v1/providers/novita/video-models").then((r) => r.ok ? r.json() : FALLBACK_VIDEO).then((d: VideoCatalog) => setCatalog(d.models?.length ? d : FALLBACK_VIDEO)).catch(() => undefined); }, []);
  return catalog;
}
const NO_MODELS: CatalogModel[] = []; // stable reference, so effects keyed on the catalog don't loop
type Resources = { ram_total_gb: number; ram_available_gb: number; gpu: { detected: boolean; vram_total_gb: number | null; vram_available_gb: number | null } };
type Check = { id: string; label: string; ok: boolean; detail: string };
type SongJob = { id: string; kind: string; status: string; quote_usd: number; progress?: Progress; payload: { title: string; prompt: string; genre: string; mood: string; language: string; duration_seconds: number; lyrics: string; master_preset?: string; instrumental?: boolean; mode?: string }; provider_task_id?: string | null; result?: { audio_url?: string; lyrics?: string; metadata?: Record<string, unknown>; files?: Record<string, string>; mastering?: unknown } | null; warnings?: string[]; error?: string | null; estimate_note?: string; max_cost_usd?: number };
type VideoJob = { id: string; kind: string; status: string; quote_usd: number; payload: { prompt: string; duration: number; size: string; resolution?: string; video_model_name?: string }; provider_task_id?: string | null; result?: { video_urls?: string[] } | null; error?: string | null; estimate_note?: string; max_cost_usd?: number };
type MediaJob = { id: string; kind: string; status: string; progress?: Progress; payload: { song_job_id: string; video_job_id: string }; result?: { formats?: string[]; duration_seconds?: number; lyrics_available?: boolean } | null; error?: string | null };

const fallback: Provider[] = [
  { id: "ollama", name: "Ollama", description: "Local LLM", configured: false, model: null, pricing_configured: true, kind: "local" },
  { id: "openrouter", name: "OpenRouter", description: "LLM routing", configured: false, model: null, pricing_configured: false, kind: "cloud" },
  { id: "novita", name: "Novita", description: "LLM and video API", configured: false, model: null, pricing_configured: false, kind: "cloud" },
  { id: "nvidia", name: "NVIDIA", description: "NVIDIA NIM", configured: false, model: null, pricing_configured: false, kind: "cloud" },
  { id: "huggingface", name: "Hugging Face", description: "Inference Providers", configured: false, model: null, pricing_configured: false, kind: "cloud" },
];

export default function App() {
  const [view, setView] = useState<View>(() => (window.localStorage.getItem("meloforge.view") as View) || "fast"); const [providers, setProviders] = useState(fallback); const [resources, setResources] = useState<Resources | null>(null); const [checks, setChecks] = useState<Check[]>([]);
  const [mode, setMode] = useState<Mode>("hybrid"); const [budget, setBudget] = useState(2); const [fallbackAllowed, setFallbackAllowed] = useState(true); const [loading, setLoading] = useState(false); const [saving, setSaving] = useState(false); const [api, setApi] = useState<"loading" | "online" | "offline">("loading"); const [notice, setNotice] = useState("");
  function go(next: View) { setView(next); window.localStorage.setItem("meloforge.view", next); }
  async function refresh() { setLoading(true); try { const [p, r, d, m] = await Promise.all([fetch("/api/v1/providers"), fetch("/api/v1/resources"), fetch("/api/v1/diagnostics"), fetch("/api/v1/music/readiness")]); if (!p.ok || !r.ok || !d.ok) throw new Error("offline"); const [pd, rd, dd, md] = await Promise.all([p.json(), r.json(), d.json(), m.ok ? m.json() : Promise.resolve({ ready: false, reason: "Проверка е недостъпна." })]); setProviders(pd.providers); setMode(pd.default_mode); setBudget(pd.max_task_budget_usd); setFallbackAllowed(pd.allow_cloud_fallback); setResources(rd); setChecks([...dd.checks, { id: "ace_step", label: "ACE-Step music engine", ok: Boolean(md.ready), detail: md.ready ? `Модел ${md.model} е зареден` : (md.reason || "Не е готов") }]); setApi("online"); } catch { setApi("offline"); setResources(null); setProviders(fallback); setChecks([]); } finally { setLoading(false); } }
  async function savePreferences() { setSaving(true); setNotice(""); try { const response = await fetch("/api/v1/settings", { method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ default_mode: mode, max_task_budget_usd: budget, allow_cloud_fallback: fallbackAllowed }) }); if (!response.ok) throw new Error("save failed"); const data = await response.json(); setMode(data.default_mode); setBudget(data.max_task_budget_usd); setFallbackAllowed(data.allow_cloud_fallback); setNotice("Настройките са запазени локално. API ключове не се записват тук."); } catch { setNotice("Настройките не бяха записани. Провери дали backend работи."); } finally { setSaving(false); } }
  useEffect(() => { void refresh(); }, []);
  const configured = providers.filter((p) => p.configured).length; const cloudCount = providers.filter((p) => p.kind === "cloud" && p.configured).length;
  return <div className="shell"><aside className="sidebar"><div className="brand"><div className="brand-icon"><AudioLines /></div><div><b>MeloForge</b><small>STUDIO</small></div></div><p className="side-label">РЕЖИМ</p><nav><Nav active={view === "fast"} icon={<Zap size={17} />} label="Бърз режим" onClick={() => go("fast")} /><Nav active={view === "music"} icon={<AudioLines size={17} />} label="Music Studio (пълен)" onClick={() => go("music")} /><Nav active={view === "video"} icon={<Video size={17} />} label="Музикален клип" onClick={() => go("video")} /><Nav active={view === "control"} icon={<Layers3 size={17} />} label="Настройки и AI модели" onClick={() => go("control")} /></nav><div className="side-note"><ShieldCheck size={16} /> Ключовете остават локално</div></aside><main><header><div><small className="eyebrow">MELOFORGE / {view === "fast" ? "БЪРЗ РЕЖИМ" : view === "control" ? "НАСТРОЙКИ" : view === "music" ? "MUSIC STUDIO" : "КЛИП"}</small><h1>{view === "fast" ? "Песен в 5 стъпки" : view === "control" ? "Настройки и AI модели" : view === "music" ? "Music Studio" : "Музикален клип"}</h1></div><div className="actions"><span className={`api ${api}`}><i />{api === "online" ? "API свързан" : api === "offline" ? "API недостъпен" : "Проверка…"}</span><button className="refresh" onClick={() => void refresh()} disabled={loading} aria-label="Обнови"><RefreshCw size={17} /></button></div></header>{view === "fast" && <FastMode apiOnline={api === "online"} onOpenStudio={() => go("music")} />}{view === "control" && <ControlCenter resources={resources} providers={providers} checks={checks} configured={configured} cloudCount={cloudCount} mode={mode} setMode={setMode} budget={budget} setBudget={setBudget} fallbackAllowed={fallbackAllowed} setFallbackAllowed={setFallbackAllowed} savePreferences={() => void savePreferences()} saving={saving} notice={notice} loading={loading} refreshProviders={() => void refresh()} />}{view === "music" && <MusicStudio apiOnline={api === "online"} />}{view === "video" && <VideoStudio apiOnline={api === "online"} checks={checks} />}<footer>MELOFORGE STUDIO <span>Adaptive local + cloud AI architecture</span><span>v0.4.0</span></footer></main></div>;
}

function ControlCenter({ resources, providers, checks, configured, cloudCount, mode, setMode, budget, setBudget, fallbackAllowed, setFallbackAllowed, savePreferences, saving, notice, loading, refreshProviders }: { resources: Resources | null; providers: Provider[]; checks: Check[]; configured: number; cloudCount: number; mode: Mode; setMode: (value: Mode) => void; budget: number; setBudget: (value: number) => void; fallbackAllowed: boolean; setFallbackAllowed: (value: boolean) => void; savePreferences: () => void; saving: boolean; notice: string; loading: boolean; refreshProviders: () => void }) {
  return <><section className="hero"><div><small className="eyebrow">ADAPTIVE AI PIPELINE</small><h2>Качествен резултат.<br /><span>Контролирана цена.</span></h2><p>Локалните задачи използват RAM и GPU; тежките генерации преминават към облак само при наличен модел, цена и бюджет.</p></div><div className="hero-art"><div className="ring" /><div className="core"><Sparkles size={29} /></div></div></section><div className="section-head"><div><small className="eyebrow">LIVE OVERVIEW</small><h3>Състояние на системата</h3></div><span>{loading ? "Обновяване…" : "Проверено при отваряне"}</span></div><section className="metrics"><Metric icon={<Cpu />} label="GPU" value={resources?.gpu.detected ? `${resources.gpu.vram_total_gb} GB` : "Не е открита"} detail={resources?.gpu.detected ? `${resources.gpu.vram_available_gb} GB свободни` : "Изисква nvidia-smi"} /><Metric icon={<HardDrive />} label="RAM" value={resources ? `${resources.ram_total_gb} GB` : "—"} detail={resources ? `${resources.ram_available_gb} GB свободни` : "Няма данни"} /><Metric icon={<Activity />} label="Доставчици" value={`${configured} / ${providers.length}`} detail={`${cloudCount} облачни конфигурирани`} /><Metric icon={<Gauge />} label="Лимит на задача" value={`$${budget.toFixed(2)}`} detail="Таван за една задача" /></section><section className="columns"><div className="panel"><div className="panel-head"><div><small className="eyebrow">ROUTING POLICY</small><h3>Стратегия за генериране</h3></div><SlidersHorizontal /></div><div className="modes">{([ ["local_first", "Local First", "Локално първо; облак само при разрешен fallback"], ["hybrid", "Smart Hybrid", "Локално за леки задачи, облак за тежките"], ["cloud_quality", "Cloud Quality", "Предпочитан облачен модел с бюджетен контрол"] ] as const).map(([id, title, sub]) => <button key={id} className={`mode ${mode === id ? "selected" : ""}`} onClick={() => setMode(id)}><span className="radio" /><span><b>{title}{id === "hybrid" && <i>Recommended</i>}</b><small>{sub}</small></span></button>)}</div><div className="budget-head"><div><b>Максимална цена за задача</b><small>Генерацията се блокира над тази сума</small></div><strong>${budget.toFixed(2)}</strong></div><input className="slider" aria-label="Максимална цена" type="range" min="0.1" max="20" step="0.1" value={budget} onChange={(e) => setBudget(Number(e.target.value))} /><div className="range-labels"><span>$0.10</span><span>$20.00</span></div><label className="checkline"><input type="checkbox" checked={fallbackAllowed} onChange={(e) => setFallbackAllowed(e.target.checked)} /> Разреши cloud fallback при недостъпен локален модел</label><button className="primary-button" disabled={saving} onClick={savePreferences}>{saving ? "Запазване…" : "Запази настройките"}</button>{notice && <p className="inline-notice">{notice}</p>}</div><div className="panel"><div className="panel-head"><div><small className="eyebrow">MODEL CONNECTORS</small><h3>AI доставчици</h3></div><span className="count">{configured} активни</span></div><div className="providers">{providers.map((p) => <ProviderRow key={p.id} p={p} />)}</div><ProviderConnector providers={providers} onSaved={refreshProviders} /><RoutingChoices providers={providers} /><ModalBudget /><p className="hint">Ключът се предава локално и се шифрова с Windows DPAPI за текущия профил. Не се записва във файловете на проекта.</p></div></section><section className="panel diagnostics"><div className="panel-head"><div><small className="eyebrow">SAFE PRE-FLIGHT</small><h3>Диагностика и готовност</h3></div><span className="count">{checks.filter((check) => check.ok).length} / {checks.length || 5} готови</span></div><div className="check-grid">{checks.length ? checks.map((check) => <div className="check" key={check.id}>{check.ok ? <CheckCircle2 /> : <AlertCircle />}<span><b>{check.label}</b><small>{check.detail}</small></span></div>) : <p className="hint">Стартирай backend, за да видиш диагностика.</p>}</div></section><section className="panel roadmap"><div className="panel-head"><div><small className="eyebrow">PIPELINE ROADMAP</small><h3>Състояние на модулите</h3></div></div><div className="roadmaps"><Roadmap icon={<AudioLines />} title="Song Builder" sub="ACE-Step + текст + аудио" status="Свързва се" /><Roadmap icon={<Video />} title="AI Music Video" sub="Novita MiniMax H3 · оферта + потвърждение" status="Адаптер готов" /><Roadmap icon={<Layers3 />} title="Media Composer" sub="FFmpeg монтаж към цялата песен" status="Локален монтаж" /></div></section></>;
}

type BudgetStatus = { month: string; limit_usd: number; spent_usd: number; remaining_usd: number; by_server: Record<string, number> };
function ModalBudget() {
  const [status, setStatus] = useState<BudgetStatus | null>(null); const [outside, setOutside] = useState(""); const [notice, setNotice] = useState("");
  const load = () => fetch("/api/v1/modal/budget").then((r) => r.ok ? r.json() : null).then(setStatus).catch(() => undefined);
  useEffect(() => { void load(); }, []);
  async function saveOutside() { const response = await fetch(`/api/v1/modal/budget/outside?usd=${Number(outside) || 0}`, { method: "POST" }); if (response.ok) { setStatus(await response.json()); setNotice("Записано."); setOutside(""); } else setNotice("Не се записа."); }
  if (!status) return null;
  const pct = Math.min(100, Math.round((status.spent_usd / Math.max(0.01, status.limit_usd)) * 100));
  return <div className="provider-connect"><div className="connect-heading"><b>Modal · месечен лимит</b><small>{status.month} · обща за MeloForge и Atelier на този компютър</small></div><p className={`inline-notice ${pct >= 90 ? "error-text" : ""}`}>Изразходвани ~${status.spent_usd.toFixed(2)} от ${status.limit_usd.toFixed(2)} ({pct}%) · остават ~${status.remaining_usd.toFixed(2)}. Нова задача, която би минала лимита, не се изпраща.</p><small>{Object.entries(status.by_server).map(([name, usd]) => `${name}: $${usd.toFixed(2)}`).join(" · ") || "Няма разход този месец."}</small><label>Разход другаде този месец <span>сумата, която Modal показва за неща извън този компютър</span><input type="number" min="0" step="0.01" value={outside} onChange={(event) => setOutside(event.target.value)} placeholder="напр. 2.40" /></label><button className="primary-button" disabled={outside === ""} onClick={() => void saveOutside()}>Запиши</button>{notice && <p className="inline-notice" role="status">{notice}</p>}</div>;
}

function RoutingChoices({ providers }: { providers: Provider[] }) {
  const [primary, setPrimary] = useState("openrouter"); const [notice, setNotice] = useState("");
  useEffect(() => { void fetch("/api/v1/settings").then((r) => r.json()).then((d) => setPrimary(d.primary_cloud_provider || "openrouter")).catch(() => undefined); }, []);
  async function save(value: string) { setPrimary(value); const response = await fetch("/api/v1/settings", { method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ primary_cloud_provider: value }) }); setNotice(response.ok ? "Записано." : "Не се записа."); }
  const cloud = providers.filter((p) => p.kind === "cloud");
  return <div className="provider-connect"><div className="connect-heading"><b>Основен облачен модел</b><small>за режим „качество“ и за текстовете на песни</small></div><label>Доставчик<select value={primary} onChange={(event) => void save(event.target.value)}>{cloud.map((p) => <option key={p.id} value={p.id}>{p.name}{p.ready ? "" : " (не е готов)"}</option>)}</select></label><p className="inline-notice">Ако избраният не е готов (няма ключ или цена), се ползва първият готов. В „хибриден“ режим се избира най-евтиният готов.</p>{notice && <p className="inline-notice" role="status">{notice}</p>}</div>;
}

function ProviderConnector({ providers, onSaved }: { providers: Provider[]; onSaved: () => void }) {
  const [provider, setProvider] = useState<"openrouter" | "novita" | "nvidia" | "huggingface" | "custom">("openrouter");
  const [baseUrl, setBaseUrl] = useState("");
  const [orModels, setOrModels] = useState<CatalogModel[]>([]);
  const [nvModels, setNvModels] = useState<CatalogModel[]>([]);
  const videoModels = useVideoModels().models;
  const [videoModel, setVideoModel] = useState("MiniMax-H3");
  const [customModel, setCustomModel] = useState(false);
  const [keyCheck, setKeyCheck] = useState<{ ok: boolean | null; reason?: string; limit_remaining?: number | null } | null>(null);
  const checkKey = () => fetch("/api/v1/providers/openrouter/check").then((r) => r.json()).then(setKeyCheck).catch(() => undefined);
  useEffect(() => { void checkKey(); }, []);
  useEffect(() => { void fetch("/api/v1/providers/openrouter/models").then((r) => r.ok ? r.json() : { models: [] }).then((d) => setOrModels(d.models || [])).catch(() => undefined); }, []);
  useEffect(() => { void fetch("/api/v1/providers/novita/models").then((r) => r.ok ? r.json() : { models: [] }).then((d) => setNvModels(d.models || [])).catch(() => undefined); }, []);
  const [apiKey, setApiKey] = useState(""); const [model, setModel] = useState(""); const [inputRate, setInputRate] = useState(0); const [outputRate, setOutputRate] = useState(0); const [videoRate, setVideoRate] = useState(0);
  const [saving, setSaving] = useState(false); const [notice, setNotice] = useState(""); const [failed, setFailed] = useState(false);
  const activeProvider = providers.find((item) => item.id === provider);
  const catalog = provider === "openrouter" ? orModels : provider === "novita" ? nvModels : NO_MODELS;
  useEffect(() => { const saved = activeProvider?.model || ""; setModel(saved || catalog[0]?.id || ""); setInputRate(activeProvider?.input_usd_per_1m || 0); setOutputRate(activeProvider?.output_usd_per_1m || 0); setVideoRate(activeProvider?.video_cost_per_second_usd || 0); setVideoModel(activeProvider?.video_model || "MiniMax-H3"); setNotice(""); setCustomModel(Boolean(saved && catalog.length > 0 && !catalog.some((item) => item.id === saved))); }, [activeProvider, provider, catalog]); // eslint-disable-line react-hooks/exhaustive-deps
  const orChoice = catalog.find((item) => item.id === model);
  // OpenRouter and Novita catalog models bring their own prices; only a hand-typed Novita/NVIDIA/HF model needs manual rates.
  const autoPriced = provider === "openrouter" || provider === "custom" || (provider === "novita" && !customModel);
  const keyReady = apiKey.trim().length === 0 ? Boolean(activeProvider?.configured) : apiKey.trim().length >= 8;
  const missing = !keyReady ? "Постави API ключа." : !model.trim() ? "Избери модел." : provider === "custom" && !baseUrl.trim() && !activeProvider?.configured ? "Въведи адреса на сървъра." : "";
  async function saveProvider() {
    setSaving(true); setNotice(""); setFailed(false);
    try {
      const body = { provider, api_key: apiKey.trim() || null, model: model.trim(), ...(provider === "custom" && baseUrl.trim() ? { base_url: baseUrl.trim() } : {}), ...(autoPriced ? {} : { input_usd_per_1m: inputRate, output_usd_per_1m: outputRate }), ...(provider === "novita" ? { novita_video_cost_per_second_usd: videoRate, novita_video_model: videoModel } : {}) };
      const response = await fetch("/api/v1/providers/configure", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }); const data = await response.json().catch(() => ({ detail: `Сървърът върна грешка ${response.status}.` }));
      if (!response.ok) throw new Error(typeof data.detail === "string" ? data.detail : "Настройката не беше записана.");
      setApiKey(""); setNotice(`${data.provider.name} е свързан и ключът е проверен. Шифрован е за този Windows профил.`); onSaved(); void checkKey();
    } catch (error) { setFailed(true); setNotice(error instanceof Error ? error.message : "Настройката не беше записана."); }
    finally { setSaving(false); }
  }
  return <div className="provider-connect"><div className="connect-heading"><b>Свържи или обнови доставчик</b><small>Ключът не се връща обратно от backend.</small></div><label>Доставчик<select value={provider} onChange={(event) => setProvider(event.target.value as typeof provider)}><option value="openrouter">OpenRouter (препоръчан за текстове)</option><option value="novita">Novita</option><option value="nvidia">NVIDIA NIM</option><option value="huggingface">Hugging Face</option><option value="custom">Собствен сървър (напр. BgGPT на Modal)</option></select></label>{provider === "custom" && <><label>Адрес на сървъра <span>OpenAI-съвместим, завършва на /v1</span><input value={baseUrl} onChange={(event) => setBaseUrl(event.target.value)} placeholder="https://…modal.direct/v1" /></label><p className="inline-notice">Плаща се времето на видеокартата в Modal, не токените; важи месечният лимит за Modal. Първата заявка след пауза чака ~4 мин.</p></>}{provider === "openrouter" && keyCheck && keyCheck.reason !== "missing" && <p className={`inline-notice ${keyCheck.ok === false ? "error-text" : ""}`}>{keyCheck.ok ? `✓ Записаният OpenRouter ключ работи${keyCheck.limit_remaining != null ? ` (остават $${Number(keyCheck.limit_remaining).toFixed(2)})` : ""}.` : keyCheck.ok === false ? "✗ Записаният OpenRouter ключ е отхвърлен (401). Постави го отново — целия, започва с sk-or-." : "Ключът не можа да бъде проверен (няма връзка)."}</p>}<label>API ключ<input type="password" value={apiKey} onChange={(event) => setApiKey(event.target.value)} autoComplete="new-password" placeholder="Постави нов или завъртян ключ" /></label>{catalog.length > 0 && !customModel ? <label>Модел <span>цените се попълват автоматично</span><select value={model} onChange={(event) => { if (event.target.value === "__custom") { setCustomModel(true); setModel(""); } else setModel(event.target.value); }}>{[...new Set(catalog.map((item) => item.group))].map((group) => <optgroup key={group} label={group}>{catalog.filter((item) => item.group === group).map((item) => <option key={item.id} value={item.id}>{item.label} · ~${item.usd_per_lyrics.toFixed(4)} на текст</option>)}</optgroup>)}<option value="__custom">Друг модел (въведи ID)…</option></select></label>
      : <label>Model ID <span>{provider === "openrouter" ? "напр. anthropic/claude-haiku-5.5" : "ID от каталога на доставчика"}</span><input value={model} onChange={(event) => setModel(event.target.value)} placeholder="ID от каталога на доставчика" />{catalog.length > 0 && <button type="button" className="link-button" onClick={() => { setCustomModel(false); setModel(catalog[0]?.id || ""); }}>← Обратно към каталога</button>}</label>}
    {orChoice && <p className="inline-notice">Цена: ${orChoice.input_usd_per_1m} / ${orChoice.output_usd_per_1m} за 1M токена — един текст на песен ≈ ${orChoice.usd_per_lyrics.toFixed(4)}. Ключ: {provider === "novita" ? "novita.ai → Key Management" : "openrouter.ai → Keys"}.</p>}
    {provider === "novita" && <label>Видео модел по подразбиране <span>може да се смени и във Video Studio</span><select value={videoModel} onChange={(event) => setVideoModel(event.target.value)}>{videoModels.map((item) => <option key={item.id} value={item.id}>{item.name} · {item.resolutions.join(" / ")} · {item.min_seconds}–{item.max_seconds} сек.</option>)}</select></label>}
    {!autoPriced && <div className="form-grid"><label>Вход · USD / 1M токена<input type="number" min="0" step="0.0001" value={inputRate} onChange={(event) => setInputRate(Number(event.target.value))} /></label><label>Изход · USD / 1M токена<input type="number" min="0" step="0.0001" value={outputRate} onChange={(event) => setOutputRate(Number(event.target.value))} /></label></div>}{provider === "novita" && <label>Видео · USD / секунда <span>от ценоразписа на Novita за MiniMax</span><input type="number" min="0" step="0.001" value={videoRate} onChange={(event) => setVideoRate(Number(event.target.value))} /></label>}<button className="primary-button" disabled={saving || Boolean(missing)} onClick={() => void saveProvider()}>{saving ? "Запазване…" : "Запази ключа и модела"}</button>{missing && !saving && <p className="inline-notice">{missing}</p>}{notice && <p className={`inline-notice ${failed ? "error-text" : ""}`} role={failed ? "alert" : "status"}>{notice}</p>}</div>;
}

type Loudness = { integrated_lufs: number; true_peak_dbtp: number; loudness_range_lu: number; duration_seconds: number };
type Mastering = { preset: string; target: { lufs: number; true_peak: number }; before: Loudness; after: Loudness; compliant: boolean };
type GenreOption = { id: string; label: string; caption: string; bpm: [number, number]; mood: string };
type TrendBrief = { caption: string; mood: string; bpm: number; duration_seconds: number; structure: string; themes: string[]; lyric_style: string; summary?: string; source: string };
type TrendResult = { genre: { id: string; label: string }; source: string; tracks: { rank: number; title: string; artist: string; duration: number; release_date: string | null }[]; stats: { median_duration_seconds: number | null; median_bpm: number | null; bpm_samples: number; released_last_90_days_pct: number | null; released_last_year_pct: number | null }; notes: string[]; brief: TrendBrief; analysis: { used_llm: boolean; provider: string | null; model: string | null; estimated_cost_usd: number | null; note: string | null } };
type Readiness = { ready: boolean; reason?: string | null; model?: string; base_url?: string; models?: string[]; lm_enabled?: boolean; remote?: boolean };
const stateLabels: Record<string, string> = { awaiting_confirmation: "Чака потвърждение", queued: "На опашка", running: "Генерира се", mastering: "Мастериране", completed: "Готова песен", failed: "Неуспешно" };
const presetLabels: Record<string, string> = { streaming: "Streaming · −14 LUFS", apple: "Apple Music · −16 LUFS", broadcast: "Broadcast EBU R128 · −23 LUFS" };
const errorText = (data: { detail?: unknown }, fallbackText: string) => typeof data.detail === "string" ? data.detail : (data.detail as { message?: string } | undefined)?.message || fallbackText;

function MusicStudio({ apiOnline }: { apiOnline: boolean }) {
  const [prompt, setPrompt] = useState("Мелодична песен за нощно пътуване през неонов град, топли аналогови синтезатори, пулсиращ бас, емоционален вокал.");
  const [title, setTitle] = useState(""); const [genre, setGenre] = useState("Synthwave pop"); const [mood, setMood] = useState("Cinematic, hopeful");
  const [duration, setDuration] = useState(90); const [language, setLanguage] = useState<"bg" | "en">("bg"); const [lyrics, setLyrics] = useState("");
  const [instrumental, setInstrumental] = useState(false); const [bpm, setBpm] = useState(""); const [keyScale, setKeyScale] = useState(""); const [timeSignature, setTimeSignature] = useState(""); const [seed, setSeed] = useState(""); const [preset, setPreset] = useState("streaming");
  const [readiness, setReadiness] = useState<Readiness>({ ready: false });
  const [engineUrl, setEngineUrl] = useState("http://127.0.0.1:8001"); const [engineModel, setEngineModel] = useState("acestep-v15-turbo"); const [engineKey, setEngineKey] = useState(""); const [engineRate, setEngineRate] = useState(0); const [engineLm, setEngineLm] = useState(false); const [engineSaving, setEngineSaving] = useState(false); const [engineNotice, setEngineNotice] = useState("");
  const [job, setJob] = useState<SongJob | null>(null); const [busy, setBusy] = useState(false); const [error, setError] = useState(""); const [warnings, setWarnings] = useState<string[]>([]);
  const [genres, setGenres] = useState<GenreOption[]>([]); const [genreId, setGenreId] = useState("synthwave"); const [llmProvider, setLlmProvider] = useState(""); const [llmOptions, setLlmOptions] = useState<{ id: string; name: string; model: string | null }[]>([]);
  const [trend, setTrend] = useState<TrendResult | null>(null); const [trendBusy, setTrendBusy] = useState(false); const [trendError, setTrendError] = useState(""); const [appliedBrief, setAppliedBrief] = useState<TrendBrief | null>(null);
  const [story, setStory] = useState(""); const [textAi, setTextAi] = useState<{ ready: boolean; local: { running: boolean; suggested: string | null; models: string[] } } | null>(null);
  const [editingLyrics, setEditingLyrics] = useState(false); const [editedLyrics, setEditedLyrics] = useState(""); const [noticeTop, setNoticeTop] = useState("");

  async function deleteSong(target: SongJob) {
    const name = target.payload.title || "тази песен";
    if (!window.confirm(`Да изтрия ли „${name}“ от MeloForge? Това не може да се върне.`)) return;
    const alsoLibrary = window.confirm("Да изтрия ли и папката ѝ в Музика\\MeloForge?\n\nOK = изтрий и нея · Отказ = остави копието там");
    const response = await fetch(`/api/v1/jobs/${target.id}/delete?library_copy=${alsoLibrary}`, { method: "POST" });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) { setError(typeof data.detail === "string" ? data.detail : "Песента не беше изтрита."); return; }
    if (job?.id === target.id) { setJob(null); window.localStorage.removeItem("meloforge.latestSongJob"); }
    void loadHistory();
  }

  async function saveEditedLyrics() {
    if (!job) return;
    const response = await fetch(`/api/v1/songs/${job.id}/lyrics`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ lyrics: editedLyrics }) });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) { setError(typeof data.detail === "string" ? data.detail : "Текстът не беше записан."); return; }
    setJob(data); setEditingLyrics(false);
  }
  const [lyricsBusy, setLyricsBusy] = useState(false); const [lyricsNotice, setLyricsNotice] = useState(""); const [history, setHistory] = useState<SongJob[]>([]);

  const loadHistory = () => fetch("/api/v1/jobs?kind=song&limit=8").then((response) => response.ok ? response.json() : { jobs: [] }).then((data) => setHistory(data.jobs || [])).catch(() => undefined);

  useEffect(() => {
    let alive = true;
    void fetch("/api/v1/music/readiness").then((response) => response.json()).then((data: Readiness) => { if (alive) { setReadiness(data); setEngineUrl(data.base_url || "http://127.0.0.1:8001"); setEngineModel(data.model || "acestep-v15-turbo"); setEngineLm(Boolean(data.lm_enabled)); } }).catch(() => { if (alive) setReadiness({ ready: false, reason: "Backend не е достъпен." }); });
    const savedId = window.localStorage.getItem("meloforge.latestSongJob");
    if (savedId) void fetch(`/api/v1/jobs/${savedId}`).then((response) => response.ok ? response.json() : null).then((data) => { if (alive && data?.kind === "song") setJob(data); }).catch(() => undefined);
    void loadHistory();
    void fetch("/api/v1/text-ai/status").then((response) => response.json()).then((data) => { if (alive) setTextAi(data); }).catch(() => undefined);
    void fetch("/api/v1/music/genres").then((response) => response.json()).then((data) => { if (alive) setGenres(data.genres || []); }).catch(() => undefined);
    void fetch("/api/v1/providers").then((response) => response.json()).then((data) => { if (alive) setLlmOptions((data.providers || []).filter((item: Provider) => item.configured).map((item: Provider) => ({ id: item.id, name: item.name, model: item.model }))); }).catch(() => undefined);
    return () => { alive = false; };
  }, []);

  useEffect(() => {
    if (!job || !["running", "queued", "mastering"].includes(job.status)) return;
    const timer = window.setTimeout(async () => {
      try { const response = await fetch(`/api/v1/jobs/${job.id}`); if (response.ok) { const next = await response.json(); setJob(next); if (next.status === "completed" || next.status === "failed") void loadHistory(); } }
      catch { /* A temporary polling error leaves the job available for the next refresh. */ }
    }, 3000);
    return () => window.clearTimeout(timer);
  }, [job]);

  function chooseGenre(id: string) {
    setGenreId(id); setTrend(null); setTrendError(""); setAppliedBrief(null);
    const preset = genres.find((item) => item.id === id);
    if (preset) { setGenre(preset.caption.split(",")[0]); setMood(preset.mood); }
  }

  async function analyzeTrends(refresh = false) {
    setTrendBusy(true); setTrendError("");
    try {
      const body: Record<string, unknown> = { genre: genreId, language, analyze: true, refresh };
      if (llmProvider) body.provider = llmProvider;
      const response = await fetch("/api/v1/music/trends", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
      const data = await response.json();
      if (!response.ok) throw new Error(errorText(data, "Анализът не беше успешен."));
      setTrend(data);
    } catch (caught) { setTrendError(caught instanceof Error ? caught.message : "Анализът не беше успешен."); }
    finally { setTrendBusy(false); }
  }

  function applyTrend() {
    if (!trend) return;
    const brief = trend.brief;
    setPrompt(brief.caption); setMood(brief.mood); setBpm(String(brief.bpm)); setDuration(Math.min(300, Math.max(10, brief.duration_seconds))); setAppliedBrief(brief);
  }

  async function draftLyrics() {
    setLyricsBusy(true); setLyricsNotice("");
    try {
      const response = await fetch("/api/v1/music/lyrics", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ prompt, story, title, genre, mood, language, duration_seconds: duration, ...(llmProvider ? { provider: llmProvider } : {}), ...(appliedBrief ? { themes: appliedBrief.themes, structure: appliedBrief.structure, lyric_style: appliedBrief.lyric_style } : {}) }) });
      const data = await response.json();
      if (!response.ok) throw new Error(errorText(data, "Текстът не беше генериран."));
      setLyrics(data.lyrics); setInstrumental(false); if (data.title && !title.trim()) setTitle(data.title);
      if (data.style && /[а-яА-Я]/.test(prompt)) { setPrompt(data.style); }
      setLyricsNotice(`${data.style && /[а-яА-Я]/.test(prompt) ? "Стилът е преведен на кратки английски тагове за ACE-Step, а желанията за структурата са вкарани в текста. " : ""}Текст от ${data.provider} · ${data.model}${data.estimated_cost_usd ? ` · ~$${Number(data.estimated_cost_usd).toFixed(4)}` : " · $0"}. Прегледай и редактирай преди генериране.`);
    } catch (caught) { setLyricsNotice(caught instanceof Error ? caught.message : "Текстът не беше генериран."); }
    finally { setLyricsBusy(false); }
  }

  async function quoteSong() {
    setBusy(true); setError(""); setJob(null); setWarnings([]);
    const body: Record<string, unknown> = { title, prompt, genre, mood, language, duration_seconds: duration, lyrics: instrumental ? "" : lyrics, instrumental, master_preset: preset };
    if (bpm) body.bpm = Number(bpm); if (keyScale.trim()) body.key_scale = keyScale.trim(); if (timeSignature) body.time_signature = timeSignature; if (seed) body.seed = Number(seed);
    try {
      const response = await fetch("/api/v1/jobs/song/quote", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
      const data = await response.json();
      if (!response.ok) throw new Error(Array.isArray(data.detail) ? "Провери полетата (BPM 30–300, тоналност напр. „A minor“)." : errorText(data, "Неуспешна ценова оценка."));
      setJob(data); setWarnings(data.warnings || []); window.localStorage.setItem("meloforge.latestSongJob", data.id);
    } catch (caught) { setError(caught instanceof Error ? caught.message : "Неуспешна проверка на ACE-Step."); }
    finally { setBusy(false); }
  }

  async function configureEngine() {
    setEngineSaving(true); setEngineNotice("");
    try {
      const response = await fetch("/api/v1/music/configure", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ base_url: engineUrl, model: engineModel, api_key: engineKey || null, cost_per_second_usd: engineRate, lm_enabled: engineLm }) });
      const data = await response.json();
      if (!response.ok) throw new Error(errorText(data, "ACE-Step настройките не бяха запазени."));
      setReadiness(data.readiness); setEngineKey(""); setEngineNotice(data.readiness.ready ? "ACE-Step е свързан и готов." : "Настройката е запазена. Стартирай endpoint и зареди избрания модел.");
    } catch (caught) { setEngineNotice(caught instanceof Error ? caught.message : "Настройката не беше запазена."); }
    finally { setEngineSaving(false); }
  }

  async function confirmSong() {
    if (!job || job.status !== "awaiting_confirmation") return;
    setBusy(true); setError("");
    try {
      const response = await fetch(`/api/v1/jobs/${job.id}/confirm`, { method: "POST" }); const data = await response.json();
      if (!response.ok) throw new Error(errorText(data, "ACE-Step не прие задачата."));
      setJob(data);
    } catch (caught) { setError(caught instanceof Error ? caught.message : "Неуспешно изпращане към ACE-Step."); }
    finally { setBusy(false); }
  }

  const [waking, setWaking] = useState(false);
  const [wakeNotice, setWakeNotice] = useState("");
  async function wakeServer() { setWaking(true); setWakeNotice(""); try { const response = await fetch("/api/v1/music/wake", { method: "POST" }); const data = await response.json(); setWakeNotice(response.ok ? "Сървърът е буден. Ако няма заявки 5 минути, Modal го изключва отново." : (data.detail || "Сървърът не се събуди.")); } catch { setWakeNotice("Backend не е достъпен."); } finally { setWaking(false); } }
  const needsLyrics = !instrumental && !lyrics.trim() && !readiness.lm_enabled;
  const files = job?.result?.files || {};
  const mastering = job?.result?.mastering as Mastering | undefined;
  const songTitle = (candidate: SongJob) => candidate.payload.title || candidate.payload.prompt.slice(0, 42);
  return <section className="studio-layout"><div className="studio-intro"><small className="eyebrow">SONG BUILDER</small><h2>Текст и музика<br /><span>в един поток.</span></h2><p>ACE-Step генерира песента от стил, текст и музикални параметри. Готовият запис се мастерира по стандартите за streaming (LUFS / true peak) и се изнася като WAV 24-bit и MP3 320 kbps с вграден текст.</p><div className="safety-strip"><ShieldCheck /> Нищо не се изпраща преди потвърждение на офертата. Локалният ACE-Step е безплатен.</div><div className="preflight"><b>{readiness.model || "ACE-Step"}</b><span className={readiness.ready ? "good" : "warn"}>{readiness.ready ? "Свързан и готов" : "Не е готов"}</span><span className={readiness.lm_enabled ? "good" : "off"}>{readiness.lm_enabled ? "5Hz LM: авто текст" : "Без 5Hz LM"}</span>{readiness.remote && readiness.ready && <button className="primary-button" disabled={waking} onClick={() => void wakeServer()}>{waking ? "Събужда се… (до 5 мин)" : "Събуди сървъра"}</button>}</div>{wakeNotice && <p className="inline-notice" role="status">{wakeNotice}</p>}{!readiness.ready && <p className="inline-notice">{readiness.reason || "Настрой endpoint и стартирай ACE-Step."}</p>}
    {history.length > 0 && <div className="song-history"><small className="eyebrow">ПОСЛЕДНИ ПЕСНИ</small>{history.map((item) => <div key={item.id} className="history-row"><button className={item.id === job?.id ? "active" : ""} onClick={() => { setJob(item); setWarnings([]); setEditingLyrics(false); window.localStorage.setItem("meloforge.latestSongJob", item.id); }}><b>{songTitle(item)}</b><span className={`job-state ${item.status}`}>{stateLabels[item.status] || item.status}</span></button>{!["queued", "running", "mastering"].includes(item.status) && <button className="icon-button" title="Изтрий песента" onClick={() => void deleteSong(item)}><Trash2 size={14} /></button>}</div>)}</div>}
  </div><div className="panel composer"><details className="engine-settings" open={!readiness.ready}><summary>Настрой музикалния engine</summary><p>Инсталирай и стартирай ACE-Step 1.5 API. За локален адрес не се начислява API цена; отдалечен endpoint изисква зададена тарифа.</p><label>ACE-Step API адрес<input value={engineUrl} onChange={(event) => setEngineUrl(event.target.value)} placeholder="http://127.0.0.1:8001" /></label><label>Модел<select value={engineModel} onChange={(event) => setEngineModel(event.target.value)}>{readiness.models?.length ? readiness.models.map((name) => <option key={name} value={name}>{name}</option>) : <option value={engineModel}>{engineModel}</option>}</select></label><label>API ключ <span>по избор</span><input type="password" value={engineKey} onChange={(event) => setEngineKey(event.target.value)} autoComplete="new-password" placeholder="Ключ за private endpoint" /></label><label>Цена · USD / секунда<input type="number" min="0" step="0.001" value={engineRate} onChange={(event) => setEngineRate(Number(event.target.value))} /></label><label className="checkline"><input type="checkbox" checked={engineLm} onChange={(event) => setEngineLm(event.target.checked)} /> ACE-Step е стартиран с 5Hz LM (ACESTEP_INIT_LLM=true) — автоматичен текст и „thinking“</label><button className="primary-button" disabled={engineSaving || !engineUrl.trim() || !engineModel.trim()} onClick={() => void configureEngine()}>{engineSaving ? "Запазване…" : "Запази и провери връзката"}</button>{engineNotice && <p className="inline-notice" role="status">{engineNotice}</p>}</details>
    <div className="form-grid"><label>Заглавие<input value={title} onChange={(event) => setTitle(event.target.value)} maxLength={120} placeholder="По желание" /></label><label>Език на текста<select value={language} onChange={(event) => setLanguage(event.target.value as "bg" | "en")}><option value="bg">Български</option><option value="en">English</option></select></label></div>
    <div className="form-grid"><label>Жанр<select value={genreId} onChange={(event) => chooseGenre(event.target.value)}>{genres.map((item) => <option key={item.id} value={item.id}>{item.label}</option>)}</select></label><label>AI модел за текст и анализ<select value={llmProvider} onChange={(event) => setLlmProvider(event.target.value)}><option value="">Автоматично (по режим и бюджет)</option>{llmOptions.map((item) => <option key={item.id} value={item.id}>{item.name}{item.model ? ` · ${item.model}` : ""}</option>)}</select></label></div>
    {textAi && !textAi.ready && <div className="fast-callout"><b>Няма свързан AI за текстове.</b><p>{textAi.local.running ? `На компютъра има Ollama (${textAi.local.suggested || textAi.local.models[0]}) — безплатно, но българският е по-слаб. За по-добър текст добави OpenRouter ключ (под 1 цент на текст) в „Настройки и AI модели“.` : "Стартирай Ollama или добави облачен ключ в „Настройки и AI модели“. Можеш и сам да напишеш текста."}</p>{textAi.local.running && <button className="secondary-button" onClick={() => void fetch("/api/v1/text-ai/local", { method: "POST" }).then((r) => r.json()).then(setTextAi)}>Ползвай локалния модел</button>}</div>}
    <div className="trend-box"><div className="trend-head"><b>Актуални тенденции · {genres.find((item) => item.id === genreId)?.label || genreId}</b><button className="secondary-button compact" disabled={!apiOnline || trendBusy} onClick={() => void analyzeTrends()}><Activity size={14} />{trendBusy ? "Анализирам…" : trend ? "Анализирай отново" : "Анализирай хитовете"}</button></div>
      {trendError && <p className="inline-notice error-text">{trendError}</p>}
      {trend && <><div className="trend-stats"><span><b>{trend.stats.median_duration_seconds ? `${Math.floor(trend.stats.median_duration_seconds / 60)}:${String(trend.stats.median_duration_seconds % 60).padStart(2, "0")}` : "—"}</b> средна дължина</span><span><b>{trend.brief.bpm}</b> BPM препоръка</span><span><b>{trend.stats.released_last_year_pct ?? "—"}%</b> издадени до 1 г.</span></div>
        {trend.notes.map((note) => <p key={note} className="inline-notice warn-text">⚠ {note}</p>)}
        {trend.brief.summary && <p className="trend-summary">{trend.brief.summary}</p>}
        <p className="trend-caption"><b>Звук:</b> {trend.brief.caption}</p>
        {trend.brief.themes.length > 0 && <div className="theme-tags">{trend.brief.themes.map((theme) => <span key={theme}>{theme}</span>)}</div>}
        <p className="inline-notice">{trend.analysis.used_llm ? `Анализ: ${trend.analysis.provider} · ${trend.analysis.model}${trend.analysis.estimated_cost_usd ? ` · ~$${trend.analysis.estimated_cost_usd.toFixed(4)}` : " · $0"}` : (trend.analysis.note || "Анализ по класацията и жанровия профил (без AI).")}</p>
        <details className="lyrics-result"><summary>Топ 10 в класацията ({trend.source})</summary><ol className="chart-list">{trend.tracks.slice(0, 10).map((track) => <li key={track.rank}>{track.artist} — {track.title}<em>{track.release_date?.slice(0, 4) || ""}</em></li>)}</ol></details>
        <button className="primary-button" onClick={applyTrend}>Приложи към песента (звук, настроение, BPM, дължина, теми)</button>
        {appliedBrief && <p className="inline-notice">✓ Приложено. „Напиши текст с AI“ ще използва темите и структурата от анализа.</p>}</>}
    </div>
    <label>За какво е песента <span>за кого, повод, история, имена и места — AI ще пише текста по това</span><textarea value={story} onChange={(event) => setStory(event.target.value)} maxLength={1500} placeholder="Например: Песен за рождения ден на баба Пенка от Враца, която прави най-хубавата баница и обича хорото." /></label>
    <label>Стил и звучене <span>инструменти, вокал, емоция (на английски работи най-добре)</span><textarea value={prompt} onChange={(event) => setPrompt(event.target.value)} maxLength={1200} /></label>
    <div className="form-grid"><label>Жанр (за engine-а)<input value={genre} onChange={(event) => setGenre(event.target.value)} maxLength={80} /></label><label>Настроение<input value={mood} onChange={(event) => setMood(event.target.value)} maxLength={80} /></label></div>
    <label className="checkline"><input type="checkbox" checked={instrumental} onChange={(event) => setInstrumental(event.target.checked)} /> Инструментал (без вокал)</label>
    {!instrumental && <label>Текст на песента <span>{readiness.lm_enabled ? "празно = ACE-Step пише сам" : "тагове [Verse] / [Chorus] се добавят автоматично"}</span><textarea className="lyrics-input" value={lyrics} onChange={(event) => setLyrics(event.target.value)} maxLength={10000} placeholder={"[Verse 1]\nПърви куплет…\n\n[Chorus]\nПрипев…"} /></label>}
    {!instrumental && <button className="secondary-button" disabled={!apiOnline || lyricsBusy || prompt.trim().length < 3} onClick={() => void draftLyrics()}><Sparkles size={15} />{lyricsBusy ? "Пиша текст…" : "Напиши текст с AI"}</button>}
    {lyricsNotice && <p className="inline-notice" role="status">{lyricsNotice}</p>}
    <label>Дължина <span>{Math.floor(duration / 60)}:{String(duration % 60).padStart(2, "0")} мин.</span><input className="slider" type="range" min="10" max="300" step="5" value={duration} onChange={(event) => setDuration(Number(event.target.value))} /></label>
    <details className="engine-settings"><summary>Музикални параметри и мастеринг</summary><div className="form-grid"><label>BPM <span>30–300</span><input type="number" min="30" max="300" value={bpm} onChange={(event) => setBpm(event.target.value)} placeholder="авто" /></label><label>Тоналност<input value={keyScale} onChange={(event) => setKeyScale(event.target.value)} maxLength={24} placeholder="напр. A minor" /></label><label>Размер<select value={timeSignature} onChange={(event) => setTimeSignature(event.target.value)}><option value="">авто</option><option value="4">4/4</option><option value="3">3/4</option><option value="6">6/8</option><option value="2">2/4</option></select></label><label>Seed <span>за повторяемост</span><input type="number" min="0" value={seed} onChange={(event) => setSeed(event.target.value)} placeholder="случаен" /></label></div><label>Мастеринг стандарт<select value={preset} onChange={(event) => setPreset(event.target.value)}>{Object.entries(presetLabels).map(([value, label]) => <option key={value} value={value}>{label}</option>)}</select></label></details>
    <button className="primary-button large" disabled={!apiOnline || !readiness.ready || busy || prompt.trim().length < 3 || needsLyrics} onClick={() => void quoteSong()}><WandSparkles size={17} />{busy ? "Проверка…" : "Изчисли цена"}</button>
    {needsLyrics && readiness.ready && <p className="inline-notice">Въведи текст, натисни „Напиши текст с AI“ или избери инструментал — този ACE-Step работи без 5Hz LM.</p>}
    {noticeTop && <p className="inline-notice">{noticeTop}</p>}
    {!apiOnline && <p className="inline-notice">Backend е офлайн.</p>}{error && <p className="inline-notice error-text" role="alert">{error}</p>}
    {job && <div className="job-card"><div className="job-head"><span className={`job-state ${job.status}`}>{stateLabels[job.status] || job.status}</span><strong>${job.quote_usd.toFixed(4)}</strong></div><p>{job.estimate_note || `ACE-Step · ${job.payload.duration_seconds}s · ${job.payload.language === "bg" ? "български" : "English"}`}</p>
      {warnings.map((warning) => <p key={warning} className="inline-notice warn-text">⚠ {warning}</p>)}
      {job.status === "awaiting_confirmation" && <button className="primary-button large" disabled={busy} onClick={() => void confirmSong()}><ShieldCheck size={17} />Потвърди и създай песента</button>}
      {["queued", "running", "mastering"].includes(job.status) && <JobProgress progress={job.progress} fallback={job.payload.mode === "voice_swap" ? "Отделям вокала и го преобразувам в избрания глас…" : "ACE-Step генерира… проверявам статуса автоматично."} />}
      {job.status === "failed" && <p className="inline-notice error-text">{job.error || "Генерацията не беше успешна."}</p>}
      {job.status === "completed" && (files.mp3 || job.result?.audio_url) && <><audio className="generated-audio" src={files.mp3 || job.result?.audio_url} controls />
        {mastering && <div className="master-meter"><span><b>{mastering.after.integrated_lufs.toFixed(1)}</b> LUFS</span><span><b>{mastering.after.true_peak_dbtp.toFixed(1)}</b> dBTP</span><span><b>{mastering.after.loudness_range_lu.toFixed(1)}</b> LU LRA</span><span><b>{mastering.after.duration_seconds.toFixed(0)}</b> сек.</span><em className={mastering.compliant ? "good" : "warn"}>{mastering.compliant ? `Отговаря на ${presetLabels[mastering.preset] || mastering.preset}` : "Извън целевия диапазон"}</em></div>}
        <div className="download-row">{files.mp3 && <a href={files.mp3} download>MP3 320k</a>}{files.wav && <a href={files.wav} download>WAV 24-bit</a>}{files.lyrics && <a href={files.lyrics} download>Текст TXT</a>}{files.raw && <a href={files.raw} download>Оригинал</a>}{files.vocals && <a href={files.vocals} download>Само вокал</a>}{files.instrumental && <a href={files.instrumental} download>Само музика</a>}</div>
        <div className="library-row"><button className="secondary-button compact" onClick={() => void fetch(`/api/v1/library/open?job_id=${job.id}`, { method: "POST" })}>Отвори папката с песента</button><small>{(job.result as { library_dir?: string } | null | undefined)?.library_dir || "Музика\MeloForge"}</small></div>
        <div className="song-actions">
          <button className="secondary-button" onClick={() => { setEditedLyrics(job.result?.lyrics || job.payload.lyrics || ""); setEditingLyrics(true); }}><Pencil size={15} />Промени думите</button>
          <button className="secondary-button" onClick={() => { setLyrics(job.result?.lyrics || job.payload.lyrics || ""); setTitle(job.payload.title || ""); setPrompt(job.payload.prompt || prompt); if (job.payload.genre) setGenre(job.payload.genre); if (job.payload.mood) setMood(job.payload.mood); if (job.payload.duration_seconds) setDuration(job.payload.duration_seconds); setNoticeTop(`„${job.payload.title || "Песента"}“ е заредена във формата — промени текста, стила или дължината и натисни „Изчисли цена“. Ще се създаде нова версия, старата остава.`); document.querySelector(".lyrics-input")?.scrollIntoView({ behavior: "smooth", block: "center" }); }}><RefreshCw size={15} />Промени песента (нова версия)</button>
          <button className="secondary-button danger" onClick={() => void deleteSong(job)}><Trash2 size={15} />Изтрий</button>
        </div>
        {!editingLyrics ? <details className="lyrics-result"><summary>Покажи текста на песента</summary><pre>{job.result?.lyrics || job.payload.lyrics || "ACE-Step не върна текст в резултата."}</pre></details>
          : <div className="lyrics-edit"><textarea className="lyrics-input" value={editedLyrics} onChange={(event) => setEditedLyrics(event.target.value)} /><p className="inline-notice">Поправките влизат в TXT файла, субтитрите на клиповете и папката за публикуване. Звукът не се променя — за изпят нов текст ползвай „Нова версия с този текст“.</p><div className="fast-actions"><button className="primary-button" onClick={() => void saveEditedLyrics()}>Запази текста</button><button className="secondary-button" onClick={() => setEditingLyrics(false)}>Откажи</button></div></div>}
        <AtelierClip song={job} />
        <VoiceStudio song={job} onCreated={(next: SongJob) => { setJob(next); setWarnings([]); void loadHistory(); }} /></>}
    </div>}</div></section>;
}
function VideoStudio({ apiOnline, checks }: { apiOnline: boolean; checks: Check[] }) {
  const ffmpeg = checks.find((check) => check.id === "ffmpeg");
  const [prompt, setPrompt] = useState("Cinematic night drive through a neon-lit European city, emotional and atmospheric, slow camera movement");
  const [duration, setDuration] = useState(5);
  const [videoProvider, setVideoProvider] = useState("auto"); const [videoAvailable, setVideoAvailable] = useState<{ novita: boolean; modal: boolean }>({ novita: false, modal: false });
  useEffect(() => { void fetch("/api/v1/settings").then((r) => r.json()).then((d) => { setVideoProvider(d.video_provider || "auto"); setVideoAvailable(d.video_providers || { novita: false, modal: false }); }).catch(() => undefined); }, []);
  async function chooseVideoProvider(value: string) { setVideoProvider(value); setJob(null); await fetch("/api/v1/settings", { method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ video_provider: value }) }); }
  const usesModal = videoProvider === "modal" || (videoProvider === "auto" && videoAvailable.modal);
  const [size, setSize] = useState("1280*720");
  const videoCatalog = useVideoModels();
  const [videoModelId, setVideoModelId] = useState(""); const [resolution, setResolution] = useState("");
  const chosenModel = videoCatalog.models.find((item) => item.id === (videoModelId || videoCatalog.default)) || videoCatalog.models[0];
  // Offer the usual clip lengths that this model supports, up to the cap set in the backend.
  const durationOptions = [4, 5, 6, 8, 10, 15].filter((value) => value >= chosenModel.min_seconds && value <= Math.min(chosenModel.max_seconds, videoCatalog.max_seconds));
  const chosenResolution = chosenModel.resolutions.includes(resolution) ? resolution : (chosenModel.resolutions.includes("768P") ? "768P" : chosenModel.resolutions[0]);
  useEffect(() => { if (durationOptions.length && !durationOptions.includes(duration)) setDuration(durationOptions.includes(5) ? 5 : durationOptions[0]); }, [chosenModel.id, videoCatalog.max_seconds]); // eslint-disable-line react-hooks/exhaustive-deps
  const [job, setJob] = useState<VideoJob | null>(null);
  const [songJob, setSongJob] = useState<SongJob | null>(null);
  const [mediaJob, setMediaJob] = useState<MediaJob | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [songs, setSongs] = useState<SongJob[]>([]); const [vizSongId, setVizSongId] = useState(""); const [vizStyle, setVizStyle] = useState("spectrum"); const [vizPalette, setVizPalette] = useState("neon"); const [vizLyrics, setVizLyrics] = useState(false);
  const [vizJob, setVizJob] = useState<MediaJob | null>(null); const [vizBusy, setVizBusy] = useState(false); const [vizError, setVizError] = useState("");
  const [clipSongId, setClipSongId] = useState(""); const clipSong = songs.find((item) => item.id === clipSongId);

  useEffect(() => {
    let alive = true;
    void fetch("/api/v1/jobs?kind=song&limit=30").then((response) => response.json()).then((data) => {
      if (!alive) return;
      const ready = (data.jobs || []).filter((item: SongJob) => item.status === "completed" && item.result?.files?.mp3);
      setSongs(ready); if (ready.length) { setVizSongId(ready[0].id); setClipSongId(ready[0].id); }
    }).catch(() => undefined);
    const savedViz = window.localStorage.getItem("meloforge.latestVisualizerJob");
    if (savedViz) void fetch(`/api/v1/jobs/${savedViz}`).then((response) => response.ok ? response.json() : null).then((data) => { if (alive && data?.kind === "composition") setVizJob(data); }).catch(() => undefined);
    return () => { alive = false; };
  }, []);

  useEffect(() => {
    if (!vizJob || !["queued", "running"].includes(vizJob.status)) return;
    const timer = window.setTimeout(async () => {
      try { const response = await fetch(`/api/v1/jobs/${vizJob.id}`); if (response.ok) setVizJob(await response.json()); }
      catch { /* The next poll can recover. */ }
    }, 3000);
    return () => window.clearTimeout(timer);
  }, [vizJob]);

  async function deleteClip() {
    if (!vizJob || !window.confirm("Да изтрия ли този клип от MeloForge? Копието в Музика\\MeloForge остава.")) return;
    const response = await fetch(`/api/v1/jobs/${vizJob.id}/delete`, { method: "POST" });
    if (response.ok) { setVizJob(null); window.localStorage.removeItem("meloforge.latestVisualizerJob"); }
  }

  async function createVisualizer() {
    setVizBusy(true); setVizError("");
    try {
      const response = await fetch("/api/v1/media/visualizer", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ song_job_id: vizSongId, style: vizStyle, palette: vizPalette, show_lyrics: vizLyrics }) });
      const data = await response.json();
      if (!response.ok) throw new Error(typeof data.detail === "string" ? data.detail : "Клипът не можа да започне.");
      setVizJob(data); window.localStorage.setItem("meloforge.latestVisualizerJob", data.id);
    } catch (caught) { setVizError(caught instanceof Error ? caught.message : "Клипът не можа да започне."); }
    finally { setVizBusy(false); }
  }

  useEffect(() => {
    let alive = true;
    const savedVideoId = window.localStorage.getItem("meloforge.latestVideoJob");
    const savedSongId = window.localStorage.getItem("meloforge.latestSongJob");
    const savedMediaId = window.localStorage.getItem("meloforge.latestCompositionJob");
    const restore = async (id: string | null, accept: (data: any) => void, kind: string) => {
      if (!id) return;
      try {
        const response = await fetch(`/api/v1/jobs/${id}`);
        const data = response.ok ? await response.json() : null;
        if (alive && data?.kind === kind) accept(data);
      } catch { /* Keep the studio usable when saved jobs cannot be restored. */ }
    };
    void Promise.all([
      restore(savedVideoId, setJob, "video"),
      restore(savedSongId, setSongJob, "song"),
      restore(savedMediaId, setMediaJob, "composition"),
    ]);
    return () => { alive = false; };
  }, []);

  useEffect(() => {
    if (![job?.status, songJob?.status, mediaJob?.status].some((status) => status === "running" || status === "queued")) return;
    const timer = window.setTimeout(async () => {
      const poll = async (id: string, apply: (data: any) => void) => {
        try { const response = await fetch(`/api/v1/jobs/${id}`); if (response.ok) apply(await response.json()); }
        catch { /* Keep the previous state; the next poll can recover. */ }
      };
      await Promise.all([
        job?.status === "running" ? poll(job.id, setJob) : Promise.resolve(),
        songJob?.status === "running" ? poll(songJob.id, setSongJob) : Promise.resolve(),
        mediaJob && ["running", "queued"].includes(mediaJob.status) ? poll(mediaJob.id, setMediaJob) : Promise.resolve(),
      ]);
    }, 3000);
    return () => window.clearTimeout(timer);
  }, [job, songJob, mediaJob]);

  async function getQuote() {
    setBusy(true); setError(""); setJob(null);
    try {
      const response = await fetch("/api/v1/jobs/video/quote", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(usesModal ? { prompt, duration, size } : { prompt, duration, size, video_model: chosenModel.id, resolution: chosenResolution }) });
      const data = await response.json().catch(() => ({ detail: `Сървърът върна грешка ${response.status}.` }));
      if (!response.ok) throw new Error(typeof data.detail === "string" ? data.detail : "Неуспешна ценова оценка.");
      setJob(data);
      window.localStorage.setItem("meloforge.latestVideoJob", data.id);
      setMediaJob(null);
      window.localStorage.removeItem("meloforge.latestCompositionJob");
    } catch (caught) { setError(caught instanceof Error ? caught.message : "Backend не е достъпен."); }
    finally { setBusy(false); }
  }

  async function confirmGeneration() {
    if (!job || job.status !== "awaiting_confirmation") return;
    setBusy(true); setError("");
    try {
      const response = await fetch(`/api/v1/jobs/${job.id}/confirm`, { method: "POST" });
      const data = await response.json();
      if (!response.ok) throw new Error(typeof data.detail === "string" ? data.detail : "Видео доставчикът не прие задачата.");
      setJob(data);
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "Неуспешно изпращане към видео доставчика.");
      try { const current = await fetch(`/api/v1/jobs/${job.id}`); if (current.ok) setJob(await current.json()); } catch { /* Keep the quoted job visible for recovery. */ }
    }
    finally { setBusy(false); }
  }

  async function composeFullVideo() {
    if (!job || job.status !== "completed" || !songJob || songJob.status !== "completed") return;
    setBusy(true); setError("");
    try {
      const response = await fetch("/api/v1/media/compose", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ song_job_id: songJob.id, video_job_id: job.id }) });
      const data = await response.json();
      if (!response.ok) throw new Error(typeof data.detail === "string" ? data.detail : "Монтажът не можа да започне.");
      setMediaJob(data); window.localStorage.setItem("meloforge.latestCompositionJob", data.id);
    } catch (caught) { setError(caught instanceof Error ? caught.message : "Монтажът не можа да започне."); }
    finally { setBusy(false); }
  }

  const songReady = songJob?.status === "completed" && Boolean(songJob.result?.audio_url);
  const videoReady = job?.status === "completed" && Boolean(job.result?.video_urls?.length);
  return <section className="studio-layout"><div className="studio-intro"><small className="eyebrow">MUSIC VIDEO</small><h2>Клип за цялата<br /><span>песен, по твой избор.</span></h2><p>Три пътя: пълен клип с Atelier (сценарий, кадри и монтаж в ритъма за 2–5 минути), безплатна визуализация, или кратка AI сцена (Novita или собствения Modal LTX), повторена по дължината на песента.</p><div className="safety-strip"><Cloud /> Платената генерация започва само след потвърждение. Финалният монтаж е локален.</div><div className="preflight"><b>Локален монтаж</b><span className={ffmpeg?.ok ? "good" : "warn"}>{ffmpeg?.ok ? "FFmpeg готов" : "FFmpeg не е открит"}</span></div></div><div className="panel video-flow"><div className="job-card atelier-card"><div className="job-head"><b>Пълен клип за песента · Atelier</b><span className="job-state">цяла дължина · с таван на разхода</span></div>
      {songs.length === 0 ? <p className="inline-notice">Няма мастерирана песен. Създай песен в Music Studio.</p> : <><label>Песен<select value={clipSongId} onChange={(event) => setClipSongId(event.target.value)}>{songs.map((item) => <option key={item.id} value={item.id}>{item.payload.title || item.payload.prompt.slice(0, 40)} · {item.payload.duration_seconds}s</option>)}</select></label>
      {clipSong && <AtelierClip song={clipSong} embedded />}</>}
    </div>
    <div className="job-card viz-card"><div className="job-head"><b>Безплатен клип · визуализация на звука</b><span className="job-state completed">Локално · $0</span></div><p>Анимиран фон, визуализация, която реагира на музиката, заглавие и по желание текст на екрана. Без AI видео и без API разходи.</p>
      {songs.length === 0 ? <p className="inline-notice">Няма мастерирана песен. Създай песен в Music Studio.</p> : <><label>Песен<select value={vizSongId} onChange={(event) => setVizSongId(event.target.value)}>{songs.map((item) => <option key={item.id} value={item.id}>{item.payload.title || item.payload.prompt.slice(0, 40)} · {item.payload.duration_seconds}s</option>)}</select></label>
      <div className="form-grid"><label>Стил<select value={vizStyle} onChange={(event) => setVizStyle(event.target.value)}><option value="spectrum">Спектър</option><option value="wave">Вълна</option><option value="pulse">Пулс (осцилоскоп)</option></select></label><label>Палитра<select value={vizPalette} onChange={(event) => setVizPalette(event.target.value)}><option value="neon">Неон</option><option value="sunset">Залез</option><option value="ocean">Океан</option><option value="mono">Монохром</option></select></label></div>
      <label className="checkline"><input type="checkbox" checked={vizLyrics} onChange={(event) => setVizLyrics(event.target.checked)} /> Текст на екрана (приблизителен тайминг)</label>
      <button className="primary-button large" disabled={!apiOnline || vizBusy || !ffmpeg?.ok || !vizSongId || Boolean(vizJob && ["queued", "running"].includes(vizJob.status))} onClick={() => void createVisualizer()}><Layers3 size={17} />{vizJob && ["queued", "running"].includes(vizJob.status) ? "Рендерира се…" : "Създай клип 16:9 и 9:16"}</button></>}
      {vizError && <p className="inline-notice error-text">{vizError}</p>}
      {vizJob && <>{["queued", "running"].includes(vizJob.status) && <JobProgress progress={vizJob.progress} fallback="Рендерирам локално с FFmpeg…" />}{vizJob.status === "failed" && <p className="inline-notice error-text">{vizJob.error}</p>}{vizJob.status === "completed" && <><video className="generated-video" src={`/api/v1/media/${vizJob.id}/16x9`} controls /><div className="assembly-links"><a className="primary-button" href={`/api/v1/media/${vizJob.id}/16x9`} download>Изтегли 16:9 · YouTube</a><a className="primary-button" href={`/api/v1/media/${vizJob.id}/9x16`} download>Изтегли 9:16 · Shorts/TikTok/Reels</a>{vizJob.result?.lyrics_available && <a className="text-download" href={`/api/v1/media/${vizJob.id}/lyrics`} download>Текст · TXT</a>}</div><div className="danger-row"><button className="secondary-button compact danger" onClick={() => void deleteClip()}><Trash2 size={14} />Изтрий клипа</button></div></>}</>}
    </div>
    <div className="section-divider"><b>Кратка AI сцена · {usesModal ? "Modal LTX · собствена видеокарта" : `Novita ${chosenModel.name}`} (върти се в цикъл до края на песента)</b><span>{usesModal ? "платено · месечен лимит Modal" : videoCatalog.configured ? "платено" : "платено, изисква Novita ключ в Resource Manager"}</span></div><label className="video-label">Опиши сцената<textarea className="video-prompt" value={prompt} onChange={(event) => setPrompt(event.target.value)} maxLength={800} /></label><div className="form-grid video-options"><label>Видео услуга<select value={videoProvider} onChange={(event) => void chooseVideoProvider(event.target.value)}><option value="auto">Автоматично{videoAvailable.modal ? " (Modal LTX)" : " (Novita)"}</option><option value="modal" disabled={!videoAvailable.modal}>Modal LTX · собствена видеокарта{videoAvailable.modal ? "" : " (не е настроен)"}</option><option value="novita" disabled={!videoAvailable.novita}>Novita{videoAvailable.novita ? "" : " (няма ключ)"}</option></select></label>{!usesModal && <><label>Модел<select value={chosenModel.id} onChange={(event) => setVideoModelId(event.target.value)}>{videoCatalog.models.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}</select></label><label>Резолюция<select value={chosenResolution} onChange={(event) => setResolution(event.target.value)}>{chosenModel.resolutions.map((item) => <option key={item} value={item}>{item}</option>)}</select></label></>}<label>Продължителност<select value={duration} onChange={(event) => setDuration(Number(event.target.value))}>{(usesModal ? [5, 8, 10] : durationOptions).map((value) => <option key={value} value={value}>{value} секунди</option>)}</select></label><label>Формат<select value={size} onChange={(event) => setSize(event.target.value)}><option value="1280*720">16:9 · YouTube</option><option value="720*1280">9:16 · Shorts/TikTok/Reels</option><option value="624*624">1:1 · квадрат</option></select></label></div><button className="primary-button large" disabled={!apiOnline || busy || prompt.trim().length < 3} onClick={() => void getQuote()}><WandSparkles size={17} />{busy ? "Изчисляване…" : "Изчисли цена"}</button>{!apiOnline && <p className="inline-notice">Backend е офлайн.</p>}{error && <p className="inline-notice error-text" role="alert">{error}</p>}{job && <div className="job-card"><div className="job-head"><span className={`job-state ${job.status}`}>{job.status === "awaiting_confirmation" ? "Чака потвърждение" : job.status === "queued" ? "На опашка" : job.status === "running" ? "Генерира се" : job.status === "completed" ? "Готово" : "Неуспешно"}</span><strong>${job.quote_usd.toFixed(4)}</strong></div><p>{job.estimate_note || `Novita ${job.payload.video_model_name || "MiniMax"} · ${job.payload.resolution || ""} · ${job.payload.duration}s`}</p>{job.status === "awaiting_confirmation" && <button className="primary-button large" disabled={busy} onClick={() => void confirmGeneration()}><ShieldCheck size={17} />Потвърди и генерирай за ${job.quote_usd.toFixed(4)}</button>}{job.status === "running" && <p className="inline-notice">Задача {job.provider_task_id || "изпратена"}. Статусът се обновява автоматично.</p>}{job.status === "failed" && <p className="inline-notice error-text">{job.error || "Генерацията не беше успешна."}</p>}{job.status === "completed" && (job.result?.video_urls?.length ? job.result.video_urls.map((url) => <video key={url} className="generated-video" src={url} controls />) : <p className="inline-notice">Видеото е завършено, но доставчикът не върна preview URL.</p>)}</div>}{(songReady || (job?.status === "completed" && !songReady)) && <div className="job-card assembly-card"><div className="job-head"><b>Пълно музикално видео</b><span className="job-state">Локално · без допълнителна API такса</span></div><p>{songReady ? `Песен: ${songJob?.payload.title || "ACE-Step"} · ${songJob?.payload.duration_seconds}s` : "Създай и завърши песен в Song Builder, за да я свържеш с видеото."}{videoReady ? " · видео готово" : ""}</p>{songReady && videoReady && !mediaJob && <button className="primary-button large" disabled={busy || !ffmpeg?.ok} onClick={() => void composeFullVideo()}><Layers3 size={17} />Сглоби песен и видео</button>}{mediaJob && <><div className="job-head"><span className={`job-state ${mediaJob.status}`}>{mediaJob.status === "queued" || mediaJob.status === "running" ? "Обработва се локално" : mediaJob.status === "completed" ? "Монтажът е готов" : "Монтажът не завърши"}</span></div>{mediaJob.status === "queued" || mediaJob.status === "running" ? <p className="inline-notice">Повтарям видео сцената до дължината на песента и създавам 16:9 и 9:16 версии.</p> : mediaJob.status === "failed" ? <><p className="inline-notice error-text">{mediaJob.error}</p><button className="primary-button" disabled={busy} onClick={() => void composeFullVideo()}>Опитай отново</button></> : <div className="assembly-links"><a className="primary-button" href={`/api/v1/media/${mediaJob.id}/16x9`} download>Изтегли 16:9 · 720p</a><a className="primary-button" href={`/api/v1/media/${mediaJob.id}/9x16`} download>Изтегли 9:16 · 720p</a>{mediaJob.result?.lyrics_available && <a className="text-download" href={`/api/v1/media/${mediaJob.id}/lyrics`} download>Изтегли текста · TXT</a>}</div>}</>}</div>}</div></section>;
}
function Flow({ n, title, detail }: { n: string; title: string; detail: string }) { return <div className="flow-step"><span>{n}</span><div><b>{title}</b><small>{detail}</small></div></div>; }
function Nav({ active, icon, label, onClick }: { active: boolean; icon: ReactNode; label: string; onClick: () => void }) { return <button className={active ? "active" : ""} onClick={onClick}>{icon}{label}</button>; }
function Metric({ icon, label, value, detail }: { icon: ReactNode; label: string; value: string; detail: string }) { return <div className="metric"><div className="metric-top"><span>{icon}</span><small>{label}</small></div><b>{value}</b><em>{detail}</em></div>; }
function ProviderRow({ p }: { p: Provider }) { const mark = p.id === "ollama" ? <Cpu size={18} /> : p.id === "huggingface" ? "HF" : p.id === "nvidia" ? "N" : p.id === "novita" ? "nv" : p.id === "custom" ? "BG" : "OR"; return <div className="provider"><div className={`provider-mark ${p.id}`}>{mark}</div><div className="provider-text"><b>{p.name}</b><small>{p.model || p.description}</small></div><div className="tags"><span className={p.ready ? "good" : p.configured ? "warn" : "off"}>{p.ready ? "Готов" : p.configured ? (p.kind === "cloud" ? "Липсва цена" : "Не е готов") : "Не е настроен"}</span>{p.kind === "cloud" && p.id !== "custom" && <span className={p.pricing_configured ? "good" : "warn"}>{p.pricing_configured ? "Цена: да" : "Цена: няма"}</span>}{p.id === "custom" && <span className="off">GPU време</span>}</div></div>; }
function Roadmap({ icon, title, sub, status }: { icon: ReactNode; title: string; sub: string; status: string }) { return <div className="roadmap-item"><div>{icon}</div><span><b>{title}</b><small>{sub}</small></span><em>{status}</em></div>; }
