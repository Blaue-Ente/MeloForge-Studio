# Video page, stage 1: one form, Modal LTX for Atelier clips, "Отвори в Atelier"

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** One clip form in MeloForge with four kinds (lyrics clip, visualizer, loop scene, Atelier clip). Atelier clips can use any image-to-video model Atelier has, including Modal LTX. A finished Atelier clip opens in Atelier with one click.

**Architecture:** Atelier is the source of truth for which video models a clip can use. It exposes `GET /api/musicvideo/video-models` (its keys, its prices). MeloForge proxies that list to a picker and passes the chosen provider and model through. MeloForge's three stacked cards become one `VideoPage` component. It reuses the existing endpoints: Atelier musicvideo, `/api/v1/media/visualizer`, `/api/v1/jobs/video/quote` + `/api/v1/media/compose`. The Atelier clip logic moves out of `AtelierClip.tsx` into a hook. A deep link `#clip=<project>` opens a clip in Atelier's UI.

**Tech Stack:**
- MeloForge: FastAPI, pydantic, pytest; React 18 + TypeScript + Vite (no frontend test runner, so UI steps are verified with `tsc` and the browser preview).
- Atelier: FastAPI, pytest, vanilla JS.

**Spec:** `docs/superpowers/specs/2026-12-02-video-page-design.md` (this repo). Stage 1 = "The form in MeloForge + Modal LTX in Atelier (incl. Atelier's own model picker) + Отвори в Atelier".

**Deviation from the spec (tell the user when handing over):** the spec says the Atelier model picker uses MeloForge's per-task catalog. That catalog lists MeloForge's keys and models (no fal; Modal id `ltx-2.5`), while Atelier does the work with its own keys and ids (`modal-ltx` / `ltx-2.5-distilled-fp8`). So the picker shows Atelier's own list instead: same "model · provider · price" look, but correct keys and prices.

## Global Constraints

- The two programs stay separate: no code copied between repos; they talk over HTTP (`settings.atelier_base_url`, default `http://127.0.0.1:8765`).
- Nothing paid starts without the estimate → confirm step. Modal jobs keep going through Atelier's Modal ledger check (`app/service.py`, unchanged).
- MeloForge tests never make real network calls (`backend/tests/conftest.py`). Run them from `Music/backend` with `PYTHONPATH=.`.
- UI text is Bulgarian, matching today's labels. Kind labels, verbatim: `Текстов клип (безплатно)`, `Визуализация (безплатно)`, `Кратка сцена в цикъл`, `Клип в Atelier`.
- The loop's seam and text on screen are stage 2. Publish and fixes are stage 3. Do not start them here.
- Branches: MeloForge `feat/video-page` (exists, holds the spec), Atelier `feat/clip-video-models` from `main`.

## Review Focus

1. **Atelier is offline when the page opens.** The picker and buttons must show "Atelier не работи" with the existing "Стартирай Atelier" button, never an empty select or a crash. Owner: Task 3 (backend 503 test) and Task 4 (UI).
2. **The chosen model has no key in Atelier.** It must not be offered. Owner: Task 1 test `test_clip_video_models_lists_only_usable_first_frame_models`.
3. **A video model that cannot take a first frame (text-to-video only).** Create must refuse it with a clear message, not fail mid-clip after paying for pictures. Owner: Task 1 test `test_create_refuses_a_video_model_without_first_frame`.
4. **The user switches kind after an estimate.** A stale estimate of another kind must not be confirmable. Owner: Task 4 (clear the current job state on kind or song change).
5. **A deep link to a clip that no longer exists.** Atelier shows its clip list with a note, no exception. Owner: Task 2.

---

### Task 1: Atelier lists the video models a clip can use, and refuses unusable ones

**Files:**
- Modify: `atelier-video-studio/app/musicvideo/service.py` (new method; check in `create`)
- Modify: `atelier-video-studio/app/server.py` (route next to `@app.get("/api/musicvideo")`)
- Test: `atelier-video-studio/tests/test_musicvideo.py`

**Interfaces:**
- Produces: `async MusicVideoService.video_models() -> list[dict]`. Each item is `{"provider": str, "model": str, "label": str, "usd_per_second": float | None, "default": bool, "note": str}`.
  - Only models whose `supported_frame_images` contains `"first_frame"` and whose provider `has_key()`.
  - Exactly one item has `default: True`: the `CLOUD_VIDEO` pair when it is listed, else the first item. The default comes first; the others follow, sorted by price (unknown price last).
  - `note` is the provider's first `warnings` entry, or `""`.
