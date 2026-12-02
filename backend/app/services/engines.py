"""One catalog of the models usable right now, per task (song text, music, video).

Each option is one concrete model with its provider ("Claude Haiku 5.5 · OpenRouter"); choosing it
sets everything that model needs. Only providers with a key (or a running local engine) appear.
Nothing here contacts a model server: listing must never wake (and bill) a GPU. The public
OpenRouter catalog is read (cached for hours) to name models and prices.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from app import modal_budget
from app.config import Settings
from app.services import local_llm, novita_catalog, openrouter_catalog
from app.services.providers import provider_specs
from app.services.router import estimate_cost
from app.services.runtime_settings import (
    _provider_settings_file,
    update_provider_preferences,
    update_runtime_preferences,
)

LOCAL_ACE = {
    "ace_step_enabled": True,
    "ace_step_base_url": "http://127.0.0.1:8001",
    "ace_step_model": "acestep-v15-turbo",
    "ace_step_lm_enabled": False,
    "ace_step_cost_per_second_usd": 0.0,
}
_ACE_FIELDS = tuple(LOCAL_ACE)
_LYRICS_IN, _LYRICS_OUT = 1500, 2500  # one song text
_MODEL_FIELD = {"openrouter": "openrouter_model", "novita": "novita_model", "nvidia": "nvidia_model",
                "huggingface": "hf_model", "custom": "custom_llm_model"}
_PRICE_PREFIX = {"openrouter": "openrouter", "novita": "novita", "nvidia": "nvidia", "huggingface": "hf"}
_PROVIDER_NAME = {"openrouter": "OpenRouter", "novita": "Novita", "nvidia": "NVIDIA", "huggingface": "Hugging Face",
                  "custom": "собствен сървър (Modal)"}


def _is_local(url: str) -> bool:
    return urlparse(url or "").hostname in {"localhost", "127.0.0.1", "::1"}


def _option(provider: str, model: str, label: str, group: str, note: str = "", ready: bool = True) -> dict[str, Any]:
    return {"id": f"{provider}|{model}", "label": label, "group": group, "note": note, "ready": ready}


# ---------------------------------------------------------------- music presets (local / Modal ACE-Step)

def _presets_file() -> Path:
    return _provider_settings_file().parent / "engine-presets.json"


def _modal_ace_default() -> dict[str, Any] | None:
    try:
        catalog = json.loads((Path(__file__).resolve().parents[1] / "local-tools.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    for category in catalog.get("categories", []):
        for item in category.get("items", []):
            if item.get("id") == "ace-step-xl-modal":
                env = item.get("env", {})
                return {"ace_step_enabled": True, "ace_step_base_url": env.get("ACE_STEP_BASE_URL", ""),
                        "ace_step_model": env.get("ACE_STEP_MODEL", "acestep-v15-xl-turbo"),
                        "ace_step_lm_enabled": str(env.get("ACE_STEP_LM_ENABLED", "true")).lower() == "true",
                        "ace_step_cost_per_second_usd": float(env.get("ACE_STEP_COST_PER_SECOND_USD", 0.001))}
    return None


def music_presets(settings: Settings) -> dict[str, dict[str, Any]]:
    """Local and Modal ACE-Step setups; the one in use is always taken from the live settings."""
    try:
        stored = json.loads(_presets_file().read_text(encoding="utf-8")).get("music", {})
    except (OSError, json.JSONDecodeError, AttributeError):
        stored = {}
    presets = {"local": {**LOCAL_ACE, **stored.get("local", {})}}
    modal = stored.get("modal") or _modal_ace_default()
    if modal:
        presets["modal"] = modal
    current = {field: getattr(settings, field) for field in _ACE_FIELDS}
    presets["local" if _is_local(current["ace_step_base_url"]) else "modal"] = current
    return presets


def _save_presets(presets: dict[str, dict[str, Any]]) -> None:
    path = _presets_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"music": presets}, ensure_ascii=False, indent=2), encoding="utf-8")


# ---------------------------------------------------------------- catalogs per task

def _openrouter_models() -> list[dict]:
    try:
        return openrouter_catalog.recommended()
    except Exception:  # noqa: BLE001 - offline: only the configured model is offered
        return []


def _lyrics(settings: Settings) -> dict[str, Any]:
    options = [{"id": "auto", "label": "Автоматично — най-подходящият готов модел", "group": "", "note": "", "ready": True}]
    installed = local_llm.list_models(settings.local_llm_base_url) or []
    for model in installed:
        options.append(_option("ollama", model["name"], f"{model['name']} · Ollama", "На този компютър (безплатно)",
                               f"{model['size_gb']} GB, работи локално"))
    specs = provider_specs(settings)
    if specs["openrouter"].api_key:
        listed = _openrouter_models()
        ids = {m["id"] for m in listed}
        current = settings.openrouter_model
        if current and current not in ids:
            cost = estimate_cost(specs["openrouter"], _LYRICS_IN, _LYRICS_OUT)
            listed.insert(0, {"id": current, "label": current, "usd_per_lyrics": cost})
        for m in listed:
            name = m["label"].split(": ", 1)[-1]
            per = m.get("usd_per_lyrics")
            options.append(_option("openrouter", m["id"], f"{name} · OpenRouter", "OpenRouter (облак)",
                                   f"~${per:.4f} на текст" if per else ""))
    for provider in ("novita", "nvidia", "huggingface"):
        spec = specs[provider]
        if spec.api_key and spec.model:
            cost = estimate_cost(spec, _LYRICS_IN, _LYRICS_OUT)
            options.append(_option(provider, spec.model, f"{spec.model} · {_PROVIDER_NAME[provider]}",
                                   f"{_PROVIDER_NAME[provider]} (облак)",
                                   f"~${cost:.4f} на текст" if cost is not None else "без въведена цена — няма да се ползва",
                                   ready=cost is not None))
    custom = specs["custom"]
    if custom.api_key and custom.model and custom.base_url:
        options.append(_option("custom", custom.model, f"{custom.model} · собствен сървър", "Собствен сървър (Modal)",
                               "BgGPT на Modal · плаща се GPU времето · първата заявка след пауза ~4 мин."))
    if settings.lyrics_provider == "auto":
        choice = "auto"
    elif settings.lyrics_provider == "ollama":
        choice = f"ollama|{settings.local_llm_model}"
    else:
        choice = f"{settings.lyrics_provider}|{getattr(settings, _MODEL_FIELD[settings.lyrics_provider])}"
    return {"choice": choice, "options": options}


def _music(settings: Settings) -> dict[str, Any]:
    presets = music_presets(settings)
    local = presets["local"]["ace_step_model"]
    options = [_option("local", local, f"ACE-Step {local} · на този компютър", "На този компютър (безплатно)",
                       "ACE-Step трябва да е пуснат локално")]
    if "modal" in presets and settings.ace_step_api_key:
        model = presets["modal"]["ace_step_model"]
        server = modal_budget.server_for(presets["modal"]["ace_step_base_url"]) or "modal"
        song = modal_budget.job_cost(server, 90 + 1.5 * 150)
        options.append(_option("modal", model, f"ACE-Step {model} · Modal", "Modal (облачна видеокарта)",
                               f"~${song:.2f} за песен от 2:30 мин. · първата след пауза чака 1–5 мин."))
    kind = "local" if _is_local(settings.ace_step_base_url) else "modal"
    return {"choice": f"{kind}|{settings.ace_step_model}", "options": options}


def _video(settings: Settings) -> dict[str, Any]:
    options = []
    if settings.modal_video_base_url and settings.modal_video_api_key:
        clip = modal_budget.job_cost("ltx-video", 90 + 25 * 5)
        options.append(_option("modal", "ltx-2.5", "LTX-2.5 · Modal", "Modal (облачна видеокарта)",
                               f"~${clip:.2f} за клип от 5 s · до 10 s"))
    if settings.novita_api_key:
        for model in novita_catalog.VIDEO_MODELS:
            options.append(_option("novita", model["id"], f"{model['name']} · Novita", "Novita (облак)",
                                   f"{model['min_seconds']}–{model['max_seconds']} s"))
    uses_modal = settings.video_provider == "modal" or (settings.video_provider == "auto" and settings.modal_video_enabled
                                                      and any(o["id"].startswith("modal|") for o in options))
    choice = "modal|ltx-2.5" if uses_modal else f"novita|{novita_catalog.video_model(settings.novita_video_model)['id']}"
    if not any(o["id"] == choice for o in options):
        choice = options[0]["id"] if options else ""
    return {"choice": choice, "options": options}


def status(settings: Settings) -> dict[str, Any]:
    budget = modal_budget.status()
    return {"lyrics": _lyrics(settings), "music": _music(settings), "video": _video(settings),
            "modal_budget": {"spent_usd": budget["spent_usd"], "limit_usd": budget["limit_usd"]}}


def choose(settings: Settings, task: str, choice: str) -> dict[str, Any]:
    provider, _, model = choice.partition("|")
    if task == "lyrics":
        if choice == "auto":
            update_runtime_preferences(settings, {"lyrics_provider": "auto"})
        elif provider == "ollama" and model:
            update_provider_preferences(settings, "ollama", {"local_llm_enabled": True, "local_llm_model": model})
            update_runtime_preferences(settings, {"lyrics_provider": "ollama"})
        elif provider in _MODEL_FIELD and model:
            values: dict[str, Any] = {_MODEL_FIELD[provider]: model}
            if provider == "openrouter":
                info = openrouter_catalog.price(model) if model != settings.openrouter_model else None
                if info:  # a model picked from the catalog brings its own prices
                    values.update(openrouter_input_usd_per_1m=info["input_usd_per_1m"], openrouter_output_usd_per_1m=info["output_usd_per_1m"])
            update_provider_preferences(settings, provider, values)
            update_runtime_preferences(settings, {"lyrics_provider": provider})
        else:
            raise ValueError("Непознат модел за текст.")
    elif task == "music":
        presets = music_presets(settings)
        if provider not in presets:
            raise ValueError("Няма такава настройка за музика.")
        _save_presets(presets)  # remember the setup being left
        update_provider_preferences(settings, "ace_step", presets[provider])
    elif task == "video":
        if provider == "modal":
            update_runtime_preferences(settings, {"video_provider": "modal"})
        elif provider == "novita" and model:
            update_provider_preferences(settings, "novita", {"novita_video_model": novita_catalog.video_model(model)["id"]})
            update_runtime_preferences(settings, {"video_provider": "novita"})
        else:
            raise ValueError("Непознат модел за видео.")
    else:
        raise ValueError("Непозната задача.")
    return status(settings)
