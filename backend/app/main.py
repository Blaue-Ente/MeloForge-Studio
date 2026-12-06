import asyncio
import dataclasses
import logging
import shutil
import sys
import time
import webbrowser
from pathlib import Path
from urllib.parse import urlparse

import httpx
from fastapi import BackgroundTasks, FastAPI, HTTPException, Query, Request
from fastapi import Path as Path_
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app import modal_budget
from app.config import get_settings
from app.schemas import (
    AceStepConfigUpdate,
    AtelierAudioRequest,
    AtelierPublishOpen,
    AtelierPublishRequest,
    AtelierVideoRequest,
    ChatRequest,
    ComposeRequest,
    DirectorNoteRequest,
    ElevenLabsImport,
    ElevenLabsKey,
    EngineChoice,
    LyricsDraftRequest,
    LyricsEdit,
    ProviderConfigUpdate,
    RuntimeSettingsUpdate,
    SongRequest,
    StudioDraftRequest,
    StyleMixRequest,
    TrendRequest,
    VideoRequest,
    VisualizerRequest,
    VoiceSongRequest,
)
from app.services import (
    atelier,
    elevenlabs,
    jobs,
    library,
    local_llm,
    modal_video,
    novita_catalog,
    openrouter_catalog,
    progress,
    voice_clone,
)
from app.services.ace_step import AceStepConfig
from app.services.ace_step import list_models as ace_step_models
from app.services.ace_step import song_status as ace_step_song_status
from app.services.ace_step import submit_song as ace_step_submit_song
from app.services.composer import compose_song_video, lyrics_path, output_path
from app.services.director_note import clean_note, director_note_messages
from app.services.hardware import get_hardware_status, local_tool_status
from app.services.lyrics import (
    clean_generated_lyrics,
    extract_style,
    extract_title,
    lyric_warnings,
    lyrics_writer_messages,
    structure_lyrics,
)
from app.services.providers import (
    create_chat_completion,
    novita_create_video,
    novita_video_status,
    public_provider_status,
)
from app.services.router import RoutingError, choose_provider, estimate_cost, usable_cloud
from app.services.runtime_settings import (
    load_runtime_preferences,
    public_runtime_preferences,
    update_provider_preferences,
    update_runtime_preferences,
)
from app.services.secret_store import store_secret
from app.services.song_package import PackageError, export_package
from app.services.songs import finalize_song, finalize_voice_song, song_file
from app.services.style_mix import blend_styles
from app.services.trends import (
    GENRES,
    ChartTrack,
    analysis_messages,
    chart_stats,
    default_brief,
    fetch_chart,
    freshness_notes,
    load_cached,
    parse_brief,
    public_genres,
    save_cache,
)
from app.services.visualizer import render_visualizer

settings = get_settings()
logger = logging.getLogger("meloforge")
load_runtime_preferences(settings)
app = FastAPI(title="MeloForge Studio API", version="0.4.0", description="Adaptive local/cloud AI orchestration")
app.add_middleware(CORSMiddleware, allow_origins=settings.origins(), allow_credentials=False, allow_methods=["GET", "POST"], allow_headers=["Content-Type"])


@app.get("/health")
async def health():
    return {"status": "ok", "service": "meloforge-api", "version": "0.4.0"}


@app.get("/api/v1/resources")
async def resources():
    return get_hardware_status(settings)


@app.get("/api/v1/providers")
async def providers():
    return {"providers": public_provider_status(settings), **public_runtime_preferences(settings)}


@app.get("/api/v1/settings")
async def runtime_settings():
    return public_runtime_preferences(settings)


@app.patch("/api/v1/settings")
async def update_settings(payload: RuntimeSettingsUpdate):
    return update_runtime_preferences(settings, payload.model_dump(exclude_none=True))


@app.get("/api/v1/providers/openrouter/models")
async def openrouter_models():
    """Recommended OpenRouter models with live prices (public catalog, no key sent)."""
    try:
        return {"models": await asyncio.to_thread(openrouter_catalog.recommended)}
    except Exception:
        raise HTTPException(503, "Каталогът на OpenRouter не се зареди. Провери интернет връзката.")


@app.get("/api/v1/providers/novita/models")
async def novita_models():
    """Novita chat models with live prices (public catalog, no key sent)."""
    try:
        return {"models": await asyncio.to_thread(novita_catalog.chat_models)}
    except Exception:
        raise HTTPException(503, "Каталогът на Novita не се зареди. Провери интернет връзката.")


@app.get("/api/v1/providers/novita/video-models")
async def novita_video_models():
    """Video models Novita accepts (MiniMax route), plus the saved default and the duration cap."""
    return {"models": list(novita_catalog.VIDEO_MODELS), "default": novita_catalog.video_model(settings.novita_video_model)["id"],
            "max_seconds": settings.novita_video_max_seconds, "configured": bool(settings.novita_api_key)}


@app.get("/api/v1/providers/openrouter/check")
async def openrouter_check():
    """Is the stored OpenRouter key accepted? (free call, no tokens used)."""
    if not settings.openrouter_api_key:
        return {"ok": False, "reason": "missing"}
    return await asyncio.to_thread(openrouter_catalog.check_key, settings.openrouter_api_key)


@app.post("/api/v1/providers/configure")
async def configure_provider(payload: ProviderConfigUpdate):
    key_fields = {"openrouter": "openrouter_api_key", "novita": "novita_api_key", "nvidia": "nvidia_api_key", "huggingface": "hf_token",
                  "custom": "custom_llm_api_key"}
    model_fields = {"openrouter": "openrouter_model", "novita": "novita_model", "nvidia": "nvidia_model", "huggingface": "hf_model",
                    "custom": "custom_llm_model"}
    if payload.provider == "custom" and not (payload.base_url or settings.custom_llm_base_url):
        raise HTTPException(400, "Въведи адреса на собствения сървър (OpenAI-съвместим, завършва на /v1).")
    new_key = (payload.api_key or "").strip()
    if new_key and len(new_key) < 8:
        raise HTTPException(400, "Ключът е твърде кратък. Копирай целия ключ.")
    api_key = new_key or getattr(settings, key_fields[payload.provider], "") or ""
    if not api_key:
        raise HTTPException(400, "Постави API ключа.")
    if payload.provider == "openrouter":
        checked = await asyncio.to_thread(openrouter_catalog.check_key, api_key)
        if checked.get("ok") is False:
            raise HTTPException(400, "OpenRouter не прие този ключ (401). Копирай целия ключ отново от openrouter.ai → Keys; започва с sk-or-.")
    if payload.provider == "openrouter" and not (payload.input_usd_per_1m and payload.output_usd_per_1m):
        # Fill in the real prices so the budget guard can allow the requests.
        try:
            info = await asyncio.to_thread(openrouter_catalog.price, payload.model.strip())
        except Exception:
            info = None
        if not info:
            raise HTTPException(400, f"Моделът „{payload.model.strip()}“ не е намерен в каталога на OpenRouter. Избери от списъка.")
        payload.input_usd_per_1m, payload.output_usd_per_1m = info["input_usd_per_1m"], info["output_usd_per_1m"]
    if payload.provider == "novita" and not (payload.input_usd_per_1m and payload.output_usd_per_1m):
        # A model picked from Novita's public catalog brings its own prices.
        try:
            info = await asyncio.to_thread(novita_catalog.chat_price, payload.model.strip())
        except Exception:
            info = None
        if not info:
            raise HTTPException(400, f"Моделът „{payload.model.strip()}“ не е намерен в каталога на Novita. Избери от списъка или въведи цените ръчно.")
        payload.input_usd_per_1m, payload.output_usd_per_1m = info["input_usd_per_1m"], info["output_usd_per_1m"]
    if new_key:
        try:
            store_secret(payload.provider, new_key)
        except (OSError, RuntimeError, ValueError):
            raise HTTPException(503, "Ключът не беше шифрован и записан локално.")
        setattr(settings, key_fields[payload.provider], new_key)
    safe_values = {model_fields[payload.provider]: payload.model.strip()}
    if payload.provider == "custom":
        # Billed per GPU time (Modal), not per token: no prices; the monthly Modal limit applies.
        if payload.base_url:
            safe_values["custom_llm_base_url"] = str(payload.base_url).rstrip("/")
        payload.input_usd_per_1m = payload.output_usd_per_1m = None
    prefix = "hf" if payload.provider == "huggingface" else payload.provider
    if payload.input_usd_per_1m is not None:
        safe_values[f"{prefix}_input_usd_per_1m"] = payload.input_usd_per_1m
    if payload.output_usd_per_1m is not None:
        safe_values[f"{prefix}_output_usd_per_1m"] = payload.output_usd_per_1m
    if payload.novita_video_cost_per_second_usd is not None and payload.provider == "novita":
        safe_values["novita_video_cost_per_second_usd"] = payload.novita_video_cost_per_second_usd
    if payload.novita_video_model is not None and payload.provider == "novita":
        safe_values["novita_video_model"] = novita_catalog.video_model(payload.novita_video_model.strip())["id"]
    try:
        update_provider_preferences(settings, payload.provider, safe_values)
    except OSError:
        raise HTTPException(500, "Ключът е записан локално, но моделните настройки не се записаха.")
    status = next(row for row in public_provider_status(settings) if row["id"] == payload.provider)
    return {"provider": status, "api_key_stored": True, "storage": "Windows DPAPI"}


@app.post("/api/v1/music/configure")
async def configure_music_engine(payload: AceStepConfigUpdate):
    base_url = str(payload.base_url).rstrip("/")
    if not _is_local_endpoint(base_url) and payload.cost_per_second_usd <= 0:
        raise HTTPException(409, "За външен ACE-Step endpoint въведи актуална цена за секунда.")
    if payload.api_key and payload.api_key.strip():
        try:
            store_secret("ace_step", payload.api_key.strip())
            settings.ace_step_api_key = payload.api_key.strip()
        except (OSError, RuntimeError, ValueError):
            raise HTTPException(503, "Ключът не беше шифрован и записан локално.")
    safe_values = {
        "ace_step_enabled": True,
        "ace_step_base_url": base_url,
        "ace_step_model": payload.model.strip(),
        "ace_step_cost_per_second_usd": payload.cost_per_second_usd,
        "ace_step_lm_enabled": payload.lm_enabled,
    }
    try:
        update_provider_preferences(settings, "ace_step", safe_values)
    except OSError:
        raise HTTPException(500, "Настройките на ACE-Step не бяха запазени.")
    return {"configured": True, "base_url": base_url, "model": settings.ace_step_model, "readiness": await music_readiness()}


@app.get("/api/v1/diagnostics")
async def diagnostics():
    hardware = get_hardware_status(settings)
    tools = local_tool_status()
    return {
        "api": "ok",
        "hardware": hardware,
        "tools": tools,
        "checks": [
            {"id": "backend", "label": "MeloForge backend", "ok": True, "detail": "API is responding"},
            {"id": "nvidia", "label": "NVIDIA diagnostics", "ok": tools["nvidia_smi"], "detail": "nvidia-smi found" if tools["nvidia_smi"] else "nvidia-smi is not available"},
            {"id": "ollama", "label": "Ollama", "ok": tools["ollama"], "detail": "Ollama command found" if tools["ollama"] else "Install Ollama to use local LLMs"},
            {"id": "ffmpeg", "label": "FFmpeg", "ok": tools["ffmpeg"], "detail": "FFmpeg found" if tools["ffmpeg"] else "Install FFmpeg for final video assembly"},
        ],
    }


