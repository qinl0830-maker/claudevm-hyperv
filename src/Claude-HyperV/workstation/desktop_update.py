"""One-shot Ubuntu maintenance. Only the installed, fixed Claude Desktop source is used."""
import json
import secrets
from pathlib import Path
from tempfile import TemporaryDirectory
import hashlib, os, re, shutil, subprocess, sys, time

APP="claude-desktop"
REPO="https://downloads.claude.ai/claude-desktop/apt/stable"
KEY=Path("/usr/share/keyrings/claude-desktop-archive-keyring.asc")
SOURCE=Path("/etc/apt/sources.list.d/claude-desktop.list")
# SHA-256 of the originally verified armored Anthropic signing key (outer whitespace stripped).
SIGNER_SHA256="ee813f273d28d8866eef48780032d90314872e621fd83964eddf1c75f57dc890"
HOME=Path("/run/cvm-desktop-update")
IPV6=Path("/proc/sys/net/ipv6/conf/all/disable_ipv6")
PROC=Path("/proc")
GATE="__GATE_ADDR__"
BACKUP=Path("/opt/cvm/claude-desktop.deb")
MANIFEST=Path("/opt/cvm/verified.json")
VERSION=r"[0-9]+(?:\.[0-9]+){1,4}(?:[-+~][a-zA-Z0-9.+~\-]+)?"
ENV={"PATH":"/usr/sbin:/usr/bin:/sbin:/bin","LC_ALL":"C","LANG":"C","HOME":"/root",
     "DEBIAN_FRONTEND":"noninteractive","NEEDRESTART_MODE":"l"}
phase="initial"
def require(condition):
    if not condition:
        raise RuntimeError("precondition")
def trusted_file(path):
    return path.is_file() and not path.is_symlink() and path.stat().st_uid==0 and not path.stat().st_mode & 0o022


def send(step,version="-"):
    global phase
    phase=step
    require(re.fullmatch("[a-z-]{2,36}",step))
    require(version=="-" or re.fullmatch(VERSION,version))
    if task is not None:
        task["phase"]=step
        if step=="installed":
            task["installed"]=version
        elif step=="candidate":
            task["target"]=version
        save(task)


task=None


def call(*args,timeout=40):
    answer=subprocess.run(args,env=ENV,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,timeout=timeout,encoding="utf-8",errors="replace")
    if answer.returncode:
        msg=answer.stdout.lower()
        for hint,reason in (("temporary failure resolving","dns"),("unable to locate package","index"),
            ("could not get lock","busy"),("could not lock","busy"),("hash sum mismatch","hash"),
            ("not signed","signature"),("signatures couldn't be verified","signature"),
            ("certificate verification failed","certificate"),("connection timed out","timeout"),
            ("could not connect","connect"),("failed to fetch","fetch"),("unmet dependencies","depends")):
            if hint in msg:
                send("error-"+reason)
                break
        raise RuntimeError("command")
    return answer.stdout.strip()
def sha(path):
    h=hashlib.sha256()
    with path.open("rb") as src:
        for chunk in iter(lambda:src.read(1024*1024),b""):
            h.update(chunk)
    return h.hexdigest()
def installed():
    state,arch,ver=call("dpkg-query","-W","-f="+"$"+"{Status}|"+"$"+"{Architecture}|"+"$"+"{Version}",APP).split("|")
    require(state=="install ok installed" and arch=="amd64" and re.fullmatch(VERSION,ver))
    return ver
def validate_source(body,key):
    active=[s.strip() for s in body.splitlines() if s.strip() and not s.lstrip().startswith("#")]
    require(len(active)==1)
    rx=r"deb\s+\[(?:arch=amd64(?:,arm64)?\s+)?signed-by="+re.escape(KEY.as_posix())+r"\]\s+"+re.escape(REPO)+r"/?\s+stable\s+main"
    require(re.fullmatch(rx,active[0]))
    require(hashlib.sha256(key.strip()).hexdigest()==SIGNER_SHA256)
def check_route():
    routes=call("ip","-4","route","show","default").splitlines()
    require(len(routes)==1 and routes[0].split()[:5]==["default","via",GATE,"dev","cvmws0"])
    require(IPV6.read_text().strip()=="1")
    require(not call("ip","-6","route","show","default"))
    servers=call("resolvectl","dns","cvmws0").split(":",1)[1].split()
    require(servers==[GATE])
    require(call("systemctl","is-active","cvm-work.service")=="active")
def validate_plan(plan):
    lines=[line.split() for line in plan.splitlines() if line.split() and line.split()[0] in ("Inst","Conf","Remv","Purg")]
    require([l[0] for l in lines]==["Inst","Conf"] and all(l[1].split(":")[0]==APP for l in lines))
    require(re.search(r"(?m)^1 upgraded, 0 newly installed, 0 to remove and [0-9]+ not upgraded\.",plan))
