"""Modal GPU endpoints (ACE-Step music, LTX video) against fake servers: no real GPU is woken."""

import asyncio
import json
import os
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from fastapi import HTTPException

from app import main
from app.schemas import VideoRequest
from app.services import ace_step, jobs, modal_video

MODAL_ACE = "https://ws--acestep-15-server.us-east.modal.direct"
MODAL_LTX = "https://ws--ltx-video-api.us-east.modal.run"


def _fake_async_client(monkeypatch, module, handler):
    real = httpx.AsyncClient

    def factory(*args, **kwargs):
        kwargs["transport"] = httpx.MockTransport(handler)
        return real(*args, **kwargs)

    monkeypatch.setattr(module.httpx, "AsyncClient", factory)


def test_remote_ace_step_retries_while_the_gpu_wakes(monkeypatch):
    monkeypatch.setattr(ace_step, "RETRY_PAUSE", 0)
    calls = []

    def handler(request):
        calls.append(request.headers.get("authorization"))
        if len(calls) < 3:
            return httpx.Response(503, text="waking")
        return httpx.Response(200, json={"data": [{"id": "acestep/acestep-v15-xl-turbo"}]})

    _fake_async_client(monkeypatch, ace_step, handler)
    body = asyncio.run(ace_step.list_models(ace_step.AceStepConfig(MODAL_ACE, True, "k-123")))
    assert body["data"][0]["id"].endswith("xl-turbo")
    assert calls == ["Bearer k-123"] * 3


def test_remote_ace_step_follows_modal_wait_redirects(monkeypatch):
    seen = []

    def handler(request):
        seen.append((request.method, request.url.query.decode(), request.headers.get("authorization")))
        if "__modal_attempt_token" not in str(request.url):
            return httpx.Response(303, headers={"location": f"{MODAL_ACE}/release_task?__modal_attempt_token=t1"})
        return httpx.Response(200, json={"data": {"task_id": "t-9"}})

    _fake_async_client(monkeypatch, ace_step, handler)
    result = asyncio.run(ace_step.submit_song(ace_step.AceStepConfig(MODAL_ACE, True, "k-123"), {"prompt": "x"}))
    assert result["task_id"] == "t-9"
    assert seen[1][1] == "__modal_attempt_token=t1" and seen[1][2] == "Bearer k-123"


def test_local_ace_step_does_not_retry(monkeypatch):
    _fake_async_client(monkeypatch, ace_step, lambda _r: httpx.Response(503))
    with pytest.raises(httpx.HTTPStatusError):
        asyncio.run(ace_step.list_models(ace_step.AceStepConfig("http://127.0.0.1:8001", True)))


def _remote_ace(monkeypatch, tmp_path):
    monkeypatch.setattr(jobs, "ROOT", tmp_path)
    monkeypatch.setattr(main.settings, "ace_step_enabled", True)
    monkeypatch.setattr(main.settings, "ace_step_base_url", MODAL_ACE)
    monkeypatch.setattr(main.settings, "ace_step_api_key", "k-123")
    monkeypatch.setattr(main.settings, "ace_step_model", "acestep-v15-xl-turbo")
    monkeypatch.setattr(main.settings, "ace_step_cost_per_second_usd", 0.001)

    async def must_not_wake(_config):
        raise AssertionError("readiness and quotes must not wake the Modal GPU")

    monkeypatch.setattr(main, "ace_step_models", must_not_wake)


def test_remote_readiness_and_quote_do_not_wake_the_gpu(monkeypatch, tmp_path):
    _remote_ace(monkeypatch, tmp_path)
    ready = asyncio.run(main.music_readiness())
    assert ready["ready"] is True and ready["remote"] is True
    quote = asyncio.run(main.create_song_quote(main.SongRequest(prompt="лятна песен", lyrics="[Verse]\nла", duration_seconds=30)))
    assert quote["status"] == "awaiting_confirmation" and quote["quote_usd"] > 0


def test_modal_payload_sizes_fit_ltx():
    payload = modal_video.build_payload({"prompt": "море", "size": "720*1280", "duration": 8, "seed": 7})
    assert (payload["width"], payload["height"]) == (704, 1280)
    assert payload["duration_seconds"] == 8 and payload["seed"] == 7


def test_modal_video_url_must_stay_on_the_endpoint():
    config = modal_video.ModalVideoConfig(MODAL_LTX, "k", True)
    assert modal_video.video_url(config, "/v1/video/files/a.mp4") == f"{MODAL_LTX}/v1/video/files/a.mp4"
    with pytest.raises(ValueError):
        modal_video.video_url(config, "https://evil.example/a.mp4")