def _ace_step_config() -> AceStepConfig:
    return AceStepConfig(settings.ace_step_base_url, settings.ace_step_enabled, settings.ace_step_api_key)


def _is_local_endpoint(base_url: str) -> bool:
    return urlparse(base_url).hostname in {"localhost", "127.0.0.1", "::1"}


def _ace_step_model_catalog(payload: dict) -> tuple[list[str], str | None]:
    data = payload.get("data")
    if isinstance(data, list):
        entries = data
        default_model = payload.get("default_model")
    elif isinstance(data, dict):
        entries = data.get("models") or []
        default_model = data.get("default_model") or payload.get("default_model")
    else:
        entries = []
        default_model = payload.get("default_model")

    names = []
    for item in entries:
        if not isinstance(item, dict):
            continue
        identifier = item.get("id") or item.get("name")
        if identifier:
            name = str(identifier).rsplit("/", 1)[-1]
            if name not in names:
                names.append(name)

    normalized_default = str(default_model).rsplit("/", 1)[-1] if default_model else None
    return names, normalized_default


@app.get("/api/v1/music/readiness")
async def music_readiness():
    """Read-only ACE-Step preflight; this endpoint never submits a generation."""
    if not settings.ace_step_enabled:
        return {"ready": False, "reason": "ACE-Step е изключен.", "models": [], "base_url": settings.ace_step_base_url, "model": settings.ace_step_model}
    if not _is_local_endpoint(settings.ace_step_base_url):
        # A remote GPU endpoint (Modal) would wake up and bill for every check: trust the
        # configuration here; "Събуди сървъра" (POST /api/v1/music/wake) contacts it on demand.
        model = (settings.ace_step_model or "").rsplit("/", 1)[-1]
        ready = bool(model and settings.ace_step_api_key)
        return {"ready": ready, "model": model, "models": [model] if model else [], "base_url": settings.ace_step_base_url,
                "lm_enabled": settings.ace_step_lm_enabled, "remote": True,
                "reason": None if ready else "За отдалечен ACE-Step задай ACE_STEP_MODEL и API ключ."}
    try:
        body = await ace_step_models(_ace_step_config())
        names, default_model = _ace_step_model_catalog(body)
        model = settings.ace_step_model or default_model
        if model:
            model = str(model).rsplit("/", 1)[-1]
        ready = bool(names and model in names)
        return {"ready": ready, "model": model, "models": names, "base_url": settings.ace_step_base_url, "lm_enabled": settings.ace_step_lm_enabled, "reason": None if ready else "Избраният ACE-Step модел не е зареден."}
    except Exception:
        return {"ready": False, "reason": "ACE-Step API не отговаря. Провери адреса и дали услугата работи.", "models": [], "base_url": settings.ace_step_base_url, "model": settings.ace_step_model}


@app.post("/api/v1/music/wake")
async def music_wake():
    """Wake a remote ACE-Step GPU before a generation. This starts paid GPU time."""
    if not settings.ace_step_enabled:
        raise HTTPException(409, "ACE-Step е изключен.")
    started = progress.now_iso()
    try:
        body = await ace_step_models(_ace_step_config())
    except httpx.HTTPStatusError as exc:
        code = exc.response.status_code
        message = {401: "ACE-Step отказа ключа (401). Провери API ключа.", 403: "ACE-Step отказа достъп (403). Провери API ключа.",
                   404: "На този адрес няма ACE-Step (404). Провери ACE_STEP_BASE_URL."}.get(
            code, f"ACE-Step върна грешка {code}. Опитай пак след малко.")
        raise HTTPException(502, message)
    except Exception:
        raise HTTPException(504, "ACE-Step сървърът не се събуди за 5 минути. Опитай пак след малко.")
    names, _ = _ace_step_model_catalog(body)
    return {"awake": True, "models": names, "started_at": started}


@app.get("/api/v1/engines")
async def engines_status():
    """The models usable now for each task (song text, music, video), as one catalog. Never wakes a GPU."""
    from app.services import engines

    return await asyncio.to_thread(engines.status, settings)


@app.post("/api/v1/engines")
async def engines_choose(payload: EngineChoice):
    from app.services import engines

    try:
        return await asyncio.to_thread(engines.choose, settings, payload.task, payload.choice)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@app.get("/api/v1/modal/budget")
async def modal_budget_status():
    """This month's Modal GPU spending (both apps on this computer) against the monthly limit."""
    return await asyncio.to_thread(modal_budget.status)


@app.post("/api/v1/modal/budget/outside")
async def modal_budget_outside(usd: float = Query(ge=0, le=10000)):
    """Spending this computer did not see (another computer, manual tests), from the Modal dashboard."""
    return await asyncio.to_thread(modal_budget.set_outside_spend, usd)


@app.post("/api/v1/studio/plan")
async def studio_plan(request: StudioDraftRequest):
    """Route a music/video brief without contacting a provider or spending money."""
    message = "\n".join(part for part in [request.prompt, f"Genre: {request.genre}" if request.genre else "", f"Mood: {request.mood}" if request.mood else ""] if part)
    preview = ChatRequest(messages=[{"role": "user", "content": message}], max_output_tokens=min(1200, max(250, request.duration_seconds * 2)))
    try:
        _, decision = choose_provider(preview, settings)
        return {"ready": True, "decision": decision, "brief": {"duration_seconds": request.duration_seconds}}
    except RoutingError as exc:
        return {"ready": False, "reason": {"code": exc.code, "message": exc.message}, "brief": {"duration_seconds": request.duration_seconds}}

def _modal_video_config() -> modal_video.ModalVideoConfig:
    return modal_video.ModalVideoConfig(settings.modal_video_base_url, settings.modal_video_api_key, settings.modal_video_enabled)


def _uses_modal(base_url: str) -> bool:
    host = urlparse(base_url).hostname or ""
    return host.endswith((".modal.run", ".modal.direct"))


# After giving up on a queued Modal job it may still start there; keep the GPU marked busy this long.
MODAL_HOLD_SECONDS = 900


def _modal_gpu_busy(except_id: str = "") -> str | None:
    """The Modal account runs one L40S at a time: music and video go one after another.

    A job counts from confirmation (it may still be waking the GPU) until it finishes, and a job
    given up while queued at Modal keeps the GPU marked busy for MODAL_HOLD_SECONDS."""
    for job in jobs.list_recent(limit=100000):
        if job.id == except_id or not job.payload.get("_modal_gpu"):
            continue
        active = job.status in {"queued", "running"}
        held = float(job.payload.get("_gpu_hold_until") or 0) > time.time()
        if active or held:
            return "песен" if job.kind == "song" else "видео"
    return None


def _job_uses_modal(job) -> bool:
    return (job.kind == "song" and _uses_modal(settings.ace_step_base_url)) or job.payload.get("_video_provider") == "modal"


async def _create_modal_video_quote(request: VideoRequest) -> dict:
    if not (settings.modal_video_base_url and settings.modal_video_api_key):
        raise HTTPException(409, "Modal видео няма адрес или ключ (MODAL_VIDEO_BASE_URL / MODAL_VIDEO_API_KEY).")
    if settings.modal_video_cost_per_second_usd <= 0:
        raise HTTPException(409, "Задай MODAL_VIDEO_COST_PER_SECOND_USD, за да има оценка преди GPU времето.")
    if request.duration > 10:
        raise HTTPException(400, "Modal LTX прави клипове до 10 секунди.")
    estimate = round(request.duration * settings.modal_video_cost_per_second_usd * 1.25, 4)
    server = modal_budget.server_for(settings.modal_video_base_url)
    if server:
        estimate = max(estimate, modal_budget.job_cost(server, _video_gpu_seconds(request.duration)))
    budget = request.max_cost_usd if request.max_cost_usd is not None else settings.max_task_budget_usd
    if estimate > budget:
        raise HTTPException(402, f"Оценката ${estimate:.4f} надхвърля лимита ${budget:.2f}.")
    job = jobs.create("video", {**request.model_dump(exclude={"max_cost_usd"}), "_video_provider": "modal"}, estimate)
    note = f"LTX-2.5 на Modal: GPU време с зареждане и празен ход до изключване. Студен старт: 1–5 мин. {_month_note()}"
    return {**job.__dict__, "max_cost_usd": budget, "estimate_note": note}


def _video_gpu_seconds(duration: int) -> float:
    return 90 + 25 * duration  # model load plus about 20-25 s of GPU per second of video


def _song_gpu_seconds(duration: int) -> float:
    return 90 + 1.5 * duration


def _month_note() -> str:
    status = modal_budget.status()
    return f"Modal този месец: ~${status['spent_usd']:.2f} от ${status['limit_usd']:.2f}."


def _budget_finish(job) -> None:
    """The job stopped using the Modal GPU: close its ledger entry."""
    entry = (job.payload or {}).get("_budget_entry")
    if entry:
        try:
            modal_budget.finish(entry)
        except (OSError, TimeoutError):
            logger.warning("Modal budget ledger could not be updated for %s", job.id)


@app.post("/api/v1/jobs/video/quote")
async def create_video_quote(request: VideoRequest):
    choice = settings.video_provider
    if choice == "modal" or (choice == "auto" and settings.modal_video_enabled):
        return await _create_modal_video_quote(request)
    if not settings.novita_api_key:
        raise HTTPException(409, "Novita не е конфигуриран. Добави нов ключ в локалния .env файл.")
    if request.duration > settings.novita_video_max_seconds:
        raise HTTPException(400, f"Продължителността надвишава лимита от {settings.novita_video_max_seconds} сек.")
    video_model = novita_catalog.video_model(request.video_model or settings.novita_video_model)
    if request.video_model and request.video_model != video_model["id"]:
        raise HTTPException(400, f"Видео моделът „{request.video_model}“ не се поддържа. Избери от списъка.")
    if not video_model["min_seconds"] <= request.duration <= video_model["max_seconds"]:
        raise HTTPException(400, f"{video_model['name']} прави клипове от {video_model['min_seconds']} до {video_model['max_seconds']} сек.")
    resolution = request.resolution or ("768P" if "768P" in video_model["resolutions"] else video_model["resolutions"][0])
    if resolution not in video_model["resolutions"]:
        raise HTTPException(400, f"{video_model['name']} поддържа само {', '.join(video_model['resolutions'])}.")
    if settings.novita_video_cost_per_second_usd <= 0:
        raise HTTPException(409, "Липсва тарифа за Novita видео. Попълни NOVITA_VIDEO_COST_PER_SECOND_USD в .env.")
    estimate = round(request.duration * settings.novita_video_cost_per_second_usd * 1.25, 4)
    budget = request.max_cost_usd if request.max_cost_usd is not None else settings.max_task_budget_usd
    if estimate > budget:
        raise HTTPException(402, f"Оценката ${estimate:.4f} надхвърля лимита ${budget:.2f}.")
    # Pin the video model at quote time so a later settings change can't alter a confirmed job.
    payload = {**request.model_dump(exclude={"max_cost_usd", "video_model", "resolution"}),
               "_novita_video_model": video_model["id"], "resolution": resolution, "video_model_name": video_model["name"]}
    job = jobs.create("video", payload, estimate)
    return {**job.__dict__, "max_cost_usd": budget,
            "estimate_note": f"{video_model['name']} · {resolution} · {request.duration} сек. Тарифата за секунда от Resource Manager плюс 25% резерв; потвърди преди изпращане."}


