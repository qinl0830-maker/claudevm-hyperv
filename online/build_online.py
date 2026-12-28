"""Build the Windows network setup executable from project files only. No external downloads."""
from pathlib import Path
import hashlib
import json
import os
import re
import runpy
import subprocess
import sys
import tempfile
import zipfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
APP = ROOT / "src/Claude-HyperV/app"
INCLUDE = ("sources.txt", "ws-packages.txt", "build.py", "client_media.py", "LICENSE",
           "requirements.txt", "requirements-disk.txt", "online/installer.py",
           "online/download.py", "online/downloads.json", "online/verify_apt.py")
EXCLUSIONS = {".exe", ".deb", ".img", ".iso", ".vhd", ".vhdx", ".dll", ".pyd", ".zip",
              ".key", ".pem", ".log", ".bak", ".gz", ".xz", ".bin"}


def files():
    names = list(INCLUDE) + ["src/" + name for name in runpy.run_path(str(ROOT/"build.py"))["sources"]()]
    if len(names) != len(set(n.lower() for n in names)):
        raise ValueError("Source collision")
    for rel in sorted(names):
        path = ROOT/rel
        real = path.resolve(strict=True)
        if (real != path or not real.is_relative_to(ROOT) or not path.is_file() or
                path.suffix.lower() in EXCLUSIONS or real.relative_to(ROOT).as_posix() != rel):
            raise ValueError("Not a first-party source path: " + rel)
        yield rel


def payload(path):
    if (APP/"version.txt").read_text("utf8").strip() != "1.7":
        raise ValueError("Version and release manifest differ")
    with zipfile.ZipFile(path, "x", compression=zipfile.ZIP_DEFLATED) as out:
        for name in files():
            info = zipfile.ZipInfo(name, (1980, 1, 1, 0, 0, 0))
            out.writestr(info, (ROOT/name).read_bytes(), compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build(output):
    output = output.resolve()
    if output.is_relative_to(ROOT):
        raise ValueError("Use a new folder outside the repository")
    output.mkdir(parents=True, exist_ok=False)
    target = output / "ClaudeVM-Setup.exe"
    data = runpy.run_path(str(HERE/"download.py"))["manifest"]()
    py = data["python.zip"]
    if not re.fullmatch(r"https://www\.python\.org/ftp/python/3\.13\.\d+/python-3\.13\.\d+-embed-amd64\.zip",
                        py["url"]):
        raise ValueError("Python release URL")
    csc = Path(os.environ["SystemRoot"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    with tempfile.TemporaryDirectory(dir=output) as job:
        work = Path(job)
        digest = payload(work/"source.zip")
        print("Embedded project archive", digest, flush=True)
        (work/"Pins.cs").write_text(
            'namespace ClaudeVM.Online { internal static class Pins {\n'
            f'  internal const string SourceHash="{digest}";\n'
            f'  internal const string PythonUrl="{py["url"]}";\n'
            f'  internal const string PythonHash="{py["sha256"]}";\n'
            f'  internal const int PythonBytes={py["bytes"]};\n'
            '} }\n', encoding="ascii")
        env = dict(os.environ, TEMP=job, TMP=job, LOCALAPPDATA=job, APPDATA=job)
        subprocess.run([csc, "/nologo", "/platform:x64", "/target:winexe", "/optimize+", "/codepage:65001",
                        "/warnaserror+", "/r:System.Windows.Forms.dll", "/r:System.Drawing.dll",
                        "/r:System.IO.Compression.dll", "/r:System.IO.Compression.FileSystem.dll",
                        "/win32icon:"+str(APP/"ClaudeVM.ico"), "/win32manifest:"+str(APP/"desktop.manifest"),
                        "/resource:source.zip,source", "/out:"+str(target), "Pins.cs", HERE/"Bootstrap.cs"],
                       cwd=work, env=env, check=True)
        subprocess.run([target, "--verify"], cwd=work, env=env, check=True, timeout=30)
    print(hashlib.sha256(target.read_bytes()).hexdigest(), target.name, target.stat().st_size, "bytes")
    return target


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("Usage: python -I -B -X utf8 online/build_online.py NEW_OUTPUT_FOLDER")
    build(Path(sys.argv[1]))