def _modal_video(monkeypatch, tmp_path):
    monkeypatch.setattr(jobs, "ROOT", tmp_path)
    monkeypatch.setattr(main.settings, "modal_video_enabled", True)
    monkeypatch.setattr(main.settings, "modal_video_base_url", MODAL_LTX)
    monkeypatch.setattr(main.settings, "modal_video_api_key", "v-123")
    monkeypatch.setattr(main.settings, "modal_video_cost_per_second_usd", 0.02)


def test_modal_video_quote_confirm_poll_and_download(monkeypatch, tmp_path):
    _modal_video(monkeypatch, tmp_path)
    sent = []

    async def submit(_config, payload):
        sent.append(payload)
        return "job-1"

    async def status(_config, _job_id):
        return {"status": "completed", "video_url": "/v1/video/files/job-1.mp4", "generation_seconds": 40}

    def download(_config, _url, target):
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"mp4")
        return target

    monkeypatch.setattr(modal_video, "submit", submit)
    monkeypatch.setattr(modal_video, "status", status)
    monkeypatch.setattr(modal_video, "download", download)
    quote = asyncio.run(main.create_video_quote(VideoRequest(prompt="нощен град", duration=5)))
    # GPU time, not per-second tariff: 90 s load + 125 s generation + 180 s idle at $1.95/h
    assert quote["quote_usd"] == 0.214 and sent == []
    job = asyncio.run(main.confirm_job(quote["id"]))
    assert job.status == "running" and job.provider_task_id == "job-1" and len(sent) == 1
    done = asyncio.run(main.get_job(quote["id"]))
    assert done["status"] == "completed"
    assert done["result"]["video_urls"] == [f"/api/v1/jobs/{quote['id']}/video"]


def test_modal_video_download_is_retried_before_failing(monkeypatch, tmp_path):
    _modal_video(monkeypatch, tmp_path)
    tries = []

    async def status(_config, _job_id):
        return {"status": "completed", "video_url": "/v1/video/files/j.mp4"}

    def download(_config, _url, target):
        tries.append(1)
        if len(tries) < 3:
            raise httpx.HTTPStatusError("404", request=httpx.Request("GET", MODAL_LTX), response=httpx.Response(404))
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"mp4")
        return target

    monkeypatch.setattr(modal_video, "status", status)
    monkeypatch.setattr(modal_video, "download", download)
    job = jobs.create("video", {"prompt": "x", "_video_provider": "modal", "_submitted_ts": time.time()}, 0.1)
    jobs.update(job.id, status="running", provider_task_id="j")
    states = [asyncio.run(main.get_job(job.id))["status"] for _ in range(3)]
    assert states == ["running", "running", "completed"]


def test_modal_video_gives_up_when_no_gpu_is_free(monkeypatch, tmp_path):
    _modal_video(monkeypatch, tmp_path)
    monkeypatch.setattr(main.settings, "modal_video_queue_timeout_seconds", 300)

    async def status(_config, _job_id):
        return {"status": "queued"}

    monkeypatch.setattr(modal_video, "status", status)
    job = jobs.create("video", {"prompt": "x", "_video_provider": "modal", "_submitted_ts": time.time() - 400}, 0.1)
    jobs.update(job.id, status="running", provider_task_id="job-2")
    result = asyncio.run(main.get_job(job.id))
    assert result["status"] == "failed" and "видеокарта" in result["error"]


def test_music_and_video_do_not_share_the_modal_gpu(monkeypatch, tmp_path):
    _modal_video(monkeypatch, tmp_path)
    monkeypatch.setattr(main.settings, "ace_step_base_url", MODAL_ACE)
    song = jobs.create("song", {"prompt": "x", "_modal_gpu": True}, 0.1)
    jobs.update(song.id, status="running", provider_task_id="ace-1")
    quote = asyncio.run(main.create_video_quote(VideoRequest(prompt="нощен град", duration=5)))
    with pytest.raises(HTTPException) as error:
        asyncio.run(main.confirm_job(quote["id"]))
    assert error.value.status_code == 409
    assert jobs.get(quote["id"]).status == "awaiting_confirmation"


def _confirm_blocked(job_id):
    with pytest.raises(HTTPException) as error:
        asyncio.run(main.confirm_job(job_id))
    return error.value.status_code


def test_a_song_still_waking_the_gpu_blocks_a_modal_video(monkeypatch, tmp_path):
    _modal_video(monkeypatch, tmp_path)
    song = jobs.create("song", {"prompt": "x", "_modal_gpu": True}, 0.1)
    jobs.update(song.id, status="queued")  # confirmed, ACE-Step still waking up
    quote = asyncio.run(main.create_video_quote(VideoRequest(prompt="нощен град", duration=5)))
    assert _confirm_blocked(quote["id"]) == 409


