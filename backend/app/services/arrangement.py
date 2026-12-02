"""Lyric timing and multi-voice arrangement (duets, choir) on top of voice conversion.

* ``transcribe_words`` runs faster-whisper (CPU int8) on the separated vocal stem.
* ``align_lyrics`` matches the known lyric lines to those words in order, so
  every line gets start/end times (``lyric_timing`` in the song package).
* ``section_spans`` turns the timed lines into time ranges per lyric section
  ([Verse 1], [Chorus] ...), which is what duet and choir assignments use.
* ``plan_layers`` builds the vocal mix: each section is sung by voice A, B,
  both together, the original AI singer, or a choir (several detuned, delayed
  and panned doublings of the available voices).
"""

from __future__ import annotations

import difflib
import json
import re
import subprocess
from pathlib import Path

from app.services.arrangement_worker import WORKER_SOURCE

PART_MODES = ("A", "B", "AB", "harmony", "choir", "original")
_TAG = re.compile(r"^\s*\[([^\]\n]{1,60})\]\s*$")
_WORD = re.compile(r"[^\w']+", re.UNICODE)


class ArrangementError(RuntimeError):
    pass


def run_worker(job: dict, *, timeout: int = 3600) -> dict:
    from app.services import voice_clone

    if not voice_clone.engine_status()["installed"]:
        raise ArrangementError("Seed-VC environment is not installed")
    env = voice_clone._engine_env()
    env.pop("HF_HOME", None)  # faster-whisper models live in the normal HF cache
    completed = subprocess.run(
        [str(voice_clone.engine_python()), "-c", WORKER_SOURCE, json.dumps(job, ensure_ascii=False)],
        check=False, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout,
        creationflags=voice_clone._flags(), env=env,
    )
    marker = "@@RESULT@@"
    if completed.returncode != 0 or marker not in completed.stdout:
        raise ArrangementError(f"worker {job.get('cmd')} failed: {(completed.stderr or completed.stdout)[-600:]}")
    return json.loads(completed.stdout.rsplit(marker, 1)[1])


# ------------------------------------------------------------------ lyric timing

def parse_lyrics(lyrics: str) -> tuple[list[dict], list[dict]]:
    """Return (sections, lines). Each line carries the index of its section."""
    sections: list[dict] = []
    lines: list[dict] = []
    for raw in (lyrics or "").splitlines():
        text = raw.strip()
        if not text:
            continue
        tag = _TAG.match(text)
        if tag:
            sections.append({"index": len(sections), "label": tag.group(1).strip()})
            continue
        if not sections:
            sections.append({"index": 0, "label": "Verse"})
        lines.append({"text": text, "section": sections[-1]["index"]})
    return sections, lines


def _norm(text: str) -> str:
    return " ".join(_WORD.sub(" ", text.lower()).split())


def transcribe_words(vocals: Path, *, language: str = "bg", cache: Path | None = None, lyrics: str = "") -> list[dict]:
    if cache and cache.is_file():
        return json.loads(cache.read_text(encoding="utf-8"))
    prompt = " ".join(line["text"] for line in parse_lyrics(lyrics)[1]) if lyrics else ""
    words = run_worker({"cmd": "words", "audio": str(vocals), "language": language, "lyrics": prompt})["words"]
    if cache:
        cache.write_text(json.dumps(words, ensure_ascii=False), encoding="utf-8")
    return words


