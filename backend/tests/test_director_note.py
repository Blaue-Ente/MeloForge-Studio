import asyncio
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app import main
from app.schemas import DirectorNoteRequest
from app.services.director_note import clean_note, director_note_messages


def test_prompt_matches_kind_and_mode():
    lyr = director_note_messages(lyrics="[Chorus]\nла", title="T", genre="pop", mood="", kind="lyrics", mode="stills")[0]["content"]
    vid = director_note_messages(lyrics="x", title="T", genre="pop", mood="", kind="atelier", mode="video")[0]["content"]
    stills = director_note_messages(lyrics="x", title="T", genre="pop", mood="", kind="atelier", mode="stills")[0]["content"]
    assert "light" in lyr and "camera" in vid and "camera" not in stills
    assert "Bulgarian" in lyr and "400" in lyr


def test_instrumental_song_uses_title_and_genre():
    user = director_note_messages(lyrics="[Instrumental]", title="Нощ", genre="synthwave", mood="", kind="atelier", mode="mixed")[1]["content"]
    assert "Нощ" in user and "synthwave" in user and "[Instrumental]" not in user


def test_clean_note_trims_and_unquotes():
    long = "„" + "Кръчма в зимна нощ. " * 40 + "“"
    out = clean_note(long)
    assert len(out) <= 400 and out.endswith(".") and not out.startswith("„")
    assert clean_note("**Бележки:** Топла светлина.") == "Топла светлина."
    assert clean_note('"Селска кръчма, жълта светлина."') == "Селска кръчма, жълта светлина."


def test_route_uses_song_lyrics(monkeypatch):
    song = SimpleNamespace(payload={"title": "Сланина", "genre": "balkan pop", "mood": "festive", "lyrics": "[Verse 1]\nсланина и ракия"}, result={})
    monkeypatch.setattr(main.jobs, "get", lambda job_id: song if job_id == "song1" else None)
    monkeypatch.setattr(main.settings, "lyrics_provider", "auto")
    seen = {}

    def choose(request, _settings):
        seen["tokens"] = request.max_output_tokens
        seen["text"] = request.messages[1].content
        return SimpleNamespace(name="novita", model="m1", kind="cloud"), {"estimated_cost_usd": 0.0002}

    async def complete(selected, messages, max_tokens):
        return {"content": "**Бележки:** Селска кръчма, зимна вечер."}

    monkeypatch.setattr(main, "choose_provider", choose)
    monkeypatch.setattr(main, "create_chat_completion", complete)
    result = asyncio.run(main.music_director_note(DirectorNoteRequest(song_job_id="song1", kind="atelier", mode="mixed")))
    assert result == {"notes": "Селска кръчма, зимна вечер.", "provider": "novita", "model": "m1", "estimated_cost_usd": 0.0002}
    assert seen["tokens"] == 200 and "сланина и ракия" in seen["text"]
    with pytest.raises(HTTPException) as exc:
        asyncio.run(main.music_director_note(DirectorNoteRequest(song_job_id="missing", kind="lyrics")))
    assert exc.value.status_code == 404


def test_route_reports_empty_answer(monkeypatch):
    song = SimpleNamespace(payload={"title": "T", "lyrics": ""}, result={})
    monkeypatch.setattr(main.jobs, "get", lambda job_id: song)
    monkeypatch.setattr(main, "choose_provider", lambda request, _s: (SimpleNamespace(name="x", model="m", kind="cloud"), {"estimated_cost_usd": 0}))

    async def complete(selected, messages, max_tokens):
        return {"content": "  "}

    monkeypatch.setattr(main, "create_chat_completion", complete)
    with pytest.raises(HTTPException) as exc:
        asyncio.run(main.music_director_note(DirectorNoteRequest(song_job_id="s", kind="lyrics")))
    assert exc.value.status_code == 502


def test_local_model_is_unloaded_after_the_note(monkeypatch):
    song = SimpleNamespace(payload={"title": "T", "lyrics": "ла"}, result={})
    monkeypatch.setattr(main.jobs, "get", lambda job_id: song)
    monkeypatch.setattr(main.settings, "lyrics_provider", "auto")
    monkeypatch.setattr(main, "choose_provider", lambda request, _s: (SimpleNamespace(name="ollama", model="gemma", kind="local"), {"estimated_cost_usd": 0}))
    unloaded = []
    monkeypatch.setattr(main.local_llm, "unload_all", lambda base_url: unloaded.append(base_url) or [])

    async def complete(selected, messages, max_tokens):
        return {"content": "Топла светлина."}

    monkeypatch.setattr(main, "create_chat_completion", complete)
    asyncio.run(main.music_director_note(DirectorNoteRequest(song_job_id="s", kind="lyrics")))
    assert unloaded == [main.settings.local_llm_base_url]
