import os
import tempfile
from pathlib import Path

import pytest

# Tests must never see the user's real configuration: Music/.env enables paid endpoints
# (Modal GPUs, cloud LLMs) and the Windows secret store holds their keys. Both are cut off
# here, before app.main creates its settings at import time.
_EMPTY_ENV = Path(tempfile.mkdtemp(prefix="meloforge-tests-")) / "empty.env"
_EMPTY_ENV.write_text("", encoding="utf-8")
os.environ["MELOFORGE_ENV_FILE"] = str(_EMPTY_ENV)
for _name in list(os.environ):
    if _name.startswith(("ACE_STEP_", "MODAL_VIDEO_", "CUSTOM_LLM_", "OPENROUTER_", "NOVITA_", "NVIDIA_", "HF_", "LOCAL_LLM_")):
        del os.environ[_name]

from app.services import secret_store  # noqa: E402

secret_store.read_secret = lambda _name: None


@pytest.fixture(autouse=True)
def _no_real_network(monkeypatch):
    """Any HTTP request that is not answered by a test's MockTransport fails loudly instead of
    reaching a real (possibly paid) endpoint."""
    import httpx

    def refuse(self, request):
        raise RuntimeError(f"Test tried a real network call: {request.method} {request.url.host}")

    async def refuse_async(self, request):
        refuse(self, request)

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", refuse)
    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", refuse_async)


@pytest.fixture(autouse=True)
def _isolated_modal_budget(monkeypatch, tmp_path):
    """The shared Modal spending ledger of both apps is real data: tests use their own."""
    monkeypatch.setenv("MODAL_BUDGET_LEDGER", str(tmp_path / "modal-ledger.json"))
    monkeypatch.delenv("MODAL_MONTHLY_BUDGET_USD", raising=False)


@pytest.fixture(autouse=True)
def _isolated_library(monkeypatch, tmp_path):
    """Never let tests write into the user's real Music folder."""
    monkeypatch.setenv("MELOFORGE_LIBRARY_DIR", str(tmp_path / "library"))


@pytest.fixture(autouse=True)
def _no_real_worker(monkeypatch):
    """The arrangement worker runs whisper / the MMS aligner in the Seed-VC venv and may download
    a model of more than 1 GB. Tests get the same error as a machine without the engine."""
    from app.services import arrangement

    def refuse(job, **_kwargs):
        raise arrangement.ArrangementError(f"Test tried to run the real worker ({job.get('cmd')})")

    monkeypatch.setattr(arrangement, "run_worker", refuse)


@pytest.fixture(autouse=True)
def _no_real_ollama(monkeypatch):
    """Tests must not depend on (or auto-enable) a locally running Ollama."""
    from app.services import local_llm

    monkeypatch.setattr(local_llm, "list_models", lambda *args, **kwargs: None)
    monkeypatch.setattr(local_llm, "unload_all", lambda *args, **kwargs: [])