def test_a_song_started_on_modal_still_counts_after_switching_ace_to_local(monkeypatch, tmp_path):
    _modal_video(monkeypatch, tmp_path)
    monkeypatch.setattr(main.settings, "ace_step_base_url", "http://127.0.0.1:8001")
    song = jobs.create("song", {"prompt": "x", "_modal_gpu": True}, 0.1)
    jobs.update(song.id, status="running", provider_task_id="ace-1")
    quote = asyncio.run(main.create_video_quote(VideoRequest(prompt="нощен град", duration=5)))
    assert _confirm_blocked(quote["id"]) == 409


def test_a_video_given_up_in_the_queue_keeps_the_gpu_marked_busy(monkeypatch, tmp_path):
    _modal_video(monkeypatch, tmp_path)

    async def status(_config, _job_id):
        return {"status": "queued"}

    monkeypatch.setattr(modal_video, "status", status)
    payload = {"prompt": "x", "_video_provider": "modal", "_modal_gpu": True, "_submitted_ts": time.time() - 400}
    old = jobs.create("video", payload, 0.1)
    jobs.update(old.id, status="running", provider_task_id="j-old")
    assert asyncio.run(main.get_job(old.id))["status"] == "failed"
    quote = asyncio.run(main.create_video_quote(VideoRequest(prompt="нощен град", duration=5)))
    assert _confirm_blocked(quote["id"]) == 409


def test_a_modal_video_running_for_too_long_is_stopped(monkeypatch, tmp_path):
    _modal_video(monkeypatch, tmp_path)

    async def status(_config, _job_id):
        return {"status": "running"}

    monkeypatch.setattr(modal_video, "status", status)
    job = jobs.create("video", {"prompt": "x", "_video_provider": "modal", "_submitted_ts": time.time() - 2000}, 0.1)
    jobs.update(job.id, status="running", provider_task_id="j")
    assert asyncio.run(main.get_job(job.id))["status"] == "failed"


def test_a_song_unknown_to_ace_step_fails_instead_of_running_forever(monkeypatch, tmp_path):
    _remote_ace(monkeypatch, tmp_path)

    async def lost(_config, _task_id):
        raise ValueError("ACE-Step task was not found")

    monkeypatch.setattr(main, "ace_step_song_status", lost)
    song = jobs.create("song", {"prompt": "x"}, 0.1)
    jobs.update(song.id, status="running", provider_task_id="ace-gone")
    assert asyncio.run(main.get_job(song.id))["status"] == "failed"


def _ace_answers(monkeypatch, entry):
    """The fake ACE-Step server answers every status poll with ``entry``; returns the polls it got."""
    polls = []

    def handler(request):
        polls.append(request.url.path)
        return httpx.Response(200, json={"data": [{"task_id": "ace-1", **entry}], "code": 200})

    _fake_async_client(monkeypatch, ace_step, handler)
    return polls


def _running_song(minutes_ago=1, **payload):
    started = (datetime.now(UTC) - timedelta(minutes=minutes_ago)).isoformat()
    song = jobs.create("song", {"prompt": "x", "started_at": started, **payload}, 0.1)
    return jobs.update(song.id, status="running", provider_task_id="ace-1")


def test_a_song_lost_in_a_server_restart_fails_on_the_first_poll(monkeypatch, tmp_path):
    # What ACE-Step really answers for a task it does not know: 200, status 0 and an empty result.
    # Taken for "still running", it was polled for over an hour and kept the paid GPU awake.
    from app import modal_budget

    _remote_ace(monkeypatch, tmp_path)
    _ace_answers(monkeypatch, {"result": "[]", "status": 0})
    entry = modal_budget.start("acestep-15", 300, app="meloforge")
    song = _running_song(_modal_gpu=True, _budget_entry=entry)
    result = asyncio.run(main.get_job(song.id))
    assert result["status"] == "failed" and "рестартиран" in result["error"]
    assert main._modal_gpu_busy() is None  # the song can be started again at once
    entries = json.loads(Path(os.environ["MODAL_BUDGET_LEDGER"]).read_text(encoding="utf-8"))
    assert [e["end"] is not None for e in entries if e.get("id") == entry] == [True]


def test_a_song_still_waiting_in_ace_step_keeps_running(monkeypatch, tmp_path):
    _remote_ace(monkeypatch, tmp_path)
    waiting = [{"file": "", "status": 0, "progress": 0.0, "stage": "queued"}]
    _ace_answers(monkeypatch, {"result": json.dumps(waiting), "status": 0})
    song = _running_song(_modal_gpu=True)
    assert asyncio.run(main.get_job(song.id))["status"] == "running"


