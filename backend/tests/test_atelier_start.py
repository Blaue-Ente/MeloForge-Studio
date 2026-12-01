"""Starting the local Atelier from MeloForge (launcher at startup, "Start Atelier" button)."""

import socket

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