@app.post("/api/v1/jobs/song/quote")
async def create_song_quote(request: SongRequest):
    if not settings.ace_step_enabled:
        raise HTTPException(409, "ACE-Step е изключен. Настрой ACE_STEP_ENABLED и адреса му в локалния .env.")
    if _is_local_endpoint(settings.ace_step_base_url):
        try:
            model_data = await ace_step_models(_ace_step_config())
        except Exception:
            raise HTTPException(409, "ACE-Step API не отговаря. Стартирай услугата и провери ACE_STEP_BASE_URL.")
        available_models, default_model = _ace_step_model_catalog(model_data)
    else:
        # Remote GPU: a quote must not wake (and bill) it; the configured model is trusted.
        available_models = [(settings.ace_step_model or "").rsplit("/", 1)[-1]]
        default_model = None
    model = settings.ace_step_model or default_model
    if model:
        model = str(model).rsplit("/", 1)[-1]
    if not model or model not in available_models:
        raise HTTPException(409, "Избраният ACE-Step модел не е зареден. Зареди го или коригирай ACE_STEP_MODEL.")

    local_endpoint = _is_local_endpoint(settings.ace_step_base_url)
    if not local_endpoint and settings.ace_step_cost_per_second_usd <= 0:
        raise HTTPException(409, "За отдалечен ACE-Step endpoint задай актуална ACE_STEP_COST_PER_SECOND_USD.")
    estimate = 0.0 if local_endpoint else round(request.duration_seconds * settings.ace_step_cost_per_second_usd * 1.25, 4)
    ace_server = modal_budget.server_for(settings.ace_step_base_url)
    if ace_server:
        estimate = max(estimate, modal_budget.job_cost(ace_server, _song_gpu_seconds(request.duration_seconds)))
    budget = request.max_cost_usd if request.max_cost_usd is not None else settings.max_task_budget_usd
    if estimate > budget:
        raise HTTPException(402, f"Оценката ${estimate:.4f} надхвърля лимита ${budget:.2f}.")
    payload = request.model_dump(exclude={"max_cost_usd"})
    warnings: list[str] = []
    if request.instrumental:
        payload["lyrics"] = "[Instrumental]"
    elif request.lyrics.strip():
        structured = structure_lyrics(request.lyrics)
        if structured != request.lyrics.strip():
            warnings.append("Текстът нямаше секции; добавени са [Verse]/[Chorus] тагове за ACE-Step.")
        payload["lyrics"] = structured
        warnings += lyric_warnings(structured, request.duration_seconds)
    elif not settings.ace_step_lm_enabled:
        raise HTTPException(409, "ACE-Step работи без езиковия си модел (5Hz LM) и не може сам да напише текст. Въведи текст, използвай „Напиши текст с AI“ или избери инструментал.")
    payload["_ace_step_model"] = model
    job = jobs.create("song", payload, estimate)
    note = ("Локален ACE-Step; не се таксува API." if local_endpoint
            else f"ACE-Step на Modal: GPU време с празен ход до изключване. {_month_note()}" if ace_server
            else "Отдалечена ACE-Step тарифа от .env плюс 25% резерв.")
    return {**job.__dict__, "max_cost_usd": budget, "warnings": warnings, "estimate_note": f"{note} Потвърди преди изпращане."}


def local_llm_spec(model: str):
    from app.services.providers import provider_specs

    return dataclasses.replace(provider_specs(settings)["ollama"], model=model)


@app.post("/api/v1/music/lyrics")
async def draft_lyrics(request: LyricsDraftRequest):
    """Draft ACE-Step-tagged lyrics with the routed LLM (local first, budget-gated cloud)."""
    await asyncio.to_thread(local_llm.auto_enable, settings)
    messages = lyrics_writer_messages(prompt=request.prompt, genre=request.genre, mood=request.mood, language=request.language, duration_seconds=request.duration_seconds, title=request.title, themes=request.themes, structure=request.structure, lyric_style=request.lyric_style, story=request.story, duet=request.duet, choir=request.choir, duet_language=request.duet_language)
    # Song text quality matters and a cloud draft costs about a tenth of a cent: when a cloud model
    # is connected, lyrics use it even in local-first mode (unless a provider is picked explicitly).
    # Only a cloud model that can really be used (key, model, price) takes over; otherwise the
    # chosen mode decides. A user who switched cloud fallback off keeps their local model.
    if not request.provider and settings.lyrics_provider != "auto":
        request = request.model_copy(update={"provider": settings.lyrics_provider})
    usable = usable_cloud(settings)
    lyrics_mode = "cloud_quality" if not request.provider and usable and (settings.allow_cloud_fallback or settings.default_mode == "cloud_quality") else None
    chat_request = ChatRequest(messages=messages, provider=request.provider, mode=lyrics_mode, max_output_tokens=min(4096, 2500 + request.duration_seconds * 8), max_cost_usd=request.max_cost_usd)
    try:
        selected, decision = choose_provider(chat_request, settings)
        if selected.kind == "local":
            # Use the largest installed model that fits the RAM free right now.
            models = await asyncio.to_thread(local_llm.list_models, settings.local_llm_base_url)
            if models is None:
                raise RoutingError("local_unavailable", "Ollama не работи. Стартирай Ollama или добави облачен ключ в Resource Manager.", 503)
            fitting = local_llm.pick_model(models, local_llm.free_ram_gb(), preferred=selected.model)
            if fitting and fitting != selected.model:
                selected = dataclasses.replace(selected, model=fitting)
        result = await create_chat_completion(selected, messages, chat_request.max_output_tokens)
        if not (result.get("content") or "").strip() and selected.kind == "cloud":
            # Reasoning ran out of tokens: one retry with a larger budget.
            retry_tokens = min(12000, chat_request.max_output_tokens * 2)
            retry_cost = estimate_cost(selected, 0, retry_tokens) or 0.0
            budget = chat_request.max_cost_usd if chat_request.max_cost_usd is not None else settings.max_task_budget_usd
            if (decision.get("estimated_cost_usd") or 0.0) + retry_cost > budget:
                raise RoutingError("budget_exceeded", "Моделът върна празен текст, а повторен опит би надхвърлил лимита за задачата.", 402)
            logger.warning("Empty lyrics from %s (%s); retrying once", selected.model, result.get("finish_reason"))
            result = await create_chat_completion(selected, messages, retry_tokens)
    except RoutingError as exc:
        raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": exc.message}) from exc
    except httpx.HTTPStatusError as exc:
        logger.error("Lyrics draft failed (%s: %s)", type(exc).__name__, str(exc)[:300])
        code = exc.response.status_code
        message = {401: "Облачният ключ е невалиден (401). Запиши го отново в „Настройки и AI модели“.",
                   402: "Кредитите в облачния акаунт са свършили (402). Зареди OpenRouter или ползвай локалния модел.",
                   429: "Облачният модел е претоварен или лимитът е достигнат (429). Опитай след минута."}.get(code, f"AI доставчикът върна грешка {code}. Опитай пак или избери друг модел.")
        # A broken cloud key must not stop the person: fall back to the free local model if it runs.
        models = await asyncio.to_thread(local_llm.list_models, settings.local_llm_base_url) if selected.kind == "cloud" else None
        fallback_model = local_llm.pick_model(models or [], local_llm.free_ram_gb()) if models else None
        if not fallback_model:
            raise HTTPException(502, {"code": f"provider_http_{code}", "message": message})
        selected = local_llm_spec(fallback_model)
        decision = {"estimated_cost_usd": 0.0}
        try:
            result = await create_chat_completion(selected, messages, chat_request.max_output_tokens)
        except Exception:
            raise HTTPException(502, {"code": f"provider_http_{code}", "message": message})
        fallback_warning = message + " Текстът е написан от локалния модел."
    except Exception as exc:
        logger.error("Lyrics draft failed (%s: %s)", type(exc).__name__, str(exc)[:300])
        raise HTTPException(502, {"code": "provider_error", "message": "AI моделът не върна текст. Опитай пак след малко или избери друг модел."})
    else:
        fallback_warning = None
    if selected.kind == "local":
        # Free the VRAM right away so the song generation that usually follows runs on the GPU.
        await asyncio.to_thread(local_llm.unload_all, settings.local_llm_base_url)
    lyrics = clean_generated_lyrics(result.get("content") or "")
    suggested_title = extract_title(result.get("content") or "")
    suggested_style = extract_style(result.get("content") or "")
    if not lyrics:
        raise HTTPException(502, {"code": "empty_lyrics", "message": f"Моделът {selected.model} не върна текст (най-вероятно е „мислещ“ модел и изразходва лимита). Избери Claude Haiku или GPT Luna в настройките."})
    warnings = lyric_warnings(lyrics, request.duration_seconds)
    if fallback_warning:
        warnings = [fallback_warning, *warnings]
    return {"lyrics": lyrics, "title": suggested_title, "style": suggested_style, "provider": selected.name, "model": selected.model, "estimated_cost_usd": decision["estimated_cost_usd"], "warnings": warnings, "fallback": bool(fallback_warning)}

@app.get("/api/v1/text-ai/status")
async def text_ai_status():
    """Is any text model usable (local Ollama or a cloud key)? Used by the UI before writing lyrics."""
    await asyncio.to_thread(local_llm.auto_enable, settings)
    return await asyncio.to_thread(local_llm.status, settings)


@app.post("/api/v1/text-ai/local")
async def text_ai_use_local(model: str | None = Query(default=None, max_length=80)):
    """Switch lyrics to the local Ollama model (free) and remember it."""
    models = await asyncio.to_thread(local_llm.list_models, settings.local_llm_base_url)
    if models is None:
        raise HTTPException(503, "Ollama не работи. Стартирай Ollama (или го инсталирай от ollama.com) и опитай пак.")
    names = [m["name"] for m in models]
    chosen = model if model in names else local_llm.pick_model(models, None)
    if not chosen:
        raise HTTPException(409, "В Ollama няма подходящ модел. Изтегли например: ollama pull qwen2.5:7b")
    update_provider_preferences(settings, "ollama", {"local_llm_enabled": True, "local_llm_model": chosen})
    return await asyncio.to_thread(local_llm.status, settings)


@app.get("/api/v1/music/genres")
async def music_genres():
    return {"genres": public_genres()}


