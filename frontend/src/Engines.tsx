import { useEffect, useState } from "react";
import { AudioLines, FileText, Settings2, Video } from "lucide-react";

export type EngineOption = { id: string; label: string; group: string; note: string; ready: boolean };
export type EngineTask = { choice: string; options: EngineOption[] };
export type EngineStatus = { lyrics: EngineTask; music: EngineTask; video: EngineTask; modal_budget: { spent_usd: number; limit_usd: number } };
type TaskId = "lyrics" | "music" | "video";

const TASKS: { id: TaskId; title: string; icon: JSX.Element }[] = [
  { id: "lyrics", title: "Текст на песните", icon: <FileText size={18} /> },
  { id: "music", title: "Музика", icon: <AudioLines size={18} /> },
  { id: "video", title: "Видео сцена", icon: <Video size={18} /> },
];

export function useEngines() {
  const [status, setStatus] = useState<EngineStatus | null>(null);
  const load = () => fetch("/api/v1/engines").then((r) => (r.ok ? r.json() : null)).then((d) => { if (d) setStatus(d); }).catch(() => undefined);
  useEffect(() => { void load(); }, []);
  async function choose(task: TaskId, choice: string): Promise<string> {
    const response = await fetch("/api/v1/engines", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ task, choice }) });
    const data = await response.json();
    if (!response.ok) throw new Error(typeof data.detail === "string" ? data.detail : "Изборът не се записа.");
    setStatus(data);
    return choice;
  }
  return { status, choose, reload: load };
}

const chosen = (task: EngineTask) => task.options.find((o) => o.id === task.choice);

/** One dropdown: every usable model for a task, grouped by where it runs. */
export function ModelSelect({ task, value, onChange, disabled }: { task: EngineTask; value: string; onChange: (id: string) => void; disabled?: boolean }) {
  const groups: [string, EngineOption[]][] = [];
  for (const option of task.options) {
    const last = groups[groups.length - 1];
    if (last && last[0] === option.group) last[1].push(option); else groups.push([option.group, [option]]);
  }
  if (!task.options.length) return <select disabled><option>Няма достъпен модел — добави ключ в Настройки</option></select>;
  return (
    <select value={value} disabled={disabled} onChange={(event) => onChange(event.target.value)}>
      {groups.map(([group, options]) => group
        ? <optgroup key={group} label={group}>{options.map((o) => <option key={o.id} value={o.id} disabled={!o.ready}>{o.label}</option>)}</optgroup>
        : options.map((o) => <option key={o.id} value={o.id}>{o.label}</option>))}
    </select>
  );
}

/** Compact line on every working screen: what is used right now, with a link to change it. */
export function EnginesStrip({ onChange }: { onChange: () => void }) {
  const { status } = useEngines();
  if (!status) return null;
  return (
    <div className="engines-strip">
      {TASKS.map((t) => <span key={t.id}>{t.icon}<b>{t.title}:</b> {chosen(status[t.id])?.label || "—"}</span>)}
      <span>Modal: ${status.modal_budget.spent_usd.toFixed(2)} / ${status.modal_budget.limit_usd.toFixed(0)}</span>
      <button className="link-button" onClick={onChange}><Settings2 size={15} /> Смени</button>
    </div>
  );
}

/** The one place to pick the model for each task. */
export function EnginesPanel() {
  const { status, choose, reload } = useEngines();
  const [notice, setNotice] = useState("");
  const [saving, setSaving] = useState("");
  async function pick(task: TaskId, id: string) {
    setSaving(task); setNotice("");
    try { await choose(task, id); setNotice("Записано."); }
    catch (error) { setNotice(error instanceof Error ? error.message : "Изборът не се записа."); }
    finally { setSaving(""); }
  }
  async function outsideSpend() {
    const value = window.prompt("Колко показва таблото на Modal за неща извън този компютър този месец (USD)?", "0");
    if (value === null) return;
    await fetch(`/api/v1/modal/budget/outside?usd=${Number(value.replace(",", ".")) || 0}`, { method: "POST" });
    void reload();
  }
  if (!status) return <section className="engines-panel"><p className="inline-notice">Зареждане…</p></section>;
  return (
    <section className="engines-panel">
      <div className="section-head"><div><small className="eyebrow">МОДЕЛИ</small><h3>Кой модел прави всяка задача</h3></div>
        <button className="link-button" onClick={() => void outsideSpend()} title="Общ месечен лимит за MeloForge и Atelier">Modal този месец: ${status.modal_budget.spent_usd.toFixed(2)} от ${status.modal_budget.limit_usd.toFixed(0)}</button></div>
      <div className="engines-grid">
        {TASKS.map((t) => {
          const task = status[t.id];
          return (
            <label key={t.id} className="engine-card">
              <span className="engine-title">{t.icon}<b>{t.title}</b></span>
              <ModelSelect task={task} value={task.choice} disabled={saving === t.id} onChange={(id) => void pick(t.id, id)} />
              <small className="engine-note">{chosen(task)?.note}</small>
            </label>
          );
        })}
      </div>
      {notice && <p className="inline-notice" role="status">{notice}</p>}
    </section>
  );
}