def align_lyrics(lyrics: str, words: list[dict], duration: float) -> list[dict]:
    """Sequentially match lyric lines to recognised words; interpolate the misses."""
    """Monotonic global alignment (dynamic programming): lines may be skipped by the
    singer and words may be noise, but order is kept, so a missed first chorus
    cannot steal the second one."""
    _, lines = parse_lyrics(lyrics)
    tokens = [_norm(w["word"]) for w in words]
    n_lines, n_words = len(lines), len(tokens)
    targets = [_norm(line["text"]) for line in lines]
    threshold = 0.42
    neg = float("-inf")
    # best[i][j]: max score aligning first i lines within first j words.
    best = [[neg] * (n_words + 1) for _ in range(n_lines + 1)]
    back: list[list[tuple | None]] = [[None] * (n_words + 1) for _ in range(n_lines + 1)]
    best[0] = [0.0] * (n_words + 1)
    for i in range(n_lines):
        size = max(1, len(targets[i].split()))
        for j in range(n_words + 1):
            base = best[i][j]
            if base == neg:
                continue
            if base > best[i + 1][j]:  # line not sung / not recognised
                best[i + 1][j], back[i + 1][j] = base, ("skip", j)
            for length in range(max(1, size - 2), size + 4):
                k = j + length
                if k > n_words:
                    break
                score = difflib.SequenceMatcher(None, targets[i], " ".join(tokens[j:k])).ratio()
                if score >= threshold and base + score > best[i + 1][k]:
                    best[i + 1][k], back[i + 1][k] = base + score, ("match", j, score)
        # Allow leaving words unused (noise, ad-libs) before the next line.
        for j in range(1, n_words + 1):
            if best[i + 1][j - 1] > best[i + 1][j]:
                best[i + 1][j], back[i + 1][j] = best[i + 1][j - 1], ("noise", j - 1)
    matches: dict[int, tuple[int, int, float]] = {}
    i, j = n_lines, max(range(n_words + 1), key=lambda col: best[n_lines][col])
    while i > 0:
        step = back[i][j]
        if step is None:
            break
        if step[0] == "noise":
            j = step[1]
            continue
        if step[0] == "match":
            matches[i - 1] = (step[1], j, step[2])  # word range [start, end) and score
            j = step[1]
        i -= 1
    timed: list[dict] = []
    for index, line in enumerate(lines):
        if index in matches:
            start, end, score = matches[index]
            timed.append({**line, "start": words[start]["start"], "end": words[end - 1]["end"], "heard": True, "score": round(score, 2),
                          "heard_words": words[start:end]})
        else:
            timed.append({**line, "start": None, "end": None, "heard": False, "score": 0.0})
    _interpolate(timed, duration)
    return timed


def _interpolate(timed: list[dict], duration: float) -> None:
    """Give unheard lines times between their heard neighbours (or the song edges)."""
    i = 0
    while i < len(timed):
        if timed[i]["heard"]:
            i += 1
            continue
        j = i
        while j < len(timed) and not timed[j]["heard"]:
            j += 1
        left = timed[i - 1]["end"] if i > 0 else duration * 0.05
        right = timed[j]["start"] if j < len(timed) else duration * 0.97
        if right <= left:
            right = left + 0.5 * (j - i)
        step = (right - left) / (j - i)
        for k in range(i, j):
            timed[k]["start"] = round(left + step * (k - i), 3)
            timed[k]["end"] = round(left + step * (k - i + 1) - min(0.1, step / 4), 3)
        i = j


# ------------------------------------------------------------------ sync with the real voice

FRAME = 0.02  # seconds per voice-activity frame


