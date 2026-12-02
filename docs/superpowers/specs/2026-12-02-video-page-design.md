# One video page: four clip kinds, publish, and small fixes without a new clip

Date: 2026-12-02. Repos: MeloForge Studio (`Tools/Neuer Ordner/Music`) and Atelier
(`Tools/Neuer Ordner/atelier-video-studio`). The two stay separate programs (kit rule: they find and call
each other, no shared code).

## Why

The "Музикален клип" page in MeloForge stacks three cards with different forms, field names and model
pickers. It is confusing, and the one useful model the user owns (Modal LTX) can only make a short scene
that is repeated with a visible jump; a real full-song clip cannot use it. The user wants one place to
choose what kind of clip to make, the freedom to pick the model, a finished clip that can be watched and
published from MeloForge, and small fixes later without paying for and waiting on a whole new clip.

## Goals

1. One form on the video page. At the top: song, clip kind, format. Below: only the fields of that kind.
   Four kinds:
   - **Текстов клип** (lyrics clip, as made for "Суджуци"): free and local; Atelier + Vork do it in the
     background.
   - **Визуализация**: free local visualizer, as today.
   - **Кратка сцена в цикъл**: one AI scene (Modal LTX or Novita) looped for the whole song **without a
     visible seam**, with the song text at the bottom, in time.
   - **Клип в Atelier**: Atelier modes stills / mixed / all video, with a model picker that includes
     **Modal LTX**. Work runs in Atelier; MeloForge shows the progress bar as it does now.
2. When a clip is done (any kind):
   - it can be watched in MeloForge; Atelier clips also in Atelier;
   - **"Подготви за публикуване"** runs Atelier's publish preparation (16:9, 9:16, Shorts, TikTok, texts)
     into the shared publish folder;
   - Atelier clips get **"Отвори в Atelier"**: all edits are made there.
3. Fixes in Atelier without making the clip again:
   - **text out of time with the singing**: shift the whole text, or one line;
   - **change the voice**: put a new version of the song's audio (a MeloForge voice swap) into the
     finished clip;
   - **one bad picture**: already exists (redo one shot, pay only for it).

## Non-goals

- Re-singing unclear words (fast lines, poor diction). It needs an ACE-Step "repaint" feature that
  MeloForge does not have. Later, separately.
- Moving the visualizer or the loop into Atelier.
- Editing a clip inside MeloForge (edits happen in Atelier).

## Anti-goals (failure even if it works)

- Three forms in one card, i.e. the same confusion in a new layout.
- A fix that silently regenerates paid pictures or video.
- A loop whose cut is still visible.
- Any paid call (Modal, Novita, fal, OpenRouter) without the estimate-then-confirm step that exists today.
  A Modal job is always checked against the shared monthly ledger first (Atelier already does this).

## Approaches considered

1. **One form over the existing parts (chosen).** New form; underneath it calls what already works:
   lyrics clip and Atelier clip -> the existing MeloForge->Atelier link (`/api/v1/atelier/musicvideo`,
   progress polling); visualizer -> `/api/v1/media/visualizer`; loop -> the existing short AI scene job
   plus local compose. The Atelier video model is picked from MeloForge's existing per-task catalog
   ("model · provider · price", the same one as in Settings) and sent to Atelier as provider + model.
   Chosen: it fixes both the confusion and Modal-for-full-clips with the least new code.
2. All kinds go through Atelier, MeloForge only launches them. One clip system, but the visualizer and
   the loop would have to be rewritten in Atelier although they work well in MeloForge. Rejected.

Loop seam (chosen: **A**):
- **A. Crossfade**: the last ~1 s of the scene is blended into the first; the loop flows. Free, CPU,
  works with every model. With very fast motion a faint "ghost" can show for half a second.
- B. Forward-then-backward: no seam, but reversed motion is noticeable. Rejected.
- C. Model-made loop (last frame fed back as first frame): cleanest, but a second paid generation and
  unclear support on Modal LTX. Rejected for now.

## Decided parts of the how

### MeloForge: the form (`frontend/src/App.tsx` VideoStudio, `AtelierClip.tsx`)