def test_an_old_modal_song_is_given_up_without_waking_the_gpu(monkeypatch, tmp_path):
    _remote_ace(monkeypatch, tmp_path)
    polls = _ace_answers(monkeypatch, {"result": json.dumps([{"stage": "Generating music...", "progress": 0.5}]), "status": 0})
    song = _running_song(minutes_ago=31, _modal_gpu=True)
    result = asyncio.run(main.get_job(song.id))
    assert result["status"] == "failed" and "30 минути" in result["error"]
    assert polls == []


def test_a_slow_song_on_the_own_computer_is_not_given_up(monkeypatch, tmp_path):
    _remote_ace(monkeypatch, tmp_path)
    monkeypatch.setattr(main.settings, "ace_step_base_url", "http://127.0.0.1:8001")
    polls = _ace_answers(monkeypatch, {"result": json.dumps([{"stage": "Generating music...", "progress": 0.5}]), "status": 0})
    song = _running_song(minutes_ago=90)
    assert asyncio.run(main.get_job(song.id))["status"] == "running"
    assert polls == ["/query_result"]


def test_a_paid_song_submit_is_not_sent_twice_after_a_timeout(monkeypatch):
    monkeypatch.setattr(ace_step, "RETRY_PAUSE", 0)
    posts = []

    def handler(request):
        posts.append(1)
        raise httpx.ReadTimeout("no answer", request=request)

    _fake_async_client(monkeypatch, ace_step, handler)
    with pytest.raises(httpx.ReadTimeout):
        asyncio.run(ace_step.submit_song(ace_step.AceStepConfig(MODAL_ACE, True, "k"), {"prompt": "x"}))
    assert len(posts) == 1


def test_a_paid_song_submit_is_retried_while_the_server_is_not_up(monkeypatch):
    monkeypatch.setattr(ace_step, "RETRY_PAUSE", 0)
    codes = iter([503, 503, 200])

    def handler(_request):
        code = next(codes)
        return httpx.Response(code, json={"data": {"task_id": "t1"}} if code == 200 else {})

    _fake_async_client(monkeypatch, ace_step, handler)
    config = ace_step.AceStepConfig(MODAL_ACE, True, "k")
    assert asyncio.run(ace_step.submit_song(config, {"prompt": "x"}))["task_id"] == "t1"


def test_wake_reports_a_rejected_key(monkeypatch, tmp_path):
    _remote_ace(monkeypatch, tmp_path)

    async def rejected(_config):
        request = httpx.Request("GET", MODAL_ACE)
        raise httpx.HTTPStatusError("401", request=request, response=httpx.Response(401, request=request))

    monkeypatch.setattr(main, "ace_step_models", rejected)
    with pytest.raises(HTTPException) as error:
        asyncio.run(main.music_wake())
    assert "401" in error.value.detail


def test_the_monthly_modal_limit_stops_a_confirm_before_any_paid_call(monkeypatch, tmp_path):
    _modal_video(monkeypatch, tmp_path)
    monkeypatch.setenv("MODAL_MONTHLY_BUDGET_USD", "30")
    from app import modal_budget

    modal_budget.set_outside_spend(29.9)  # the Modal dashboard says the credit is nearly used
    sent = []

    async def submit(_config, payload):
        sent.append(payload)
        return "job-x"

    monkeypatch.setattr(modal_video, "submit", submit)
    quote = asyncio.run(main.create_video_quote(VideoRequest(prompt="нощен град", duration=5)))
    assert _confirm_blocked(quote["id"]) == 402
    assert sent == [] and jobs.get(quote["id"]).status == "awaiting_confirmation"


def test_a_finished_modal_job_closes_its_ledger_entry(monkeypatch, tmp_path):
    _modal_video(monkeypatch, tmp_path)
    from app import modal_budget

    async def submit(_config, _payload):
        return "job-1"

    async def status(_config, _job_id):
        return {"status": "failed", "error": "boom"}

    monkeypatch.setattr(modal_video, "submit", submit)
    monkeypatch.setattr(modal_video, "status", status)
    quote = asyncio.run(main.create_video_quote(VideoRequest(prompt="нощен град", duration=5)))
    asyncio.run(main.confirm_job(quote["id"]))
    asyncio.run(main.get_job(quote["id"]))
    entries = json.loads(Path(os.environ["MODAL_BUDGET_LEDGER"]).read_text(encoding="utf-8"))
    assert [e["end"] is not None for e in entries if e.get("kind") == "job"] == [True]
    assert modal_budget.status()["spent_usd"] > 0


def test_deleting_a_modal_video_removes_its_file(monkeypatch, tmp_path):
    _modal_video(monkeypatch, tmp_path)
    job = jobs.create("video", {"prompt": "x", "_video_provider": "modal"}, 0.1)
    jobs.update(job.id, status="completed")
    target = main.modal_video_file(job.id)
    target.parent.mkdir(parents=True)
    target.write_bytes(b"mp4")
    asyncio.run(main.delete_job(job.id))
    assert not target.exists()