@app.post("/api/v1/music/style-mix")
async def music_style_mix(request: StyleMixRequest):
    """Main style with a share of a second one, plus duet and choir tags (computed, free)."""
    main_genre = GENRES.get(request.main)
    second = GENRES.get(request.second) if request.second else None
    if not main_genre or (request.second and not second):
        raise HTTPException(404, "Непознат жанр.")
    return blend_styles(main_genre, second, request.share, request.duet, request.choir)


@app.post("/api/v1/music/director-note")
async def music_director_note(request: DirectorNoteRequest):
    """A short Bulgarian note for the clip director, from the song's lyrics (one cheap text call)."""
    song = jobs.get(request.song_job_id)
    if not song:
        raise HTTPException(404, "Песента не е намерена.")
    payload = song.payload or {}
    lyrics = (song.result or {}).get("lyrics") or payload.get("lyrics") or ""
    messages = director_note_messages(lyrics=lyrics, title=payload.get("title", ""), genre=payload.get("genre", ""),
                                      mood=payload.get("mood", ""), kind=request.kind, mode=request.mode)
    await asyncio.to_thread(local_llm.auto_enable, settings)
    provider = request.provider or (settings.lyrics_provider if settings.lyrics_provider != "auto" else None)
    chat_request = ChatRequest(messages=messages, provider=provider, max_output_tokens=200)
    selected = None
    try:
        selected, decision = choose_provider(chat_request, settings)
        cost = decision.get("estimated_cost_usd") or 0.0
        result = await create_chat_completion(selected, messages, chat_request.max_output_tokens)
        if not (result.get("content") or "").strip() and selected.kind == "cloud":
            # A reasoning model can spend the whole small budget thinking: one retry with twice the room.
            retry_tokens = chat_request.max_output_tokens * 2
            cost += estimate_cost(selected, 0, retry_tokens) or 0.0
            result = await create_chat_completion(selected, messages, retry_tokens)
    except RoutingError as exc:
        raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": exc.message}) from exc
    except modal_budget.BudgetExceeded as exc:
        raise HTTPException(402, {"code": "modal_budget", "message": f"{exc} Бележката не е написана; избери друг AI модел или напиши бележката сам."}) from exc
    except Exception as exc:
        logger.error("Director note failed (%s: %s)", type(exc).__name__, str(exc)[:300])
        raise HTTPException(502, {"code": "provider_error", "message": "AI доставчикът не върна бележка. Опитай пак след малко или избери друг модел."}) from exc
    finally:
        if selected is not None and selected.kind == "local":  # free the VRAM for local image generation
            await asyncio.to_thread(local_llm.unload_all, settings.local_llm_base_url)
    notes = clean_note(result.get("content") or "", truncated=result.get("finish_reason") == "length")
    if not notes:
        raise HTTPException(502, {"code": "empty_note", "message": f"Моделът {selected.model} не върна бележка. Опитай пак или избери друг модел."})
    return {"notes": notes, "provider": selected.name, "model": selected.model, "estimated_cost_usd": cost}


@app.post("/api/v1/music/trends")
async def music_trends(request: TrendRequest):
    """Current chart for a genre (Deezer, cached 6 h) plus a production/lyrics brief.

    With ``analyze`` the brief comes from the routed LLM (budget-gated); otherwise,
    or if no LLM is available, a deterministic brief from preset + chart numbers.
    """
    genre = GENRES.get(request.genre)
    if not genre:
        raise HTTPException(404, "Непознат жанр.")
    cached = None if request.refresh else load_cached(jobs.ROOT, genre.id)
    if cached is None:
        try:
            tracks = await fetch_chart(genre)
        except Exception:
            raise HTTPException(502, "Класацията не можа да бъде заредена (Deezer). Провери интернет връзката.")
        if not tracks:
            raise HTTPException(502, "Класацията за този жанр е празна.")
        cached = save_cache(jobs.ROOT, genre.id, tracks, chart_stats(tracks))
    tracks = [ChartTrack(**row) for row in cached["tracks"]]
    stats = cached["stats"]
    brief = default_brief(genre, stats)
    analysis = {"used_llm": False, "provider": None, "model": None, "estimated_cost_usd": 0.0, "note": None}
    if request.analyze:
        messages = analysis_messages(genre, tracks, stats, request.language)
        chat_request = ChatRequest(messages=messages, provider=request.provider, max_output_tokens=700, max_cost_usd=request.max_cost_usd)
        try:
            selected, decision = choose_provider(chat_request, settings)
            result = await create_chat_completion(selected, messages, chat_request.max_output_tokens)
            brief = parse_brief(result.get("content") or "", brief)
            analysis.update(used_llm=brief.get("source") == "llm", provider=selected.name, model=selected.model, estimated_cost_usd=decision["estimated_cost_usd"])
        except RoutingError as exc:
            analysis["note"] = exc.message
        except Exception:
            analysis["note"] = "LLM анализът не беше успешен; показан е анализ по класацията."
    return {
        "genre": {"id": genre.id, "label": genre.label},
        "source": "Deezer chart (регионална класация)",
        "fetched_at": cached["fetched_at"],
        "tracks": [row for row in cached["tracks"]][:25],
        "stats": stats,
        "notes": freshness_notes(stats),
        "brief": brief,
        "analysis": analysis,
    }


@app.get("/api/v1/jobs")
async def list_jobs(kind: str | None = Query(default=None, pattern="^(song|video|composition)$"), limit: int = Query(default=20, ge=1, le=200)):
    return {"jobs": [_with_progress(job) for job in jobs.list_recent(kind=kind, limit=limit)]}


def _with_progress(job) -> dict:
    """Job as JSON plus a live progress estimate (pct, stage, remaining seconds) while it runs."""
    data = dataclasses.asdict(job)
    data["progress"] = progress.estimate(job)
    return data


@app.get("/api/v1/songs/{job_id}/{kind}")
async def download_song(job_id: str, kind: str):
    job = jobs.get(job_id)
    if not job or job.kind != "song" or job.status != "completed":
        raise HTTPException(404, "Готовата песен не е намерена.")
    found = song_file(job.id, kind)
    if not found or not found[0].is_file():
        raise HTTPException(404, "Файлът не е наличен.")
    path, media_type = found
    title = "".join(ch for ch in (job.payload.get("title") or "MeloForge-song") if ch.isalnum() or ch in " -_").strip() or "MeloForge-song"
    return FileResponse(path, media_type=media_type, filename=f"{title}{path.suffix}" if kind in {"mp3", "wav", "raw"} else f"{title} - {kind}{path.suffix}" if kind in {"vocals", "instrumental"} else path.name)


@app.post("/api/v1/jobs/{job_id}/delete")
async def delete_job(job_id: str, library_copy: bool = Query(default=False)):
    """Delete a finished/failed song or clip with its files. Running work cannot be deleted."""
    job = jobs.get(job_id)
    if not job:
        raise HTTPException(404, "Задачата не е намерена.")
    if job.status in {"queued", "running", "mastering"} and not _older_than(job.created_at, 2 * 3600):
        raise HTTPException(409, "Задачата още работи. Изчакай да свърши и тогава я изтрий.")
    removed = await asyncio.to_thread(_delete_job_files, job, library_copy)
    return {"deleted": job.id, "removed": removed}


def _delete_job_files(job, library_copy: bool) -> list[str]:
    import shutil as _shutil

    from app.services.songs import song_dir

    removed = []
    folders = []
    if job.kind == "song":
        folders.append(song_dir(job.id))
        if library_copy:
            folder = library.library_dir_for(job.id)
            if folder:
                folders.append(folder)
            library.forget(job.id)
    elif job.kind == "composition":
        folders.append(output_path(job.id, "16x9").parent)
    elif job.kind == "video":
        folders.append(modal_video_file(job.id).parent)
    for folder in folders:
        if folder.is_dir():
            _shutil.rmtree(folder, ignore_errors=True)
            removed.append(str(folder))
    jobs.delete(job.id)
    return removed


@app.post("/api/v1/songs/{job_id}/lyrics")
async def edit_song_lyrics(job_id: str, payload: LyricsEdit):
    """Correct the text of a finished song (subtitles, clips, publishing). The audio stays as it is."""
    job = jobs.get(job_id)
    if not job or job.kind != "song" or job.status != "completed":
        raise HTTPException(409, "Избери завършена песен.")
    from app.services.songs import song_dir

    folder = song_dir(job.id)
    text = payload.lyrics.strip()
    (folder / "lyrics.txt").write_text(text + "\n", encoding="utf-8", newline="\n")
    for stale in ("lyric-timing.json",):
        (folder / stale).unlink(missing_ok=True)
    job = jobs.update(job.id, result={**(job.result or {}), "lyrics": text, "lyrics_edited": True}) or job
    await asyncio.to_thread(library.publish_song, job.id)
    return _with_progress(job)


@app.get("/api/v1/jobs/{job_id}")
async def get_job(job_id: str):
    job = jobs.get(job_id)
    if not job:
        raise HTTPException(404, "Задачата не е намерена.")
    if (job.kind == "song" and job.status == "running" and job.provider_task_id and job.payload.get("_modal_gpu")
            and _older_than(job.payload.get("started_at"), MODAL_SONG_MAX_SECONDS)):
        # Not even one more poll: it would wake the paid GPU, or keep it awake.
        job = jobs.update(job.id, status="failed", error=(
            "Песента не е готова 30 минути след пускането. MeloForge спря да чака, за да не се плаща празна видеокарта. "
            "Пусни песента отново.")) or job
    elif job.kind == "song" and job.status == "running" and job.provider_task_id:
        try:
            provider_result = await ace_step_song_status(_ace_step_config(), job.provider_task_id)
            if provider_result["status"] == 1:
                if provider_result.get("audio_url"):
                    result = {key: provider_result[key] for key in ("audio_url", "lyrics", "metadata")}
                    job = jobs.update(job.id, status="mastering", result=result) or job
                    _start_finalize(job.id)
                else:
                    job = jobs.update(job.id, status="failed", error="ACE-Step приключи задачата, но не върна аудио файл.") or job
            elif provider_result["status"] == 2:
                job = jobs.update(job.id, status="failed", error="ACE-Step не успя да генерира песента.") or job
            else:
                progress.record(job.id, progress.ace_step_fraction(provider_result.get("progress", 0.0)), provider_result.get("stage") or "")
                job = jobs.get(job.id) or job
        except ValueError as exc:
            if "not found" in str(exc):
                job = jobs.update(job.id, status="failed", error="ACE-Step вече не познава тази задача (сървърът е рестартиран). Пусни песента отново.") or job
        except Exception:
            # Provider polling is read-only; transient failures leave the job recoverable,
            # unless the job has been waiting far too long.
            if _older_than(job.payload.get("started_at"), SONG_MAX_SECONDS):
                job = jobs.update(job.id, status="failed", error="ACE-Step не отговаря повече от час; задачата е спряна. Пусни песента отново.") or job
    elif job.kind == "song" and job.status == "running" and job.payload.get("mode") == "voice_swap" and job.id not in _voice_running:
        # The worker thread died with the previous app process.
        job = jobs.update(job.id, status="failed", error="Обработката беше прекъсната (приложението се рестартира). Пусни я отново.") or job
    elif job.kind == "song" and job.status == "mastering":
        # Resume after a restart; the in-memory guard prevents duplicate work.
        _start_finalize(job.id)
    if job.kind == "video" and job.status == "running" and job.provider_task_id and job.payload.get("_video_provider") == "modal":
        job = await _poll_modal_video(job)
    if job.status in {"mastering", "completed", "failed"} and job.payload.get("_budget_entry") and not job.payload.get("_budget_closed"):
        _budget_finish(job)
        job = jobs.update(job.id, payload={**job.payload, "_budget_closed": True}) or job
    elif job.kind == "video" and job.status == "running" and job.provider_task_id:
        try:
            provider_result = await novita_video_status(settings, job.provider_task_id)
            task = provider_result.get("task") or provider_result
            raw_status = str(task.get("status") or task.get("task_status") or "running").lower()
            result = _video_result(provider_result)
            if raw_status in {"success", "succeeded", "succeed", "completed", "done"} or raw_status.endswith(("_succeed", "_succeeded")):
                job = jobs.update(job.id, status="completed", result=result) or job
            elif raw_status in {"failed", "failure", "error", "canceled", "cancelled"} or raw_status.endswith(("_failed", "_failure", "_error", "_canceled", "_cancelled")):
                reason = str((task.get("error") or {}).get("message") or "").strip() if isinstance(task.get("error"), dict) else ""
                job = jobs.update(job.id, status="failed", error=f"Novita не успя да генерира видеото{f': {reason}' if reason else '.'}") or job
        except Exception:
            # A transient status poll failure does not change the provider job state.
            pass
    return _with_progress(job)