- Replace the three stacked cards (Atelier card, visualizer, "Кратка AI сцена" + "Пълно музикално видео")
  with one card. Fields:
  - always: song (finished songs), kind, format 16:9 / 9:16;
  - lyrics clip: pictures local (default) or cloud, notes;
  - visualizer: style, palette, text on screen (today's options);
  - loop: scene description, model (catalog: Modal LTX / Novita models), scene length, text on screen
    (default on);
  - Atelier clip: mode (stills / mixed / all video), AI video model (catalog), pictures local or cloud,
    text on screen, notes, cost ceiling.
- One button **"Изчисли цена"** -> estimate -> **"Потвърди"** (free kinds: straight to "Създай").
- One progress area and one result area for whichever job runs; keep today's persistence of the last job
  per kind (localStorage) so a reload shows it.
- The music studio page that embeds `AtelierClip` after a song is finished gets a "Направи клип" link to
  the video page with that song selected instead of its own form (my call: one place to make clips).

### MeloForge -> Atelier: model choice

- `AtelierVideoRequest.video_provider` accepts `modal-ltx` (today `fal | novita`), `video_model` the
  catalog's model id. The UI maps the catalog choice (`modal|...`, `novita|...`, `fal|...`) to these.
- Atelier: `modal-ltx` is already a provider (`config/providers/modal-ltx.yaml`, first frame -> video,
  1-10 s, $0.045/s, Modal ledger check). Needed: its backup route (today only fal <-> novita): Modal's
  backup is "none" unless the user picks one; the estimate must show the Modal price and the cold-start
  note. Atelier's own clip form gets the same model choice (it has none today).

### Loop without a seam, with text (MeloForge `services/composer.py`)

- Today: `-stream_loop -1` repeats the scene with a hard cut.
- New: make one loop unit from the scene with a crossfade of ~1 s (end into start), then repeat the
  unit to the song's length.
- Burn the song text at the bottom from `lyric-timing.json` (lines, the same lead/hold rules as the
  visualizer: show 0.25 s early, never overlap). Both 16:9 and 9:16 outputs.

### Publish from MeloForge (Atelier `publish.py`)

- Atelier clip and lyrics clip: MeloForge calls Atelier `POST /api/musicvideo/{name}/publish`. It runs
  for minutes (Shorts, TikTok on the CPU), so MeloForge must not use its 30 s client timeout: run it as a
  background job with progress, or Atelier gains an async variant (builder's choice).
- Visualizer and loop clips are not Atelier projects. Atelier gains a way to publish a finished video
  file from a song package (video path + song folder -> the same publish folder layout). MeloForge calls
  it. Output goes to Atelier's publish folder (`publish_dir` / `ATELIER_PUBLISH_DIR`).
- **One shared folder (user's decision):** every format of every clip goes to one place,
  `C:\Users\nikol\Desktop\Claude\Videos\Публикуване\<song>\` (16:9, 9:16, Shorts, TikTok and texts
  together), not to the per-channel folders. Set as Atelier's `publish_dir` on this machine (a setting, not
  code); today it is unset and falls back to `~/Videos/Atelier`. The folder name is my call.
- Result shows the folder and an "Отвори папката" button (Atelier has `/open` routes).

### "Отвори в Atelier"

- Atelier's web UI cannot open a given clip from a link today. Add a link form (e.g.
  `http://127.0.0.1:8765/#clip=<project>`) that opens that clip; MeloForge opens it in the browser.

### Fixes in Atelier (clip page + API + CLI)

- **Text timing:** a whole-text offset (seconds, +/-) and a per-line nudge, stored in the project and
  applied to the line and word times before drawing. Then the clip is put together again from what it
  has (`rerender`): lyrics clip -> new Vork scene with the same pictures; other modes -> subtitles burnt
  again. Must never regenerate pictures or video; the UI says "безплатно".
- **New audio (voice):** "Смени звука" takes another song folder (a MeloForge voice swap is a new song
  with `source_song_id`). Accept it only if its length matches the clip's (small tolerance); then only
  the audio is replaced (re-mux) and the analysis kept. MeloForge offers it as a shortcut on the voice-swap
  result of a song that has a clip, but the command lives in Atelier.
- **One picture:** existing `shots/{id}/redo`.

## Order (three stages, each one PR per repo touched)

1. The form in MeloForge + Modal LTX in Atelier (incl. Atelier's own model picker) + "Отвори в Atelier".
2. Loop without a seam, with text.
3. Publish from MeloForge + the fixes in Atelier.

## Left to the builder

- Exact crossfade length and filter chain; how many loop units are pre-rendered.
- Whether publish runs as a MeloForge job polling Atelier or as an Atelier async task.
- Field order, labels and help texts beyond the ones named here (Bulgarian, matching today's UI).
- Where the per-line nudge is shown in Atelier's clip page.
- Tests: MeloForge tests keep refusing real network calls (`backend/tests/conftest.py`); Atelier tests
  use fakes for Vork, ComfyUI and video providers, as today.
