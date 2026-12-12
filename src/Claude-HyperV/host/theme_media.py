"""NoCloud boot update for the registered Cinnamon workstation; no system-disk mount."""
import io
import shlex
import sys
from pathlib import Path

import pycdlib
import yaml
from media import M, ROOT, make_iso

ISO = M / "ws-theme-v1.iso"


def contents():
    script = (ROOT / "workstation" / "apply-background.py").read_text(encoding="utf-8")
    config = {
        "cloud_init_modules": ["bootcmd"], "cloud_config_modules": [], "cloud_final_modules": [],
        "users": [], "ssh_deletekeys": False, "allow_public_ssh_keys": False,
        "package_update": False, "package_upgrade": False,
        "bootcmd": [["sh", "-ec", "test -f /var/lib/cvm-session-v4\n"
                     "test -f /var/lib/cvm-ws-registered\n"
                     "test \"$(getent passwd claude | cut -d: -f6)\" = /home/claude\n"
                     "exec runuser -u claude -- env HOME=/home/claude dbus-run-session -- /usr/bin/python3 -I -B -c "
                     + shlex.quote(script)]],
    }
    return {"meta-data": "instance-id: cvm-ws-theme-01\nlocal-hostname: cvm-work\n",
            "user-data": "#cloud-config\n" + yaml.safe_dump(config, sort_keys=False),
            "network-config": ROOT / "workstation" / "network-config.yaml"}


def verify():
    iso = pycdlib.PyCdlib()
    iso.open(str(ISO))
    try:
        expected = contents()
        if iso.pvd.volume_identifier.rstrip() != b"CIDATA" or {
                name for _, _, names in iso.walk(rr_path="/") for name in names} != set(expected):
            raise ValueError("Unexpected desktop update volume")
        for name, value in expected.items():
            actual = io.BytesIO()
            iso.get_file_from_iso_fp(actual, rr_path="/" + name)
            if actual.getvalue() != (value.read_bytes() if isinstance(value, Path) else value.encode()):
                raise ValueError("Desktop update ISO mismatch")
    finally:
        iso.close()


if __name__ == "__main__":
    if sys.argv[1:] == ["--build"]:
        make_iso(ISO, "CIDATA", contents())
    elif sys.argv[1:] != ["--verify"]:
        raise SystemExit(2)
    verify()
