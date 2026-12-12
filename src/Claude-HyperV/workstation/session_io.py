"""Serial operations for the installed desktop and its dedicated exchange volume."""
import hashlib
import json
import os
import re
import secrets
import subprocess
import sys
import time
import uuid
from pathlib import Path

from work import handle as installed, serve

MOUNT = Path("/run/cvm-files")


def run(*args, timeout=12):
    try:
        return subprocess.run(args, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise ValueError(f"{Path(args[0]).name} timed out") from None


def checked(*args):
    result = run(*args)
    if result.returncode:
        raise ValueError(f"{Path(args[0]).name} rc={result.returncode}")
    return result.stdout.strip()


def exchange(ticket, folder):
    if not re.fullmatch("[0-9a-f]{32}", ticket):
        raise ValueError("invalid exchange ticket")
    src = folder / f"host-{ticket}.bin"
    dst = folder / f"guest-{ticket}.bin"
    if src.is_symlink() or not src.is_file() or src.stat().st_size != 16384:
        raise ValueError("exchange host marker missing or invalid")
    first = hashlib.sha256(src.read_bytes()).hexdigest()
    payload = secrets.token_bytes(16384)
    with dst.open("xb") as stream:
        stream.write(payload)
        stream.flush()
        os.fsync(stream.fileno())
    return {"hostHash": first, "guestHash": hashlib.sha256(payload).hexdigest()}


def device(part_id):
    try:
        part_id = str(uuid.UUID(part_id))
    except (ValueError, TypeError, AttributeError):
        raise ValueError("invalid exchange partition GUID") from None
    part = Path("/dev/disk/by-partuuid") / part_id
    deadline = time.monotonic() + 20
    while not part.is_block_device() and time.monotonic() < deadline:
        time.sleep(.25)
    if not part.is_block_device():
        raise ValueError("exchange SCSI partition absent after 20 seconds")
    dev = str(part.resolve(strict=True))
    meta = dict(line.split("=", 1) for line in
                checked("blkid", "-p", "-o", "export", dev).splitlines() if "=" in line)
    if meta.get("LABEL") != "CVMFILES" or meta.get("TYPE") != "exfat":
        raise ValueError("exchange filesystem identity differs from exFAT/CVMFILES")
    return dev


def mounts(dev):
    # FUSE mounts can expose a synthetic major:minor. Match their source path as well.
    rows = json.loads(checked("findmnt", "--json", "--list", "-o", "SOURCE,TARGET,MAJ:MIN"))["filesystems"]
    rdev = os.stat(dev).st_rdev
    number = f"{os.major(rdev)}:{os.minor(rdev)}"
    return [r["target"] for r in rows if r["maj:min"] == number or
            ((r["source"] or "").startswith("/dev/") and os.path.realpath(r["source"]) == dev)]


def disk_exchange(ticket, dev):
    targets = mounts(dev)
    if targets:
        if len(targets) != 1:
            raise ValueError("exchange partition has multiple mount targets")
        return exchange(ticket, Path(targets[0]))
    MOUNT.mkdir(mode=0o700, exist_ok=True)
    if os.path.ismount(MOUNT) or MOUNT.is_symlink():
        raise ValueError("exchange mount directory already in use")
    checked("mount.exfat-fuse", "-o", "nosuid,nodev,noexec", dev, str(MOUNT))
    try:
        if mounts(dev) != [str(MOUNT)]:
            raise ValueError("mounted exchange partition identity mismatch")
        return exchange(ticket, MOUNT)
    finally:
        checked("umount", str(MOUNT))


def redirected(ticket):
    for folder in Path("/home/claude/thinclient_drives").glob("*"):
        if (folder / f"host-{ticket}.bin").is_file():
            return exchange(ticket, folder)
    raise ValueError("dedicated drive is not redirected")


def wait_for_desktop_listener():
    deadline = time.monotonic() + 20
    while True:
        listeners = checked("ss", "-Hln", "-A", "vsock_stream")
        if checked("ss", "-H", "-lnt", "sport = :3389"):
            raise ValueError("WS TCP 3389 listener detected")
        for line in listeners.splitlines():
            # Numeric stream endpoints appear in local, peer order; ss can pad columns.
            local = re.search(r"(?<!\S)(?:\*|[0-9]+):\s*(\*|[0-9]+)(?=\s|$)", line)
            if local and local[1] == "3389":
                return {"vsock3389": True, "tcp3389": False}
        if time.monotonic() >= deadline:
            raise ValueError("WS VSOCK stream listener on 3389 absent after 20 seconds")
        time.sleep(.25)


def has_window_manager(display):
    args = ("runuser", "-u", "claude", "--", "env", "-i", "HOME=/home/claude",
            "DISPLAY=" + display, "/usr/bin/xprop")
    root = run(*args, "-root", "_NET_SUPPORTING_WM_CHECK")
    pattern = r"(?m)^_NET_SUPPORTING_WM_CHECK\(WINDOW\): window id # (0x[0-9a-fA-F]+)\s*$"
    match = re.search(pattern, root.stdout)
    if root.returncode or not match or int(match[1], 16) == 0:
        return False
    child = run(*args, "-id", match[1], "_NET_SUPPORTING_WM_CHECK", "_NET_WM_NAME")
    owner = re.search(pattern, child.stdout)
    return bool(child.returncode == 0 and owner and int(owner[1], 16) == int(match[1], 16)
                and re.search(r'(?im)^_NET_WM_NAME\(UTF8_STRING\) = "[^"\n]*(?:cinnamon|muffin)[^"\n]*"$', child.stdout))


def session():
    listeners = wait_for_desktop_listener()
    active = lambda unit: run("systemctl", "is-active", "--quiet", unit).returncode == 0
    processes = {"cinnamon": set(), "xrdp-chansrv": set()}
    for line in run("ps", "-u", "claude", "-o", "pid=,comm=").stdout.splitlines():
        pid, name = line.split(None, 1)
        if name not in processes or not pid.isdecimal():
            continue
        try:
            values = (Path("/proc") / pid / "environ").read_bytes().split(b"\0")
        except (FileNotFoundError, ProcessLookupError, PermissionError):
            continue
        displays = [v.split(b".", 1)[0] for v in values if re.fullmatch(rb"DISPLAY=:[0-9]+(?:\.[0-9]+)?", v)]
        processes[name].update(displays)
    shared = processes["cinnamon"] & processes["xrdp-chansrv"]
    wm = any(has_window_manager(value.decode("ascii").split("=", 1)[1]) for value in shared)
    return {**listeners,
            "xrdp": active("xrdp"), "sesman": active("xrdp-sesman"),
            "console": active("lightdm"), "cinnamon": bool(processes["cinnamon"]),
            "channel": bool(processes["xrdp-chansrv"]),
            "sameDisplay": bool(shared), "windowManagerReady": wm}


def handle(q):
    op = q["op"]
    if op == "ping":
        revision = 4 if Path("/var/lib/cvm-session-v4").is_file() else 0
        return dict(installed(q), sessionRevision=revision)
    if op == "session-status":
        return session()
    if op == "transfer-rdp":
        token = q["value"]
        if not re.fullmatch("[0-9a-f]{32}", token):
            raise ValueError("invalid exchange ticket")
        child = run("runuser", "-u", "claude", "--", "python3", "-B", __file__, token)
        if child.returncode:
            raise ValueError("redirected drive transfer unavailable rc=" + str(child.returncode))
        return json.loads(child.stdout)
    if op in ("transfer-disk", "release-disk", "mount-exchange"):
        dev = device(q["partition"])
        if op == "transfer-disk":
            return disk_exchange(q["value"], dev)
        if op == "mount-exchange":
            targets = mounts(dev)
            if not targets:
                folder = Path("/mnt/CVMFILES")
                folder.mkdir(exist_ok=True)
                if folder.is_symlink() or os.path.ismount(folder):
                    raise ValueError("desktop exchange mount directory in use")
                uid = checked("id", "-u", "claude")
                gid = checked("id", "-g", "claude")
                checked("mount.exfat-fuse", "-o", f"nosuid,nodev,noexec,allow_other,uid={uid},gid={gid},umask=077", dev, str(folder))
                targets = mounts(dev)
            if len(targets) != 1:
                raise ValueError("desktop exchange mount unverified")
            return {"mounted": True, "path": targets[0]}
        for target in mounts(dev):
            checked("umount", target)
        if mounts(dev):
            raise ValueError("exchange partition remains mounted")
        checked("blockdev", "--flushbufs", dev)
        return {"safe": True}
    if op in ("unmount", "transfer"):
        raise ValueError("use an explicit exchange operation")
    return installed(q)


if __name__ == "__main__":
    if sys.argv[1:] == ["--wait-listener"]:
        try:
            wait_for_desktop_listener()
        except ValueError as exc:
            sys.exit(str(exc))
    elif len(sys.argv) == 2:
        print(json.dumps(redirected(sys.argv[1])))
    else:
        serve(handle)
