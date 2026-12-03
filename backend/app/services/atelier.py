"""Thin client for Atelier's music-video API (contract ``meloforge.song/1``).

Atelier runs locally. MeloForge hands it the absolute path of a song package;
Atelier answers with an estimate and never spends money before ``confirm``.
"""

from __future__ import annotations

import socket
import subprocess
import sys
from pathlib import Path
from urllib.parse import quote, urlparse

import httpx

LOOPBACK = {"127.0.0.1", "localhost", "::1"}


class AtelierError(RuntimeError):
    def __init__(self, message: str, status: int = 502, detail: object = None):
        super().__init__(message)
        self.status = status
        self.detail = detail


def _base(url: str) -> str:
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or (parsed.hostname or "") not in LOOPBACK:
        raise AtelierError("Atelier address must be a local (loopback) URL", 400)
    return url.rstrip("/")


async def _call(method: str, url: str, *, json: dict | None = None, timeout: float = 30) -> dict:
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            response = await client.request(method, url, json=json)
    except httpx.HTTPError as exc:
        raise AtelierError("Atelier не отговаря. Стартирай Atelier и провери адреса в настройките.", 503) from exc
    try:
        body = response.json()
    except ValueError:
        body = {"detail": response.text[:300]}
    if response.status_code >= 400:
        detail = body.get("detail") or body.get("error") if isinstance(body, dict) else body
        if isinstance(detail, dict):  # Atelier's {"error": {"code", "message", "status"}}
            detail = detail.get("message") or detail.get("code")
        raise AtelierError(str(detail or f"Atelier върна {response.status_code}"), response.status_code, body)
    return body if isinstance(body, dict) else {"data": body}


async def health(base_url: str) -> dict:
    """Online check. A busy Atelier (rendering) may answer slowly; only a refused connection is offline."""
    base = _base(base_url)
    try:
        async with httpx.AsyncClient(timeout=8) as client:
            response = await client.get(base + "/api/health")
        return {"online": True, "status_code": response.status_code}
    except httpx.TimeoutException:
        return {"online": True, "busy": True}
    except httpx.HTTPError:
        return {"online": False}


def find_home(configured: str = "") -> Path | None:
    """Atelier's source folder: ATELIER_HOME, else `atelier-video-studio` next to this MeloForge checkout."""
    candidates = [Path(configured).expanduser()] if configured else []
    parents = Path(__file__).resolve().parents
    if len(parents) > 4:  # backend/app/services -> checkout -> its folder
        candidates.append(parents[4] / "atelier-video-studio")
    for home in candidates:
        if (home / ".venv" / "Scripts" / "python.exe").is_file() and (home / "app").is_dir():
            return home
    return None


def _listening(host: str, port: int) -> bool:
    try:
        with socket.create_connection((host, port), timeout=0.5):
            return True
    except OSError:
        return False


def start_local(base_url: str, configured_home: str = "") -> dict:
    """Start Atelier hidden in the background, the same way its own launch-atelier.ps1 does.

    Does nothing when something already listens on Atelier's port. The process outlives MeloForge.
    """
    parsed = urlparse(_base(base_url))
    host, port = parsed.hostname or "127.0.0.1", parsed.port or 8765
    if _listening(host, port):
        return {"started": False, "running": True}
    home = find_home(configured_home)
    if home is None:
        return {"started": False, "running": False,
                "reason": "Не намирам Atelier. Задай ATELIER_HOME (папката на atelier-video-studio) в config.env."}
    data = home / "data"
    data.mkdir(parents=True, exist_ok=True)
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    with open(data / "atelier-server.log", "ab") as out, open(data / "atelier-server.err.log", "ab") as err:
        subprocess.Popen(  # noqa: S603 - fixed argv, the interpreter of the user's own Atelier venv
            [str(home / ".venv" / "Scripts" / "python.exe"), "-m", "app", "serve", "--host", "127.0.0.1",
             "--port", str(port), "--no-browser"],
            cwd=home, stdin=subprocess.DEVNULL, stdout=out, stderr=err,
            creationflags=flags if sys.platform == "win32" else 0, close_fds=True,
        )
    return {"started": True, "running": False, "home": str(home)}


async def video_models(base_url: str) -> list[dict]:
    """Image-to-video models Atelier can use for a clip right now (its keys, its prices)."""
    body = await _call("GET", _base(base_url) + "/api/musicvideo/video-models")
    return list(body.get("models") or [])


async def singers(base_url: str) -> list[dict]:
    """Atelier's singer library: characters marked as singers (one face in every singing shot)."""
    body = await _call("GET", _base(base_url) + "/api/singers")
    return list(body.get("singers") or [])


async def lipsync_models(base_url: str) -> list[dict]:
    """Atelier's lip-sync models, cheapest first, with availability and the price of 5 s."""
    body = await _call("GET", _base(base_url) + "/api/lipsync/models")
    return list(body.get("models") or [])


def clip_url(base_url: str, project: str) -> str:
    """Link that opens one clip in Atelier's web UI."""
    return f"{_base(base_url)}/#clip={quote(project, safe='')}"


async def create_music_video(base_url: str, payload: dict) -> dict:
    return await _call("POST", _base(base_url) + "/api/musicvideo", json=payload, timeout=120)


async def confirm(base_url: str, project: str) -> dict:
    return await _call("POST", f"{_base(base_url)}/api/musicvideo/{quote(project, safe='')}/confirm", json={})


async def status(base_url: str, project: str) -> dict:
    return await _call("GET", f"{_base(base_url)}/api/musicvideo/{quote(project, safe='')}")


async def publish_start(base_url: str, body: dict) -> dict:
    """Start Atelier's background publish job (folder with formats, subtitles, captions, thumbnail)."""
    return await _call("POST", _base(base_url) + "/api/publish/jobs", json=body)


async def publish_status(base_url: str, job_id: str) -> dict:
    return await _call("GET", f"{_base(base_url)}/api/publish/jobs/{quote(job_id, safe='')}")


async def publish_open(base_url: str, folder: str) -> dict:
    """Atelier opens the folder in Explorer; it refuses anything outside its publish root."""
    return await _call("POST", _base(base_url) + "/api/publish/open", json={"folder": folder})


async def replace_audio(base_url: str, project: str, song_dir: str) -> dict:
    """Re-mux a finished clip with another song of the same length; Atelier republishes it in the background."""
    return await _call("POST", f"{_base(base_url)}/api/musicvideo/{quote(project, safe='')}/audio",
                       json={"song_dir": song_dir}, timeout=120)
