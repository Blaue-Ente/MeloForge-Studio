# Style mix, duet/choir, AI director's note — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A second style with an influence slider, duet and choir switches, and an "Напиши с AI" button for the clip director's note.

**Architecture:** One pure backend module `app/services/style_mix.py` computes the blended caption, mood, BPM and vocal tags; `POST /api/v1/music/style-mix` exposes it so Fast mode and Music Studio show the same result. The lyrics writer gets `duet`/`choir` flags. `POST /api/v1/music/director-note` reads the song's lyrics and asks the routed text model for a short note.

**Tech Stack:** FastAPI + Pydantic, pytest (no network), React + TypeScript (Vite).

**Spec:** `docs/superpowers/specs/2026-12-03-style-mix-duet-director-note-design.md`

## Global Constraints

- Slider: 10–50 %, default 30 %, step 5 %. Backend accepts `share` 0.1–0.5.
- Caption tags: duet `male and female duet vocals`; choir backing `choir backing vocals`; choir chorus `choir in chorus`.
- Lyrics tags for a duet: `[Verse 1 - male]`, `[Verse 2 - female]`, `[Chorus - duet]`; choir in chorus: `[Chorus - choir]`.
- Director's note: Bulgarian, 1–3 sentences, ≤ 400 characters, ~200 output tokens, paid only on click.
- Lyrics the person typed are never rewritten; only caption tags change.
- Tests run from `backend` with `PYTHONPATH=.`; they never touch the network.
- Hit analysis stays on the main genre only.

## Review Focus

1. Second style equal to the main style → treated as no second style (caption unchanged, no "with X influences").
2. Unknown genre id in style-mix → 404 with a Bulgarian message, not a 500.
3. Director's note for a song with no lyrics or `[Instrumental]` → still works, from title/genre/mood only.
4. Model answer longer than 400 characters or wrapped in quotes/markdown → trimmed at a sentence end and cleaned.
5. Fast mode: duet on while a cloned voice is selected → duet wins; the singer picker is hidden and `singer` resets to `male`.

---

### Task 1: Style blend and vocal tags (backend)

**Files:**
- Create: `backend/app/services/style_mix.py`
- Modify: `backend/app/schemas.py` (add `StyleMixRequest`), `backend/app/main.py` (route)
- Test: `backend/tests/test_style_mix.py`

**Interfaces:**
- Produces:
  - `vocal_tags(duet: bool, choir: Literal["none","backing","chorus"]) -> list[str]`
  - `blend_styles(main: GenrePreset, second: GenrePreset | None, share: float, duet=False, choir="none") -> dict` with keys `caption: str`, `mood: str`, `bpm: [int, int]`, `vocal_tags: list[str]`.
  - `StyleMixRequest{main: str, second: str = "", share: float = 0.3 (0.1–0.5), duet: bool = False, choir: Literal["none","backing","chorus"] = "none"}`; ids use pattern `^[a-z0-9_-]*$`.
  - `POST /api/v1/music/style-mix` → `blend_styles(...)` result; 404 `"Непознат жанр."` for an unknown id.

- [ ] **Step 1: Write the failing tests** in `test_style_mix.py`:

```python
def test_no_second_style_keeps_main_caption():
    r = blend_styles(GENRES["pop"], None, 0.3)
    assert r["caption"] == GENRES["pop"].caption and r["mood"] == GENRES["pop"].mood and r["bpm"] == [95, 125]

def test_second_style_adds_tags_by_share():
    low = blend_styles(GENRES["balkan"], GENRES["synthwave"], 0.1)
    high = blend_styles(GENRES["balkan"], GENRES["synthwave"], 0.5)
    syn = [t.strip() for t in GENRES["synthwave"].caption.split(",")]
    assert low["caption"].startswith(GENRES["balkan"].caption)
    assert sum(t in low["caption"] for t in syn) == 1          # round(5*0.1*2) = 1
    assert all(t in high["caption"] for t in syn)
    assert high["caption"].endswith("balkan pop with synthwave influences")

def test_bpm_and_mood_are_weighted():
    r = blend_styles(GENRES["balkan"], GENRES["synthwave"], 0.3)
    assert r["bpm"] == [95, 126]   # round(95*.7+95*.3), round(130*.7+118*.3 = 126.4)
    assert r["mood"] == "passionate, festive, nostalgic"
    assert blend_styles(GENRES["balkan"], GENRES["synthwave"], 0.2)["mood"] == "passionate, festive"

def test_same_second_style_is_ignored():
    assert blend_styles(GENRES["pop"], GENRES["pop"], 0.5) == blend_styles(GENRES["pop"], None, 0.5)

def test_vocal_tags_end_the_caption():
    r = blend_styles(GENRES["pop"], None, 0.3, duet=True, choir="chorus")
    assert r["vocal_tags"] == ["male and female duet vocals", "choir in chorus"]
    assert r["caption"].endswith("male and female duet vocals, choir in chorus")
    assert vocal_tags(False, "backing") == ["choir backing vocals"] and vocal_tags(False, "none") == []

def test_style_mix_route_rejects_unknown_genre():
    with pytest.raises(HTTPException) as exc:
        asyncio.run(main.music_style_mix(StyleMixRequest(main="nope")))
    assert exc.value.status_code == 404
```

