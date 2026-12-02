# Video page stage 2: loop without a seam, with text — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans. Steps use checkbox (`- [ ]`) syntax.

**Goal:** The "Кратка сцена в цикъл" clip repeats its AI scene with no visible cut and shows the song text at the bottom, in time.

**Architecture:** `services/composer.py` first renders one *loop unit* from the scene (its last X s crossfaded into its
start, so the unit ends on the frame it starts with), then repeats the unit to the song's length per aspect and burns
the lyric lines with `drawtext` (the visualizer's lines, lead and hold rules, shared through one helper in
`services/visualizer.py`). `POST /api/v1/media/compose` gains `show_lyrics` (default on); the loop form gets the
"Текст на екрана" checkbox.

**Tech Stack:** FFmpeg (`xfade`, `drawtext`), FastAPI, React.

**Spec:** `docs/superpowers/specs/2026-12-02-video-page-design.md` (section "Loop without a seam, with text").

## Global Constraints

- Free and local: no new paid call; the scene is generated once as today.
- Both outputs 16:9 (1280x720) and 9:16 (720x1280), audio from the mastered song, length = the song's.
- Lines: `timed_lyric_timeline` (show 0.25 s early, never overlap) from `lyric-timing.json`; without timing the
  visualizer's approximate spread. "[Instrumental]" songs get no text.
- Tests never touch the network (`backend/tests/conftest.py`).

## Review Focus

- A scene too short for a crossfade (< 2 s) or whose length cannot be read: falls back to today's hard-cut loop.
- A song shorter than one loop unit: output still has the song's length.
- Text with quotes, colons, Cyrillic: written through text files, never inline in the filter.
- Lyric timing fails (no stems, no aligner): clip still renders, with approximate timing.
- Old composition jobs (no `show_lyrics` in payload) still download.

---

### Task 1: Seamless loop unit (composer)

**Files:** Modify `backend/app/services/composer.py`; Test `backend/tests/test_composer_ffmpeg.py`.

- [ ] Test `test_looped_scene_has_no_jump_at_the_seam`: a 4 s 64x64 scene whose brightness ramps 0→240; song 9 s;
  decode the 16:9 output at 8x8 gray; the largest mean-brightness change between consecutive frames is < 40
  (today's hard cut jumps ~200). Output length within 0.2 s of the song.
- [ ] Run it: FAIL (jump at the seam).
- [ ] Implement `crossfade_seconds(scene: float) -> float` (`min(1.0, scene / 4)`, 0 below 2 s) and
  `_loop_unit(ffmpeg, scene, target) -> bool` (`trim X..D` xfade `trim 0..X`, offset `D-2X`, fps 30, crf 16);
  compose loops the unit with `-stream_loop -1`, else the scene as before.
- [ ] Run test file: PASS. Commit.

### Task 2: Lyrics burned in (composer + shared helper)

**Files:** Modify `services/visualizer.py` (extract `lyric_chains(workdir, width, height, timeline, last) ->
(list[str], str)` used by `build_filter_script`), `services/composer.py` (`timing`, `show_lyrics` params,
`-filter_complex_script`); Test `tests/test_composer_ffmpeg.py`, `tests/test_visualizer.py` stays green.

- [ ] Test `test_loop_burns_the_sung_line_at_its_time`: black scene, timing `[{"start":1.0,"end":2.0,"text":"Тест: \"а\""}]`,
  song 3 s; bottom-third brightness at t=1.5 clearly above t=0.3.
- [ ] Run: FAIL. Implement. Run composer + visualizer tests: PASS. Commit.

### Task 3: Route, request and form

**Files:** `schemas.py` (`ComposeRequest.show_lyrics: bool = True`), `main.py` (`create_composition` stores it,
`_run_composition` passes `timing=_sung_timing(...)` when on and lyrics are sung), `frontend/src/VideoPage.tsx`
(checkbox, default on, sent in `composeLoop`; progress text mentions the text); Test `tests/test_generation_routes.py`.

- [ ] Test: the compose route passes `show_lyrics=True` and the timing to `compose_song_video`; with
  `show_lyrics=False` no timing is asked for.
- [ ] Run: FAIL. Implement. Full backend suite + ruff + `npm run build`: PASS. Commit.

### Task 4: Real check

- [ ] Compose a loop from an existing finished scene and song on this machine (no paid call); look at frames around a
  seam and at a lyric line, in both formats.
