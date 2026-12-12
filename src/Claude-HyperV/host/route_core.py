"""Authenticated, single-destination host relay for the private Hyper-V uplink."""
import ctypes
import datetime
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import time
from ctypes import wintypes

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools/py"))
import psutil
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

LAN = "172.29.251.1"
SNI = "relay.cvm.internal"


class Blob(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("data", ctypes.POINTER(ctypes.c_ubyte))]


def protect(data, encrypt):
    buf = (ctypes.c_ubyte * len(data)).from_buffer_copy(data)
    src, dst = Blob(len(data), buf), Blob()
    api = ctypes.windll.crypt32
    fn = api.CryptProtectData if encrypt else api.CryptUnprotectData
    if not fn(ctypes.byref(src), None, None, None, None, 1, ctypes.byref(dst)):
        raise OSError("Windows user key unavailable")
    try:
        return ctypes.string_at(dst.data, dst.size)
    finally:
        ctypes.windll.kernel32.LocalFree(ctypes.cast(dst.data, ctypes.c_void_p))


def new_identity():
    key = ec.generate_private_key(ec.SECP256R1())
    now = datetime.datetime.now(datetime.timezone.utc)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, SNI)])
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name)
            .public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(days=1))
            .not_valid_after(now + datetime.timedelta(days=1825))
            .add_extension(x509.SubjectAlternativeName([x509.DNSName(SNI)]), False)
            .sign(key, hashes.SHA256()))
    private = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                serialization.NoEncryption())
    item = dict(cert=cert.public_bytes(serialization.Encoding.PEM).decode(), key=private.decode(),
                fingerprint=cert.fingerprint(hashes.SHA256()).hex(), password=secrets.token_urlsafe(32))
    return item


def entry(item, port, addr=LAN):
    return {"type":"hysteria2", "name":"entry", "server":addr, "port":port,
            "password":item["password"], "sni":SNI, "fingerprint":item["fingerprint"],
            "skip-cert-verify":False, "alpn":["h3"]}


def config(item, port, interface, addr=LAN):
    return {"mode":"rule", "ipv6":False, "allow-lan":False, "log-level":"silent",
            "dns":{"enable":False}, "geo-auto-update":False, "find-process-mode":"off",
            "listeners":[{"name":"guest", "type":"hysteria2", "listen":addr, "port":port,
                          "users":{"guest":item["password"]}, "certificate":item["cert"],
                          "private-key":item["key"], "alpn":["h3"]}],
            "proxies":[{"name":"vpn-only", "type":"direct", "interface-name":interface,
                        "ip-version":"ipv4", "udp":False}],
            "rules":["MATCH,REJECT"]}


def start(cfg, exe):
    env = {k:v for k,v in os.environ.items() if not k.upper().startswith(("MIHOMO","CLASH"))
           and not k.upper().endswith("_PROXY")}
    for k in ("TEMP","TMP","APPDATA","LOCALAPPDATA","USERPROFILE","XDG_CONFIG_HOME"):
        env[k] = str(exe.parent)
    proc = subprocess.Popen([str(exe),"-d",str(exe.parent),"-f","-"], cwd=exe.parent,
                            env=env, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
    try:
        proc.stdin.write(json.dumps(cfg).encode())
        proc.stdin.close()
        listener = cfg["listeners"][0]
        for _ in range(80):
            if proc.poll() is not None:
                raise RuntimeError("relay exited during startup")
            if any(c.laddr.ip==listener["listen"] and c.laddr.port==listener["port"]
                   for c in psutil.Process(proc.pid).net_connections(kind="udp") if c.laddr):
                return proc
            time.sleep(.1)
        raise RuntimeError("relay socket did not bind to its designated interface")
    except BaseException:
        if proc.poll() is None:
            proc.terminate()
            proc.wait(5)
        raise
