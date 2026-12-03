"""Starting the local Atelier from MeloForge (launcher at startup, "Start Atelier" button)."""

import socket
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app import main
from app.schemas import AtelierVideoRequest
from app.services import atelier


def _fake_home(tmp_path):
    home = tmp_path / "atelier-video-studio"
    (home / ".venv" / "Scripts").mkdir(parents=True)
    (home / ".venv" / "Scripts" / "python.exe").write_bytes(b"")
    (home / "app").mkdir()
    return home


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def test_find_home_uses_the_configured_folder(tmp_path):
    home = _fake_home(tmp_path)
    assert atelier.find_home(str(home)) == home
    assert atelier.find_home(str(tmp_path / "missing")) != tmp_path / "missing"


def test_start_is_a_no_op_when_atelier_already_listens(monkeypatch, tmp_path):
    with socket.socket() as server:
        server.bind(("127.0.0.1", 0))
        server.listen()
        port = server.getsockname()[1]
        monkeypatch.setattr(atelier.subprocess, "Popen", lambda *a, **k: (_ for _ in ()).throw(AssertionError("spawned")))
        assert atelier.start_local(f"http://127.0.0.1:{port}", str(_fake_home(tmp_path))) == {"started": False, "running": True}


def test_start_without_an_atelier_folder_says_what_to_set(monkeypatch, tmp_path):
    monkeypatch.setattr(atelier, "find_home", lambda configured="": None)
    result = atelier.start_local(f"http://127.0.0.1:{_free_port()}", "")
    assert result["started"] is False and "ATELIER_HOME" in result["reason"]


def test_start_runs_atelier_serve_from_its_venv_on_the_configured_port(monkeypatch, tmp_path):
    home = _fake_home(tmp_path)
    port = _free_port()
    seen = {}

    def fake_popen(argv, **kwargs):
        seen["argv"], seen["cwd"] = argv, kwargs["cwd"]

    monkeypatch.setattr(atelier.subprocess, "Popen", fake_popen)
    result = atelier.start_local(f"http://127.0.0.1:{port}", str(home))
    assert result["started"] is True
    assert seen["cwd"] == home
    assert seen["argv"][1:] == ["-m", "app", "serve", "--host", "127.0.0.1", "--port", str(port), "--no-browser"]
    assert (home / "data" / "atelier-server.log").exists()


# ---------------------------------------------------------------- video page: models, any provider, open in Atelier

@pytest.fixture
def client():
    with TestClient(main.app) as test_client:
        yield test_client


def test_video_models_are_passed_through_from_atelier(client, monkeypatch):
    async def fake_call(method, url, **kw):
        assert method == "GET" and url.endswith("/api/musicvideo/video-models")
        return {"models": [{"provider": "modal-ltx", "model": "ltx-2.5-distilled-fp8", "default": False}]}

    monkeypatch.setattr(atelier, "_call", fake_call)
    assert client.get("/api/v1/atelier/video-models").json()["models"][0]["provider"] == "modal-ltx"


def test_video_models_say_when_atelier_is_down(client, monkeypatch):
    async def down(*a, **k):
        raise atelier.AtelierError("offline", 503)

    monkeypatch.setattr(atelier, "_call", down)
    reply = client.get("/api/v1/atelier/video-models")
    assert reply.status_code == 503 and reply.json()["detail"] == "Atelier не работи."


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


# ---------------------------------------------------------------- singers and singing modes

def test_clip_request_carries_singer_and_sing_mode():
    request = AtelierVideoRequest(song_job_id=uuid4(), sing_mode="singing", singer_id="mira",
                                  lipsync_model="fal-ai/kling-video/lipsync/audio-to-video")
    body = request.model_dump(exclude={"song_job_id"})
    assert body["sing_mode"] == "singing" and body["singer_id"] == "mira"
    assert body["lipsync_model"] == "fal-ai/kling-video/lipsync/audio-to-video"
    assert AtelierVideoRequest(song_job_id=uuid4()).sing_mode == "mixed"
    for bad in ({"sing_mode": "loud"}, {"singer_id": "../x"}):
        with pytest.raises(ValidationError):
            AtelierVideoRequest(song_job_id=uuid4(), **bad)


@pytest.mark.parametrize("path,upstream,key", [("/api/v1/atelier/singers", "/api/singers", "singers"),
                                               ("/api/v1/atelier/lipsync-models", "/api/lipsync/models", "models")])
def test_singer_and_lipsync_lists_come_from_atelier(client, monkeypatch, path, upstream, key):
    async def fake_call(method, url, **kw):
        assert method == "GET" and url.split("?")[0].endswith(upstream)
        return {key: [{"id": "x"}]}

    monkeypatch.setattr(atelier, "_call", fake_call)
    assert client.get(path).json()[key] == [{"id": "x"}]

    async def down(*a, **k):
        raise atelier.AtelierError("offline", 503)

    monkeypatch.setattr(atelier, "_call", down)
    reply = client.get(path)
    assert reply.status_code == 503 and reply.json()["detail"] == "Atelier не работи."