def voice_activity(vocals: Path) -> list[bool]:
    """Per 20 ms frame: is the voice on? Energy on the separated vocal stem, threshold from its own
    loudness, so quiet and loud songs work alike. Plain Python (the app ships without numpy)."""
    import array
    import math

    rate = 8000
    hop = int(rate * FRAME)
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(vocals), "-ac", "1", "-ar", str(rate), "-f", "s16le", "-"],
                         capture_output=True, check=True).stdout
    samples = array.array("h")
    samples.frombytes(raw[: len(raw) // 2 * 2])
    if len(samples) < hop:
        return []
    db = []
    for k in range(0, len(samples) - hop + 1, hop):
        chunk = samples[k:k + hop]
        energy = sum(s * s for s in chunk) / hop
        db.append(10 * math.log10(energy + 1e-3))
    ranked = sorted(db)
    def pct(p: float) -> float:
        return ranked[min(len(ranked) - 1, int(p / 100 * len(ranked)))]

    threshold = max(pct(20) + 18, pct(98) - 30)
    on = [v > threshold for v in db]
    # Close tiny gaps (consonants, breaths inside a phrase), then drop tiny blips.
    on = _fill_runs(on, False, 6)
    return _fill_runs(on, True, 4)


def _fill_runs(mask: list[bool], value: bool, max_len: int) -> list[bool]:
    out = list(mask)
    n, i = len(out), 0
    while i < n:
        if out[i] == value:
            j = i
            while j < n and out[j] == value:
                j += 1
            if j - i <= max_len and i > 0 and j < n:
                out[i:j] = [not value] * (j - i)
            i = j
        else:
            i += 1
    return out


def _runs(active: list[bool]) -> list[tuple[float, float]]:
    runs, start = [], None
    for k, on in enumerate(active + [False]):
        if on and start is None:
            start = k
        elif not on and start is not None:
            runs.append((start * FRAME, k * FRAME))
            start = None
    return runs


def _syllables(text: str) -> int:
    return max(1, len(re.findall(r"[aeiouyаъоуеиюяѝ]", text.lower())))


def refine_with_voice(timed: list[dict], active: list[bool]) -> list[dict]:
    """Move line edges onto the moments the voice really starts and stops.

    * a heard line starts at the voice onset nearest its first recognised word (whisper is often
      0.1-0.5 s late or early on singing) and ends where that phrase falls silent;
    * lines whisper did not catch are laid only over the sung parts between their heard
      neighbours (not over instrumental gaps), in proportion to their syllables;
    * every line gets word times: recognised words keep theirs, the rest share the line by syllables.
    """
    if not active:
        return timed
    runs = _runs(active)
    starts = [a for a, _ in runs]

    def onset_near(t: float, before: float = 0.6, after: float = 0.4) -> float | None:
        close = [s for s in starts if t - before <= s <= t + after]
        return min(close, key=lambda s: abs(s - t)) if close else None

    def offset_after(t: float, limit: float) -> float | None:
        ends = [b for a, b in runs if a < t + 0.05 <= b + 0.6 and b <= limit]
        return max(ends) if ends else None

    for line in timed:
        if line["heard"]:
            snapped = onset_near(line["start"])
            if snapped is not None:
                line["start"] = round(snapped, 3)

    # Unheard stretches: spread over voiced time between the heard neighbours.
    i = 0
    while i < len(timed):
        if timed[i]["heard"]:
            i += 1
            continue
        j = i
        while j < len(timed) and not timed[j]["heard"]:
            j += 1
        left = timed[i - 1]["end"] if i > 0 else 0.0
        right = timed[j]["start"] if j < len(timed) else len(active) * FRAME
        voiced = [(max(a, left), min(b, right)) for a, b in runs if b > left and a < right]
        voiced = [(a, b) for a, b in voiced if b - a > 0.1]
        total = sum(b - a for a, b in voiced)
        if total > 0.5 * (j - i):
            weights = [_syllables(timed[k]["text"]) for k in range(i, j)]
            budget = [total * w / sum(weights) for w in weights]
            cursor_run, offset = 0, 0.0
            for k, need in zip(range(i, j), budget):
                a, b = voiced[cursor_run]
                start = a + offset
                remaining = need
                while remaining > 1e-6:
                    a, b = voiced[cursor_run]
                    room = b - (a + offset)
                    if remaining < room or cursor_run == len(voiced) - 1:
                        offset += min(remaining, room)
                        remaining = 0
                    else:
                        remaining -= room
                        cursor_run += 1
                        offset = 0.0
                a, _ = voiced[cursor_run]
                timed[k]["start"], timed[k]["end"] = round(start, 3), round(a + offset, 3)
                timed[k]["placed"] = "voice"
        i = j

    for idx, line in enumerate(timed):
        limit = timed[idx + 1]["start"] if idx + 1 < len(timed) and timed[idx + 1]["start"] is not None else len(active) * FRAME
        end = offset_after(line["end"], limit)
        if end is not None and end > line["start"]:
            line["end"] = round(min(end, limit), 3)
        line["words"] = _word_times(line)
    return timed


def _word_times(line: dict) -> list[dict]:
    """Times for every written word of the line: recognised words matched in order, the rest
    filled in between by syllables."""
    written = [w for w in line["text"].split() if _norm(w)]
    if not written or line.get("start") is None:
        return []
    heard = line.get("heard_words") or []
    times: list[tuple[float, float] | None] = [None] * len(written)
    h = 0
    for k, word in enumerate(written):
        for look in range(h, min(h + 3, len(heard))):
            if difflib.SequenceMatcher(None, _norm(word), _norm(heard[look]["word"])).ratio() >= 0.6:
                times[k] = (heard[look]["start"], heard[look]["end"])
                h = look + 1
                break
    anchors = [(-1, line["start"])] + [(k, t[0]) for k, t in enumerate(times) if t] + [(len(written), line["end"])]
    for (ka, ta), (kb, tb) in zip(anchors, anchors[1:]):
        gap = list(range(ka + 1, kb))
        if not gap:
            continue
        span_start = times[ka][1] if ka >= 0 and times[ka] else ta
        weights = [_syllables(written[k]) for k in gap]
        step = max(0.0, tb - span_start) / sum(weights)
        cursor = span_start
        for k, w in zip(gap, weights):
            times[k] = (cursor, cursor + step * w)
            cursor += step * w
    return [{"text": word, "start": round(a, 3), "end": round(b, 3)} for word, (a, b) in zip(written, times)]


# ------------------------------------------------------------------ forced alignment (MMS)

_CYRILLIC = {
    "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ж": "zh", "з": "z", "и": "i", "й": "y",
    "к": "k", "л": "l", "м": "m", "н": "n", "о": "o", "п": "p", "р": "r", "с": "s", "т": "t", "у": "u",
    "ф": "f", "х": "h", "ц": "ts", "ч": "ch", "ш": "sh", "щ": "sht", "ъ": "a", "ь": "y", "ю": "yu", "я": "ya",
    "ѝ": "i", "ё": "yo", "ы": "y", "э": "e", "є": "ye", "і": "i", "ї": "yi",
}


def romanise(word: str) -> str:
    """The MMS aligner knows only a-z, ' and -: Bulgarian is spelled out the way it is pronounced."""
    out = []
    for ch in word.lower():
        if ch in _CYRILLIC:
            out.append(_CYRILLIC[ch])
        elif "a" <= ch <= "z" or ch == "'":
            out.append(ch)
    return "".join(out)


def forced_align_lyrics(lyrics: str, vocals: Path, duration: float) -> list[dict]:
    """Every written word placed where it is sung (MMS forced alignment on the vocal stem).

    Raises ArrangementError when the aligner is not available, so callers can fall back to whisper."""
    _, lines = parse_lyrics(lyrics)
    written = [[w for w in line["text"].split()] for line in lines]
    result = run_worker({"cmd": "align", "audio": str(vocals), "lines": [[romanise(w) for w in ws] for ws in written]},
                        timeout=5400)
    placed: dict[tuple[int, int], dict] = {(w["line"], w["word"]): w for w in result["words"]}
    timed = []
    for li, line in enumerate(lines):
        words = []
        for wi, text in enumerate(written[li]):
            hit = placed.get((li, wi))
            if hit:
                words.append({"text": text, "start": hit["start"], "end": hit["end"], "score": hit["score"]})
        # Words with no letters (numbers, dashes) borrow the time of their neighbours.
        if not words:
            timed.append({**line, "start": None, "end": None, "heard": False, "score": 0.0, "words": []})
            continue
        score = sum(w["score"] for w in words) / len(words)
        timed.append({**line, "start": words[0]["start"], "end": words[-1]["end"], "heard": score >= 0.2,
                      "score": round(score, 2), "words": words, "aligner": "mms"})
    _interpolate(timed, duration)
    for line in timed:
        if not line["words"] and line["start"] is not None:
            line["words"] = _word_times(line)
    return timed


MMS_MIN_SCORE = 0.3  # mean aligner confidence a line needs before its word times replace whisper's


def mms_words_in_lines(timed: list[dict], vocals: Path) -> list[dict]:
    """Word times from the MMS aligner, run only inside the window of each timed line.

    Aligning the whole song at once drifts on sung vocals (ad-libs, reverb, lines the model did not
    sing): measured on three songs it was worse than whisper. Inside a line's own window it cannot
    drift. Lines where the aligner is unsure keep their whisper / syllable word times."""
    windows, owners = [], []
    for index, line in enumerate(timed):
        if line.get("start") is None or not line.get("heard"):
            continue
        before = timed[index - 1]["end"] if index and timed[index - 1].get("end") is not None else 0.0
        after = timed[index + 1]["start"] if index + 1 < len(timed) and timed[index + 1].get("start") is not None else line["end"] + 1.0
        start = max(before, line["start"] - 0.3)
        end = min(max(after, line["end"]), line["end"] + 0.4)
        windows.append({"start": round(start, 3), "end": round(end, 3), "words": [romanise(w) for w in line["text"].split()]})
        owners.append(index)
    if not windows:
        return timed
    result = run_worker({"cmd": "align", "audio": str(vocals), "segments": windows}, timeout=5400)
    for index, placed in zip(owners, result["segments"]):
        line = timed[index]
        written = line["text"].split()
        if not placed or len(placed) < len([w for w in written if romanise(w)]):
            continue
        score = sum(w["score"] for w in placed) / len(placed)
        if score < MMS_MIN_SCORE:
            continue
        by_index = {w["word"]: w for w in placed}
        words, last = [], line["start"]
        for wi, text in enumerate(written):
            hit = by_index.get(wi)
            start, end = (hit["start"], hit["end"]) if hit else (last, last)
            words.append({"text": text, "start": round(max(start, line["start"]), 3), "end": round(max(end, start), 3)})
            last = end
        line["words"], line["aligner"] = words, "mms"
    return timed


def time_lyrics(lyrics: str, vocals: Path, duration: float, *, language: str = "bg", cache: Path | None = None) -> list[dict]:
    """Whisper words matched to the lyrics and pulled onto the real voice; then, when the aligner
    is installed, exact word times from MMS inside each line."""
    words = transcribe_words(vocals, language=language, cache=cache, lyrics=lyrics)
    timed = refine_with_voice(align_lyrics(lyrics, words, duration), voice_activity(vocals))
    try:
        return mms_words_in_lines(timed, vocals)
    except (ArrangementError, subprocess.SubprocessError, KeyError, ValueError):
        return timed


def section_spans(lyrics: str, timed: list[dict], duration: float) -> list[dict]:
    """Time range of every lyric section; sections without lines borrow the gap they sit in."""
    sections, _ = parse_lyrics(lyrics)
    for section in sections:
        own = [line for line in timed if line["section"] == section["index"]]
        section["lines"] = len(own)
        section["start"] = round(max(0.0, own[0]["start"] - 0.35), 3) if own else None
        section["end"] = round(own[-1]["end"] + 0.35, 3) if own else None
    # Fill empty sections and close gaps so spans tile the song.
    previous_end = 0.0
    for idx, section in enumerate(sections):
        if section["start"] is None:
            following = next((s["start"] for s in sections[idx + 1:] if s["start"] is not None), duration)
            section["start"], section["end"] = previous_end, following
        else:
            section["start"] = max(section["start"], previous_end)
        previous_end = section["end"]
    # Tile the song: each section runs until the next one starts (instrumental gaps
    # stay with the section before them, so no sung note falls outside every span).
    for current, following in zip(sections, sections[1:]):
        current["end"] = following["start"]
    if sections:
        sections[0]["start"] = 0.0
        sections[-1]["end"] = max(sections[-1]["end"], duration)
    return sections


def lyric_timing(timed: list[dict]) -> list[dict]:
    """Contract shape for the song package (``words`` is optional for older readers)."""
    return [{"start": line["start"], "end": line["end"], "text": line["text"], "heard": line["heard"],
             **({"words": line["words"]} if line.get("words") else {})} for line in timed]


# ------------------------------------------------------------------ arrangement

def is_chorus(label: str) -> bool:
    """[Chorus], [Chorus 2], [Припев] — but not [Pre-Chorus] / [Post-Chorus]."""
    return bool(re.match(r"^\s*(chorus|припев|refrain|hook)\b", label.strip().lower()))


def default_parts(sections: list[dict], *, duet: bool) -> dict[int, str]:
    """Sensible duet: A sings odd verses, B even verses, both on choruses; choir only if asked."""
    parts = {}
    verse_count = 0
    for section in sections:
        label = section["label"].lower()
        if not section.get("lines"):
            continue
        if not duet:
            parts[section["index"]] = "A"
        elif is_chorus(section["label"]):
            parts[section["index"]] = "AB"
        elif "verse" in label or "куплет" in label:
            verse_count += 1
            parts[section["index"]] = "A" if verse_count % 2 else "B"
        else:
            parts[section["index"]] = "AB"
    return parts


def plan_layers(*, spans: list[dict], parts: dict[int, str], converted: dict[str, Path], original: Path) -> list[dict]:
    """Translate section assignments into mix layers for the worker."""
    # (voice, together) -> spans; voices singing together drop 3 dB each and spread slightly.
    segments: dict[tuple[str, bool], list[tuple[float, float]]] = {}
    choir: list[tuple[float, float]] = []
    for section in spans:
        mode = parts.get(section["index"], "A")
        span = (section["start"], section["end"])
        if mode == "choir":
            choir.append(span)
            continue
        voices = [v for v in ("A", "B") if v in converted] if mode == "AB" else ["A"] if mode == "harmony" else [mode]
        for voice in voices:
            key = voice if voice in converted or voice == "original" else "A"
            segments.setdefault((key, len(voices) > 1), []).append(span)
    layers = []
    for (key, together), spans_for_key in segments.items():
        path = original if key == "original" else converted[key]
        pan = (-0.2 if key == "A" else 0.2) if together else 0.0
        layers.append({"path": str(path), "segments": spans_for_key, "gain_db": -3.0 if together else 0.0, "pan": pan})
    if choir:
        # Lead stays clear in the centre; doublings are only the cloned voices (the
        # original AI singer has a different timbre and smears consonants), with
        # small delays and pitch-only detune (rendered by Rubber Band, no timing drift).
        voices = [converted[k] for k in ("A", "B") if k in converted]
        spreads = [(0, 0, 0.0, 0.0), (11, 7, -0.6, -9.0), (19, -7, 0.6, -9.0), (27, 4, -0.9, -11.0)]
        for index, (delay, cents, pan, gain) in enumerate(spreads):
            voice = voices[index % len(voices)]
            layers.append({"path": str(voice), "segments": choir, "delay_ms": delay, "cents": cents, "pan": pan,
                           "gain_db": gain})
    return layers


# ------------------------------------------------------------------ per-line parts

def apply_line_parts(spans: list[dict], parts: dict[int, str], timed: list[dict],
                     line_parts: dict[int, str]) -> tuple[list[dict], dict[int, str]]:
    """Carve per-line overrides out of the section spans.

    Returns pieces (index, start, end) that tile the song plus their modes, so the
    normal ``plan_layers`` can mix a duet line by line.
    """
    pieces = [(s["start"], s["end"], parts.get(s["index"], "A")) for s in spans]
    for line_index, mode in sorted(line_parts.items()):
        if line_index < 0 or line_index >= len(timed):
            continue
        line = timed[line_index]
        start, end = max(0.0, line["start"] - 0.2), line["end"] + 0.2
        carved = []
        for a, b, m in pieces:
            if b <= start or a >= end:
                carved.append((a, b, m))
                continue
            if a < start:
                carved.append((a, start, m))
            carved.append((max(a, start), min(b, end), mode))
            if b > end:
                carved.append((end, b, m))
        pieces = carved
    out_spans, out_parts = [], {}
    for index, (a, b, m) in enumerate(p for p in pieces if p[1] - p[0] > 0.01):
        out_spans.append({"index": index, "start": round(a, 3), "end": round(b, 3)})
        out_parts[index] = m
    return out_spans, out_parts


# ------------------------------------------------------------------ diatonic harmony

_NOTE = {"c": 0, "d": 2, "e": 4, "f": 5, "g": 7, "a": 9, "b": 11}
_MAJOR = [0, 2, 4, 5, 7, 9, 11]
_MINOR = [0, 2, 3, 5, 7, 8, 10]


def parse_key(keyscale: str | None) -> tuple[int, list[int]] | None:
    """'D minor' / 'F# major' / 'Bbm' -> (tonic pitch class, scale pitch classes)."""
    text = (keyscale or "").strip().lower().replace("♯", "#").replace("♭", "b")
    match = re.match(r"^([a-g])\s*([#b]?)\s*(m(?:in(?:or)?)?|maj(?:or)?)?\b", text)
    if not match:
        return None
    tonic = (_NOTE[match.group(1)] + {"#": 1, "b": -1, "": 0}[match.group(2)]) % 12
    minor = bool(match.group(3)) and match.group(3).startswith("m") and not match.group(3).startswith("maj")
    return tonic, [(tonic + step) % 12 for step in (_MINOR if minor else _MAJOR)]


def diatonic_shift(midi: int, scale: list[int], steps: int) -> int:
    """Semitones from ``midi`` to the scale note ``steps`` degrees above (2 = third, 4 = fifth)."""
    pc = midi % 12
    degree = min(range(7), key=lambda d: min((pc - scale[d]) % 12, (scale[d] - pc) % 12))
    target = scale[(degree + steps) % 7]
    return (target - scale[degree]) % 12 or 12


def harmony_segments(notes: list[list], key: tuple[int, list[int]], interval: str = "third") -> dict[int, list[tuple[float, float]]]:
    """Group sung notes by the semitone shift that keeps the harmony in key."""
    steps = {"third": 2, "fifth": 4, "sixth": 5}.get(interval, 2)
    _, scale = key
    groups: dict[int, list[tuple[float, float]]] = {}
    for start, end, midi in notes:
        shift = diatonic_shift(int(midi), scale, steps)
        bucket = groups.setdefault(shift, [])
        if bucket and start - bucket[-1][1] < 0.06:
            bucket[-1] = (bucket[-1][0], end)
        else:
            bucket.append((start, end))
    return groups


def intersect(segments: list[tuple[float, float]], windows: list[tuple[float, float]]) -> list[tuple[float, float]]:
    out = []
    for a, b in segments:
        for c, d in windows:
            lo, hi = max(a, c), min(b, d)
            if hi - lo > 0.02:
                out.append((lo, hi))
    return out
