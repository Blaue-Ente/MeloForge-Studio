"""Novita model catalogs: chat models (public, with prices) and video models.

Chat: GET https://api.novita.ai/openai/v1/models is public and returns each model's
price per 1M tokens as a decimal string (``pricing.prompt.price_per_m_decimal``).

Video: Novita retired its per-model ``/v3/async/<model>`` routes (Wan 2.2 and others
answer "route not found") and offers no listing endpoint. What works is MiniMax H3:
POST /v3/minimax-en/v2/video_generation, polled through
GET /v3/minimax-en/v2/query/video_generation/{task_id} (docs: model-apis-minimax-h3).
The video catalog below is therefore static and mirrors that documentation.
"""

from __future__ import annotations

import time
from typing import Any

import httpx

CHAT_MODELS_URL = "https://api.novita.ai/openai/v1/models"
MINIMAX_BASE = "https://api.novita.ai/v3/minimax-en/v2"

# Text-to-video models Novita accepts on the MiniMax route (checked against the live API).
VIDEO_MODELS: tuple[dict, ...] = (
    {"id": "MiniMax-H3", "name": "MiniMax H3", "resolutions": ["768P", "2K"], "min_seconds": 4, "max_seconds": 15},
    {"id": "MiniMax-H3-Max", "name": "MiniMax H3 Max", "resolutions": ["480P", "768P"], "min_seconds": 5, "max_seconds": 15},
)
DEFAULT_VIDEO_MODEL = "MiniMax-H3"
# Ratios MiniMax accepts for text-to-video ("adaptive" is not allowed there).
_RATIOS = {"16:9", "9:16", "1:1", "4:3", "3:4", "21:9"}

_chat_cache: dict = {"at": 0.0, "models": {}}


def _decimal(pricing: dict, side: str, fallback: Any) -> float:
    block = pricing.get(side) or {}
    for value in (block.get("price_per_m_decimal"), None if fallback is None else float(fallback) / 10000):
        try:
            if value is not None:
                return round(float(value), 6)
        except (TypeError, ValueError):
            continue
    return 0.0


def chat_catalog(timeout: float = 15) -> dict[str, dict]:
    """{model id: {...}} for serverless chat models; cached for 6 hours."""
    if _chat_cache["models"] and time.time() - _chat_cache["at"] < 6 * 3600:
        return _chat_cache["models"]
    response = httpx.get(CHAT_MODELS_URL, timeout=timeout)
    response.raise_for_status()
    models = {}
    for item in response.json().get("data", []):
        if item.get("model_type", "chat") != "chat" or item.get("status", 1) != 1:
            continue
        pricing = item.get("pricing") or {}
        model_id = str(item["id"])
        models[model_id] = {
            "name": item.get("display_name") or item.get("title") or model_id,
            "created": int(item.get("created") or 0),
            "input_usd_per_1m": _decimal(pricing, "prompt", item.get("input_token_price_per_m")),
            "output_usd_per_1m": _decimal(pricing, "completion", item.get("output_token_price_per_m")),
        }
    _chat_cache.update(at=time.time(), models=models)
    return models


def chat_models() -> list[dict]:
    """All chat models grouped by vendor, newest first, with the cost of one song text."""
    out = []
    for model_id, info in chat_catalog().items():
        if info["output_usd_per_1m"] <= 0:
            continue
        # A song text is ~600 input + ~1500 output tokens (same estimate as OpenRouter).
        per_song = (600 * info["input_usd_per_1m"] + 1500 * info["output_usd_per_1m"]) / 1_000_000
        group = model_id.split("/", 1)[0] if "/" in model_id else "other"
        out.append({"id": model_id, "group": group, "label": info["name"], **info, "usd_per_lyrics": round(per_song, 5)})
    return sorted(out, key=lambda item: (item["group"].lower(), -item["created"]))


def chat_price(model_id: str) -> dict | None:
    return chat_catalog().get(model_id)


def video_model(model_id: str | None) -> dict:
    """The catalog entry for a video model; unknown or retired ids (e.g. Wan 2.2) fall back to the default."""
    return next((item for item in VIDEO_MODELS if item["id"] == model_id),
                next(item for item in VIDEO_MODELS if item["id"] == DEFAULT_VIDEO_MODEL))


def ratio_for_size(size: str) -> str:
    """Map MeloForge's "W*H" size to a MiniMax ratio."""
    if size in _RATIOS:
        return size
    width, _, height = str(size).partition("*")
    try:
        w, h = int(width), int(height)
    except ValueError:
        return "16:9"
    return "16:9" if w > h else "9:16" if h > w else "1:1"


def minimax_body(request_data: dict) -> dict:
    """Request body for POST /v3/minimax-en/v2/video_generation."""
    model = video_model(request_data.get("_novita_video_model"))
    resolution = request_data.get("resolution") or ("768P" if "768P" in model["resolutions"] else model["resolutions"][0])
    if resolution not in model["resolutions"]:
        raise ValueError(f"{model['id']} does not support {resolution}")
    duration = int(request_data.get("duration") or 5)
    duration = max(model["min_seconds"], min(model["max_seconds"], duration))
    text = str(request_data.get("prompt") or "").strip()
    negative = str(request_data.get("negative_prompt") or "").strip()
    if negative:
        # MiniMax has no negative-prompt field; say it in the prompt instead.
        text = f"{text}\nAvoid: {negative}"
    return {"model": model["id"], "content": [{"type": "text", "text": text[:7000]}],
            "resolution": resolution, "duration": duration, "ratio": ratio_for_size(request_data.get("size", "1280*720"))}


async def create_video(api_key: str, request_data: dict) -> dict:
    async with httpx.AsyncClient(timeout=60.0) as client:
        response = await client.post(f"{MINIMAX_BASE}/video_generation", headers={"Authorization": f"Bearer {api_key}"},
                                     json=minimax_body(request_data))
        response.raise_for_status()
        return response.json()


async def video_status(api_key: str, task_id: str) -> dict:
    async with httpx.AsyncClient(timeout=30.0) as client:
        response = await client.get(f"{MINIMAX_BASE}/query/video_generation/{task_id}", headers={"Authorization": f"Bearer {api_key}"})
        response.raise_for_status()
        return response.json()
