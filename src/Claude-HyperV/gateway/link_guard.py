"""Keep workstation forwarding leased to one verified WAN attachment."""
import os
import re
import socket
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from dns_gate import dot_handshake

RUN = Path("/run/cvm")
WAN = Path("/sys/class/net/cvmwan")
SET = "inet cvm ws_forward"
CLIENT = "172.29.252.2"


def attachment():
    if (WAN / "carrier").read_text().strip() != "1":
        raise ValueError("gateway WAN has no carrier")
    return ":".join(str(int((WAN / key).read_text())) for key in ("ifindex", "carrier_changes"))


def lease(enable):
    batch = f"flush set {SET}\n"
    if enable:
        batch += f"add element {SET} {{ {CLIENT} timeout 10s }}\n"
    subprocess.run(["nft", "-f", "-"], input=batch, text=True, check=True, timeout=2,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def member():
    return subprocess.run(["nft", "get", "element", "inet", "cvm", "ws_forward", "{", CLIENT, "}"],
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=2).returncode == 0


def notify_ready():
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sock:
        sock.sendto(b"READY=1", os.environ["NOTIFY_SOCKET"].replace("@", "\0", 1))


def watch(epoch, pool):
    started = False
    next_check = 0
    pending = None
    while True:
        if attachment() != epoch:
            raise ValueError("gateway WAN attachment changed")
        now = time.monotonic()
        if pending is None and now >= next_check:
            pending = pool.submit(dot_handshake)
        if pending is not None and pending.done():
            if pending.result() != "verified" or attachment() != epoch:
                raise ValueError("gateway uplink verification failed")
            if started and not member():
                raise ValueError("workstation forwarding lease expired")
            lease(True)
            if not started:
                notify_ready()
                started = True
            next_check = now + 3
            pending = None
        time.sleep(.1)


def maintain(epoch, pool):
    try:
        watch(epoch, pool)
    finally:
        lease(False)


if __name__ == "__main__":
    # Only a fresh full gate grants this one-shot start. A service restart cannot reopen the set.
    (RUN / "guard-start").unlink()
    with ThreadPoolExecutor(max_workers=1) as pool:
        epoch=(RUN/"wan-epoch").read_text()
        maintain(epoch,pool)
