import { useEffect, useState } from "react";
import { Minus, Plus, X } from "lucide-react";

export type Choir = "none" | "backing" | "chorus";
export type StyleMixValue = { second: string; share: number; duet: boolean; choir: Choir };
export type StyleMixResult = { caption: string; mood: string; bpm: [number, number]; vocal_tags: string[] };
type GenreLike = { id: string; label: string };

export const DEFAULT_MIX: StyleMixValue = { second: "", share: 0.3, duet: false, choir: "none" };
const MIN = 0.1, MAX = 0.5, STEP = 0.05;
const clampShare = (value: number) => Math.round(Math.min(MAX, Math.max(MIN, value)) * 100) / 100;

// The blended caption, mood and tempo from the backend (computed, free); refreshed 250 ms after a change.
export function useStyleMix(main: string, value: StyleMixValue): StyleMixResult | null {
  const [result, setResult] = useState<StyleMixResult | null>(null);
  const { second, share, duet, choir } = value;
  useEffect(() => {
    if (!main) { setResult(null); return; }
    let alive = true;
    const timer = window.setTimeout(() => {
      void fetch("/api/v1/music/style-mix", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ main, second, share, duet, choir }) })
        .then((response) => response.ok ? response.json() : null)
        .then((data) => { if (alive) setResult(data); })
        .catch(() => { if (alive) setResult(null); });
    }, 250);
    return () => { alive = false; window.clearTimeout(timer); };
  }, [main, second, share, duet, choir]);
  return result;
}

// The same voice tags the backend adds (style_mix.py), for when the style-mix call failed.
export function fallbackVocalTags(duet: boolean, choir: Choir): string[] {
  return [...(duet ? ["male and female duet vocals"] : []), ...(choir === "backing" ? ["choir backing vocals"] : choir === "chorus" ? ["choir in chorus"] : [])];
}

// Middle of the blended tempo range, used only when a second style is mixed in.
export const blendBpm = (result: StyleMixResult | null) => (result ? Math.round((result.bpm[0] + result.bpm[1]) / 2) : null);

// Song prompt: the style tags plus the chosen voice tags. The person's voice choice wins: a gendered voice tag
// in the style text ("female lead vocal") is dropped, and with a duet every single-voice tag is dropped.
export function withVoices(style: string, tags: string[], duet = false): string {
  const single = duet ? /\bvocals?$/i : /\b(male|female|man|woman)\b.*\bvocals?$/i;
  const parts = style.split(",").map((tag) => tag.trim()).filter((tag) => tag && !single.test(tag));
  const have = new Set(parts.map((tag) => tag.toLowerCase()));
  return [...parts, ...tags.filter((tag) => !have.has(tag.toLowerCase()))].join(", ");
}

export function StyleMixControls({ genres, main, value, onChange, showVoices = true }: { genres: GenreLike[]; main: string; value: StyleMixValue; onChange: (next: StyleMixValue) => void; showVoices?: boolean }) {
  const [open, setOpen] = useState(Boolean(value.second));
  useEffect(() => { if (value.second) setOpen(true); }, [value.second]);
  const set = (patch: Partial<StyleMixValue>) => onChange({ ...value, ...patch });
  const options = genres.filter((genre) => genre.id !== main);
  const percent = Math.round(value.share * 100);
  return <div className="style-mix">
    {!open ? <button type="button" className="link-button" onClick={() => setOpen(true)}><Plus size={14} />Добави втори стил</button>
      : <div className="style-mix-row">
        <select value={value.second} onChange={(event) => set({ second: event.target.value })} aria-label="Втори стил"><option value="">Втори стил…</option>{options.map((genre) => <option key={genre.id} value={genre.id}>{genre.label}</option>)}</select>
        {value.second && <div className="style-mix-share">
          <button type="button" className="icon-button" aria-label="По-малко влияние" disabled={value.share <= MIN} onClick={() => set({ share: clampShare(value.share - STEP) })}><Minus size={14} /></button>
          <input type="range" min={MIN} max={MAX} step={STEP} value={value.share} onChange={(event) => set({ share: clampShare(Number(event.target.value)) })} aria-label="Влияние на втория стил" />
          <button type="button" className="icon-button" aria-label="Повече влияние" disabled={value.share >= MAX} onClick={() => set({ share: clampShare(value.share + STEP) })}><Plus size={14} /></button>
          <b>{percent}%</b>
        </div>}
        <button type="button" className="icon-button" aria-label="Махни втория стил" onClick={() => { set({ second: "", share: DEFAULT_MIX.share }); setOpen(false); }}><X size={14} /></button>
      </div>}
    {showVoices && <div className="style-mix-row">
      <label className="style-mix-check"><input type="checkbox" checked={value.duet} onChange={(event) => set({ duet: event.target.checked })} />Дует (мъжки и женски глас)</label>
      <label className="style-mix-check">Хор<select value={value.choir} onChange={(event) => set({ choir: event.target.value as Choir })}><option value="none">Без хор</option><option value="backing">В заден план</option><option value="chorus">В припева</option></select></label>
    </div>}
  </div>;
}