- Produces: route `GET /api/musicvideo/video-models` → `{"models": [...]}`.
- Produces: `create` raises `ValidationFailed("Видео моделът <model> не приема начален кадър; избери друг.")` when mode is `mixed` or `video`, `local_only` is false, and the chosen model is known and lacks `first_frame`.

- [ ] **Step 1: Write the failing tests** (use the existing `runtime`, `song_dir`, `fake_provider`, `fake_image_provider` fixtures, `_service` and `OPTS` of this file; the fake video model is `fake/demo` with `supported_frame_images=["first_frame","last_frame"]`)

```python
async def test_clip_video_models_lists_only_usable_first_frame_models(runtime, fake_provider, monkeypatch):
    models = await runtime.musicvideo.video_models()
    assert sum(1 for m in models if m["default"]) == 1 and models[0]["default"]
    fake = next(m for m in models if m["provider"] == "fake")
    assert fake["model"] == "fake/demo" and fake["usd_per_second"] == pytest.approx(0.10)
    monkeypatch.setattr(type(fake_provider), "has_key", lambda self: False)   # no key -> not offered
    assert all(m["provider"] != "fake" for m in await runtime.musicvideo.video_models())

async def test_create_refuses_a_video_model_without_first_frame(runtime, monkeypatch, song_dir,
                                                                fake_image_provider, fake_provider):
    service, _ = _service(runtime, monkeypatch)
    monkeypatch.setattr(fake_provider.model, "supported_frame_images", [])     # text-to-video only
    with pytest.raises(ValidationFailed, match="начален кадър"):
        await service.create({"song_dir": str(song_dir), "mode": "mixed", "budget_usd": 5, **OPTS})

async def test_modal_ltx_has_no_automatic_backup(runtime):
    routes = await runtime.musicvideo._video_routes(
        {"video_provider": "modal-ltx", "video_model": "ltx-2.5-distilled-fp8", "video_fallback": None})
    assert routes == [("modal-ltx", "ltx-2.5-distilled-fp8")]
```

If `VideoModel` is a frozen dataclass, replace `fake_provider.model` with `dataclasses.replace(fake_provider.model, supported_frame_images=[])` instead of setting the field. Read `_video_routes` for its real signature before writing the third test. That test pins today's behaviour, so it may pass at once; it guards the spec's rule "Modal's backup is none".

- [ ] **Step 2: Run them; expect the first two to fail** (`AttributeError: video_models`, no `ValidationFailed`)

Run: `.venv/Scripts/python.exe -m pytest -q tests/test_musicvideo.py -k "video_models or first_frame or modal_ltx"`

- [ ] **Step 3: Implement `video_models()`, the create check and the route.** Prices come from `self.rt.service.prepare_request({"provider", "model", "prompt": "x", "duration": 5, "aspect_ratio": "16:9"})` → `amount_usd / 5` (the same call `_unit_costs` uses). A model whose price is unknown keeps `usd_per_second: None`. Catch `AtelierError` per provider, so one broken provider never empties the list.

- [ ] **Step 4: Run the file; expect all to pass**

Run: `.venv/Scripts/python.exe -m pytest -q tests/test_musicvideo.py`

- [ ] **Step 5: Commit** on `feat/clip-video-models`: `Clips list the video models they can use; refuse text-only models`

### Task 2: Atelier clip form gets the model picker and a `#clip=` deep link

**Files:**
- Modify: `atelier-video-studio/app/static/index.html` (clip form, after `mv_aspect`)
- Modify: `atelier-video-studio/app/static/clip.js` (fill picker, send it, deep link)

**Interfaces:**
- Consumes: `GET /api/musicvideo/video-models` (Task 1).
- Produces: URL `http://127.0.0.1:8765/#clip=<project>` opens the "Клип" tab with that clip open (used by Task 3).

- [ ] **Step 1: Add `<select id="mv_video">`, label `AI видео (модел · доставчик · цена)`.**
  - Options are `"<provider>|<model>"`, text `"<label> · ~$<usd_per_second*5> за 5 s"`, or `"цена неизвестна"`.
  - The default model is selected.
  - Hide the row when the mode is `stills` or `lyrics`, or when `mv_local` is checked.
- [ ] **Step 2: In the `mv-form` submit, send `video_provider` and `video_model` split from `mv_video` when the row is visible.**
- [ ] **Step 3: Deep link.** On load and on `hashchange`, a hash `#clip=<name>` calls `showTab("clip")` and then `openClip(name)`. If `openClip` fails (unknown clip), set `mv_status` to `Клипът <name> не е намерен.` and leave the list visible.
- [ ] **Step 4: Verify in the browser preview** (Atelier already runs on 8765; restart it so the new route loads):
  - the clip form lists Modal LTX when Atelier has its key;
  - the row hides for "Текстов клип" and "Само кадри";
  - `/#clip=lyrics-test-d` opens that clip;
  - `/#clip=nope` shows the "не е намерен" note.
