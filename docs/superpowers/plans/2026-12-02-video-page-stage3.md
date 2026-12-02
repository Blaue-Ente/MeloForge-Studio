# Video page stage 3: publish from MeloForge, fixes in Atelier — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans. Steps use checkbox (`- [ ]`) syntax.

**Goal:** Every finished clip (four kinds) can be prepared for publishing into one folder from MeloForge, and an
Atelier clip can be fixed without a new paid clip: shift its text (whole or one line), or put in a new voice.

**Architecture:** Atelier owns publishing and fixes (API + clip page + CLI); MeloForge only calls it over HTTP. Long
publishing runs as an Atelier background job (`/api/publish/jobs`) that MeloForge polls. Visualizer and loop clips are
published from their MP4 files plus the song package (Atelier analyses the package from its lyric timing; no Whisper).
Lyric fixes are stored in the clip project as `lyric_shift` and applied to a copy of the analysis wherever lines are
drawn or written (render, Vork scene, SRT, Shorts); then the clip is put together again from what it has.

**Spec:** `docs/superpowers/specs/2026-12-02-video-page-design.md` (sections "Publish from MeloForge", "Fixes in Atelier").

## Global Constraints

- Free: no fix or publish may generate pictures or video or call a paid provider. Rerender reuses assets.
- Publish root: Atelier `publish_dir` (setting); on this machine set to `C:\Users\nikol\Desktop\Claude\Videos\Публикуване`.
- New audio is accepted only when its length matches the clip's (tolerance `max(0.5 s, 1 %)`).
- Programs stay separate: MeloForge passes local paths/ids over HTTP; no shared code.
- MeloForge tests refuse network calls; Atelier tests use fakes.
- UI text in Bulgarian.

## Rulings (builder's calls, spec "Left to the builder" or silent)

- Publish runs as an Atelier async job (in-memory job table; a restart loses only the progress view, never files).
- Folder: `<root>\<song>\<Клип вид дата>\` — the "Клипове" level is dropped so the user's folder is `Публикуване\<song>\`
  as decided; one subfolder per clip so two clips of one song never overwrite each other.
- Line identity for the nudge: `"<section id>:<line index>"`. Limits: whole text ±10 s, one line ±5 s.
- New audio replaces the clip's MP4 in place (video stream copied, audio re-encoded) and re-publishes the folder.

## Review Focus

- A shift that pushes a line before 0 or past the song end: clamped, never a negative time.
- Rerender after a shift must not regenerate pictures (assert the image service is not called).
- Publishing a file whose song package has no lyric timing: still publishes (no SRT, no text on Shorts).
- `POST /api/publish/open` must refuse folders outside the publish root.
- Replacing audio on a clip that is not done, or with a song of another length: refused with a clear message.

---

### Task A1 (Atelier): lyric shift
Files: `app/musicvideo/analysis.py` (`shift_lines(analysis, shift) -> SongAnalysis`), `service.py`
(`set_lyric_shift`, `effective_analysis`, use in `_run_steps`/`_run_lyrics`), `publish.py` (use effective analysis),
`server.py` (`POST /api/musicvideo/{name}/lyric-shift` {all, lines, rerender}), tests in `tests/test_musicvideo.py`.
Tests: shifted line and word times (clamped); unknown line key refused; rerender after shift draws shifted lines and
calls no image generation.

### Task A2 (Atelier): new audio
Files: `service.py` (`replace_audio(name, song_dir)`), `server.py` (`POST /api/musicvideo/{name}/audio`), tests.
Tests: length mismatch refused; not-done clip refused; matching song: audio stream replaced, `song` updated, analysis kept.

### Task A3 (Atelier): publish jobs and publishing a file
Files: `publish.py` (job table, `publish_video(videos, song_dir, source, lyrics_on_screen)`, progress for clips,
folder layout), `server.py` (`POST /api/publish/jobs`, `GET /api/publish/jobs/{id}`, `POST /api/publish/open`), tests in
`tests/test_publish.py`.
Tests: file publish makes 16x9 + 9x16 + Shorts/TikTok + texts from a package with timing; without timing still works;
job reaches `done` with the manifest; open outside root refused; clip folder is `<root>/<song>/Клип …`.

### Task A4 (Atelier): clip page and CLI
Files: `app/static/clip.js`, `app/static/index.html`, `app/musicvideo/cli.py`.
Clip page: "Текст" box (whole-text offset, per-line nudge, "Приложи (безплатно)"), "Смени звука" (song folder),
publish folder + "Отвори папката" + "Подготви отново". CLI: `musicvideo shift`, `musicvideo audio`, `publish-video`.
Check in the browser.

### Task M1 (MeloForge): proxies
Files: `services/atelier.py`, `main.py`, tests `tests/test_atelier_start.py`.
Routes: `POST /api/v1/atelier/publish` {kind: visualizer|loop, job_id} (exports the package without stems, sends both
MP4 paths) or {kind: atelier, project}; `GET /api/v1/atelier/publish/{id}`; `POST /api/v1/atelier/publish/open`;
`GET /api/v1/atelier/clips?song_job_id=`; `POST /api/v1/atelier/musicvideo/{project}/audio` {song_job_id}.

### Task M2 (MeloForge): UI
Files: `frontend/src/PublishPanel.tsx` (new), `VideoPage.tsx`, voice-swap result (`App.tsx`/`VoiceStudio.tsx`).
"Подготви за публикуване" on every finished clip, progress, folder + "Отвори папката"; on a finished voice swap of a
song that has an Atelier clip: "Сложи новия глас в клипа".

### Task V: setting, real check, review
Set Atelier `publish_dir` on this machine; publish a real visualizer clip and a real Atelier clip; shift text on a
real lyrics clip (free rerender); full suites in both repos; self-review; ask before push/PR.
