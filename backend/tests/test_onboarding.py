import json
from pathlib import Path

from app import onboarding as ob

CATALOG = Path(ob.__file__).resolve().parent / "local-tools.json"


def hw(vram=4.0, ram=16.0, vendor="nvidia", disk=400.0, models=()):
    return {"platform": "win32", "ram_gb": ram, "disk_free_gb": disk, "ollama_models": list(models),
            "gpu": {"vendor": vendor, "name": "GPU", "vram_gb": vram}}


def plan_for(tmp_path, **kw):
    catalog = json.loads(CATALOG.read_text(encoding="utf-8"))
    return ob.make_plan(catalog, hw(**kw), ob.context(tmp_path, catalog, tmp_path / "tools"))


def picked(plan, category):
    return [s["item"]["id"] for s in plan if s["category"] == category and s["item"]]


def test_4gb_laptop_gets_lowvram_ace_step_and_small_llm(tmp_path):
    plan = plan_for(tmp_path, vram=4, ram=16)
    assert picked(plan, "music") == ["ace-step-lowvram"]
    assert picked(plan, "llm") == ["qwen3-4b"]
    assert picked(plan, "vocals") == ["seed-vc"]


def test_big_gpu_gets_ace_step_with_lm(tmp_path):
    plan = plan_for(tmp_path, vram=12, ram=32)
    step = next(s for s in plan if s["category"] == "music")
    assert step["item"]["id"] == "ace-step-full"
    assert step["item"]["env"]["ACE_STEP_LM_ENABLED"] == "true"


def test_no_gpu_has_no_local_music(tmp_path):
    plan = plan_for(tmp_path, vram=0, vendor="none", ram=8)
    assert [s["status"] for s in plan if s["category"] in ("music", "vocals")] == ["none", "none"]


def test_install_writes_start_script(tmp_path):
    catalog = json.loads(CATALOG.read_text(encoding="utf-8"))
    ctx = ob.context(tmp_path, catalog, tmp_path / "tools")
    item = next(i for c in catalog["categories"] for i in c["items"] if i["id"] == "ace-step-lowvram")
    (tmp_path / "tools" / "ACE-Step-1.5" / "acestep").mkdir(parents=True)
    (tmp_path / "tools" / "ACE-Step-1.5" / "acestep" / "api_server.py").write_text("", encoding="utf-8")
    assert ob.install(item, ctx, print, lambda *a, **k: 0)
    bat = (tmp_path / "tools" / "ACE-Step-1.5" / "start_meloforge.bat").read_text(encoding="utf-8")
    assert "ACESTEP_INIT_LLM=false" in bat and "%~dp0" in bat


def test_env_values_go_to_config(tmp_path, monkeypatch):
    monkeypatch.setattr(ob, "probe", lambda root: {**hw(models=["qwen3:4b"]), "os": "W", "cpu": "c", "cores": 4})
    monkeypatch.setattr(ob, "is_present", lambda item, hw, ctx: True)
    env = tmp_path / "config.env"
    env.write_text("LOCAL_LLM_ENABLED=false\nLOCAL_LLM_MODEL=qwen2.5:3b\n", encoding="utf-8")
    state = tmp_path / "onboarding.json"
    assert ob.run_onboarding(["--yes"], root=tmp_path, catalog_path=CATALOG, state_path=state,
                             env_file=env, title="T") == 0
    text = env.read_text(encoding="utf-8")
    assert "LOCAL_LLM_ENABLED=true" in text and "LOCAL_LLM_MODEL=qwen3:4b" in text
    assert "ACE_STEP_ENABLED=true" in text and state.exists()


def test_env_check_reads_env_file_and_secret_skips_without_terminal(tmp_path, monkeypatch):
    monkeypatch.delenv("CUSTOM_LLM_API_KEY", raising=False)
    env_file = tmp_path / ".env"
    c = {"env_file": str(env_file)}
    item = {"id": "x", "name": "x", "check": {"env": "CUSTOM_LLM_API_KEY"},
            "install": {"kind": "secret", "env": "CUSTOM_LLM_API_KEY", "text": "key"}}
    assert ob.is_present(item, {}, c) is False
    monkeypatch.setattr("sys.stdin", None)
    assert ob.install(item, c, lambda _m: None) is False
    env_file.write_text("CUSTOM_LLM_API_KEY=abc\n", encoding="utf-8")
    assert ob.is_present(item, {}, c) is True


def test_cloud_llm_is_offered_on_any_machine(tmp_path):
    plan = plan_for(tmp_path, vram=0, ram=8, vendor="none")
    assert picked(plan, "cloud_llm") == ["bggpt-27b-modal"]


def test_setup_values_beat_older_settings_screen_values(tmp_path):
    saved = tmp_path / "provider-settings.json"
    saved.write_text(json.dumps({"ace_step": {"ace_step_base_url": "http://127.0.0.1:8001", "ace_step_model": "acestep-v15-turbo"},
                                 "ollama": {"local_llm_model": "qwen3:4b"}}), encoding="utf-8")
    ob.drop_saved_overrides({"ACE_STEP_BASE_URL": "https://x.modal.run", "ACE_STEP_ENABLED": "true"}, [tmp_path])
    left = json.loads(saved.read_text(encoding="utf-8"))
    assert left == {"ace_step": {"ace_step_model": "acestep-v15-turbo"}, "ollama": {"local_llm_model": "qwen3:4b"}}
