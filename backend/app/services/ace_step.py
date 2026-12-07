"""ACE-Step 1.5 async API adapter.

The connector only submits work after a user confirmed a server-side quote.
"""

import asyncio
import json
import time
from dataclasses import dataclass
from urllib.parse import urljoin, urlparse

import httpx

# A scale-to-zero GPU endpoint (Modal) answers 502/503/504 or times out while the container
# wakes up: ~1 minute to load cached weights, plus a wait for a free GPU.
WAKE_SECONDS = 300.0
RETRY_PAUSE = 5.0
_RETRY_STATUS = {502, 503, 504}


@dataclass(frozen=True)
class AceStepConfig:
    base_url: str
    enabled: bool = False
    api_key: str = ""


def is_local(base_url: str) -> bool:
    return urlparse(base_url).hostname in {"localhost", "127.0.0.1", "::1"}


async def _send(config: AceStepConfig, method: str, path: str, *, json_body: dict | None = None,
                local_timeout: float, remote: bool | None = None, idempotent: bool = True) -> httpx.Response:
    """One request; a remote endpoint gets retries on wake-up errors until WAKE_SECONDS pass.

    A non-idempotent request (a paid submit) is retried only when the server certainly did not
    take it: a refused connection or 503 (not started). A timeout or 502/504 may mean it was taken."""
    remote = (not is_local(config.base_url)) if remote is None else remote
    url = f"{config.base_url.rstrip('/')}{path}"
    deadline = time.monotonic() + WAKE_SECONDS
    timeout = httpx.Timeout(WAKE_SECONDS if remote else local_timeout, connect=30.0 if remote else 3.0)
    while True:
        try:
            # Modal answers a request still waiting after ~150 s with a 303 to the same host,
            # where the client waits for the result: follow it (same origin, so the key stays).
            async with httpx.AsyncClient(timeout=timeout, follow_redirects=remote, max_redirects=20) as client:
                response = await client.request(method, url, headers=_headers(config), json=json_body)
            retry_codes = _RETRY_STATUS if idempotent else {503}
            if not (remote and response.status_code in retry_codes and time.monotonic() < deadline):
                response.raise_for_status()
                return response
        except (httpx.ConnectError, httpx.ReadTimeout, httpx.RemoteProtocolError) as exc:
            if not remote or time.monotonic() >= deadline or (not idempotent and not isinstance(exc, httpx.ConnectError)):
                raise
        await asyncio.sleep(RETRY_PAUSE)


def _headers(config: AceStepConfig) -> dict[str, str]:
    headers = {"Content-Type": "application/json"}
    if config.api_key:
        headers["Authorization"] = f"Bearer {config.api_key}"
    return headers


async def list_models(config: AceStepConfig) -> dict:
    if not config.enabled or not config.base_url:
        raise RuntimeError("ACE-Step is not configured")
    response = await _send(config, "GET", "/v1/models", local_timeout=8.0)
    return response.json()


async def submit_song(config: AceStepConfig, payload: dict) -> dict:
    if not config.enabled or not config.base_url:
        raise RuntimeError("ACE-Step is not configured")
    response = await _send(config, "POST", "/release_task", json_body=payload, local_timeout=30.0, idempotent=False)
    body = response.json()
    data = body.get("data") or {}
    task_id = data.get("task_id") or body.get("task_id")
    if not task_id:
        raise ValueError("ACE-Step returned no task_id")
    return {"task_id": str(task_id), "provider_response": body}


async def song_status(config: AceStepConfig, task_id: str) -> dict:
    if not config.enabled or not config.base_url:
        raise RuntimeError("ACE-Step is not configured")
    # Polling stays short: a failed poll is retried by the next one.
    response = await _send(config, "POST", "/query_result", json_body={"task_id_list": [task_id]},
                           local_timeout=20.0, remote=False)
    body = response.json()
    entries = body.get("data") or []
    task = next((item for item in entries if str(item.get("task_id")) == task_id), None)
    if task is None:
        raise ValueError("ACE-Step task was not found")
    result = task.get("result") or []
    if isinstance(result, str):
        try:
            result = json.loads(result)
        except json.JSONDecodeError:
            result = []
    if isinstance(result, dict):
        result = [result]
    first = result[0] if isinstance(result, list) and result and isinstance(result[0], dict) else {}
    if not first and int(task.get("status", 0)) == 0:
        # ACE-Step keeps tasks in memory only. One it does not know (the server restarted) comes back
        # as status 0 with an empty result; a waiting or running task always has an entry.
        raise ValueError("ACE-Step task was not found")
    file_value = first.get("file") or first.get("audio_url")
    audio_url = None
    if isinstance(file_value, str) and file_value:
        audio_url = file_value if file_value.startswith(("http://", "https://")) else urljoin(f"{config.base_url.rstrip('/')}/", file_value.lstrip("/"))
    return {
        "status": int(task.get("status", 0)),
        "audio_url": audio_url,
        "lyrics": first.get("lyrics") or "",
        "metadata": first.get("metas") or {},
        "provider_result": first,
        "progress": float(first.get("progress") or 0.0),
        "stage": first.get("stage") or "",
    }
