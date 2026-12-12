"""Build and verify an offline theme update for the installed workstation."""
import hashlib
import io
import shlex
import sys
from pathlib import Path

import pycdlib
import yaml
from media import M, ROOT, make_iso

ISO = M / "ws-theme-v2.iso"
TRANSFER_ISO = M / "ws-transfer-v1.iso"
IMAGE = ROOT / "workstation/background.svg"
DIGEST = "9fd74b5a3e9a139e328def15e9861f7fd764354516dfbd6321a0c2ba7d0dbcd9"


def contents(transfer=False):
    if hashlib.sha256(IMAGE.read_bytes()).hexdigest() != DIGEST:
        raise ValueError("Unexpected desktop background")
    apply = (ROOT / "workstation/apply-bloom.py").read_text(encoding="utf-8")
    guard = ROOT / "workstation/desktop_clipboard.py"
    command = '''test -f /var/lib/cvm-session-v4 && test -f /var/lib/cvm-ws-registered || exit 1
 test "$(getent passwd claude | cut -d: -f6)" = /home/claude
 if ! printf '%s  %s\\n' DIGEST /usr/share/backgrounds/cvm-background.svg | sha256sum --check --status || ! test -f /var/lib/cvm-clipboard-v2; then
   dir=$(mktemp -d /run/cvm-bloom.XXXXXX)
   mount -o ro,nodev,nosuid,noexec /dev/disk/by-label/CIDATA "$dir" || { rmdir "$dir"; exit 1; }
   trap 'umount "$dir" && rmdir "$dir"' EXIT
   (cd "$dir" && printf '%s  %s\\n' DIGEST cvm-background.svg | sha256sum --check --status)
   install -d -m 0755 /usr/share/backgrounds
   install -m 0644 "$dir/cvm-background.svg" /usr/share/backgrounds/.cvm-bloom.new
   mv -f /usr/share/backgrounds/.cvm-bloom.new /usr/share/backgrounds/cvm-background.svg
   (cd "$dir" && printf '%s  %s\\n' GUARD desktop_clipboard.py | sha256sum --check --status)
   /usr/bin/python3 -I -B "$dir/desktop_clipboard.py" --install
   install -m 0644 "$dir/desktop_clipboard.py" /opt/cvm/desktop_clipboard.py
   test -r /etc/systemd/system/cvm-work.service.d/session.conf
   printf '[Service]\\nExecStart=\\nExecStart=/usr/bin/python3 -B /opt/cvm/desktop_clipboard.py\\n' > /etc/systemd/system/cvm-work.service.d/theme-v2.conf
   systemctl daemon-reload; systemctl --no-block try-restart cvm-work.service
   touch /var/lib/cvm-clipboard-v2
   umount "$dir"; rmdir "$dir"; trap - EXIT
 fi
 exec runuser -u claude -- env HOME=/home/claude dbus-run-session -- /usr/bin/python3 -I -B -c '''.replace("DIGEST", DIGEST).replace("GUARD", hashlib.sha256(guard.read_bytes()).hexdigest()) + shlex.quote(apply)
    config = {"cloud_init_modules": ["bootcmd"], "cloud_config_modules": [], "cloud_final_modules": [],
              "users": [], "ssh_deletekeys": False, "allow_public_ssh_keys": False, "package_update": False,
              "package_upgrade": False, "bootcmd": [["sh", "-ec", command]]}
    files = {"meta-data": "instance-id: cvm-ws-theme-02\nlocal-hostname: cvm-work\n",
            "user-data": "#cloud-config\n" + yaml.safe_dump(config, sort_keys=False),
            "network-config": ROOT / "workstation/network-config.yaml", "cvm-background.svg": IMAGE, "desktop_clipboard.py": guard}
    if transfer:
        files["meta-data"] = "instance-id: cvm-ws-transfer-01\nlocal-hostname: cvm-work\n"
        # The existing theme and clipboard boot command runs first. Only the two folder shortcuts are added.
        setup = ["test -f /var/lib/cvm-ws-registered",
                 "install -d /usr/local/bin /usr/local/share/applications"]
        helper = (ROOT / "workstation/transfer_folders.py").read_text(encoding="utf-8")
        setup += ["printf %s " + shlex.quote(helper) + " > /usr/local/bin/cvm-transfer-folder",
                  "chmod 755 /usr/local/bin/cvm-transfer-folder"]
        for folder, name, icon in (("to-vm", "电脑发来的文件", "folder-download"),
                                   ("from-vm", "发回电脑的文件", "folder")):
            entry = ("[Desktop Entry]\nType=Application\nName=" + name + "\nIcon=" + icon +
                     "\nExec=/usr/local/bin/cvm-transfer-folder " + folder + "\nTerminal=false\nCategories=Utility;\n")
            target = "/usr/local/share/applications/cvm-" + folder + ".desktop"
            setup += ["printf %s " + shlex.quote(entry) + " > " + target, "chmod 755 " + target]
            link = ('d=$(xdg-user-dir DESKTOP); case "$d" in "$HOME"/*) ;; *) exit 0;; esac; '
                    'mkdir -p -- "$d"; f="$d"/' + shlex.quote(name + ".desktop") +
                    '; if [ ! -e "$f" ] && [ ! -L "$f" ]; then ln -s -- ' + target + ' "$f"; fi')
            setup.append("runuser -u claude -- env HOME=/home/claude sh -ec " + shlex.quote(link))
        config["bootcmd"].append(["sh", "-ec", "\n".join(setup)])
        files["user-data"] = "#cloud-config\n" + yaml.safe_dump(config, sort_keys=False)
    return files


def verify(transfer=False):
    expected = contents(transfer)
    iso = pycdlib.PyCdlib()
    iso.open(str(TRANSFER_ISO if transfer else ISO))
    try:
        if iso.pvd.volume_identifier.rstrip() != b"CIDATA" or {name for _, _, names in iso.walk(rr_path="/") for name in names} != set(expected):
            raise ValueError("Unexpected theme volume")
        for name, value in expected.items():
            data = io.BytesIO()
            iso.get_file_from_iso_fp(data, rr_path="/" + name)
            if data.getvalue() != (value.read_bytes() if isinstance(value, Path) else value.encode()):
                raise ValueError("Theme volume mismatch")
    finally:
        iso.close()


if __name__ == "__main__":
    transfer = sys.argv[1:] in (["--build-transfer"], ["--verify-transfer"])
    if sys.argv[1:] in (["--build"], ["--build-transfer"]):
        make_iso(TRANSFER_ISO if transfer else ISO, "CIDATA", contents(transfer))
    elif sys.argv[1:] not in (["--verify"], ["--verify-transfer"]):
        raise SystemExit(2)
    verify(transfer)
