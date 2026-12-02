import asyncio

import pytest

from app import main
from app.config import Settings
from app.schemas import EngineChoice
from app.services import engines, local_llm, openrouter_catalog

MODAL_ACE = "https://ws--acestep-15-acestep-serve.us-east.modal.run"
CATALOG = [{"id": "anthropic/claude-haiku-5.5", "label": "Claude Haiku: Claude Haiku 5.5", "usd_per_lyrics": 0.0008,
            "input_usd_per_1m": 1.0, "output_usd_per_1m": 5.0}]


@pytest.fixture
def settings(monkeypatch, tmp_path):
    monkeypatch.setenv("MELOFORGE_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(local_llm, "list_models", lambda *a, **k: [{"name": "qwen2.5:7b", "size_gb": 4.7}])
    monkeypatch.setattr(openrouter_catalog, "recommended", lambda: list(CATALOG))
    monkeypatch.setattr(openrouter_catalog, "price", lambda model: CATALOG[0] if model == CATALOG[0]["id"] else None)
    return Settings(_env_file=None, ace_step_enabled=True, ace_step_base_url=MODAL_ACE, ace_step_api_key="k",
                    ace_step_model="acestep-v15-xl-turbo", ace_step_lm_enabled=True, ace_step_cost_per_second_usd=0.001,
                    openrouter_api_key="k", openrouter_model="openai/gpt-6.2-sol", openrouter_input_usd_per_1m=2,
                    openrouter_output_usd_per_1m=8, modal_video_enabled=True,
                    modal_video_base_url="https://ws--ltx-video-api.us-east.modal.run", modal_video_api_key="v")


def labels(task):
    return [o["label"] for o in task["options"]]


def test_one_catalog_of_concrete_models_with_their_provider(settings):
    data = engines.status(settings)
    lyrics = labels(data["lyrics"])
    assert "qwen2.5:7b · Ollama" in lyrics
    assert "Claude Haiku 5.5 · OpenRouter" in lyrics
    assert "openai/gpt-6.2-sol · OpenRouter" in lyrics  # the configured model stays listed
    assert labels(data["music"]) == ["ACE-Step acestep-v15-turbo · на този компютър", "ACE-Step acestep-v15-xl-turbo · Modal"]
    assert data["music"]["choice"] == "modal|acestep-v15-xl-turbo"
    assert labels(data["video"]) == ["LTX-2.5 · Modal"]  # no Novita key: no Novita models
    assert data["video"]["choice"] == "modal|ltx-2.5"


def test_picking_a_catalog_model_sets_provider_model_and_prices(settings):
    engines.choose(settings, "lyrics", "openrouter|anthropic/claude-haiku-5.5")
    assert settings.lyrics_provider == "openrouter"
    assert settings.openrouter_model == "anthropic/claude-haiku-5.5" and settings.openrouter_output_usd_per_1m == 5.0
    engines.choose(settings, "lyrics", "ollama|qwen2.5:7b")
    assert settings.lyrics_provider == "ollama" and settings.local_llm_model == "qwen2.5:7b" and settings.local_llm_enabled
    assert engines.status(settings)["lyrics"]["choice"] == "ollama|qwen2.5:7b"


def test_switching_music_to_local_and_back_keeps_the_modal_setup(settings):
    engines.choose(settings, "music", "local|acestep-v15-turbo")
    assert settings.ace_step_base_url == "http://127.0.0.1:8001" and settings.ace_step_lm_enabled is False
    engines.choose(settings, "music", "modal|acestep-v15-xl-turbo")
    assert settings.ace_step_base_url == MODAL_ACE and settings.ace_step_model == "acestep-v15-xl-turbo"


def test_a_fixed_lyrics_writer_is_used_for_song_texts(monkeypatch, settings):
    engines.choose(settings, "lyrics", "openrouter|anthropic/claude-haiku-5.5")
    monkeypatch.setattr(main, "settings", settings)
    seen = {}

    def choose(request, _settings):
        seen["provider"] = request.provider
        raise main.RoutingError("stop", "stop", 409)

    monkeypatch.setattr(main, "choose_provider", choose)
    with pytest.raises(main.HTTPException):
        asyncio.run(main.draft_lyrics(main.LyricsDraftRequest(prompt="лятна песен")))
    assert seen["provider"] == "openrouter"


def test_engine_route_rejects_unknown_choices(monkeypatch, settings):
    monkeypatch.setattr(main, "settings", settings)
    with pytest.raises(main.HTTPException):
        asyncio.run(main.engines_choose(EngineChoice(task="video", choice="kling|v3")))
