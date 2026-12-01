"""LTX-2.5 video on a private Modal GPU (async jobs behind a Bearer key).

POST /v1/video/generate -> {job_id}; GET /v1/video/jobs/{id} -> status and video_url;
GET video_url streams the MP4 (also behind the key). The web API runs on CPU, so these
calls do not wake the GPU; only a queued job does. Never logs the key.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urljoin, urlparse

import httpx

# LTX wants sides divisible by 32 and at most 1280 px.
SIZES = {
    "1280*720": (1280, 704), "720*1280": (704, 1280), "1920*1080": (1280, 704), "1080*1920": (704, 1280),
    "832*480": (832, 480), "480*832": (480, 832), "624*624": (704, 704),
}
MAX_BYTES = 1024 * 1024 * 1024


@dataclass(frozen=True)
class ModalVideoConfig:
    base_url: str
    api_key: str
    enabled: bool = False


def _headers(config: ModalVideoConfig) -> dict[str, str]:
    return {"Authorization": f"Bearer {config.api_key}", "Content-Type": "application/json"}


def _check(config: ModalVideoConfig) -> str:
    if not config.enabled or not config.base_url or not config.api_key:
        raise RuntimeError("Modal video is not configured")
    return config.base_url.rstrip("/")


def build_payload(request_data: dict) -> dict:
    width, height = SIZES.get(str(request_data.get("size") or ""), (1280, 704))
    payload = {
        "prompt": request_data["prompt"],
        "width": width,
        "height": height,
        "duration_seconds": min(10, int(request_data.get("duration") or 5)),
        "fps": 24,
        "num_inference_steps": 8,
    }
    if request_data.get("negative_prompt"):
        payload["negative_prompt"] = request_data["negative_prompt"]
    if request_data.get("seed") is not None:
        payload["seed"] = int(request_data["seed"])
    return payload


async def submit(config: ModalVideoConfig, payload: dict) -> str:
    base = _check(config)
    async with httpx.AsyncClient(timeout=httpx.Timeout(60.0, connect=20.0)) as client:
        response = await client.post(f"{base}/v1/video/generate", headers=_headers(config), json=payload)
        response.raise_for_status()
        body = response.json()
    job_id = body.get("job_id")
    if not job_id:
        raise ValueError("Modal video returned no job_id")
    return str(job_id)


async def status(config: ModalVideoConfig, job_id: str) -> dict:
    base = _check(config)
    async with httpx.AsyncClient(timeout=httpx.Timeout(30.0, connect=20.0)) as client:
        response = await client.get(f"{base}/v1/video/jobs/{job_id}", headers=_headers(config))
        response.raise_for_status()
        return response.json()


def video_url(config: ModalVideoConfig, value: str) -> str:
    """Absolute MP4 address; only the configured endpoint is trusted (the key goes with it)."""
    base = _check(config)
    url = value if value.startswith(("http://", "https://")) else urljoin(base + "/", value.lstrip("/"))
    if urlparse(url).hostname != urlparse(base).hostname:
        raise ValueError("Modal video returned a file outside its endpoint")
    return url


def download(config: ModalVideoConfig, value: str, target: Path) -> Path:
    url = video_url(config, value)
    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.with_suffix(".part")
    total = 0
    with httpx.Client(timeout=httpx.Timeout(300.0, connect=20.0), follow_redirects=False) as client, client.stream(
        "GET", url, headers={"Authorization": f"Bearer {config.api_key}"}
    ) as response:
        response.raise_for_status()
        with part.open("wb") as output:
            for chunk in response.iter_bytes(1024 * 1024):
                total += len(chunk)
                if total > MAX_BYTES:
                    raise ValueError("Modal video file is larger than 1 GB")
                output.write(chunk)
    part.replace(target)
    return target
