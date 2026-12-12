"""Build and verify the small, offline repair DVD for an already installed workstation."""
import io
import sys
from pathlib import Path
import pycdlib
import yaml
from media import M, ROOT, hashfile, make_iso

ISO = M / "ws-session-v4.iso"
PACKAGE_SHA = "c0ff5f611c4bd93121f8aaced42d911d76bf7e11c04192dd93450518e74c595e"


def files():
    work = ROOT / "workstation"
    package = M / "ws-exfat-fuse.deb"
    if hashfile(package) != PACKAGE_SHA:
        raise ValueError("Ubuntu exfat-fuse checksum mismatch")
    config = {"cloud_init_modules": ["bootcmd"], "cloud_config_modules": [], "cloud_final_modules": [],
              "users": [], "ssh_pwauth": False, "ssh_deletekeys": False,
              "allow_public_ssh_keys": False, "package_update": False, "package_upgrade": False,
              "bootcmd": [["bash", "-ec", """
test -f /var/lib/cvm-apps-ready
test ! -f /var/lib/cvm-session-v4 || exit 0
systemd-run --no-block --unit=cvm-session-repair --property=After=local-fs.target /bin/bash -ec '
mkdir -p /run/cvm-session-media
mountpoint -q /run/cvm-session-media || mount -o ro,nodev,nosuid,noexec /dev/disk/by-label/CIDATA /run/cvm-session-media
exec /bin/bash /run/cvm-session-media/repair-session.sh'
""".strip()]]}
    return {"meta-data": "instance-id: cvm-ws-session-04\nlocal-hostname: cvm-work\n",
            "user-data": "#cloud-config\n"+yaml.safe_dump(config, sort_keys=False),
            "network-config": work / "network-config.yaml", "repair-session.sh": work / "repair-session.sh",
            "session_io.py": work / "session_io.py", "exfat-fuse.deb": package,
            "cvm-xrdp-desktop": work / "cvm-xrdp-desktop", "desktop-home.py": work / "desktop-home.py"}


def main():
    contents = files()
    if sys.argv[1:] == ["--build"]:
        make_iso(ISO, "CIDATA", contents)
    elif sys.argv[1:] != ["--verify"]:
        raise ValueError("expected --verify or --build")
    iso = pycdlib.PyCdlib()
    iso.open(str(ISO))
    try:
        if iso.pvd.volume_identifier.rstrip() != b"CIDATA":
            raise ValueError("incorrect session repair DVD label")
        if {f for _, _, names in iso.walk(rr_path="/") for f in names} != set(contents):
            raise ValueError("unexpected session DVD contents")
        for name, source in contents.items():
            data = io.BytesIO()
            iso.get_file_from_iso_fp(data, rr_path="/"+name)
            if data.getvalue() != (source.read_bytes() if isinstance(source, Path) else source.encode()):
                raise ValueError("session repair DVD content mismatch: "+name)
    finally:
        iso.close()
    print("Offline WS repair DVD verified.")


if __name__ == "__main__":
    main()
