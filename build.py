"""Build a local Windows installer from clean inputs, outside the checkout."""
import argparse
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import zipfile

ROOT = Path(__file__).resolve().parent
MEDIA = ("gateway-base.vhd", "gateway-seed-v7.iso", "ws-noble-base.vhd",
         "ws-noble-seed.iso", "ws-session-v4.iso", "ws-transfer-v1.iso", "ws-exfat-fuse.deb")
RELAY = "5a0231811a80b27477ebdee15684b41946d01afbd2114534e9a4b256125ca147"


def sha(file):
    with file.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def sources():
    paths = (ROOT / "sources.txt").read_text("utf-8").splitlines()
    for name in paths:
        path = ROOT / "src" / name
        if path.resolve() != path or not path.is_file() or not path.is_relative_to(ROOT / "src"):
            raise ValueError(name)
    return paths


def copy(src, dst):
    if not src.is_file() or src != src.resolve():
        raise ValueError(f"Missing or redirected input: {src}")
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, dst)


def prepare(inputs, stage):
    hv = stage / "Claude-HyperV"
    for name in sources():
        if name != "Wizard.cs":
            copy(ROOT / "src" / name, stage / name)
    for name in ("tmp", "state", "logs"):
        (hv / name).mkdir()
    for folder in ("setup-python", "py", "bootstrap-reader"):
        dep = inputs / "tools" / folder
        for file in dep.rglob("*"):
            if file.is_file() and "__pycache__" not in file.parts and file.suffix != ".pyc":
                copy(file, hv / "tools" / folder / file.relative_to(dep))
    py = hv / "tools/setup-python/python.exe"
    py.with_name("python313._pth").write_text(
        "../../host\npython313.zip\n.\n../py\n../../app\n../bootstrap-reader\n", encoding="ascii")
    relay = Path("tools/relay/mihomo.exe")
    copy(inputs / relay, hv / relay)
    if sha(hv / relay) != RELAY:
        raise ValueError("Unexpected Windows relay binary")
    return py


def run(python, script, *args):
    subprocess.run([python, "-I", "-B", "-X", "utf8", script, *args],
                   cwd=script.parent, check=True)


def media(inputs, hv, py):
    raw = inputs / "media"
    target = hv / "media"
    for name in ("mihomo.gz", "debian.tar.xz", "ws-ubuntu-noble.img", "ubuntu-sums",
                 "ubuntu-sums.gpg", "ubuntu-cloud-signing.asc", "mozilla-desktop-signing.asc",
                 "ws-exfat-fuse.deb", "claude-apt/key.asc", "claude-apt/Release",
                 "claude-apt/Release.gpg", "claude-apt/Packages", "claude-apt/claude-desktop.deb"):
        copy(raw / name, target / name)
    for name in ("InRelease", "main/binary-amd64/Packages.xz"):
        copy(raw / "repo/dists/trixie" / name, hv / "tmp" / Path(name).name)
    # Only the explicitly prepared, dedicated offline Debian package cache is included.
    for file in (raw / "repo").rglob("*"):
        if file.is_file() and (file.suffix == ".deb" or file.name in ("InRelease","Packages.xz")):
            copy(file, target / file.relative_to(raw))
    for script, args in (("repo.py", ["--offline"]), ("desktop-package.py", ["--offline"]), ("media.py", []),
                         ("session_media.py", ["--build"]), ("bloom_media.py", ["--build-transfer"])):
        print(script, flush=True)
        run(py, hv / "host" / script, *args)


def package(stage, output):
    hv = stage / "Claude-HyperV"
    app = hv / "app"
    files = [stage / p for p in sources() if p != "Wizard.cs"]
    files.extend(p for p in (hv / "tools").rglob("*") if p.is_file())
    files.extend(hv / "media" / name for name in MEDIA)
    files.append(hv / "state/media.json")
    records = {p.relative_to(stage).as_posix(): p for p in files}
    manifest = output / "contents.tsv"
    with manifest.open("w", encoding="utf-8", newline="\n") as out:
        for name, file in sorted(records.items()):
            out.write(sha(file).upper() + "\t" + name + "\n")
    csc = Path(os.environ["SystemRoot"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    exe = output / "ClaudeVM-Setup.exe"
    refs = ["System.Security", "System.ServiceProcess", "System.IO.Compression", "System.Windows.Forms",
            "System.Drawing", "Microsoft.CSharp", "System.Web.Extensions"]
    subprocess.run([csc, "/nologo", "/platform:x64", "/optimize+", "/target:winexe",
                    "/codepage:65001", *["/reference:" + name + ".dll" for name in refs],
                    "/win32icon:" + str(app / "ClaudeVM.ico"),
                    "/win32manifest:" + str(app / "desktop.manifest"),
                    "/resource:contents.tsv,setup-files", "/out:" + str(exe),
                    ROOT / "src/Wizard.cs"], cwd=output, check=True)
    with zipfile.ZipFile(exe, "a", zipfile.ZIP_DEFLATED, compresslevel=2) as archive:
        for name, file in sorted(records.items()):
            archive.write(file, name)
    subprocess.run([exe, "--verify"], cwd=output, check=True, timeout=600)
    (output / "SHA256.txt").write_text(sha(exe) + "  " + exe.name + "\n", encoding="ascii")
    print("Verified", exe)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inputs", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--compile-only", action="store_true")
    args = parser.parse_args()
    inputs, output = args.inputs.resolve(), args.output.resolve()
    if (not inputs.is_dir() or output.is_relative_to(ROOT) or inputs.is_relative_to(ROOT)
            or output.is_relative_to(inputs) or output.exists()):
        parser.error("Use dedicated inputs and a new output folder outside the repository.")
    output.mkdir(parents=True)
    temp = output / "temp"
    temp.mkdir()
    for name in ("TEMP", "TMP", "LOCALAPPDATA", "APPDATA"):
        os.environ[name] = str(temp)
    stage = output / "stage"
    py = prepare(inputs, stage)
    if args.compile_only:
        run(py, stage / "configure.py")
    else:
        media(inputs, stage / "Claude-HyperV", py)
        package(stage, output)


if __name__ == "__main__":
    main()