def modal_video_file(job_id: str) -> Path:
    return jobs.ROOT / "media" / job_id / "modal-scene.mp4"


async def _poll_modal_video(job):
    config = _modal_video_config()
    try:
        state = await modal_video.status(config, job.provider_task_id)
    except Exception:
        return job  # transient; the next poll tries again
    raw = str(state.get("status") or "queued").lower()
    if raw == "completed" and state.get("video_url"):
        target = modal_video_file(job.id)
        try:
            await asyncio.to_thread(modal_video.download, config, state["video_url"], target)
        except Exception as exc:
            # The file can lag a few seconds behind "completed" on Modal's volume: retry on the next polls.
            attempts = int(job.payload.get("_download_attempts") or 0) + 1
            logger.warning("Modal video download %s attempt %s failed: %s", job.id, attempts, type(exc).__name__)
            if attempts < 6:
                return jobs.update(job.id, payload={**job.payload, "_download_attempts": attempts}) or job
            return jobs.update(job.id, status="failed", error="Видеото е готово в Modal, но не се изтегли.") or job
        result = {"video_urls": [f"/api/v1/jobs/{job.id}/video"], "video_file": str(target),
                  "generation_seconds": state.get("generation_seconds")}
        return jobs.update(job.id, status="completed", result=result) or job
    if raw == "failed":
        return jobs.update(job.id, status="failed", error=f"Modal видео: {state.get('error') or 'генерацията не успя'}.") or job
    waited = time.time() - float(job.payload.get("_submitted_ts") or time.time())
    if raw == "queued" and waited > settings.modal_video_queue_timeout_seconds:
        return jobs.update(job.id, status="failed", payload={**job.payload, "_gpu_hold_until": time.time() + MODAL_HOLD_SECONDS}, error=(
            f"Modal не даде свободна видеокарта за {round(waited / 60)} мин. Задачата може още да чака там: "
            "спри я от таблото на ltx-video, ако не я искаш, и опитай по-късно.")) or job
    if raw == "running" and waited > MODAL_VIDEO_MAX_SECONDS:
        return jobs.update(job.id, status="failed", payload={**job.payload, "_gpu_hold_until": time.time() + MODAL_HOLD_SECONDS},
                           error="Modal видеото работи над 30 минути без резултат; спряно е да се чака. Провери таблото на ltx-video.") or job
    return job


# A 10 s clip takes a few minutes; a job "running" far longer is stuck on the server.
MODAL_VIDEO_MAX_SECONDS = 1800


@app.get("/api/v1/jobs/{job_id}/video")
async def job_video(job_id: str):
    path = modal_video_file(job_id)
    if not path.is_file():
        raise HTTPException(404, "Видеото не е изтеглено.")
    return FileResponse(path, media_type="video/mp4", filename=f"{job_id}.mp4")


SONG_MAX_SECONDS = 3600
# A song takes 1-3 minutes on the Modal GPU. The server sleeps 5 minutes after the last poll and
# forgets its songs, so one this old cannot be fetched any more either.
MODAL_SONG_MAX_SECONDS = 1800


def _older_than(stamp: str | None, seconds: float) -> bool:
    from datetime import UTC, datetime

    if not stamp:
        return False
    try:
        started = datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
    except ValueError:
        return False
    if started.tzinfo is None:
        started = started.replace(tzinfo=UTC)
    return (datetime.now(UTC) - started).total_seconds() > seconds


@app.post("/api/v1/jobs/{job_id}/confirm")
async def confirm_job(job_id: str):
    job = jobs.confirm(job_id)
    if not job:
        raise HTTPException(409, "Задачата не чака потвърждение.")
    try:
        if _job_uses_modal(job):
            busy = _modal_gpu_busy(job.id)
            if busy:
                jobs.update(job.id, status="awaiting_confirmation")
                raise HTTPException(409, f"Modal видеокартата е заета ({busy}). Изчакай да завърши и потвърди отново.")
            server = modal_budget.server_for(settings.ace_step_base_url if job.kind == "song" else settings.modal_video_base_url)
            if server:
                seconds = (_song_gpu_seconds(int(job.payload.get("duration_seconds") or 45)) if job.kind == "song"
                           else _video_gpu_seconds(int(job.payload.get("duration") or 5)))
                try:
                    entry = modal_budget.start(server, seconds, app="meloforge", ref=job.id)
                except modal_budget.BudgetExceeded as exc:
                    jobs.update(job.id, status="awaiting_confirmation")
                    raise HTTPException(402, str(exc)) from exc
                job = jobs.update(job.id, payload={**job.payload, "_budget_entry": entry}) or job
            job = jobs.update(job.id, payload={**job.payload, "_modal_gpu": True}) or job
        if job.kind == "song":
            request_data = job.payload.copy()
            model = request_data.pop("_ace_step_model", settings.ace_step_model)
            provider_payload = build_ace_step_payload(request_data, model, lm_enabled=settings.ace_step_lm_enabled)
            # Local ACE-Step needs the whole (small) GPU: drop any idle Ollama model first.
            if urlparse(settings.ace_step_base_url).hostname in {"127.0.0.1", "localhost", "::1"}:
                await asyncio.to_thread(local_llm.unload_all, settings.local_llm_base_url)
            provider_result = await ace_step_submit_song(_ace_step_config(), provider_payload)
            updated_payload = {**request_data, "model": model, "started_at": progress.now_iso()}
            return jobs.update(job.id, status="running", provider_task_id=provider_result["task_id"], payload=updated_payload)
        if job.kind != "video":
            jobs.update(job.id, status="failed", error="Този тип генерация няма свързан engine.")
            raise HTTPException(409, "За този тип генерация engine не е конфигуриран.")
        if job.payload.get("_video_provider") == "modal":
            task_id = await modal_video.submit(_modal_video_config(), modal_video.build_payload(job.payload))
            return jobs.update(job.id, status="running", provider_task_id=task_id,
                               payload={**job.payload, "_submitted_ts": time.time()})
        provider_result = await novita_create_video(settings, job.payload)
        task_id = provider_result.get("task_id") or (provider_result.get("task") or {}).get("task_id")
        if not task_id:
            jobs.update(job.id, status="failed", error="Novita не върна идентификатор на задачата.")
            raise HTTPException(502, "Novita не върна идентификатор на задачата.")
        return jobs.update(job.id, status="running", provider_task_id=str(task_id))
    except HTTPException:
        raise
    except httpx.HTTPStatusError as exc:
        message = _novita_error_message(exc) if job.kind == "video" else "ACE-Step заявката не бе успешна. Провери конфигурацията и услугата."
        jobs.update(job.id, status="failed", error=message)
        raise HTTPException(502, message) from exc
    except Exception:
        message = ("ACE-Step заявката не бе успешна. Провери конфигурацията и услугата." if job.kind == "song"
                   else "Modal видео заявката не бе успешна. Провери адреса и ключа." if job.payload.get("_video_provider") == "modal"
                   else "Novita заявката не бе успешна. Провери ключа и баланса.")
        failed = jobs.update(job.id, status="failed", error=message)
        _budget_finish(failed or job)
        raise HTTPException(502, message)


def _novita_error_message(exc: httpx.HTTPStatusError) -> str:
    """Turn Novita's HTTP error into a message that says what actually went wrong."""
    status = exc.response.status_code
    try:
        body = exc.response.json()
    except ValueError:
        body = {}
    error = body.get("error")
    # MiniMax route: {"type": "error", "error": {"message": ...}}; other routes: {"reason": ...} or {"error": "..."}.
    reason = str((error.get("message") if isinstance(error, dict) else error) or body.get("reason") or "").strip()
    details = str((body.get("metadata") or {}).get("details") or "").strip()
    if status in {401, 403}:
        return "Novita не прие ключа. Провери го в novita.ai → Key Management."
    if status == 402:
        return "Novita: няма достатъчно кредит в акаунта."
    if status == 422:
        return "Novita отказа описанието като чувствително съдържание. Промени текста на сцената."
    if status == 400 and (details or reason):
        return f"Novita отказа параметрите: {details or reason}"
    if status == 404 or reason in {"route not found", "FUSION_MODEL_NOT_FOUND"}:
        return "Novita вече не предлага избрания видео модел през API (404). Избери друг видео модел."
    return f"Novita върна грешка {status}{f' ({reason})' if reason else ''}."


def build_ace_step_payload(request_data: dict, model: str, *, lm_enabled: bool) -> dict:
    """Translate a confirmed SongRequest into ACE-Step 1.5 /release_task parameters."""
    lyrics = (request_data.get("lyrics") or "").strip()
    genre, mood = request_data.get("genre", ""), request_data.get("mood", "")
    # ACE-Step guidance: caption = style/emotion/instruments; tempo and key go in metadata fields.
    caption = ", ".join(part for part in [genre, mood, request_data.get("prompt", "")] if part)
    payload = {
        "task_type": "text2music",
        "prompt": caption,
        "vocal_language": request_data.get("language", "bg"),
        "audio_duration": request_data.get("duration_seconds", 45),
        # Lossless from the engine; MeloForge produces the MP3/WAV deliverables itself.
        "audio_format": "wav",
        "model": model,
        "thinking": lm_enabled,
        "use_cot_caption": lm_enabled,
        "use_cot_language": lm_enabled,
        "inference_steps": int(request_data.get("inference_steps") or 8),
        "batch_size": 1,
    }
    if lyrics:
        payload["lyrics"] = lyrics
    elif lm_enabled:
        payload["sample_mode"] = True
        payload["sample_query"] = caption
    if request_data.get("bpm"):
        payload["bpm"] = int(request_data["bpm"])
    if request_data.get("key_scale"):
        payload["key_scale"] = request_data["key_scale"]
    if request_data.get("time_signature"):
        payload["time_signature"] = str(request_data["time_signature"])
    if request_data.get("seed") is not None:
        payload["use_random_seed"] = False
        payload["seed"] = int(request_data["seed"])
    return payload


