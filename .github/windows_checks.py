"""Run the source checks in a fresh export on a disposable Windows runner."""
import ctypes
import os
from pathlib import Path
import subprocess
import sys

SOURCE = Path(__file__).resolve().parents[1]
WORK = SOURCE.parent


def check():
    if ctypes.windll.shell32.IsUserAnAdmin():
        raise RuntimeError("The ordinary-user checks require an unelevated Windows process")
    os.chdir(SOURCE)
    tmp = WORK / "tmp"
    tmp.mkdir()
    for key in ("TMP", "TEMP", "APPDATA", "LOCALAPPDATA"):
        os.environ[key] = str(tmp)
    os.environ.update(
        PYTHONUTF8="1", PYTHONIOENCODING="utf-8", PYTHONDONTWRITEBYTECODE="1",
        PSModulePath=str(Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/Modules"),
        GIT_CONFIG_GLOBAL=str(WORK / "test.gitconfig"), GIT_TERMINAL_PROMPT="0",
        GIT_AUTHOR_NAME="Test", GIT_COMMITTER_NAME="Test",
        GIT_AUTHOR_EMAIL="test@example.invalid", GIT_COMMITTER_EMAIL="test@example.invalid",
    )
    sys.path.insert(0, str(SOURCE))
    import compile_check
    stage = WORK / "compiled"
    compile_check.stage(stage)
    fixture, = stage.rglob("StoreFixture.exe")
    os.environ["CVM_REVIEW"] = str(fixture)
    for args in (["-m", "unittest", "discover", "-v"], ["src/Claude-HostFiles/view/test_view.py"]):
        subprocess.run([sys.executable, "-B", *args], stdout=sys.stdout, stderr=sys.stderr, check=True)


if __name__ == "__main__":
    import traceback
    with (WORK / "checks.txt").open("x", encoding="utf-8", buffering=1) as log:
        sys.stdout = sys.stderr = log
        try:
            check()
        except Exception:
            traceback.print_exc()
            raise SystemExit(1)
