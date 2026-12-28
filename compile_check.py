"""Compile every Windows program from source without installer inputs, media or an installed copy.

Usage: python -B compile_check.py <new folder outside the repository>
Creates a throw-away stage with the same replacements as src/configure.py. The result is for
compilation and window fixtures only. It contains no pairing key and is not an installation.
"""
import hashlib
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parent
FX = Path(os.environ["SystemRoot"]) / "Microsoft.NET/Framework64/v4.0.30319"
WPF = [str(FX / "WPF" / (n + ".dll")) for n in ("WindowsBase", "PresentationCore", "PresentationFramework",
                                               "UIAutomationTypes", "UIAutomationProvider")]


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest().upper()


def text(path):
    return path.read_text("utf-8-sig")


def save(path, value):
    path.write_bytes(value.encode("utf-8-sig" if path.suffix == ".ps1" else "utf-8"))


def csc(folder, out, sources, refs=(), extra=(), target="winexe"):
    done = subprocess.run([str(FX / "csc.exe"), "/nologo", "/codepage:65001", "/platform:x64", "/optimize+",
                           "/target:" + target, "/out:" + str(out), *("/reference:" + str(r) for r in refs),
                           *extra, *map(str, sources)], cwd=folder, capture_output=True,
                          creationflags=subprocess.CREATE_NO_WINDOW)
    for line in (done.stdout + done.stderr).decode("utf-8", "replace").splitlines():
        if "error" in line or "warning" in line:
            print(line[-300:])
    if done.returncode:
        raise SystemExit("Compile failed: " + Path(out).name)
    print("compiled", Path(out).name, flush=True)
    return Path(out)


