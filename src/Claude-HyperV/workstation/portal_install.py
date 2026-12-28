"""Register the ordinary-user FileChooser on fresh and upgraded workstations."""
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile

# Subset of ws-packages.txt. Never replace an installed distribution version.
PACKAGES = {
    "python3-gi_3.48.2-1_amd64.deb": "2a69ad9d8ab3b5801725480986b9abbf83bd4a06c38450fe143f6689d19d4bd8",
    "python3-xlib_0.33-2_all.deb": "affdff5765d5ea3f1824a46bf83cb07666e8f0b94a90deea240c02a6083657c9",
    "xdg-desktop-portal_1.18.4-1ubuntu2.24.04.3_amd64.deb": "a2c451bed0e0f8d2e7405904e5340e8cd702a5832ca7abe50b03bc5219d4500b",
    "xdg-desktop-portal-gtk_1.15.1-1build2_amd64.deb": "111a166d3c90f566e04040dd22ac4696d4de91a4f197517f5c3cb175941c4abe",
}
SCRIPT = "opt/cvm/picker_portal.py"
SERVICE = "usr/share/dbus-1/services/org.freedesktop.impl.portal.desktop.cvm.service"
PREFS = "etc/xdg/xdg-desktop-portal/portals.conf"
DESCRIPTOR = "usr/share/xdg-desktop-portal/portals/cvm.portal"
READY = "var/lib/cvm-picker-v1"
FILES = {
    SERVICE: b"[D-BUS Service]\nName=org.freedesktop.impl.portal.desktop.cvm\nExec=/usr/bin/python3 -I -B /opt/cvm/picker_portal.py\n",
    PREFS: b"[preferred]\ndefault=gtk\norg.freedesktop.impl.portal.FileChooser=cvm;gtk;\n",
    DESCRIPTOR: b"[portal]\nDBusName=org.freedesktop.impl.portal.desktop.cvm\nInterfaces=org.freedesktop.impl.portal.FileChooser;\nUseIn=CVM;\n",
}


def ensure_packages(source):
    missing = []
    for name, digest in PACKAGES.items():
        package = name.split("_")[0]
        result = subprocess.run(["dpkg-query", "-W", "-f=${Status}", package],
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=5)
        if result.returncode == 0 and result.stdout == b"install ok installed":
            continue
        if result.returncode != 1 and result.stdout not in (b"deinstall ok config-files", b"purge ok not-installed"):
            raise ValueError("Unfinished package transaction")
        file = source / name
        if file.is_symlink() or hashlib.sha256(file.read_bytes()).hexdigest() != digest:
            raise ValueError("Unexpected portal package")
        missing.append(str(file))
    if missing:
        # No network, package resolver, removals or unattended upgrades.
        env = dict(os.environ, DEBIAN_FRONTEND="noninteractive")
        subprocess.run(["dpkg", "--dry-run", "-i", *missing], env=env, check=True, timeout=20)
        subprocess.run(["dpkg", "-i", *missing], env=env, check=True)
    subprocess.run(["/usr/bin/python3", "-I", "-B", "-c", "from gi.repository import Gio, GLib; import Xlib.display"],
                   check=True, timeout=10)


def replace(path, blob):
    if blob is None:
        path.unlink(missing_ok=True)
        return
    path.parent.mkdir(mode=0o755, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temp = Path(stream.name)
        try:
            stream.write(blob)
            stream.flush()
            os.fsync(stream.fileno())
            temp.chmod(0o644)
            stream.close()
            os.replace(temp, path)
        finally:
            temp.unlink(missing_ok=True)


def install(root, source):
    code = (source / "picker_portal.py").read_bytes()
    compile(code, SCRIPT, "exec")
    digest = hashlib.sha256(code).hexdigest().encode()
    wanted = {SCRIPT: code, **FILES, READY: digest}
    before = {}
    for name, blob in wanted.items():
        path = root / name
        if path.resolve() != path or path.is_symlink():
            raise ValueError("Redirected portal target")
        current = path.read_bytes() if path.exists() else None
        if current == blob:
            continue
        if current is not None and name in FILES:
            raise ValueError("Existing portal registration differs")
        before[name] = current
    ensure_packages(source)
    written = []
    try:
        for name in before:
            replace(root / name, wanted[name])
            written.append(name)
        if not all((root / name).read_bytes() == blob for name, blob in wanted.items()):
            raise ValueError("Portal readback failed")
    except BaseException:
        for name in reversed(written):
            replace(root / name, before[name])
        raise


if __name__ == "__main__":
    if os.geteuid() != 0 or len(sys.argv) != 1:
        raise SystemExit(2)
    os.umask(0o022)
    install(Path("/"), Path(__file__).resolve().parent)