_finalizing: set[str] = set()


def _add_timing(job_id: str, result: dict) -> None:
    """Remember how long the job worked, so later estimates learn this machine's pace."""
    job = jobs.get(job_id)
    if not job:
        return
    worked = progress.finish_timing(job)
    if worked:
        result["work_seconds"] = round(worked, 1)
    mastering = (result.get("mastering") or {}).get("after") or {}
    result.setdefault("duration_seconds", mastering.get("duration_seconds") or job.payload.get("duration_seconds"))
    result.pop("progress_info", None)


def _publish_to_library(job_id: str) -> None:
    """Copy a finished song to the readable library folder; never fails the job."""
    try:
        folder = library.publish_song(job_id)
        job = jobs.get(job_id)
        if folder and job:
            jobs.update(job_id, result={**(job.result or {}), "library_dir": str(folder)})
    except OSError as exc:
        logger.warning("Library copy of %s failed: %s", job_id, exc)


async def _finalize_song_job(job_id: str) -> None:
    try:
        result = await asyncio.to_thread(finalize_song, job_id, ace_step_base_url=settings.ace_step_base_url, ace_step_api_key=settings.ace_step_api_key)
        _add_timing(job_id, result)
        jobs.update(job_id, status="completed", result=result)
        await asyncio.to_thread(_publish_to_library, job_id)
    except Exception as exc:
        logger.error("Song finalisation %s failed (%s: %s)", job_id, type(exc).__name__, exc)
        jobs.update(job_id, status="failed", error="Песента е генерирана, но не беше изтеглена или мастерирана. Провери FFmpeg и ACE-Step.")
    finally:
        _finalizing.discard(job_id)


def _start_finalize(job_id: str) -> None:
    if job_id in _finalizing:
        return
    _finalizing.add(job_id)
    asyncio.get_running_loop().create_task(_finalize_song_job(job_id))


def _run_composition(job_id: str, song_job_id: str, video_job_id: str, show_lyrics: bool = False) -> None:
    try:
        song = jobs.get(song_job_id)
        video = jobs.get(video_job_id)
        if not song or not video or song.kind != "song" or video.kind != "video" or song.status != "completed" or video.status != "completed":
            raise ValueError("Both source jobs must be complete before assembly.")
        audio_url = (song.result or {}).get("audio_url")
        video_urls = (video.result or {}).get("video_urls") or []
        if not audio_url or not video_urls:
            raise ValueError("A source job is missing its media file.")
        lyrics = (song.result or {}).get("lyrics") or song.payload.get("lyrics") or ""
        ffmpeg = shutil.which("ffmpeg")
        if not ffmpeg:
            raise ValueError("FFmpeg is not installed.")
        mastered = song_file(song.id, "mp3")
        sung = lyrics.strip() not in ("", "[Instrumental]")
        result = compose_song_video(
            job_id,
            audio_url=audio_url,
            local_audio=mastered[0] if mastered and mastered[0].is_file() else None,
            video_url=video_urls[0],
            local_video=Path(video.result["video_file"]) if (video.result or {}).get("video_file") else None,
            duration_seconds=int(song.payload.get("duration_seconds", 0)),
            lyrics=lyrics,
            ffmpeg=ffmpeg,
            ace_step_base_url=settings.ace_step_base_url,
            ace_step_api_key=settings.ace_step_api_key,
            show_lyrics=show_lyrics and sung,
            timing=_sung_timing(song_job_id) if show_lyrics and sung else None,
        )
        result["song_job_id"] = song_job_id
        result["video_job_id"] = video_job_id
        jobs.update(job_id, status="completed", result=result)
    except Exception as exc:
        logger.error("Media composition %s failed (%s)", job_id, type(exc).__name__)
        jobs.update(job_id, status="failed", error="Неуспешно сглобяване. Провери дали FFmpeg е наличен и файловете са достъпни.")


def _sung_timing(song_job_id: str) -> list[dict] | None:
    """Line times from the vocal stem (stems + forced alignment, cached in the song folder).
    None when they cannot be made; the visualizer then spreads the lines evenly."""
    import json

    from app.services.song_package import ensure_lyric_timing, ensure_stems, song_dir

    try:
        if ensure_stems(song_job_id) and ensure_lyric_timing(song_job_id):
            return json.loads((song_dir(song_job_id) / "lyric-timing.json").read_text(encoding="utf-8"))
    except Exception as exc:  # timing is a nicety; the clip still renders without it
        logger.warning("Lyric timing for %s unavailable (%s)", song_job_id, type(exc).__name__)
    return None


def _run_visualizer(job_id: str, song_job_id: str) -> None:
    try:
        song = jobs.get(song_job_id)
        mastered = song_file(song_job_id, "mp3") if song else None
        if not song or not mastered or not mastered[0].is_file():
            raise ValueError("The song has no mastered audio.")
        ffmpeg = shutil.which("ffmpeg")
        if not ffmpeg:
            raise ValueError("FFmpeg is not installed.")
        job = jobs.get(job_id)
        options = job.payload if job else {}
        lyrics = (song.result or {}).get("lyrics") or song.payload.get("lyrics") or ""
        if lyrics.strip() == "[Instrumental]":
            lyrics = ""
        title = options.get("title") if options.get("title") is not None else song.payload.get("title", "")
        subtitle = options.get("subtitle") if options.get("subtitle") is not None else " · ".join(
            part for part in [song.payload.get("genre", ""), "MeloForge"] if part)
        show_lyrics = bool(options.get("show_lyrics"))
        timing = _sung_timing(song_job_id) if show_lyrics and lyrics.strip() else None
        progress.record(job_id, 0.0, "render")
        result = render_visualizer(
            audio=mastered[0], output_dir=output_path(job_id, "16x9").parent, ffmpeg=ffmpeg, title=title or "",
            subtitle=subtitle or "", lyrics=lyrics, style=options.get("style", "spectrum"),
            palette=options.get("palette", "neon"), show_lyrics=show_lyrics, timing=timing,
        )
        if lyrics.strip():
            lyrics_path(job_id).write_text(lyrics.strip() + "\n", encoding="utf-8", newline="\n")
        result.update(song_job_id=song_job_id, lyrics_available=bool(lyrics.strip()))
        _add_timing(job_id, result)
        jobs.update(job_id, status="completed", result=result)
        for aspect in result.get("formats", []):
            try:
                library.add_clip(song_job_id, output_path(job_id, aspect), f"визуализация {aspect}")
            except OSError as exc:
                logger.warning("Library copy of clip %s failed: %s", job_id, exc)
    except Exception as exc:
        logger.error("Visualizer %s failed (%s: %s)", job_id, type(exc).__name__, exc)
        jobs.update(job_id, status="failed", error="Локалният клип не беше създаден. Провери FFmpeg и дали песента е мастерирана.")


_VOICE_ERRORS = {
    "consent": (400, "Потвърди, че гласът е твой или имаш изричното съгласие на собственика му."),
    "empty": (400, "Файлът е празен."),
    "too_large": (413, "Файлът е над 40 MB. Качи 10–30 секунди запис."),
    "unreadable": (400, "Записът не може да бъде прочетен. Опитай WAV, MP3, M4A или запис от браузъра."),
    "too_short": (400, "Записът е под 5 секунди чист глас. Нужни са 10–30 секунди."),
}


@app.get("/api/v1/voices")
async def list_voice_profiles():
    return {"engine": voice_clone.engine_status(), "voices": voice_clone.list_voices()}


@app.post("/api/v1/voices")
async def create_voice_profile(request: Request, name: str = Query(default="Моят глас", max_length=60),
                               filename: str = Query(default="recording.webm", max_length=200), consent: bool = Query(default=False)):
    """Raw audio body (any FFmpeg-readable format). Consent is mandatory."""
    length = int(request.headers.get("content-length") or 0)
    if length > voice_clone.MAX_UPLOAD_BYTES:
        raise HTTPException(*_VOICE_ERRORS["too_large"])
    data = await request.body()
    try:
        return await asyncio.to_thread(voice_clone.create_voice, name=name, data=data, filename=filename, consent=consent)
    except voice_clone.VoiceCloneError as exc:
        code, message = _VOICE_ERRORS.get(str(exc), (400, "Гласовият профил не беше създаден."))
        raise HTTPException(code, message) from exc


@app.get("/api/v1/song-sections/{job_id}")
async def song_sections(job_id: str):
    """Lyric sections of a song, for choosing who sings what (duet / choir)."""
    from app.services import arrangement

    job = jobs.get(job_id)
    if not job or job.kind != "song":
        raise HTTPException(404, "Песента не е намерена.")
    lyrics = ((job.result or {}).get("lyrics") or job.payload.get("lyrics") or "").strip()
    sections, lines = arrangement.parse_lyrics("" if lyrics == "[Instrumental]" else lyrics)
    counts = {s["index"]: sum(1 for line in lines if line["section"] == s["index"]) for s in sections}
    return {"sections": [{"index": s["index"], "label": s["label"], "lines": counts[s["index"]],
                          "first_line": next((line["text"] for line in lines if line["section"] == s["index"]), "")} for s in sections],
            "lines": [{"index": index, "section": line["section"], "text": line["text"]} for index, line in enumerate(lines)],
            "key": ((job.result or {}).get("metadata") or {}).get("keyscale") or job.payload.get("key_scale") or None,
            "duet_default": {str(k): v for k, v in arrangement.default_parts([{**s, "lines": counts[s["index"]]} for s in sections], duet=True).items()}}


@app.get("/api/v1/elevenlabs/status")
async def elevenlabs_status():
    return {"configured": bool(elevenlabs.api_key()), "sample_characters": len(elevenlabs.sample_text("bg"))}


@app.post("/api/v1/elevenlabs/key")
async def elevenlabs_save_key(payload: ElevenLabsKey):
    """Validate the key with a read-only voice list, then keep it in the OS secret store."""
    try:
        voices = await elevenlabs.list_voices(payload.key.strip())
    except elevenlabs.ElevenLabsError as exc:
        raise HTTPException(exc.status, str(exc)) from exc
    elevenlabs.save_key(payload.key)
    return {"configured": True, "voices": len(voices)}


@app.get("/api/v1/elevenlabs/voices")
async def elevenlabs_voices():
    try:
        return {"voices": await elevenlabs.list_voices()}
    except elevenlabs.ElevenLabsError as exc:
        raise HTTPException(exc.status, str(exc)) from exc


