"""Publishing from MeloForge through Atelier, and putting a voice swap into a finished Atelier clip."""

import pytest
from fastapi.testclient import TestClient

from app import main
from app.services import atelier, jobs
from app.services.composer import output_path


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setattr(jobs, "ROOT", tmp_path)
    with TestClient(main.app) as test_client:
        yield test_client


@pytest.fixture
def calls(monkeypatch):
    seen = []

    async def fake_call(method, url, *, json=None, timeout=30):
        seen.append((method, url, json))
        return {"id": "0123456789ab", "status": "running", "pct": 0}

    monkeypatch.setattr(atelier, "_call", fake_call)
    return seen


@pytest.fixture
def packages(monkeypatch):
    made = []

    def fake_export(job_id, destination=None, *, stems=True):
        made.append((job_id, stems))
        return {"song_dir": f"C:/songs/{job_id}/package", "manifest": {"files": {}}}

    monkeypatch.setattr(main, "export_package", fake_export)
    return made


def _song():
    song = jobs.create("song", {"title": "Песен", "duration_seconds": 30, "lyrics": "Ред"}, 0)
    jobs.update(song.id, status="completed", result={"audio_url": "http://127.0.0.1:8001/s.mp3", "lyrics": "Ред"})
    return song


def _composition(song, payload=None, result=None):
    job = jobs.create("composition", {"song_job_id": song.id, **(payload or {})}, 0)
    jobs.update(job.id, status="completed", result={"song_job_id": song.id, "formats": ["16x9", "9x16"], **(result or {})})
    for aspect in ("16x9", "9x16"):
        target = output_path(job.id, aspect)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"mp4")
    return job


def test_a_visualizer_clip_is_sent_to_atelier_with_both_formats_and_its_song(client, calls, packages):
    song = _song()
    job = _composition(song, result={"mode": "visualizer", "lyrics_on_screen": True})
    reply = client.post("/api/v1/atelier/publish", json={"kind": "visualizer", "job_id": job.id})
    assert reply.status_code == 200, reply.text
    assert reply.json()["id"] == "0123456789ab"
    method, url, body = calls[-1]
    assert method == "POST" and url.endswith("/api/publish/jobs")
    assert body["videos"] == {"16x9": str(output_path(job.id, "16x9")), "9x16": str(output_path(job.id, "9x16"))}
    assert body["source"] == "visualizer" and body["lyrics_on_screen"] is True
    assert body["song_dir"] == f"C:/songs/{song.id}/package"
    assert packages == [(song.id, False)]  # no stem separation just to publish


def test_a_loop_clip_names_its_ai_model(client, calls, packages):
    song = _song()
    video = jobs.create("video", {"prompt": "night", "video_model_name": "LTX-2.5 · Modal"}, 0)
    job = _composition(song, payload={"video_job_id": video.id}, result={"lyrics_on_screen": False})
    assert client.post("/api/v1/atelier/publish", json={"kind": "loop", "job_id": job.id}).status_code == 200
    body = calls[-1][2]
    assert body["source"] == "loop" and body["video_model"] == "LTX-2.5 · Modal" and body["lyrics_on_screen"] is False


def test_an_atelier_clip_is_published_by_its_project(client, calls):
    assert client.post("/api/v1/atelier/publish", json={"kind": "atelier", "project": "суджуци-20261130-235600"}).status_code == 200
    assert calls[-1][2] == {"project": "суджуци-20261130-235600"}


def test_publish_refuses_a_clip_without_its_files(client, calls, packages):
    song = _song()
    job = _composition(song, result={"mode": "visualizer"})
    output_path(job.id, "16x9").unlink()
    assert client.post("/api/v1/atelier/publish", json={"kind": "visualizer", "job_id": job.id}).status_code == 409
    assert client.post("/api/v1/atelier/publish", json={"kind": "atelier"}).status_code == 422
    assert calls == []


def test_publish_progress_and_open_folder_go_to_atelier(client, calls):
    assert client.get("/api/v1/atelier/publish/0123456789ab").status_code == 200
    assert calls[-1][:2] == ("GET", "http://127.0.0.1:8765/api/publish/jobs/0123456789ab")
    sent = len(calls)
    assert client.get("/api/v1/atelier/publish/not-a-job-id").status_code == 422
    assert len(calls) == sent  # a malformed id never reaches Atelier
    assert client.post("/api/v1/atelier/publish/open", json={"folder": "C:/Публикуване/Песен"}).status_code == 200
    assert calls[-1] == ("POST", "http://127.0.0.1:8765/api/publish/open", {"folder": "C:/Публикуване/Песен"})


def test_clips_of_a_song_newest_first(client):
    song = _song()
    main._remember_atelier_project("песен-20261201-100000", song.id, "lyrics", "16x9")
    main._remember_atelier_project("песен-20261202-090000", song.id, "mixed", "16x9")
    main._remember_atelier_project("друга-20261202-090000", "other-song", "mixed", "16x9")
    clips = client.get(f"/api/v1/atelier/clips?song_job_id={song.id}").json()["clips"]
    assert [c["project"] for c in clips] == ["песен-20261202-090000", "песен-20261201-100000"]


def test_a_voice_swap_goes_into_the_clip(client, calls, packages):
    swap = _song()
    reply = client.post("/api/v1/atelier/musicvideo/песен-20261202-090000/audio", json={"song_job_id": swap.id})
    assert reply.status_code == 200, reply.text
    method, url, body = calls[-1]
    assert method == "POST" and url.endswith("/api/musicvideo/%D0%BF%D0%B5%D1%81%D0%B5%D0%BD-20261202-090000/audio")
    assert body == {"song_dir": f"C:/songs/{swap.id}/package"} and packages == [(swap.id, False)]


def test_atelier_errors_read_as_text(monkeypatch):
    import asyncio

    import httpx

    real = httpx.AsyncClient

    def reply(request):
        return httpx.Response(400, json={"error": {"code": "validation_error", "message": "Клипът още не е готов.", "status": 400}})

    monkeypatch.setattr(atelier.httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(reply), **kw))
    with pytest.raises(atelier.AtelierError) as caught:
        asyncio.run(atelier._call("POST", "http://127.0.0.1:8765/api/publish/jobs", json={}))
    assert str(caught.value) == "Клипът още не е готов." and caught.value.status == 400