def assert_inactive():
    for comm in PROC.glob("[0-9]*/comm"):
        try: name=comm.read_text(errors="replace").strip().lower()
        except (FileNotFoundError,ProcessLookupError): continue
        require(name not in ("claude","claude-desktop","claude desktop"))
def ensure_package(work,approved=None):
    send("package-check")
    old=installed()
    send("installed",old)
    require(not call("dpkg","--audit"))
    require(shutil.disk_usage("/var").free > 1800*1024*1024)
    send("key-check")
    for file in (KEY,SOURCE,MANIFEST,BACKUP):
        require(trusted_file(file))
    manifest=json.loads(MANIFEST.read_bytes())
    require(manifest.get("package")==APP and sha(BACKUP)==manifest.get("sha256"))
    if approved is not None:
        require(re.fullmatch(VERSION,approved))
        assert_inactive()
    validate_source(SOURCE.read_text(),KEY.read_bytes())
    lists,cache=work/"lists",work/"archives"
    for d in (lists,cache):
        d.mkdir(mode=0o755)
        (d/"partial").mkdir(mode=0o700)
    work.chmod(0o755)
    options=[f"Dir::Etc::sourcelist={SOURCE}","Dir::Etc::sourceparts=-",
        f"Dir::State::lists={lists}",f"Dir::Cache::archives={cache}",
        "Dir::Cache::pkgcache=","Dir::Cache::srcpkgcache=","Acquire::Languages=none",
        "APT::Update::Error-Mode=any","Acquire::Retries=2","Acquire::https::Timeout=35",
        "Acquire::https::Verify-Peer=true","Acquire::https::Verify-Host=true",
        "Acquire::AllowInsecureRepositories=false","Acquire::AllowDowngradeToInsecureRepositories=false",
        "APT::Get::AllowUnauthenticated=false","DPkg::Lock::Timeout=50"]
    flags=[v for opt in options for v in ("-o",opt)]
    send("network-check")
    check_route()
    send("signed-index")
    call("apt-get",*flags,"update",timeout=220)
    send("candidate-check")
    info=call("apt-cache",*flags,"madison",APP)
    entries=[s.strip().split("|") for s in info.splitlines() if REPO in s]
    versions=[ss[1].strip() for ss in entries if len(ss)==3 and ss[0].strip()==APP and
              re.fullmatch(VERSION,ss[1].strip()) and ss[2].strip().split()[0].rstrip("/")==REPO]
    require(versions)
    policy=call("apt-cache",*flags,"policy",APP)
    target=re.search(r"(?m)^\s*Candidate: (\S+)$",policy).group(1)
    require(target in versions)
    def newer(a,b):
        p=subprocess.run(["dpkg","--compare-versions",a,"gt",b],env=ENV,timeout=8)
        require(p.returncode in (0,1))
        return p.returncode==0
    for ver in set(versions):
        require(not newer(ver,target))
    if approved is not None:
        require(target==approved)
    send("candidate",target)
    if target==old:
        return "current",target
    require(newer(target,old))
    package=APP+"="+target
    opts=(*flags,"--only-upgrade","--no-install-recommends","--no-remove")
    send("plan")
    validate_plan(call("apt-get",*opts,"--simulate","install",package))
    meta=call("apt-cache",*flags,"show",package)
    hashes=set(re.findall(r"(?m)^SHA256: ([0-9a-f]{64})$",meta))
    require(len(hashes)==1)
    require(re.search(r"(?m)^Architecture: amd64$",meta))
    require(re.search(r"(?m)^Filename: pool/main/c/claude-desktop/claude-desktop_"+re.escape(target)+r"_amd64\.deb$",meta))
    check_route()
    if approved is None:
        return "available",target
    send("download",target)
    call("apt-get",*opts,"-y","--download-only","install",package,timeout=960)
    send("verify-download")
    deb,=list(cache.glob("*.deb"))
    require(not deb.is_symlink() and sha(deb) in hashes)
    for field,value in (("Package",APP),("Architecture","amd64"),("Version",target)):
        require(call("dpkg-deb","-f",str(deb),field)==value)
    send("pre-install")
    check_route()
    assert_inactive()
    require(installed()==old)
    validate_plan(call("apt-get",*opts,"--simulate","install",package))
    send("install",target)
    # No download during the install. Do not kill dpkg in the middle of a transaction.
    call("apt-get",*opts,"--no-download","-y","install",package,timeout=None)
    send("verify-install")
    require(installed()==target and os.access("/usr/bin/claude-desktop",os.X_OK))
    require(not call("dpkg","--audit"))
    check_route()
    return "updated",target