@app.post("/api/v1/elevenlabs/import")
async def elevenlabs_import(payload: ElevenLabsImport):
    """Paid (ElevenLabs credits): renders a ~250-character sample and saves it as a voice profile."""
    if not payload.consent:
        raise HTTPException(400, "Потвърди, че използваш глас от своя ElevenLabs акаунт според условията му.")
    try:
        return await elevenlabs.import_voice(payload.voice_id, payload.name or "ElevenLabs глас", language=payload.language)
    except elevenlabs.ElevenLabsError as exc:
        raise HTTPException(exc.status, str(exc)) from exc
    except voice_clone.VoiceCloneError as exc:
        code, message = _VOICE_ERRORS.get(str(exc), (400, "Гласовият профил не беше създаден."))
        raise HTTPException(code, message) from exc


@app.get("/api/v1/voices/{voice_id}/sample")
async def voice_sample(voice_id: str):
    if not voice_clone.get_voice(voice_id):
        raise HTTPException(404, "Гласът не е намерен.")
    return FileResponse(voice_clone.voice_dir(voice_id) / "reference.wav", media_type="audio/wav")


@app.post("/api/v1/voices/{voice_id}/delete")
async def delete_voice_profile(voice_id: str):
    try:
        removed = voice_clone.delete_voice(voice_id)
    except voice_clone.VoiceCloneError:
        removed = False
    if not removed:
        raise HTTPException(404, "Гласът не е намерен.")
    return {"deleted": voice_id}


_voice_running: set[str] = set()


def _run_voice_song(job_id: str, source_job_id: str, voice: dict, voice_b: dict | None = None) -> None:
    _voice_running.add(job_id)
    try:
        result = finalize_voice_song(job_id, source_job_id, voice, voice_b,
                                     on_progress=lambda fraction, stage: progress.record(job_id, fraction, stage))
        _add_timing(job_id, result)
        jobs.update(job_id, status="completed", result=result)
        _publish_to_library(job_id)
    except Exception as exc:
        logger.error("Voice song %s failed (%s: %s)", job_id, type(exc).__name__, str(exc)[-400:])
        jobs.update(job_id, status="failed", error="Песента не беше изпята с избрания глас. Провери дали Seed-VC е инсталиран и има свободна видео памет (спри други AI задачи).")
    finally:
        _voice_running.discard(job_id)


@app.post("/api/v1/music/voice-swap")
async def create_voice_song(request: VoiceSongRequest, background_tasks: BackgroundTasks):
    status = voice_clone.engine_status()
    if not status["installed"]:
        raise HTTPException(503, "Seed-VC не е инсталиран. " + (status["install_hint"] or ""))
    source = jobs.get(str(request.song_job_id))
    if not source or source.kind != "song" or source.status != "completed":
        raise HTTPException(409, "Избери завършена песен.")
    if source.payload.get("instrumental") or ((source.result or {}).get("lyrics") or "").strip() == "[Instrumental]":
        raise HTTPException(409, "Инструменталната песен няма вокал за заменяне.")
    voice = voice_clone.get_voice(request.voice_id)
    if not voice:
        raise HTTPException(404, "Гласът не е намерен.")
    voice_b = voice_clone.get_voice(request.voice_b_id) if request.voice_b_id else None
    if request.voice_b_id and not voice_b:
        raise HTTPException(404, "Вторият глас не е намерен.")
    if any(mode in {"B", "AB"} for mode in [*request.parts.values(), *request.line_parts.values()]) and not voice_b:
        raise HTTPException(400, "За дует избери и втори глас.")
    if not shutil.which("ffmpeg"):
        raise HTTPException(503, "FFmpeg не е инсталиран.")
    base = source.payload
    payload = {
        "mode": "voice_swap", "source_song_id": source.id, "voice_id": voice["id"], "started_at": progress.now_iso(),
        "title": f"{base.get('title') or 'Песен'} ({voice.get('name')}{' & ' + voice_b.get('name') if voice_b else ''})"[:120], "prompt": base.get("prompt", ""),
        "genre": base.get("genre", ""), "duration_seconds": base.get("duration_seconds"), "lyrics": base.get("lyrics", ""),
        **request.model_dump(exclude={"song_job_id", "voice_id", "parts", "line_parts"}),
        "parts": {str(index): mode for index, mode in request.parts.items()},
        "line_parts": {str(index): mode for index, mode in request.line_parts.items()},
    }
    job = jobs.create("song", payload, 0)
    # No provider_task_id: the status poller leaves this job to the background worker.
    jobs.update(job.id, status="running")
    _voice_running.add(job.id)
    await asyncio.to_thread(local_llm.unload_all, settings.local_llm_base_url)  # Seed-VC needs the GPU
    background_tasks.add_task(_run_voice_song, job.id, source.id, voice, voice_b)
    return jobs.get(job.id)


_PACKAGE_ERRORS = {"not_ready": "Избери завършена песен.", "no_master": "Песента няма мастериран запис."}


@app.post("/api/v1/songs/{job_id}/package")
async def song_package(job_id: str, stems: bool = Query(default=True)):
    """Export the ``meloforge.song/1`` package (song.json + master + aligned stems)."""
    try:
        return await asyncio.to_thread(export_package, job_id, None, stems=stems)
    except PackageError as exc:
        raise HTTPException(409, _PACKAGE_ERRORS.get(str(exc), "Пакетът не беше създаден.")) from exc


def _atelier_error(exc: atelier.AtelierError) -> HTTPException:
    return HTTPException(exc.status if 400 <= exc.status < 600 else 502, str(exc))


@app.get("/api/v1/atelier/status")
async def atelier_status():
    try:
        return {"base_url": settings.atelier_base_url, **(await atelier.health(settings.atelier_base_url))}
    except atelier.AtelierError as exc:
        return {"base_url": settings.atelier_base_url, "online": False, "error": str(exc)}


@app.post("/api/v1/atelier/start")
async def atelier_start():
    """Start the local Atelier (hidden) when it is not running; the UI then polls /atelier/status."""
    try:
        return await asyncio.to_thread(atelier.start_local, settings.atelier_base_url, settings.atelier_home)
    except (atelier.AtelierError, OSError) as exc:
        raise HTTPException(500, f"Atelier не стартира: {exc}") from exc


@app.get("/api/v1/atelier/video-models")
async def atelier_video_models():
    """The AI video models an Atelier clip can use (Atelier's keys and prices)."""
    try:
        return {"models": await atelier.video_models(settings.atelier_base_url)}
    except atelier.AtelierError as exc:
        if exc.status == 503:
            raise HTTPException(503, "Atelier не работи.") from exc
        raise _atelier_error(exc) from exc


@app.get("/api/v1/atelier/singers")
async def atelier_singers():
    """Singers from Atelier's library, for the clip form."""
    try:
        return {"singers": await atelier.singers(settings.atelier_base_url)}
    except atelier.AtelierError as exc:
        if exc.status == 503:
            raise HTTPException(503, "Atelier не работи.") from exc
        raise _atelier_error(exc) from exc


@app.get("/api/v1/atelier/lipsync-models")
async def atelier_lipsync_models():
    """Lip-sync models Atelier can use for singing shots, with the price of 5 s."""
    try:
        return {"models": await atelier.lipsync_models(settings.atelier_base_url)}
    except atelier.AtelierError as exc:
        if exc.status == 503:
            raise HTTPException(503, "Atelier не работи.") from exc
        raise _atelier_error(exc) from exc


@app.post("/api/v1/atelier/musicvideo/{project}/open")
async def atelier_open_clip(project: str):
    """Open the clip in Atelier's web UI; edits happen there."""
    try:
        url = atelier.clip_url(settings.atelier_base_url, project)
    except atelier.AtelierError as exc:
        raise _atelier_error(exc) from exc
    await asyncio.to_thread(webbrowser.open, url)
    return {"url": url}


@app.post("/api/v1/atelier/musicvideo")
async def atelier_music_video(request: AtelierVideoRequest):
    """Package the song, hand it to Atelier and return its estimate (nothing paid starts here)."""
    try:
        package = await asyncio.to_thread(export_package, str(request.song_job_id), None)
    except PackageError as exc:
        raise HTTPException(409, _PACKAGE_ERRORS.get(str(exc), "Пакетът не беше създаден.")) from exc
    body = {"song_dir": package["song_dir"], **request.model_dump(exclude={"song_job_id"})}
    try:
        result = await atelier.create_music_video(settings.atelier_base_url, body)
    except atelier.AtelierError as exc:
        raise _atelier_error(exc) from exc
    if result.get("project"):
        _remember_atelier_project(result["project"], str(request.song_job_id), request.mode, request.aspect)
    return {"package": {"song_dir": package["song_dir"], "stems": "vocals" in package["manifest"]["files"]}, **result}


@app.post("/api/v1/atelier/musicvideo/{project}/confirm")
async def atelier_confirm(project: str):
    try:
        return await atelier.confirm(settings.atelier_base_url, project)
    except atelier.AtelierError as exc:
        raise _atelier_error(exc) from exc


def _atelier_projects_file() -> Path:
    return jobs.ROOT / "atelier-projects.json"


