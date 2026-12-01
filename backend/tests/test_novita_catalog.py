import pytest

from app.services import novita_catalog as nc


def test_chat_models_use_decimal_prices(monkeypatch):
    monkeypatch.setattr(nc, "chat_catalog", lambda: {
        "deepseek/deepseek-v4.1-flash": {"name": "DeepSeek Flash", "created": 2, "input_usd_per_1m": 0.3, "output_usd_per_1m": 1.2},
        "deepseek/old": {"name": "Old", "created": 1, "input_usd_per_1m": 0.1, "output_usd_per_1m": 0.2},
        "free/zero": {"name": "Zero", "created": 3, "input_usd_per_1m": 0.0, "output_usd_per_1m": 0.0},
    })
    models = nc.chat_models()
    assert [m["id"] for m in models] == ["deepseek/deepseek-v4.1-flash", "deepseek/old"]  # newest first, unpriced dropped
    assert models[0]["group"] == "deepseek"
    assert models[0]["usd_per_lyrics"] == round((600 * 0.3 + 1500 * 1.2) / 1_000_000, 5)


def test_decimal_price_falls_back_to_integer_units():
    assert nc._decimal({}, "prompt", 3900) == 0.39
    assert nc._decimal({"prompt": {"price_per_m_decimal": "0.3"}}, "prompt", 9999) == 0.3


def test_retired_or_unknown_video_models_fall_back_to_minimax_h3():
    assert nc.video_model("wan-2.2-t2v")["id"] == "MiniMax-H3"
    assert nc.video_model("")["id"] == "MiniMax-H3"
    assert nc.video_model("MiniMax-H3-Max")["id"] == "MiniMax-H3-Max"


def test_minimax_body_matches_documented_schema():
    body = nc.minimax_body({"prompt": "neon city", "negative_prompt": "blur", "duration": 8, "size": "720*1280",
                            "_novita_video_model": "MiniMax-H3"})
    assert body == {"model": "MiniMax-H3", "content": [{"type": "text", "text": "neon city\nAvoid: blur"}],
                    "resolution": "768P", "duration": 8, "ratio": "9:16"}


def test_minimax_body_clamps_duration_and_rejects_unsupported_resolution():
    body = nc.minimax_body({"prompt": "p", "duration": 4, "size": "624*624", "_novita_video_model": "MiniMax-H3-Max"})
    assert body["duration"] == 5 and body["ratio"] == "1:1" and body["resolution"] == "768P"
    with pytest.raises(ValueError):
        nc.minimax_body({"prompt": "p", "duration": 5, "resolution": "2K", "_novita_video_model": "MiniMax-H3-Max"})
