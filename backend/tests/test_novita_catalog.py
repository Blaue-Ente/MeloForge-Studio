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


def test_extract_video_models_from_list_and_dict_envelopes():
    listed = nc._extract_video_models({"data": [{"model": "kling-t2v", "json_schema": {"properties": {"prompt": {}}}}]})
    keyed = nc._extract_video_models({"configs": {"wan2.6-t2v": {"json_schema": '{"properties": {"prompt": {}}}'}}})
    assert listed[0]["id"] == "kling-t2v" and listed[0]["schema"]["properties"] == {"prompt": {}}
    assert keyed[0]["id"] == "wan2.6-t2v" and keyed[0]["schema"]["properties"] == {"prompt": {}}


def test_unified_body_follows_schema_and_never_rounds_duration_up():
    schema = {"properties": {"prompt": {}, "duration": {"enum": [5, 10]}, "aspect_ratio": {"enum": ["16:9", "9:16"]}}}
    body = nc.build_unified_body("kling-t2v", schema, {"prompt": "p", "duration": 8, "size": "720*1280", "seed": 3})
    assert body == {"model": "kling-t2v", "prompt": "p", "duration": 5, "aspect_ratio": "9:16"}


def test_unified_body_without_schema_sends_common_fields():
    body = nc.build_unified_body("x", {}, {"prompt": "p", "duration": 5, "size": "1280*720"})
    assert body["model"] == "x" and body["prompt"] == "p" and body["resolution"] == "720p" and body["aspect_ratio"] == "16:9"