def _atelier_projects() -> dict:
    try:
        import json

        return json.loads(_atelier_projects_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _remember_atelier_project(project: str, song_job_id: str, mode: str, aspect: str) -> None:
    import json

    projects = _atelier_projects()
    projects[project] = {"song_job_id": song_job_id, "mode": mode, "aspect": aspect, "in_library": False}
    _atelier_projects_file().parent.mkdir(parents=True, exist_ok=True)
    _atelier_projects_file().write_text(json.dumps(projects, ensure_ascii=False, indent=2), encoding="utf-8")


def _collect_atelier_clip(project: str, state: dict) -> None:
    """Once a known project is done, copy its MP4 next to the song in the library."""
    import json

    projects = _atelier_projects()
    entry = projects.get(project)
    video = Path((state.get("outputs") or {}).get("video") or "")
    if not entry or entry.get("in_library") or state.get("status") != "done" or video.suffix.lower() != ".mp4":
        return
    modes = {"stills": "кадри", "mixed": "смесен", "video": "видео", "lyrics": "текстов"}
    try:
        if library.add_clip(entry["song_job_id"], video, f"клип {modes.get(entry.get('mode'), '')} {entry.get('aspect', '')} {project[-15:]}"):
            entry["in_library"] = True
            _atelier_projects_file().write_text(json.dumps(projects, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError as exc:
        logger.warning("Library copy of Atelier clip %s failed: %s", project, exc)


async def _song_dir(song_job_id: str) -> str:
    """The song's ``meloforge.song/1`` package without stems: publishing and re-muxing need only the master."""
    try:
        package = await asyncio.to_thread(export_package, song_job_id, None, stems=False)
    except PackageError as exc:
        raise HTTPException(409, _PACKAGE_ERRORS.get(str(exc), "Пакетът не беше създаден.")) from exc
    return package["song_dir"]


def _composition_publish_body(kind: str, job_id: str) -> tuple[dict, str]:
    """What Atelier needs to publish a MeloForge visualizer or loop clip, plus the song it belongs to."""
    job = jobs.get(job_id)
    if not job or job.kind != "composition" or job.status != "completed":
        raise HTTPException(404, "Клипът не е готов.")
    result = job.result or {}
    formats = result.get("formats") or ["16x9", "9x16"]
    videos = {aspect: output_path(job.id, aspect) for aspect in formats}
    if not videos.get("16x9") or not all(path.is_file() for path in videos.values()):
        raise HTTPException(409, "Файловете на клипа липсват. Направи клипа отново.")
    body = {
        "videos": {aspect: str(path) for aspect, path in videos.items()},
        "source": kind,
        "lyrics_on_screen": bool(result.get("lyrics_on_screen")),
    }
    if kind == "loop":
        video = jobs.get(str(job.payload.get("video_job_id") or ""))
        body["video_model"] = str((video.payload if video else {}).get("video_model_name") or "")
    song_id = str(job.payload.get("song_job_id") or result.get("song_job_id") or "")
    if not song_id:
        raise HTTPException(409, "Не знам от коя песен е клипът.")
    return body, song_id


@app.post("/api/v1/atelier/publish")
async def atelier_publish(request: AtelierPublishRequest):
    """Prepare a clip for posting. Atelier writes the folder in the background; poll /atelier/publish/{id}."""
    if request.kind == "atelier":
        if not request.project:
            raise HTTPException(422, "Липсва клипът (project).")
        body = {"project": request.project}
    else:
        if not request.job_id:
            raise HTTPException(422, "Липсва клипът (job_id).")
        body, song_id = _composition_publish_body(request.kind, str(request.job_id))
        body["song_dir"] = await _song_dir(song_id)
    try:
        return await atelier.publish_start(settings.atelier_base_url, body)
    except atelier.AtelierError as exc:
        raise _atelier_error(exc) from exc


@app.get("/api/v1/atelier/publish/{publish_id}")
async def atelier_publish_status(publish_id: str = Path_(pattern=r"^[0-9a-f]{12}$")):
    try:
        return await atelier.publish_status(settings.atelier_base_url, publish_id)
    except atelier.AtelierError as exc:
        raise _atelier_error(exc) from exc


@app.post("/api/v1/atelier/publish/open")
async def atelier_publish_open(request: AtelierPublishOpen):
    try:
        return await atelier.publish_open(settings.atelier_base_url, request.folder)
    except atelier.AtelierError as exc:
        raise _atelier_error(exc) from exc


@app.get("/api/v1/atelier/clips")
async def atelier_clips(song_job_id: str = Query(min_length=1, max_length=64)):
    """The Atelier clips made for one song, newest first (project names end with their date)."""
    projects = _atelier_projects()
    clips = [{"project": name, **entry} for name, entry in projects.items() if entry.get("song_job_id") == song_job_id]
    clips.sort(key=lambda clip: clip["project"][-15:], reverse=True)
    return {"clips": clips}


@app.post("/api/v1/atelier/musicvideo/{project}/audio")
async def atelier_replace_audio(project: str, request: AtelierAudioRequest):
    """Put another song (normally a voice swap of the clip's song) into a finished Atelier clip."""
    song_dir = await _song_dir(str(request.song_job_id))
    try:
        return await atelier.replace_audio(settings.atelier_base_url, project, song_dir)
    except atelier.AtelierError as exc:
        raise _atelier_error(exc) from exc


@app.get("/api/v1/atelier/musicvideo/{project}")
async def atelier_project(project: str):
    try:
        state = await atelier.status(settings.atelier_base_url, project)
    except atelier.AtelierError as exc:
        raise _atelier_error(exc) from exc
    await asyncio.to_thread(_collect_atelier_clip, project, state)
    return state


@app.get("/api/v1/library")
async def library_overview():
    root = library.library_root()
    songs = sorted((p.name for p in root.iterdir() if p.is_dir()), key=str.lower) if root.is_dir() else []
    return {"root": str(root), "songs": songs}


@app.post("/api/v1/library/open")
async def library_open(job_id: str | None = Query(default=None)):
    """Open the library (or one song's folder) in Explorer. Local desktop use only."""
    folder = library.library_dir_for(job_id) if job_id else library.library_root()
    if job_id and (not folder or not folder.is_dir()):
        folder = await asyncio.to_thread(library.publish_song, job_id)
    if not folder:
        raise HTTPException(404, "Песента още няма папка.")
    folder.mkdir(parents=True, exist_ok=True)
    await asyncio.to_thread(library.open_in_explorer, folder)
    return {"opened": str(folder)}


@app.get("/api/v1/atelier/musicvideo/{project}/video")
async def atelier_video(project: str):
    """Serve the finished MP4 that Atelier reports for this project (local file)."""
    try:
        state = await atelier.status(settings.atelier_base_url, project)
    except atelier.AtelierError as exc:
        raise _atelier_error(exc) from exc
    video = ((state.get("outputs") or {}).get("video") or "")
    path = Path(video) if video else None
    if not path or path.suffix.lower() != ".mp4" or not path.is_file():
        raise HTTPException(404, "Видеото още не е готово.")
    return FileResponse(path, media_type="video/mp4", filename=path.name)


@app.post("/api/v1/media/visualizer")
async def create_visualizer(request: VisualizerRequest, background_tasks: BackgroundTasks):
    song = jobs.get(str(request.song_job_id))
    if not song or song.kind != "song" or song.status != "completed":
        raise HTTPException(409, "Избери завършена песен.")
    mastered = song_file(song.id, "mp3")
    if not mastered or not mastered[0].is_file():
        raise HTTPException(409, "Песента няма мастериран запис. Генерирай я отново с тази версия на MeloForge.")
    if not shutil.which("ffmpeg"):
        raise HTTPException(503, "FFmpeg не е инсталиран.")
    payload = {"mode": "visualizer", "song_job_id": song.id, "started_at": progress.now_iso(),
               "duration_seconds": song.payload.get("duration_seconds"), **request.model_dump(exclude={"song_job_id"})}
    composition = jobs.create("composition", payload, 0)
    jobs.update(composition.id, status="queued")
    background_tasks.add_task(_run_visualizer, composition.id, song.id)
    return jobs.get(composition.id)


@app.post("/api/v1/media/compose")
async def create_composition(request: ComposeRequest, background_tasks: BackgroundTasks):
    song_job_id, video_job_id = str(request.song_job_id), str(request.video_job_id)
    song = jobs.get(song_job_id)
    video = jobs.get(video_job_id)
    if not song or song.kind != "song" or song.status != "completed":
        raise HTTPException(409, "Избери завършена песен.")
    if not video or video.kind != "video" or video.status != "completed":
        raise HTTPException(409, "Избери завършено видео.")
    if not (song.result or {}).get("audio_url") or not (video.result or {}).get("video_urls"):
        raise HTTPException(409, "Източниците нямат готов аудио и видео файл.")
    if not shutil.which("ffmpeg"):
        raise HTTPException(503, "FFmpeg не е инсталиран.")
    composition = jobs.create("composition", {"song_job_id": song.id, "video_job_id": video.id,
                                              "show_lyrics": request.show_lyrics}, 0)
    jobs.update(composition.id, status="queued")
    background_tasks.add_task(_run_composition, composition.id, song.id, video.id, request.show_lyrics)
    return jobs.get(composition.id)


@app.get("/api/v1/media/{job_id}/lyrics")
async def download_composition_lyrics(job_id: str):
    job = jobs.get(job_id)
    if not job or job.kind != "composition" or job.status != "completed":
        raise HTTPException(404, "Текстът не е намерен.")
    target = lyrics_path(job.id)
    if not target.is_file():
        raise HTTPException(404, "За тази песен няма наличен текстов файл.")
    return FileResponse(target, media_type="text/plain; charset=utf-8", filename="lyrics.txt")


@app.get("/api/v1/media/{job_id}/{aspect}")
async def download_composition(job_id: str, aspect: str):
    job = jobs.get(job_id)
    if not job or job.kind != "composition" or job.status != "completed":
        raise HTTPException(404, "Готовият монтаж не е намерен.")
    try:
        target = output_path(job.id, aspect)
    except ValueError:
        raise HTTPException(404, "Неподдържан видео формат.")
    if not target.is_file():
        raise HTTPException(404, "Видео файлът липсва.")
    return FileResponse(target, media_type="video/mp4", filename=f"MeloForge-{aspect}.mp4")


def _video_result(data: dict) -> dict:
    """Keep only user-facing video URLs from a provider status response."""
    urls: list[str] = []
    def visit(value):
        if isinstance(value, dict):
            for key, child in value.items():
                if key in {"video_url", "url", "output_url"} and isinstance(child, str) and child.startswith("https://"):
                    urls.append(child)
                else:
                    visit(child)
        elif isinstance(value, list):
            for child in value:
                visit(child)
    visit(data)
    return {"video_urls": list(dict.fromkeys(urls))}


@app.post("/api/v1/route/preview")
async def route_preview(request: ChatRequest):
    try:
        _, decision = choose_provider(request, settings)
        return {"decision": decision}
    except RoutingError as exc:
        raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": exc.message}) from exc


@app.post("/api/v1/chat")
async def chat(request: ChatRequest):
    try:
        selected, decision = choose_provider(request, settings)
        result = await create_chat_completion(selected, [m.model_dump() for m in request.messages], request.max_output_tokens)
        return {"provider": selected.name, "model": selected.model, "content": result["content"], "usage": result["usage"], "estimated_cost_usd": decision["estimated_cost_usd"], "cost_note": decision["estimate_note"]}
    except RoutingError as exc:
        raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": exc.message}) from exc
    except Exception:
        # Do not send provider request headers or credentials back to the browser.
        raise HTTPException(status_code=502, detail={"code": "provider_error", "message": "Доставчикът върна грешка. Провери ключа, модела и логовете на backend."})


@app.post("/api/v1/video/novita/wan22")
async def create_wan22_video(request: VideoRequest):
    raise HTTPException(status_code=410, detail="Този endpoint е изведен от употреба. Използвай /api/v1/jobs/video/quote, после отделно потвърди задачата.")


@app.get("/api/v1/video/novita/tasks/{task_id}")
async def get_wan22_video_status(task_id: str):
    if not task_id or len(task_id) > 200:
        raise HTTPException(status_code=400, detail="Невалиден task_id.")
    try:
        return await novita_video_status(settings, task_id)
    except Exception:
        raise HTTPException(status_code=502, detail={"code": "novita_status_error", "message": "Неуспешна проверка на статуса в Novita."})


def _frontend_dist() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys._MEIPASS) / "frontend" / "dist"  # type: ignore[attr-defined]
    return Path(__file__).resolve().parents[2] / "frontend" / "dist"


frontend_dist = _frontend_dist()
if frontend_dist.exists():
    app.mount("/assets", StaticFiles(directory=frontend_dist / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    async def studio_frontend(path: str):
        target = frontend_dist / path
        if path and target.is_file():
            return FileResponse(target)
        return FileResponse(frontend_dist / "index.html")
