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
EVERY = 3  # seconds from a good check to the next one
AGAIN = 1  # seconds from a missed check to its repetition
MISSES = 3  # so many in a row close the forwarding
LEASE = 25  # seconds. More than EVERY + MISSES * (5 for one check + AGAIN). It ends by itself when this program hangs
# What a full line does: it answers late or drops the connection. Anything else closes at once, a rejected certificate above all.
BUSY = ("tcp-timeout", "tls-timeout", "tcp-error", "tls-error")


def attachment():
    if (WAN / "carrier").read_text().strip() != "1":
        raise ValueError("gateway WAN has no carrier")
    return ":".join(str(int((WAN / key).read_text())) for key in ("ifindex", "carrier_changes"))


def lease(enable):
    batch = f"flush set {SET}\n"
    if enable:
        batch += f"add element {SET} {{ {CLIENT} timeout {LEASE}s }}\n"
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
    missed = 0
    while True:
        if attachment() != epoch:
            raise ValueError("gateway WAN attachment changed")
        now = time.monotonic()
        if pending is None and now >= next_check:
            pending = pool.submit(dot_handshake)
        if pending is not None and pending.done():
            result = pending.result()
            pending = None
            if attachment() != epoch:
                raise ValueError("gateway uplink verification failed")
            if started and not member():
                raise ValueError("workstation forwarding lease expired")
            if result != "verified":
                # The lease is not renewed. Until it ends, the workstation still reaches nothing but the tunnel.
                missed += 1
                if result not in BUSY or missed >= MISSES:
                    raise ValueError("gateway uplink verification failed")
                next_check = now + AGAIN
                continue
            missed = 0
            lease(True)
            if not started:
                notify_ready()
                started = True
            next_check = now + EVERY
        time.sleep(.1)


def maintain(epoch, pool):
    try:
        watch(epoch, pool)
    finally:
        lease(False)


def stay(place=Path("/proc/self/oom_score_adj")):
    """When memory runs out, the system ends some other program, never the one that closes the way out."""
    try:
        place.write_text("-1000")
    except OSError:
        pass


if __name__ == "__main__":
    stay()
    # Only a fresh full gate grants this one-shot start. A service restart cannot reopen the set.
    # It names the attachment that has just been checked.
    permit = RUN / "guard-start"
    epoch = permit.read_text()
    permit.unlink()
    with ThreadPoolExecutor(max_workers=1) as pool:
        maintain(epoch,pool)
