"""Novita model catalogs: chat models (public, with prices) and video models (needs a key).

Chat: GET https://api.novita.ai/openai/v1/models is public and returns each model's
price per 1M tokens as a decimal string (``pricing.prompt.price_per_m_decimal``).

Video: the unified API (POST /v3/video/create, polled through /v3/async/task-result)
takes ``model`` plus model-specific fields. The fields come from
GET /v3/admin/video-unify-api/config, which returns a ``json_schema`` per model and
requires an API key. Its exact envelope is not documented, so parsing is defensive.
"""

from __future__ import annotations

import json
import time
from typing import Any

import httpx

CHAT_MODELS_URL = "https://api.novita.ai/openai/v1/models"
VIDEO_CONFIG_URL = "https://api.novita.ai/v3/admin/video-unify-api/config"
VIDEO_CREATE_URL = "https://api.novita.ai/v3/video/create"
# The original built-in endpoint; kept as the default so existing setups keep working.
LEGACY_VIDEO_MODEL = "wan-2.2-t2v"

_chat_cache: dict = {"at": 0.0, "models": {}}
_video_cache: dict = {"at": 0.0, "models": []}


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


def _model_name(entry: dict) -> str | None:
    for key in ("model", "model_name", "name", "id", "model_id"):
        value = entry.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def _extract_video_models(payload: Any) -> list[dict]:
    """Find every model entry that carries a ``json_schema``, whatever the envelope looks like."""
    found: dict[str, dict] = {}

    def walk(node: Any, key_hint: str | None = None) -> None:
        if isinstance(node, dict):
            if "json_schema" in node:
                name = _model_name(node) or key_hint
                if name and name not in found:
                    schema = node.get("json_schema")
                    if isinstance(schema, str):
                        try:
                            schema = json.loads(schema)
                        except ValueError:
                            schema = {}
                    found[name] = {
                        "id": name,
                        "name": node.get("display_name") or node.get("title") or name,
                        "schema": schema if isinstance(schema, dict) else {},
                    }
                return
            for child_key, child in node.items():
                walk(child, child_key if isinstance(child_key, str) else None)
        elif isinstance(node, list):
            for child in node:
                walk(child, key_hint)

    walk(payload)
    return list(found.values())


def video_models(api_key: str, timeout: float = 20) -> list[dict]:
    """Video models available to this key: [{id, name, schema}]; cached for 1 hour."""
    if _video_cache["models"] and time.time() - _video_cache["at"] < 3600:
        return _video_cache["models"]
    response = httpx.get(VIDEO_CONFIG_URL, headers={"Authorization": f"Bearer {api_key}"}, timeout=timeout)
    response.raise_for_status()
    models = _extract_video_models(response.json())
    _video_cache.update(at=time.time(), models=models)
    return models


def video_model(api_key: str, model_id: str) -> dict | None:
    return next((item for item in video_models(api_key) if item["id"] == model_id), None)


def _properties(schema: dict) -> dict:
    props = schema.get("properties")
    return props if isinstance(props, dict) else {}


def _closest(value: Any, options: list) -> Any:
    numeric = [item for item in options if isinstance(item, (int, float))]
    if numeric and isinstance(value, (int, float)):
        # Never round up: a longer clip would cost more than the confirmed quote.
        not_longer = [item for item in numeric if item <= value]
        return max(not_longer) if not_longer else min(numeric)
    return value if value in options else options[0]


def build_unified_body(model_id: str, schema: dict, request_data: dict) -> dict:
    """Map MeloForge's video request onto the fields this model's schema accepts."""
    props = _properties(schema)
    width, _, height = str(request_data.get("size", "1280*720")).partition("*")
    try:
        w, h = int(width), int(height)
    except ValueError:
        w, h = 1280, 720
    aspect = "16:9" if w > h else "9:16" if h > w else "1:1"
    resolution = f"{min(w, h)}p"
    candidates = {
        "prompt": request_data.get("prompt"),
        "negative_prompt": request_data.get("negative_prompt") or None,
        "duration": request_data.get("duration"),
        "seed": request_data.get("seed"),
        "aspect_ratio": aspect,
        "resolution": resolution,
        "size": request_data.get("size"),
    }
    body: dict[str, Any] = {"model": model_id}
    for key, value in candidates.items():
        if value is None or (props and key not in props):
            continue
        options = (props.get(key) or {}).get("enum") if props else None
        if isinstance(options, list) and options:
            value = _closest(value, options)
        body[key] = value
    if "prompt" not in body:
        body["prompt"] = request_data.get("prompt")
    return body


async def create_unified_video(api_key: str, model_id: str, request_data: dict) -> dict:
    entry = video_model(api_key, model_id)
    body = build_unified_body(model_id, (entry or {}).get("schema") or {}, request_data)
    async with httpx.AsyncClient(timeout=60.0) as client:
        response = await client.post(VIDEO_CREATE_URL, headers={"Authorization": f"Bearer {api_key}"}, json=body)
        response.raise_for_status()
        return response.json()
