"""Read-only desktop maintenance disc for the 1.6 release. No boot or autorun."""
from datetime import datetime, timezone
import hashlib
from pathlib import Path
import runpy

ROOT = Path(__file__).resolve().parent
DISC = "Claude-HyperV/ClaudeDesktop.iso"
APT = "Claude-HyperV/media/claude-apt/"
WORK = "Claude-HyperV/workstation/"
TOOLS = ("desktop_update.py", "desktop_offline.py")
VERSION = "20.3155.1"
PIN = {
    'claude-desktop.deb': 'b4182c37a38a98a48b48e0d578f4a5af97ec6994f9dc590a3487ee0ec4276a82',
    'key.asc': 'bd70a5e4a268002704024ceba7f8446024114e94f3f0bdd11c23a9e592be81c6',
    'Packages': '35f5e5676fd5e54e8384e8b5d72a4d5387b8cd2268337486a394789529a08226',
    'Release': 'b3ef03f7d25888e11f72d245ea29c48078b37fd6572d966c663bbbdb04b34503',
    'Release.gpg': '75196c371b7e98497770e9ed46d94e9609de2abe973c55247e2998d5ece0c0c1',
}


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def expected(source=None):
    data = {APT + n: v for n, v in PIN.items()}
    for name in TOOLS:
        key = WORK + name
        data[key] = hashlib.sha256(source(key)).hexdigest() if source else sha(ROOT/"src"/key)
    return data


def compare(actual, wanted):
    if actual != wanted:
        raise ValueError("Missing, changed or unexpected client material")


def check_signed_cache(stage):
    # desktop-package.py has already checked the publisher's OpenPGP signature.
    folder = stage/APT
    compare({n: sha(folder/n) for n in PIN}, PIN)
    candidate = runpy.run_path(str(ROOT/"src"/WORK/"desktop_offline.py"))["candidate"]
    target = candidate((folder/"Release").read_bytes(), (folder/"Packages").read_bytes(),
                       folder/"claude-desktop.deb", datetime.now(timezone.utc))
    if target != VERSION:
        raise ValueError("Not the approved desktop version")


def verify(path, wanted):
    import pycdlib
    iso = pycdlib.PyCdlib()
    opened = False
    stream = path.open("rb")
    try:
        iso.open_fp(stream)
        opened = True
        if iso.pvd.volume_identifier.rstrip() != b"CVM16DESKTOP":
            raise ValueError("Invalid disc label")
        actual = {}
        for parent, _, files in iso.walk(rr_path="/"):
            for leaf in files:
                key = (parent.rstrip("/") + "/" + leaf).lstrip("/")
                if key in actual or key not in wanted:
                    raise ValueError("Unexpected disc member")
                h = hashlib.sha256()
                with iso.open_file_from_iso(rr_path="/" + key) as content:
                    while block := content.read(1024 * 1024):
                        h.update(block)
                actual[key] = h.hexdigest()
        compare(actual, wanted)
    except pycdlib.pycdlibexception.PyCdlibException as exc:
        raise ValueError("Invalid maintenance disc") from exc
    finally:
        if opened:
            iso.close()
        stream.close()


def create(stage):
    check_signed_cache(stage)
    wanted = expected()
    make_iso = runpy.run_path(str(ROOT/"src/Claude-HyperV/host/media.py"))["make_iso"]
    make_iso(stage/DISC, "CVM16DESKTOP", {k: stage/k for k in wanted})
    verify(stage/DISC, wanted)
    print("Verified desktop maintenance disc", VERSION, sha(stage/DISC), flush=True)
