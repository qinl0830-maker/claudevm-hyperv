"""Rebuild an isolated offline trial and exercise its Windows controls without displaying them."""
import ctypes
import os
from pathlib import Path
import subprocess
import shutil
import sys
import tempfile

ROOT = Path(__file__).resolve().parent
FIXTURES = ROOT / "test_native"
HF = ROOT / "src/Claude-HostFiles"
FILES = ROOT / "src/Claude-HyperV/app/Files.cs"


def verify(inputs, lab):
    from build_home import make
    from docx import Document
    env = dict(os.environ, TEMP=str(lab), TMP=str(lab), LOCALAPPDATA=str(lab), APPDATA=str(lab))

    def run(*args):
        result = subprocess.run(args, cwd=lab, env=env, capture_output=True, timeout=90,
                                creationflags=subprocess.CREATE_NO_WINDOW)
        for stream in (result.stdout, result.stderr):
            for line in stream.decode("utf-8", "replace").splitlines():
                if line.startswith("PASS") or result.returncode:
                    print(line[:480], flush=True)
        result.check_returncode()

    fx = Path(os.environ["SystemRoot"]) / "Microsoft.NET/Framework64/v4.0.30319"
    wpf = ("WindowsBase", "PresentationCore", "PresentationFramework", "UIAutomationTypes",
           "UIAutomationProvider")
    refs = ("System.Xaml", "System.Web.Extensions", "System.Drawing", "System.Windows.Forms")

    def build(name, *extra):
        exe = lab / (name + ".exe")
        run(fx / "csc.exe", "/nologo", "/platform:x64", "/optimize+", "/target:exe",
            "/codepage:65001", "/warnaserror+", "/out:" + str(exe),
            *("/reference:" + str(fx / "WPF" / (n + ".dll")) for n in wpf),
            *("/reference:" + n + ".dll" for n in refs), FIXTURES / (name + ".cs"), *extra)
        return exe

    run(sys.executable, "-B", ROOT / "build_trial.py", inputs, lab / "build")
    desk = lab / "文件工作台"
    # The verification executable may still have an open image handle on Windows.
    # Exercise a newly copied folder, as the documented portable workflow does.
    shutil.copytree(lab / "build/离线审阅", desk)
    home = make(lab)
    run(build("RenderHome"), home, lab / "start")
    run(build("ProjectFixture"), desk / "文件工作台.exe")
    run(build("StatusFixture", FILES, HF / "quick/WatchHistory.cs"))
    sample = desk / "审阅程序/samples"
    run(build("PanelFixture", FILES, HF / "view/DropPanel.cs", HF / "view/SessionState.cs"),
        sample / "参会通知.docx", sample / "开场演示.pptx")
    for name in ("DeskFixture", "ReviewFixture", "DemoFixture"):
        build(name)
    doc = Document(sample / "参会通知.docx")
    doc.add_paragraph("提醒时间 14:00，开场 14:00。")
    doc.save(lab / "三处时间.docx")
    run(desk / "runtime/python.exe", "-I", "-B", "-X", "utf8", FIXTURES / "exercise.py")
    run(home, "--verify")
    print("PASS built trial, all seven fixtures and final launcher verification")


if __name__ == "__main__":
    if not __debug__ or os.name != "nt" or ctypes.windll.shell32.IsUserAnAdmin():
        raise SystemExit("Use ordinary Windows x64 permissions with Python assertions enabled")
    if len(sys.argv) != 2:
        raise SystemExit("Usage: python -B verify_native.py <trusted offline build inputs>")
    inputs = Path(sys.argv[1]).resolve(strict=True)
    with tempfile.TemporaryDirectory(dir=ROOT.parent, prefix="window-test-") as temp:
        verify(inputs, Path(temp))