def stage(target):
    began = time.monotonic()
    if target.exists() or target.is_relative_to(ROOT):
        raise SystemExit("Use a new folder outside the repository")
    for name in (ROOT / "sources.txt").read_text("utf-8").splitlines():
        copy = target / name
        copy.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / "src" / name, copy)
    listed = set((ROOT / "sources.txt").read_text("utf-8").splitlines())
    present = {p.relative_to(ROOT / "src").as_posix() for p in (ROOT / "src").rglob("*")
               if p.is_file() and "__pycache__" not in p.parts}
    if listed != present:
        raise SystemExit("sources.txt differs from src: " + ", ".join(sorted(listed ^ present)))
    hv = target / "Claude-HyperV"
    app = hv / "app"
    desk = target / next(p for p in listed if p.endswith("/host.py") and "/dev/" not in p).split("/")[0]
    quick, view, clip = desk / "quick", desk / "view", desk / "clipboard"
    for name in ("tmp", "state", "logs"):
        (hv / name).mkdir()
    for folder in (desk, hv / "host", app):
        for file in folder.rglob("*"):
            if file.is_file() and file.suffix in {".in", ".cs", ".ps1", ".xaml", ".py"}:
                body = text(file)
                fresh = (body.replace("@ROOT@", str(target)).replace("@ESCAPED@", str(target).replace("\\", "\\\\"))
                         .replace("@PROJECTS@", (target / "Projects").as_posix()).replace("@PYTHON@", sys.executable))
                if fresh != body:
                    save(file, fresh)
    save(quick / "Bridge.cs", text(quick / "Bridge.cs").replace("@RELAY@", sha(desk / "relay.py")))
    forms = ["System.Windows.Forms.dll", "System.Drawing.dll"]
    csc(app, app / "Files.dll", ["Files.cs"], target="library")
    csc(desk / "dev", desk / "dev/Review.exe", ["Review.cs"], forms)
    rich = WPF + ["System.Xaml.dll", "System.Web.Extensions.dll"]
    csc(desk, desk / "BatchWindow.exe", ["BatchWindow.cs"], rich, ["/resource:BatchWindow.xaml,BatchWindow.xaml"])
    review = desk / "review"
    office = rich + ["System.Core.dll", "System.Xml.dll", "System.Xml.Linq.dll", "System.IO.Compression.dll", "System.IO.Compression.FileSystem.dll"]
    engine = ["Store.cs", "Diff.cs", "Office.cs"]
    csc(review, review / "ReviewWindow.exe", engine + ["Window.cs"], office + forms,
        ["/main:ClaudeVM.Review.Program", "/warnaserror+", "/resource:Window.xaml,Window.xaml", "/win32manifest:" + str(app / "desktop.manifest")])
    csc(review, review / "StoreFixture.exe", engine + [ROOT / "test_native/StoreFixture.cs"], office, target="exe")
    for name, mark in (("BatchWindow.exe", "@BATCH_SHA256@"), ("review/ReviewWindow.exe", "@WINDOW_SHA256@")):
        save(desk / "review_local.py", text(desk / "review_local.py").replace(mark, sha(desk / name)))
    csc(desk, desk / "CopyDesk.exe", ["BatchWindow.cs", "CopyDesk.cs"], rich,
        ["/main:ClaudeVM.CopyDesk", "/resource:CopyDesk.xaml,CopyDesk.xaml"])
    csc(desk, desk / "AccessDesk.exe", ["AccessDesk.cs"], rich + forms, ["/warnaserror+", "/resource:AccessDesk.xaml,AccessDesk.xaml"])
    gac = Path(os.environ["windir"]) / "Microsoft.NET/assembly/GAC_64"
    rdp = [next((gac / ("Microsoft.Virtualization.Client." + n)).rglob("*.dll"))
           for n in ("RdpClientAxHost", "RdpClientInterop")]
    csc(app, app / "ClaudeVM.exe",
        [quick / n for n in ("Desktop.cs", "Bridge.cs", "SessionWindow.cs", "WatchHistory.cs")] +
        [app / n for n in ("Files.cs", "Login.cs", "NetworkForm.cs", "Theme.cs", "UserGuide.cs")],
        rich + forms + ["System.Security.dll", *rdp],
        ["/resource:" + str(app / "Desktop.xaml") + ",Desktop.xaml", "/win32manifest:" + str(app / "desktop.manifest")])
    csc(app, app / "HomeFixture.exe",
        [ROOT / "test_native/HomeFixture.cs", *(quick / n for n in ("Desktop.cs", "Bridge.cs", "SessionWindow.cs", "WatchHistory.cs"))] +
        [app / n for n in ("Files.cs", "Login.cs", "NetworkForm.cs", "Theme.cs", "UserGuide.cs")],
        rich + forms + ["System.Security.dll", *rdp],
        ["/main:ClaudeVM.HomeFixture", "/resource:" + str(app / "Desktop.xaml") + ",Desktop.xaml", "/win32manifest:" + str(app / "desktop.manifest")], "exe")
    csc(clip, clip / "ClipboardRecovery.exe", ["ClipboardRecovery.cs"], forms)
    manifest = "/win32manifest:" + str(app / "desktop.manifest")
    csc(app, app / "Uninstall.exe", ["Look.cs", "Uninstall.cs"], forms, ["/warnaserror+", manifest, "/win32icon:" + str(app / "ClaudeVM.ico")])
    csc(app, app / "UninstallFixture.exe", [ROOT / "test_native/UninstallFixture.cs", "Look.cs", "Uninstall.cs"], forms, ["/main:ClaudeVM.UninstallFixture", manifest], "exe")
    worker = app / "Worker.ps1"
    save(worker, text(worker).replace("@CLIP@", sha(clip / "ClipboardRecovery.exe")).replace("@PASTE@", sha(clip / "paste_host.py")))
    runpy.run_path(str(view / "build.py"))
    # Nothing in a generated program may still point at a placeholder.
    for file in (app / "ViewWorker.ps1", view / "Desktop.cs", view / "Bridge.cs", view / "SessionWindow.cs"):
        body = text(file)
        for mark in ("@ROOT@", "@PYTHON@", "HOST_DIGEST", "PASTE_DIGEST", "FILE_METHODS"):
            if mark in body:
                raise SystemExit(mark + " left in " + file.name)
    refs = ["System.Security.dll", "System.Web.Extensions.dll", *forms, *rdp]
    csc(view, view / "SessionFixture.exe",
        [ROOT / "test_native/SessionFixture.cs", ROOT / "test_native/LiveFixture.cs", ROOT / "test_native/TypingFixture.cs", ROOT / "test_native/TogetherFixture.cs", ROOT / "test_native/DropFixture.cs", ROOT / "test_native/EntryFixture.cs", "Desktop.cs", "Bridge.cs", "SessionWindow.cs", "SessionState.cs",
         "SessionKeeper.cs", "NativeInput.cs", "Together.cs", quick / "WatchHistory.cs", "DropPanel.cs", "DropOverlay.cs", "ChangeNews.cs", "OwnerTray.cs", "Entry.cs", "StartPage.cs", "SetupPage.cs", "TitleButton.cs", "MenuLook.cs", app / "Files.cs", app / "Login.cs"],
        refs, ["/main:ClaudeVM.SessionFixture", "/win32icon:" + str(app / "ClaudeVM.ico"), "/win32manifest:" + str(app / "desktop.manifest"), "/define:FIXTURE"], "exe")
    print("PASS compile check in %.1f s" % (time.monotonic() - began))
    return view / "SessionFixture.exe"


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    fixture = stage(Path(sys.argv[1]).resolve())
    # A key made for this throw-away stage only.
    pair = os.urandom(32)
    (fixture.parent.parent / "pair.bin").write_bytes(pair)
    home = next(fixture.parents[2].glob("*HyperV")) / "app"
    shots = fixture.parents[2] / "shots"
    shots.mkdir()
    # An ordinary folder outside the stage, for the list of folders in the window. Folders in the profile are refused by design.
    (fixture.parents[2] / "Projects").mkdir(exist_ok=True)
    outside = fixture.parents[2].with_name(fixture.parents[2].name + "-资料")
    given = outside / "季度报告"
    given.mkdir(parents=True)
    profile = Path(os.environ.get("USERPROFILE") or outside.anchor + "none") / "AppData"
    log = (shots / "home.txt").open("xb")
    window = subprocess.Popen([str(home / "HomeFixture.exe"), str(shots), *([] if given.is_relative_to(profile) else [str(given)])], cwd=home, stdout=log, stderr=subprocess.STDOUT,
                              creationflags=subprocess.CREATE_NO_WINDOW)
    sys.path.insert(0, str(ROOT / "test_native"))
    import loopback
    ports = []
    for name in ("live", "typing"):
        server = loopback.Server(next(fixture.parents[2].glob("*HyperV")) / "tmp" / (name + "-events.txt"))
        words = loopback.Text(server, fixture.parent / "native_ime.py", pair)
        remote = loopback.Remote(server, words.commands())
        ports.append("%d,%d,%d" % (server.port, remote.port, words.port))
    server = loopback.Server(next(fixture.parents[2].glob("*HyperV")) / "tmp/together-events.txt")
    side = loopback.Side(server, fixture.parent / "claude_window.py", pair)
    ports.append("%d,%d,%d" % (server.port, loopback.Remote(server, side.commands()).port, side.port))
    server = loopback.Server(next(fixture.parents[2].glob("*HyperV")) / "tmp/entry-events.txt", (0x5A, 0x62, 0x6B))
    words = loopback.Text(server, fixture.parent / "native_ime.py", pair)
    ports.append("%d,%d,%d" % (server.port, loopback.Remote(server, words.commands()).port, words.port))
    environment = {**os.environ, "CVM_LIVE": ";".join(ports)}
    done = subprocess.run([str(fixture)], cwd=fixture.parent, capture_output=True, timeout=110, env=environment,
                          creationflags=subprocess.CREATE_NO_WINDOW)
    print((done.stdout + done.stderr).decode("utf-8", "replace"))
    window.wait(timeout=90)
    log.close()
    print((shots / "home.txt").read_text("utf-8",errors="replace"))
    given.rmdir()
    outside.rmdir()
    raise SystemExit(done.returncode or window.returncode)
