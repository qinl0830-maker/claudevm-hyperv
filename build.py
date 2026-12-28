"""Build a local Windows installer from clean inputs, outside the checkout."""
import argparse
import hashlib
import os
from pathlib import Path
import re
import shutil
import runpy
import sys
import subprocess
import zipfile

ROOT = Path(__file__).resolve().parent
MEDIA = ("gateway-base.vhd", "gateway-seed-v7.iso", "ws-noble-base.vhd",
         "ws-noble-seed.iso", "ws-session-v4.iso", "ws-transfer-v1.iso", "ws-exfat-fuse.deb")
# These two belong to the installer itself and are not copied to the computer.
INSTALLER = ("Wizard.cs", "Update.cs")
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
        if name not in INSTALLER:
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


def media(inputs, hv, py, *, online_setup=False, report=None):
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
    # The desktop packages for the workstation. The list belongs to the source, the files to the inputs. ws_media.py compares them.
    for file in (raw / "ws-packages").rglob("*"):
        if file.is_file():
            copy(file, target / file.relative_to(raw))
    copy(ROOT / "ws-packages.txt", target / "ws-packages/list.txt")
    for script, args in (("repo.py", ["--offline"]), ("desktop-package.py", ["--offline"]), ("media.py", []),
                         ("session_media.py", ["--build"]), ("bloom_media.py", ["--build-transfer"])):
        if report:
            report(script)
        print(script, flush=True)
        if online_setup and script == "desktop-package.py":
            # The current publisher-signed index may also list newer builds.
            # Verify this release's exact package in it. Offline media stay pinned as before.
            run(py, ROOT / "online/verify_apt.py", target / "claude-apt")
            continue
        run(py, hv / "host" / script, *args)
        if script == "desktop-package.py":
            runpy.run_path(str(ROOT/"client_media.py"))["check_signed_cache"](hv.parent)


def compile_installer(output, kind="Check"):
    app = ROOT / "src/Claude-HyperV/app"
    csc = Path(os.environ["SystemRoot"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    exe = output / ("ClaudeVM-" + kind + ".exe")
    manifest = {"Setup": ["/resource:contents.tsv,setup-files"], "Update": ["/resource:contents.tsv,update-files"]}
    refs = ["System.Security", "System.ServiceProcess", "System.Management", "System.IO.Compression", "System.Windows.Forms",
            "System.Drawing", "Microsoft.CSharp", "System.Web.Extensions"]
    subprocess.run([csc, "/nologo", "/platform:x64", "/optimize+", "/target:winexe",
                    "/codepage:65001", *["/reference:" + name + ".dll" for name in refs],
                    "/win32icon:" + str(app / "ClaudeVM.ico"),
                    "/win32manifest:" + str(app / "desktop.manifest"),
                    *manifest.get(kind, []), "/out:" + str(exe),
                    *(ROOT / "src" / name for name in INSTALLER)], cwd=output, check=True)
    return exe


def fits(size, wizard):
    """The check program says beforehand how much room an installation needs. Never too little, and not much too much."""
    said = int(re.search(r"const long Expanded=(\d+)L\*MiB;", wizard)[1]) << 20
    if not 0 <= said - size < 512 << 20:
        raise ValueError(f"Wizard.cs says that an installation needs {said} bytes, but it is {size}")


def package(stage, output):
    hv = stage / "Claude-HyperV"
    files = [stage / p for p in sources() if p not in INSTALLER]
    files.extend(p for p in (hv / "tools").rglob("*") if p.is_file())
    files.extend(hv / "media" / name for name in MEDIA)
    files.append(hv / "state/media.json")
    size = sum(p.stat().st_size for p in files)
    fits(size, (ROOT / "src/Wizard.cs").read_text("utf-8-sig"))
    print("installed size", size, flush=True)
    bundle(stage, output, files, "Setup")


def update(output, inputs):
    """Program update plus the signed Linux client in a separate, read-only disc."""
    stage = output / "update"
    for name in sources():
        if name not in INSTALLER:
            copy(ROOT / "src" / name, stage / name)
    client = runpy.run_path(str(ROOT/"client_media.py"))
    for name in client["PIN"]:
        copy(inputs/"media/claude-apt"/name, stage/client["APT"]/name)
    run(sys.executable, stage/"Claude-HyperV/host/desktop-package.py", "--offline")
    client["create"](stage)
    files = [stage / n for n in sources() if n not in INSTALLER]
    # Upgrades keep the original media directory, including its older Ubuntu cache.
    packages = runpy.run_path(str(stage / client["WORK"] / "portal_install.py"))["PACKAGES"]
    for name, digest in packages.items():
        target = stage / client["WORK"] / "picker-packages" / name
        copy(inputs / "media/ws-packages/files" / name, target)
        if sha(target) != digest:
            raise ValueError("Invalid Ubuntu portal package")
        files.append(target)
    bundle(stage, output, files + [stage/client["DISC"]], "Update")


def bundle(stage, output, files, kind):
    records = {p.relative_to(stage).as_posix(): p for p in files}
    manifest = output / "contents.tsv"
    with manifest.open("w", encoding="utf-8", newline="\n") as out:
        for name, file in sorted(records.items()):
            out.write(sha(file).upper() + "\t" + name + "\n")
    exe = compile_installer(output, kind)
    with zipfile.ZipFile(exe, "a", zipfile.ZIP_DEFLATED, compresslevel=2) as archive:
        for name, file in sorted(records.items()):
            archive.write(file, name)
    subprocess.run([exe, "--verify"], cwd=output, check=True, timeout=600)
    (output / "SHA256.txt").write_text(sha(exe) + "  " + exe.name + "\n", encoding="ascii")
    print("Verified", exe)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inputs", type=Path, nargs="?")
    parser.add_argument("output", type=Path)
    kind = parser.add_mutually_exclusive_group()
    kind.add_argument("--compile-only", action="store_true")
    kind.add_argument("--preflight-only", action="store_true")
    kind.add_argument("--update-only", action="store_true")
    args = parser.parse_args()
    if not args.update_only and args.preflight_only != (args.inputs is None):
        parser.error("Specify INPUTS OUTPUT, --preflight-only OUTPUT or --update-only [INPUTS] OUTPUT.")
    inputs, output = args.inputs.resolve() if args.inputs else None, args.output.resolve()
    if args.update_only and inputs is None:
        inputs = Path(sys.executable).resolve().parents[1]/"inputs"
    if (output.is_relative_to(ROOT) or output.exists()
            or (inputs and (not inputs.is_dir() or inputs.is_relative_to(ROOT) or output.is_relative_to(inputs)))):
        parser.error("Use dedicated inputs and a new output folder outside the repository.")
    output.mkdir(parents=True)
    temp = output / "temp"
    temp.mkdir()
    for name in ("TEMP", "TMP", "LOCALAPPDATA", "APPDATA"):
        os.environ[name] = str(temp)
    if args.update_only:
        update(output, inputs)
        return
    check = compile_installer(output)
    (output / "Check.sha256").write_text(sha(check)+"  "+check.name+"\n", encoding="ascii")
    if args.preflight_only:
        print("Read-only preflight", check)
        return
    stage = output / "stage"
    py = prepare(inputs, stage)
    if args.compile_only:
        run(py, stage / "configure.py")
    else:
        media(inputs, stage / "Claude-HyperV", py)
        package(stage, output)


if __name__ == "__main__":
    main()
