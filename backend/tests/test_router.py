from app.config import Settings
from app.schemas import ChatMessage, ChatRequest
from app.services.providers import provider_specs
from app.services.router import RoutingError, choose_provider, estimate_cost


def test_local_provider_has_zero_inference_cost():
    settings = Settings(local_llm_enabled=True, local_llm_model="qwen2.5:3b")
    assert estimate_cost(provider_specs(settings)["ollama"], 1000, 500) == 0.0


def test_cloud_estimate_includes_safety_margin():
    settings = Settings(openrouter_api_key="dummy", openrouter_model="dummy/model", openrouter_input_usd_per_1m=1, openrouter_output_usd_per_1m=2)
    assert estimate_cost(provider_specs(settings)["openrouter"], 1_000_000, 1_000_000) == 3.75


def test_unpriced_cloud_request_is_blocked():
    settings = Settings(openrouter_api_key="dummy", openrouter_model="dummy/model")
    request = ChatRequest(messages=[ChatMessage(role="user", content="Write a chorus")])
    try:
        choose_provider(request, settings)
    except RoutingError as error:
        assert error.code == "cloud_price_missing"
    else:
        raise AssertionError("An unpriced paid request must be blocked")


def test_own_endpoint_is_routed_at_zero_token_cost():
    settings = Settings(custom_llm_base_url="https://example/v1", custom_llm_api_key="dummy-key", custom_llm_model="llm")
    request = ChatRequest(messages=[ChatMessage(role="user", content="Write a chorus")])
    spec, _info = choose_provider(request, settings)
    assert spec.name == "custom" and spec.base_url == "https://example/v1"
    assert estimate_cost(spec, 1000, 500) == 0.0


def _short(mode=None):
    return ChatRequest(messages=[ChatMessage(role="user", content="Write a chorus")], mode=mode)


def test_unpriced_cloud_key_does_not_block_a_working_local_model(monkeypatch):
    import app.services.router as router_module

    monkeypatch.setattr(router_module, "get_hardware_status", lambda s: {"local_llm": {"resource_check_passed": True}})
    settings = Settings(_env_file=None, openrouter_api_key="k", openrouter_model="m/x", local_llm_enabled=True, local_llm_model="qwen3:4b")
    spec, _ = choose_provider(_short("cloud_quality"), settings)
    assert spec.name == "ollama"


def test_cloud_quality_skips_an_unpriced_primary():
    settings = Settings(_env_file=None, openrouter_api_key="k", openrouter_model="m/x",
                        novita_api_key="k", novita_model="n/y", novita_input_usd_per_1m=0.1, novita_output_usd_per_1m=0.3)
    spec, _ = choose_provider(_short("cloud_quality"), settings)
    assert spec.name == "novita"


def test_hybrid_respects_cloud_fallback_off():
    settings = Settings(_env_file=None, allow_cloud_fallback=False, openrouter_api_key="k", openrouter_model="m/x",
                        openrouter_input_usd_per_1m=1, openrouter_output_usd_per_1m=2)
    try:
        choose_provider(_short("hybrid"), settings)
    except RoutingError as error:
        assert error.code == "local_unavailable"
    else:
        raise AssertionError("cloud fallback is off: hybrid must not send the request to the cloud")


def test_openrouter_free_model_is_not_treated_as_unpriced():
    settings = Settings(_env_file=None, openrouter_api_key="k", openrouter_model="qwen/qwen3-8b:free")
    spec, decision = choose_provider(_short(), settings)
    assert spec.name == "openrouter" and decision["estimated_cost_usd"] == 0.0


def test_pick_model_keeps_the_users_choice_and_prefers_bigger_qwen3():
    from app.services.local_llm import pick_model

    models = [{"name": "qwen3:4b", "size_gb": 2.5}, {"name": "qwen3:14b", "size_gb": 9.3}]
    assert pick_model(models, 16.0) == "qwen3:14b"
    assert pick_model(models, 16.0, preferred="qwen3:4b") == "qwen3:4b"
    assert pick_model(models, 6.0, preferred="qwen3:14b") == "qwen3:4b"  # the choice no longer fits