SCRATCH=Path("/var/tmp")
MARKERS=("cvm-apps-ready","cvm-ws-registered","cvm-session-v4")
STAMP=Path("/var/lib")
JOB=re.compile(r"[0-9a-f]{32}")


def preconditions():
    require(all((STAMP/name).is_file() for name in MARKERS))
    check_route()


def save(job):
    # /run is private to root, cleared on reboot. Never store APT output or account data.
    temp=HOME/(secrets.token_hex(16)+".tmp")
    with temp.open("x", encoding="ascii") as out:
        json.dump(job,out)
        out.flush()
        os.fsync(out.fileno())
    temp.replace(HOME/"status.json")


def read():
    try:
        return json.loads((HOME/"status.json").read_bytes())
    except FileNotFoundError:
        return dict(state="idle",phase="idle",ticket="",target="",installed="")


def report(doc):
    view={k:doc[k] for k in ("state","phase","ticket","installed","target")}
    if doc["state"]=="available" and not 0<=time.monotonic()-doc["checked"]<=900:
        view.update(state="failed",phase="expired")
    return view


def progress(doc):
    # Check only on explicit requests. A transient unit can be collected even when
    # its final result never reached the journal. Do not infer success or retry.
    if time.monotonic()-doc["started"] < 30:
        return report(doc)
    tag=doc["ticket"]
    require(JOB.fullmatch(tag))
    try:
        query=subprocess.run(["systemctl","show","-p","LoadState","-p","ActiveState",
                              "cvm-desktop-"+tag+".service"],env=ENV,timeout=4,
                             stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL,encoding="ascii",errors="replace")
    except (OSError,subprocess.SubprocessError):
        return report(doc)
    if query.returncode or not ({"ActiveState=inactive","ActiveState=failed"} & set(query.stdout.splitlines())):
        return report(doc)
    latest=read()
    if latest["ticket"]==tag and latest["state"] in ("checking","installing"):
        latest.update(state="failed",phase="interrupted")
        save(latest)
    return report(latest)


def handle(op):
    """Only the existing WS serial agent calls this API. No package names or shell input."""
    if op not in ("desktop-check","desktop-state") and not re.fullmatch(r"desktop-install-[a-f0-9]{32}",op):
        raise ValueError("invalid desktop action")
    HOME.mkdir(mode=0o700,exist_ok=True)
    current=read()
    if op in ("desktop-state","desktop-check") and current["state"] in ("checking","installing"):
        return progress(current)
    if op=="desktop-state":
        return report(current)
    if op=="desktop-check":
        record=dict(state="checking",target="",installed="")
    else:
        if (current["state"]!="available" or op!="desktop-install-"+current["ticket"]
                or not 0<=time.monotonic()-current["checked"]<=900
                or not re.fullmatch(VERSION,current["target"])):
            raise ValueError("desktop check expired or mismatch")
        record=dict(state="installing",target=current["target"],installed=current["installed"])
    tag=secrets.token_hex(16)
    record.update(phase="queued",ticket=tag,started=time.monotonic())
    save(record)
    try:
        subprocess.run(["systemd-run","--no-block","--collect","--unit=cvm-desktop-"+tag,
                        "--property=UMask=0077","/usr/bin/python3","-I","-B","/opt/cvm/desktop_update.py",tag],
                       env=ENV,timeout=15,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL,check=True)
    except (OSError,subprocess.SubprocessError):
        # A timeout is not evidence that the OS did not create the transient unit.
        raise ValueError("desktop start not confirmed") from None
    return report(record)


def worker(tag):
    global task, phase
    doc=read()
    require(JOB.fullmatch(tag) and doc["ticket"]==tag and doc["phase"]=="queued")
    require(doc["state"] in ("checking","installing"))
    task=doc
    phase="initial"
    try:
        send("network-check")
        preconditions()
        approval=task["target"] if task["state"]=="installing" else None
        if approval is not None:
            send("version-check")
            require(installed()==task["installed"])
            send("close-app")
            assert_inactive()
        with TemporaryDirectory(prefix="cvm-desktop-",dir=SCRATCH) as folder:
            outcome,target=ensure_package(Path(folder),approval)
        send("readback")
        final=installed()
        if outcome in ("updated","current"):
            require(final==target)
        else:
            require(final==task["installed"])
        task.update(checked=time.monotonic(),state=outcome,phase="complete",installed=final,target=target)
    except Exception:
        task.update(state="failed",phase=phase)
    finally:
        save(task)
        task=None


if __name__=="__main__":
    if sys.platform!="linux" or os.geteuid()!=0 or len(sys.argv)!=2:
        raise SystemExit(2)
    os.umask(0o077)
    worker(sys.argv[1])