- [ ] **Step 5: Commit**: `Clip form: pick the video model; #clip= opens a clip`

### Task 3: MeloForge backend: model list proxy, any Atelier provider, "open in Atelier"

**Files:**
- Modify: `Music/backend/app/schemas.py:120-128` (`AtelierVideoRequest`)
- Modify: `Music/backend/app/services/atelier.py` (two functions)
- Modify: `Music/backend/app/main.py` (two routes next to `/api/v1/atelier/musicvideo`)
- Test: `Music/backend/tests/test_atelier_start.py` (same style: monkeypatch `atelier._call`, `webbrowser.open`)

**Interfaces:**
- Produces: `atelier.video_models(base_url: str) -> list[dict]` (GET `/api/musicvideo/video-models`, returns `["models"]`).
- Produces: `atelier.clip_url(base_url: str, project: str) -> str` → `f"{_base(base_url)}/#clip={quote(project)}"`.
- Produces: `GET /api/v1/atelier/video-models` → `{"models": [...]}`. If Atelier is unreachable: 503 `{"detail": "Atelier не работи."}`.
- Produces: `POST /api/v1/atelier/musicvideo/{project}/open` → calls `webbrowser.open(url)` and returns `{"url": url}`.
- Changes: `AtelierVideoRequest.video_provider: str | None = Field(default=None, pattern=r"^[a-z0-9-]{1,40}$")` (was `Literal["fal","novita"]`).

- [ ] **Step 1: Write the failing tests**

```python
def test_video_models_are_passed_through_from_atelier(client, monkeypatch):
    async def fake_call(method, url, **kw):
        assert url.endswith("/api/musicvideo/video-models")
        return {"models": [{"provider": "modal-ltx", "model": "ltx-2.5-distilled-fp8", "default": False}]}
    monkeypatch.setattr(atelier, "_call", fake_call)
    assert client.get("/api/v1/atelier/video-models").json()["models"][0]["provider"] == "modal-ltx"

def test_video_models_say_when_atelier_is_down(client, monkeypatch):
    async def down(*a, **k): raise atelier.AtelierError("offline")
    monkeypatch.setattr(atelier, "_call", down)
    assert client.get("/api/v1/atelier/video-models").status_code == 503

def test_open_in_atelier_opens_the_clip_link(client, monkeypatch):
    opened = []
    monkeypatch.setattr(main.webbrowser, "open", opened.append)
    reply = client.post("/api/v1/atelier/musicvideo/lyrics-test-d/open").json()
    assert reply["url"].endswith("/#clip=lyrics-test-d") and opened == [reply["url"]]

def test_clip_request_accepts_modal_ltx():
    request = AtelierVideoRequest(song_job_id=uuid4(), video_provider="modal-ltx", video_model="ltx-2.5-distilled-fp8")
    assert request.video_provider == "modal-ltx"
    with pytest.raises(ValidationError):
        AtelierVideoRequest(song_job_id=uuid4(), video_provider="../etc")
```

`test_atelier_start.py` has no API client: add a `client` fixture that yields `TestClient(main.app)` inside `with`, as `tests/test_song_pipeline.py:167` does. Check how `_atelier_error` maps `AtelierError`, and make the 503 explicit in the new route.

- [ ] **Step 2: Run; expect failures** (404 routes, Literal rejects `modal-ltx`)

Run: `cd Music/backend && PYTHONPATH=. .venv/Scripts/python.exe -m pytest -q tests/test_atelier_start.py`

- [ ] **Step 3: Implement the schema change, the two service functions and the two routes**

- [ ] **Step 4: Run the full backend suite and ruff; expect all green**

Run: `PYTHONPATH=. .venv/Scripts/python.exe -m pytest -q` and `.venv/Scripts/python.exe -m ruff check app tests`

- [ ] **Step 5: Commit** on `feat/video-page`: `Atelier clips: any Atelier video model, model list, open in Atelier`

### Task 4: MeloForge frontend: one form with four kinds

**Files:**
- Create: `Music/frontend/src/VideoPage.tsx` (the form, the per-kind fields, one result area)
- Modify: `Music/frontend/src/AtelierClip.tsx` → export the hook `useAtelierClip(songId: string)` and the result view `AtelierClipResult`; remove the form JSX from it
- Modify: `Music/frontend/src/App.tsx`: delete `VideoStudio` (lines ~291-432) and render `<VideoPage apiOnline checks initialSongId />` for `view === "video"`; keep types and helpers that other views use

