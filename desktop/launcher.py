"""Windows desktop entry point: serves the bundled React UI from the local FastAPI process."""

import logging
import os
import shutil
import sys
import threading
import webbrowser
from pathlib import Path

import uvicorn


def _root() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys._MEIPASS)  # type: ignore[attr-defined]
    return Path(__file__).resolve().parents[1]


ROOT = _root()
if getattr(sys, "frozen", False):
    user_root = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local")) / "MeloForge Studio"
    user_root.mkdir(parents=True, exist_ok=True)
    env_file = user_root / "config.env"
    template = ROOT / ".env.example"
    if not env_file.exists() and template.is_file():
        shutil.copyfile(template, env_file)
    os.environ["MELOFORGE_HOME"] = str(user_root)
    os.environ["MELOFORGE_DATA_DIR"] = str(user_root / "data")
    os.environ["MELOFORGE_ENV_FILE"] = str(env_file)
    os.environ.setdefault("APP_ENV", "desktop")
    log_dir = user_root / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        filename=log_dir / "app.log",
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
        encoding="utf-8",
        force=True,
    )
else:
    os.chdir(ROOT)
sys.path.insert(0, str(ROOT / "backend"))

def _attach_console() -> None:
    """The desktop build has no console; give the setup window one it can print to and read from."""
    if sys.platform == "win32" and getattr(sys, "frozen", False):
        import ctypes

        ctypes.windll.kernel32.AllocConsole()
        sys.stdout = open("CONOUT$", "w", encoding="utf-8", buffering=1)  # noqa: SIM115
        sys.stderr = sys.stdout
        sys.stdin = open("CONIN$", encoding="utf-8")  # noqa: SIM115


if "--onboard" in sys.argv:
    _attach_console()
    from app.onboarding import main as onboard  # noqa: E402

    code = onboard([a for a in sys.argv[1:] if a != "--onboard"])
    if getattr(sys, "frozen", False):
        try:
            input("\nНатисни Enter, за да затвориш прозореца.")
        except EOFError:
            pass
    raise SystemExit(code)


def _first_run_setup() -> None:
    """First start on this machine: open the setup in its own window, the studio starts meanwhile."""
    home = Path(os.environ.get("MELOFORGE_HOME", Path(os.environ.get("LOCALAPPDATA", Path.home())) / "MeloForge Studio"))
    data = Path(os.environ.get("MELOFORGE_DATA_DIR", home / "data"))
    if (data / "onboarding.json").exists() or os.environ.get("MELOFORGE_SKIP_ONBOARDING"):
        return
    import subprocess

    cmd = [sys.executable] + ([] if getattr(sys, "frozen", False) else [str(Path(__file__).resolve())])
    flags = getattr(subprocess, "CREATE_NEW_CONSOLE", 0)
    subprocess.Popen([*cmd, "--onboard", "--first-run"], creationflags=flags)


logging.getLogger("meloforge.launcher").info("Loading MeloForge Studio from %s", ROOT)
try:
    from app.main import app  # noqa: E402

    logging.getLogger("meloforge.launcher").info("MeloForge API imported")
except BaseException:
    logging.getLogger("meloforge.launcher").exception("MeloForge startup failed while importing the API")
    if sys.platform == "win32":
        import ctypes

        ctypes.windll.user32.MessageBoxW(
            None,
            "MeloForge Studio could not start. See %LOCALAPPDATA%\\MeloForge Studio\\logs\\app.log.",
            "MeloForge Studio",
            0x10,
        )
    raise


def _start_atelier() -> None:
    """Bring up the local Atelier with the studio, so the full music video works without a second launch."""
    try:
        from app.config import get_settings
        from app.services.atelier import start_local

        settings = get_settings()
        result = start_local(settings.atelier_base_url, settings.atelier_home)
        logging.getLogger("meloforge.launcher").info("Atelier: %s", result)
    except Exception:  # noqa: BLE001 - Atelier is optional; the studio must still start
        logging.getLogger("meloforge.launcher").exception("Atelier could not be started")


def open_studio() -> None:
    webbrowser.open_new("http://127.0.0.1:8000")


if __name__ == "__main__":
    try:
        _first_run_setup()
    except Exception:  # noqa: BLE001 - setup is optional; the studio must still start
        logging.getLogger("meloforge.launcher").exception("First-run setup could not start")
    if not os.environ.get("MELOFORGE_NO_ATELIER"):
        threading.Thread(target=_start_atelier, daemon=True).start()
    logging.getLogger("meloforge.launcher").info("Starting local API on 127.0.0.1:8000")
    threading.Timer(1.2, open_studio).start()
    try:
        uvicorn.run(app, host="127.0.0.1", port=8000, log_level="warning", log_config=None)
    except BaseException:
        logging.getLogger("meloforge.launcher").exception("MeloForge API server failed")
        if sys.platform == "win32":
            import ctypes

            ctypes.windll.user32.MessageBoxW(
                None,
                "MeloForge Studio could not start its local API. See %LOCALAPPDATA%\\MeloForge Studio\\logs\\app.log.",
                "MeloForge Studio",
                0x10,
            )
        raise