- [ ] **Step 2: Run** `cd backend; $env:PYTHONPATH="."; .venv\Scripts\python -m pytest tests/test_style_mix.py -q` — Expected: FAIL (module missing).
- [ ] **Step 3: Implement.** Tags = caption split on `,` and stripped. Main label word for the "with … influences" phrase is the first tag of each caption (`balkan pop`, `synthwave`). Duplicates (case-insensitive) dropped. Mood adds the second's first mood word when `share >= 0.3`. Vocal tags appended last. Route `music_style_mix` next to `music_genres`.
- [ ] **Step 4: Run** the same command — Expected: 6 passed.
- [ ] **Step 5: Commit** `feat: computed style mix with duet and choir tags`.

### Task 2: Duet and choir in the lyrics writer

**Files:**
- Modify: `backend/app/services/lyrics.py` (`lyrics_writer_messages`), `backend/app/schemas.py` (`LyricsDraftRequest`), `backend/app/main.py:556`
- Test: `backend/tests/test_trends.py` (next to `test_lyrics_prompt_includes_trend_brief`)

**Interfaces:**
- Consumes: nothing from Task 1.
- Produces: `lyrics_writer_messages(..., duet: bool = False, choir: str = "none")`; `LyricsDraftRequest.duet: bool = False`, `.choir: Literal["none","backing","chorus"] = "none"`.

- [ ] **Step 1: Failing test**

```python
def test_lyrics_prompt_asks_for_duet_and_choir_tags():
    msgs = lyrics_writer_messages(prompt="p", genre="pop", mood="", language="bg", duration_seconds=90, duet=True, choir="chorus")
    text = msgs[1]["content"]
    assert "[Verse 1 - male]" in text and "[Verse 2 - female]" in text and "[Chorus - duet]" in text
    assert "[Chorus - choir]" in text
    plain = lyrics_writer_messages(prompt="p", genre="pop", mood="", language="bg", duration_seconds=90)[1]["content"]
    assert "duet" not in plain and "choir" not in plain
```

- [ ] **Step 2: Run** `pytest tests/test_trends.py -q` — Expected: FAIL (unexpected keyword `duet`).
- [ ] **Step 3: Implement.** Add one user-prompt line per flag. Choir `"backing"`: ask for a backing choir and `(choir: …)` echo lines in the chorus. Pass both fields from `draft_lyrics`.
- [ ] **Step 4: Run** — Expected: all passed.
- [ ] **Step 5: Commit** `feat: lyrics writer splits a duet and adds a choir`.

### Task 3: Director's note route

**Files:**
- Create: `backend/app/services/director_note.py`
- Modify: `backend/app/schemas.py` (`DirectorNoteRequest`), `backend/app/main.py`
- Test: `backend/tests/test_director_note.py`

**Interfaces:**
- Produces:
  - `director_note_messages(*, lyrics: str, title: str, genre: str, mood: str, kind: Literal["lyrics","atelier"], mode: Literal["stills","mixed","video"]) -> list[dict]`
  - `clean_note(text: str, limit: int = 400) -> str` — strips quotes, markdown, `Бележки:`-style labels; cuts at the last sentence end within `limit`.
  - `DirectorNoteRequest{song_job_id: str (1–64), kind: Literal["lyrics","atelier"], mode: Literal["stills","mixed","video"] = "stills", provider: ProviderName | None = None}`
  - `POST /api/v1/music/director-note` → `{notes, provider, model, estimated_cost_usd}`; 404 for an unknown song.

- [ ] **Step 1: Failing tests**

```python
def test_prompt_matches_kind_and_mode():
    lyr = director_note_messages(lyrics="[Chorus]\nла", title="T", genre="pop", mood="", kind="lyrics", mode="stills")[0]["content"]
    vid = director_note_messages(lyrics="x", title="T", genre="pop", mood="", kind="atelier", mode="video")[0]["content"]
    assert "light" in lyr and "camera" in vid and "Bulgarian" in lyr and "400" in lyr

def test_instrumental_song_uses_title_and_genre():
    user = director_note_messages(lyrics="[Instrumental]", title="Нощ", genre="synthwave", mood="", kind="atelier", mode="mixed")[1]["content"]
    assert "Нощ" in user and "synthwave" in user and "[Instrumental]" not in user

def test_clean_note_trims_and_unquotes():
    long = "„" + "Кръчма в зимна нощ. " * 40 + "“"
    out = clean_note(long)
    assert len(out) <= 400 and out.endswith(".") and not out.startswith("„")
    assert clean_note("**Бележки:** Топла светлина.") == "Топла светлина."

def test_route_uses_song_lyrics(monkeypatch):   # fake jobs.get, choose_provider, create_chat_completion
    ...  # assert returned notes == cleaned fake content, the lyrics text reached the messages,
         # max_output_tokens passed == 200, unknown song_job_id -> HTTPException 404
```

