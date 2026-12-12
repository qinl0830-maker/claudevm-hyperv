"""Read selected facts from the new gateway disk without mounting it or replaying its journal."""
import argparse
import json
import re
import struct
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools/bootstrap-reader"))
from dissect.extfs import ExtFS
from dissect.hypervisor.disk.vhdx import VHDX
from dissect.util.stream import RangeStream

from bootstrap_stages import STAGE

def linux_root(disk):
    disk.seek(512)
    header = disk.read(512)
    if header[:8] != b"EFI PART":
        raise ValueError("GPT header unavailable")
    table, count, size = struct.unpack_from("<QII", header, 72)
    if not (1 <= count <= 1024 and 128 <= size <= 1024):
        raise ValueError("invalid GPT entry table")
    disk.seek(table * 512)
    entries = disk.read(count * size)
    for offset in range(0, len(entries), size):
        entry = entries[offset:offset + size]
        if str(uuid.UUID(bytes_le=entry[:16])) == "4f68bce3-e8cd-4db1-96e7-fbcaf984b709":
            first, last = struct.unpack_from("<QQ", entry, 32)
            return ExtFS(RangeStream(disk, first * 512, (last - first + 1) * 512))
    raise ValueError("Debian root partition unavailable")

def inspect(disk_path):
    allowed = [ROOT/"vm/GW"/name for name in ("system.vhdx","system-bootstrap-v2.vhdx")]
    actual = Path(disk_path).resolve(strict=True)
    if actual not in allowed:
        raise ValueError("refused disk outside registered gateway disk locations")
    with actual.open("rb") as stream:
        fs = linux_root(VHDX(stream))
        def read(name):
            try:
                with fs.get(name).open() as f:
                    return f.read(2 * 1024 * 1024).decode("utf-8", errors="replace")
            except FileNotFoundError:
                return ""
        def exists(name):
            try:
                fs.get(name)
                return True
            except FileNotFoundError:
                return False
        output = read("/var/log/cloud-init-output.log")
        result = read("/var/lib/cloud/data/result.json")
        instance = read("/var/lib/cloud/data/instance-id").strip()
        phases = STAGE.findall(read("/var/log/cvm-bootstrap.log"))
        detail = read("/var/log/cvm-bootstrap-detail.log")
        hints = [label for label, pattern in (
            ("apt-signature-or-release", r"NO_PUBKEY|EXPKEYSIG|not signed|Release file .*expired"),
            ("apt-package-or-index-missing", r"File not found|Unable to locate package|Failed to fetch"),
            ("apt-dependency", r"unmet dependencies|held broken packages"),
            ("systemd-unit-failure", r"Failed to (?:start|stop|mask|enable)"),
        ) if re.search(pattern, detail, re.I)]
        mount_error = re.search(r"install: cannot change permissions of .{0,2}/mnt/cvmmedia.{0,3}: Read-only file system", output)
        uptime = re.findall(r"Up ([\d.]+) seconds", output)
        return dict(observedUtc=datetime.now(timezone.utc).isoformat(), disk=str(actual),
                    method="read-only VHDX/ext4; disk view may lag a running guest",
                    instance=instance if instance in ("claude-hyperv-gw-01","claude-hyperv-gw-02","claude-hyperv-gw-03","claude-hyperv-gw-04") else "unknown",
                    noCloudSeedSr0="DataSourceNoCloud [seed=/dev/sr0]" in output,
                    cloudInitUptimeSeconds=float(uptime[-1]) if uptime else None,
                    failedRunCmd=bool(re.search(r"failures? \(runcmd\)",result)),
                    readOnlyMountError=bool(mount_error), matchedGuestError=mount_error.group(0) if mount_error else None,
                    agentFile=exists("/opt/cvm/control.py"), agentUnit=exists("/etc/systemd/system/cvm-agent.service"),
                    retryUnit=exists("/etc/systemd/system/cvm-bootstrap.service"),
                    installedMarker=exists("/var/lib/cvm-bootstrap-v2.ready"),
                    workerUpdateMarker=exists("/var/lib/cvm-workers-v4.ready"), stages=phases[-12:], failureHints=hints)

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("disk")
    parser.add_argument("--record",choices=["gw-bootstrap-diagnosis.json","gw-bootstrap-latest.json"])
    args = parser.parse_args()
    try:
        facts = inspect(args.disk)
    except Exception as exc:
        print("Guest disk evidence unavailable (" + type(exc).__name__ + ")")
        return 1
    if args.record:
        target = ROOT/"logs"/args.record
        target.write_text(json.dumps(facts,indent=2)+"\n", encoding="utf-8")
    print(json.dumps(facts))
    return 0

if __name__ == "__main__":
    sys.exit(main())
