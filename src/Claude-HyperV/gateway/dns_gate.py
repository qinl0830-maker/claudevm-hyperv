"""Verify DNS from the gateway, and return bounded network evidence on failure."""
import ipaddress
import json
import os
import re
import socket
import ssl
import struct
import stat
import subprocess
import time
import uuid
from pathlib import Path

SERVER="172.29.252.1"
UPSTREAM="1.1.1.1"
TUN="cvmtun"
COUNTERS=("entry_tx","entry_rx","dot_tx","dot_rx","wan_drop","wan_in_drop","v6_drop")

def validate_resolver(path=Path("/etc/resolv.conf"),nss=Path("/etc/nsswitch.conf")):
    mode=path.lstat().st_mode
    if not stat.S_ISREG(mode) or stat.S_IMODE(mode)!=0o644:
        raise ValueError("DNS system resolv.conf requires mode 0644")
    servers=[s.split()[1:] for s in path.read_text().splitlines() if s.split()[:1]==["nameserver"]]
    hosts=[s.split("#",1)[0].split()[1:] for s in nss.read_text().splitlines() if s.startswith("hosts:")]
    if servers!=[[SERVER]] or hosts!=[["files","myhostname","dns"]]:
        raise ValueError("DNS system resolver policy mismatch")

def fresh_name():
    return uuid.uuid4().hex+".1-1-1-1.sslip.io."

def fresh():
    q=fresh_name()
    try:
        run=subprocess.run(["/usr/bin/host","-4","-W","3","-R","1","-t","A",q,SERVER],
                           stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,timeout=7,
                           env={**os.environ,"LC_ALL":"C"})
    except subprocess.TimeoutExpired:raise ValueError("DNS Unbound timeout") from None
    if run.returncode:
        for code in ("SERVFAIL","REFUSED","NXDOMAIN","FORMERR","NOTIMP"):
            if re.search(r"\b"+code+r"\b",run.stdout):raise ValueError("DNS Unbound "+code)
        if "refused" in run.stdout.lower():raise ValueError("DNS Unbound connection refused")
        if "timed out" in run.stdout.lower() or "no servers could be reached" in run.stdout.lower():
            raise ValueError("DNS Unbound timeout")
        raise ValueError("DNS Unbound query failed exit="+str(run.returncode))
    answers=re.findall(r"^"+re.escape(q.rstrip("."))+r"\.? has address ([0-9.]+)\s*$",run.stdout,re.M|re.I)
    if set(answers)!={"1.1.1.1"}:raise ValueError("DNS Unbound unexpected A answer")
    try:system=socket.gethostbyname_ex(fresh_name())[2]
    except socket.gaierror as exc:
        codes={getattr(socket,k):k for k in ("EAI_AGAIN","EAI_FAIL","EAI_NONAME","EAI_NODATA") if hasattr(socket,k)}
        raise ValueError("DNS system resolver "+codes.get(exc.errno,"lookup failed")) from None
    if set(system)!={"1.1.1.1"}:raise ValueError("DNS system resolver unexpected A answer")

def counter_values(cmd):
    raw=cmd("nft","-j","list","table","inet","cvm",check=False)
    counters={}
    for item in json.loads(raw or "{}").get("nftables",[]):
        c=item.get("counter",{})
        if c.get("name") in COUNTERS and type(c.get("packets")) is int:counters[c["name"]]=c["packets"]
    return counters

def route_to(cmd,ip):
    routes=json.loads(cmd("ip","-j","-4","route","get",ip,check=False) or "[]")
    return routes[0] if routes else {}

def dot_handshake(limit=5):
    stage="ca-load";end=time.monotonic()+limit
    try:
        ctx=ssl.create_default_context(cafile="/etc/ssl/certs/ca-certificates.crt")
        with socket.socket(socket.AF_INET,socket.SOCK_STREAM) as sock:
            stage="tun-bind"
            sock.settimeout(limit)
            sock.setsockopt(socket.SOL_SOCKET,socket.SO_BINDTODEVICE,TUN.encode()+b"\0")
            stage="tcp"
            sock.connect((UPSTREAM,853))
            stage="tls";sock.settimeout(max(.5,end-time.monotonic()))
            with ctx.wrap_socket(sock,server_hostname="cloudflare-dns.com"):
                return "verified"
    except ssl.SSLCertVerificationError:return "certificate-rejected"
    except TimeoutError:return stage+"-timeout"
    except ssl.SSLError:return "tls-error"
    except OSError:return stage+"-error"

class ResolverConnection:
    """Verify DNS replies on a persistent TLS connection bound to the tunnel."""
    def __init__(self):
        self.stream=None
        self.context=ssl.create_default_context(cafile="/etc/ssl/certs/ca-certificates.crt")

    def read(self,size):
        data=bytearray()
        while len(data)<size:
            chunk=self.stream.recv(size-len(data))
            if not chunk:raise ConnectionError("DoT peer closed")
            data.extend(chunk)
        return data

    def close(self):
        if self.stream is not None:
            self.stream.close()
            self.stream=None

    def check(self):
        try:
            if self.stream is None:
                with socket.socket(socket.AF_INET,socket.SOCK_STREAM) as raw:
                    raw.settimeout(3)
                    raw.setsockopt(socket.SOL_SOCKET,socket.SO_BINDTODEVICE,TUN.encode()+b"\0")
                    raw.connect((UPSTREAM,853))
                    self.stream=self.context.wrap_socket(raw,server_hostname="cloudflare-dns.com")
            ident=os.urandom(2)
            query=ident+bytes.fromhex("010000010000000000000000020001")
            self.stream.sendall(struct.pack(">H",len(query))+query)
            size=struct.unpack(">H",self.read(2))[0]
            if not 17<=size<=8192:raise ValueError("invalid DNS reply size")
            answer=self.read(size)
            if answer[:2]!=ident or not answer[2]&128 or answer[3]&15 or answer[4:6]!=b"\0\1" or answer[6:8]==b"\0\0" or answer[12:17]!=query[12:17]:
                raise ValueError("unexpected DNS reply")
            return "verified"
        except ssl.SSLCertVerificationError:
            self.close()
            return "certificate-rejected"
        except (OSError,ValueError):
            self.close()
            return "unavailable"

def diagnose(run_dir,cmd):
    if not (run_dir/"ready").is_file():raise ValueError("DNS diagnostics require an armed gateway")
    # Extract just the static outer endpoint. Never serialize the runtime profile.
    entry=str(ipaddress.IPv4Address(json.loads((run_dir/"config.json").read_text())["proxies"][0]["server"]))
    outer=route_to(cmd,entry)
    inside_tun=route_to(cmd,UPSTREAM).get("dev")==TUN
    outer_ok=outer.get("dev")=="cvmwan" and outer.get("gateway")=="172.29.251.1"
    local=route_to(cmd,SERVER).get("dev")=="lo"
    before=counter_values(cmd)
    handshake=dot_handshake() if inside_tun and outer_ok else "skipped-route-mismatch"
    return {"entryViaWAN":outer_ok,"upstreamViaTUN":inside_tun,"resolverLocal":local,
            "upstreamVerifiedTLS":handshake,"before":before,"after":counter_values(cmd)}