- [ ] **Step 2: Run** `pytest tests/test_director_note.py -q` — Expected: FAIL (module missing).
- [ ] **Step 3: Implement.** Lyrics from `(song.result or {}).get("lyrics") or song.payload.get("lyrics")` (as `_run_visualizer` does), capped at 3000 chars. Routing like `music_trends`: `ChatRequest(messages, provider, max_output_tokens=200)`, `choose_provider`, `create_chat_completion`; `RoutingError` → `HTTPException(status, {"code","message"})`; empty answer → 502 `"AI не върна бележка. Опитай пак."`.
- [ ] **Step 4: Run** — Expected: all passed.
- [ ] **Step 5: Commit** `feat: AI director's note from the song's lyrics`.

### Task 4: Shared style controls + Fast mode

**Files:**
- Create: `frontend/src/StyleMix.tsx`
- Modify: `frontend/src/FastMode.tsx`, `frontend/src/studio.css`

**Interfaces:**
- Consumes: `POST /api/v1/music/style-mix` (Task 1), lyrics `duet`/`choir` (Task 2).
- Produces:
  - `type StyleMixValue = { second: string; share: number; duet: boolean; choir: "none"|"backing"|"chorus" }`, `DEFAULT_MIX = { second: "", share: 0.3, duet: false, choir: "none" }`
  - `useStyleMix(main: string, value: StyleMixValue): { caption: string; mood: string; bpm: [number, number]; vocal_tags: string[] } | null` (debounced 250 ms fetch)
  - `<StyleMixControls genres main value onChange showVoices />` — "+ Добави втори стил" link; once open: select (excludes main), `−`/range/`+` with "%" label (10–50, step 5), "✕" to remove; when `showVoices`: "Дует" checkbox and a "Хор" select (Без хор / В заден план / В припева).

- [ ] **Step 1:** Build `StyleMix.tsx`. In Fast mode, render it under the genre chips (step 0) with `showVoices`.
- [ ] **Step 2:** Fast mode wiring: lyrics request sends `prompt: mix.caption`, `mood: mix.mood`, `duet`, `choir`. Song prompt = `${style || mix.caption}` + (duet ? `, ${vocal_tags}` : `, ${vocal}${choir tags}`), without duplicating tags already in `style`. When duet is on, hide the singer choices in step 2, show a line "Дует: мъжки и женски глас", and set `singer` to `male`.
- [ ] **Step 3: Run** `cd frontend; npm run build` — Expected: build succeeds with no TS errors.
- [ ] **Step 4: Commit** `feat: second style, duet and choir in fast mode`.

### Task 5: Music Studio

**Files:**
- Modify: `frontend/src/App.tsx` (MusicStudio, near the genre select at line ~238)

**Interfaces:**
- Consumes: `StyleMixControls`, `useStyleMix`, `DEFAULT_MIX` (Task 4).

- [ ] **Step 1:** Render `StyleMixControls` (with `showVoices`) under the "Жанр" row. When the mix result changes and a second style or duet/choir is set, set `prompt` to `caption` and `mood`; `chooseGenre` resets the mix to `DEFAULT_MIX`. Lyrics request also sends `duet` and `choir`. Applying a hit brief keeps working as today (it overwrites prompt).
- [ ] **Step 2: Run** `npm run build` — Expected: success.
- [ ] **Step 3: Commit** `feat: style mix in Music Studio`.

### Task 6: "Напиши с AI" on the video page

**Files:**
- Modify: `frontend/src/VideoPage.tsx` (both "Бележки към режисьора" labels, lines ~234 and ~258)

**Interfaces:**
- Consumes: `POST /api/v1/music/director-note` (Task 3).

- [ ] **Step 1:** A small `secondary-button` "Напиши с AI" (Wand2 icon) beside each label; on click POST `{song_job_id, kind, mode: kind === "lyrics" ? "stills" : mode}`; busy text "Пиша…"; on success `setNotes(data.notes)` and a notice `"Написано от {model} · ~${cost}"` (cost to 4 decimals, "безплатно" when 0); errors as `error-text`. Notes change already resets an unconfirmed estimate.
- [ ] **Step 2: Run** `npm run build` — Expected: success.
- [ ] **Step 3: Commit** `feat: AI button for the director's note`.

### Task 7: Whole check

- [ ] Run full backend suite `pytest -q` (Expected: all pass, 164 + new), `ruff check app tests` (Expected: clean), `npm run build`.
- [ ] Dev server browser check: Fast mode mix slider and duet; Music Studio prompt updates; video page button with the text model (cost under a cent, the user's click). No song generation, no Modal calls.