**Interfaces:**
- Consumes: Task 3 routes; the existing routes `/api/v1/atelier/{status,start,musicvideo,musicvideo/{p},musicvideo/{p}/confirm,musicvideo/{p}/video}`, `/api/v1/media/visualizer`, `/api/v1/jobs/video/quote`, `/api/v1/jobs/{id}/confirm`, `/api/v1/media/compose`, `/api/v1/jobs?kind=song`, `useEngines()`, `useVideoModels()`.
- Produces: `VideoPage({ apiOnline: boolean; checks: Check[]; initialSongId?: string })`.
- Produces: `useAtelierClip(songId)`, which returns:
  - state: `{ online, baseUrl, project, busy, starting, error }`;
  - actions: `estimate(body: AtelierBody)`, `confirm()`, `startAtelier()`, `openInAtelier()`, `reset()`.
  - `AtelierBody = { mode: "stills"|"mixed"|"video"|"lyrics"; aspect: "16x9"|"9x16"; lyrics_on_screen: boolean; local_only: boolean; budget_usd: number; notes: string; video_provider?: string; video_model?: string }`.
  - Keeps today's polling every 4 s and its localStorage key `meloforge.atelierProject.<songId>`.
- Produces: `AtelierClipResult({ clip })` renders exactly today's job card (estimate list, raise-ceiling and go-local buttons, confirm, progress, error, video, download), plus a `Отвори в Atelier` button when the clip is `done`.

- [ ] **Step 1: Build `VideoPage.tsx`.**
  - **Top:** song select (finished songs, preselect `initialSongId`), kind select with the four verbatim labels, and format `16:9 · YouTube` / `9:16 · Shorts/TikTok/Reels`.
  - **Per kind, only these fields:**
    - **lyrics:** "Картини: локално (ComfyUI, безплатно)" default on, or cloud; notes. Sends `mode: "lyrics"`.
    - **visualizer:** style, palette, "Текст на екрана" (today's options).
    - **loop:** scene description; model via `useEngines().status.video` with `ModelSelect` (today's logic); length; Novita resolution when not Modal. Compose uses the **selected song**, not `meloforge.latestSongJob`.
    - **atelier:** mode stills/mixed/video; "AI видео" select from `GET /api/v1/atelier/video-models` (hidden for stills or local); local-only; text on screen; cost ceiling; notes.
  - **Bottom:**
    - one button: `Изчисли цена` for paid kinds, `Създай` for free ones;
    - one result area showing the job of the current kind (`AtelierClipResult`, today's visualizer card, today's video + compose cards);
    - changing the kind or the song clears the shown estimate (Review Focus 4).
- [ ] **Step 2: Atelier offline:** the atelier and lyrics kinds show the "Atelier не работи" notice and the "Стартирай Atelier" button. The picker shows `Atelier не работи` when the list call returns 503 (Review Focus 1).
- [ ] **Step 3: Typecheck.** Run: `cd Music/frontend && npx tsc --noEmit -p .`. Expected: no output.
- [ ] **Step 4: Verify in the browser preview.**
  - Add `.claude/launch.json` in `Music/` with the dev server: `scripts/dev-server.cmd`, port 8020. Build the frontend first (`npm run build`), because the dev server serves the built UI.
  - For each kind: the right fields show, an estimate appears, and switching kind clears it.
  - Pick Modal LTX for a mixed Atelier clip and get an estimate (estimate only, nothing confirmed). Its price line shows Modal.
  - Take screenshots.
- [ ] **Step 5: Commit**: `Video page: one form with four clip kinds`

### Task 5: Music Studio links to the video page instead of its own clip form

**Files:**
- Modify: `Music/frontend/src/App.tsx:287` (replace `<AtelierClip song={job} />`) and the `go()` navigation, so it can carry a song id

**Interfaces:**
- Consumes: `VideoPage`'s `initialSongId` (Task 4).

- [ ] **Step 1: Replace the embedded form with a `Направи клип` button** (icon `Clapperboard`). It switches to `view === "video"` with this song preselected (App state `clipSongId`).
- [ ] **Step 2: Typecheck** (`npx tsc --noEmit -p .`, no output). **Then verify in the preview:** from a finished song, the button opens the video page with that song selected.
- [ ] **Step 3: Commit**: `Music Studio: one place to make clips`

### Task 6: Finish

- [ ] **Step 1: Full suites.**
  - Atelier: `.venv/Scripts/python.exe -m pytest -q`.
  - MeloForge: backend tests + ruff; frontend: `npx tsc --noEmit -p .`.
  - Expected: all green.
- [ ] **Step 2: Ask the user before pushing and opening the two PRs.** Merge order: Atelier first, because MeloForge's picker needs the new route. Rebuilding and reinstalling the desktop app is a separate go-ahead.
