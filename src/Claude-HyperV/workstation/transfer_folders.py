#!/usr/bin/python3 -I
"""Open a folder on the mounted exchange disk from the Cinnamon desktop."""
import json
import os
import subprocess
import sys
from pathlib import Path

VOLUME = Path("/dev/disk/by-label/CVMFILES")
MOUNTS = ("/mnt/CVMFILES", "/media/claude/CVMFILES", "/run/media/claude/CVMFILES")


def locate(folder):
    if folder not in ("to-vm", "from-vm") or not VOLUME.is_block_device():
        return None
    # exFAT/FUSE can report a synthetic device number. Match its source path.
    rows = json.loads(subprocess.check_output(
        ["/usr/bin/findmnt", "--json", "--list", "-o", "SOURCE,TARGET"], text=True))
    device = VOLUME.resolve()
    for row in rows["filesystems"]:
        source = row.get("source") or ""
        if row["target"] in MOUNTS and source.startswith("/dev/") and Path(source).resolve() == device:
            directory = Path(row["target"]) / folder
            if directory.is_dir():
                return directory
    return None


if __name__ == "__main__":
    if len(sys.argv) != 2 or sys.argv[1] not in ("to-vm", "from-vm"):
        sys.exit(2)
    try:
        path = locate(sys.argv[1])
    except (OSError, subprocess.SubprocessError, ValueError):
        path = None
    if path:
        os.execl("/usr/bin/nemo", "nemo", str(path))
    import gi
    gi.require_version("Gtk", "3.0")
    from gi.repository import Gtk
    dialog = Gtk.MessageDialog(message_type=Gtk.MessageType.INFO, buttons=Gtk.ButtonsType.OK,
                               text="请先在 Windows 工作台点击「连接传输盘」，再打开这个文件夹。")
    dialog.set_title("传文件")
    dialog.run()
    dialog.destroy()
