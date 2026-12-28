from pathlib import Path
import base64, hashlib, json, os, re, secrets, socket, subprocess, zlib
from control import cmd, serve

def exchange(token, path):
    if not re.fullmatch("[a-f0-9]{32}",token):raise ValueError("invalid transfer id")
    src=path/("host-"+token+".bin");dst=path/("guest-"+token+".bin")
    data=src.read_bytes()
    with dst.open("xb") as f:f.write(secrets.token_bytes(16384))
    return {"hostHash":hashlib.sha256(data).hexdigest(),"guestHash":hashlib.sha256(dst.read_bytes()).hexdigest()}

def apt_progress():
    """The last thing apt has said about itself: loading or installing, how much of it, and which file of how many."""
    try:
        with open(Path("/run/cvm-ws-apt-status"),"rb") as f:
            f.seek(max(0,f.seek(0,2)-4096));rows=f.read().decode("utf-8","replace").splitlines()
    except OSError:return None
    for row in reversed(rows):
        m=re.fullmatch(r"(dl|pm)status:.*?:([0-9]{1,3})(?:\.[0-9]+)?:(.*)",row)
        if m and int(m[2])<=100:
            result={"kind":"download" if m[1]=="dl" else "install","percent":int(m[2])}
            files=re.search(r"\b([0-9]{1,5}) of ([0-9]{1,5})\b",m[3]) if m[1]=="dl" else None
            if files and 1<=int(files[1])<=int(files[2]):result.update(item=int(files[1]),total=int(files[2]))
            return result
    return None

PAIRING={"of":None}

def pair(q):
    """The setup file that connects Claude here with the PC. The owner used to start it by hand in the desktop.

    It comes in parts over the private line of this machine and stays in memory. It runs as the desktop user, never as root.
    The answer says which part is missing, so the PC can repeat one or begin again. The parts are many and short, because the
    serial port loses what comes too fast. Together they may be as long as before, 1 MiB."""
    part,count,whole,data=q["part"],q["count"],q["sha256"],q["data"]
    if type(part) is not int or type(count) is not int or not 0<=part<count<=2048 or not re.fullmatch("[0-9a-f]{64}",whole) or not re.fullmatch("[A-Za-z0-9+/=]{1,16384}",data):
        raise ValueError("pairing format rejected")
    if PAIRING["of"]!=(whole,count):PAIRING.update(of=(whole,count),parts={},done=False)
    if PAIRING["done"]:return {"paired":True} # only the answer was lost
    parts=PAIRING["parts"]
    # A line that lost some characters can still be read as a request. This part is asked for again, not the whole file later.
    if zlib.crc32(data.encode())==q.get("check",zlib.crc32(data.encode())):parts[part]=data
    if sum(map(len,parts.values()))>1048576:PAIRING["of"]=None;raise ValueError("pairing format rejected")
    missing=[n for n in range(count) if n not in parts]
    if missing:return {"paired":False,"next":missing[0]}
    PAIRING["parts"]={}
    try:
        packed=zlib.decompressobj();program=packed.decompress(base64.b64decode("".join(parts[n] for n in range(count)),validate=True),4194304)
        if not packed.eof or hashlib.sha256(program).hexdigest()!=whole:raise ValueError()
    except (ValueError,zlib.error):return {"paired":False,"next":0}
    done=subprocess.run(["runuser","-u","claude","--","env","-i","HOME=/home/claude","LANG=C.UTF-8","PATH=/usr/bin:/bin","/usr/bin/python3","-I","-B","-","--first"],
                        input=program,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=60,cwd="/")
    if done.returncode:raise ValueError("pairing rc=%d"%done.returncode)
    PAIRING["done"]=True
    return {"paired":True}

def fresh_keyring(pw):
    """The keyring of the desktop user opens with the login, so it is locked with the same word. Another word would leave it shut,
    and every program would ask for the old one. So it is set aside, and the next login makes a new one. Claude asks for its
    sign-in once more then. Nothing is deleted. The first setup finds none yet."""
    try:
        import crypt
        row=next(line for line in Path("/etc/shadow").read_text().splitlines() if line.startswith("claude:")).split(":")[1]
        if row.startswith("$") and crypt.crypt(pw,row)==row:return
    except Exception:pass # cannot be compared: treat it as another one
    code="""import os,time
from pathlib import Path
old=Path('/home/claude/.local/share/keyrings/login.keyring')
if old.is_file() and not old.is_symlink():old.rename(old.with_name('login.keyring.before-'+time.strftime('%Y%m%d-%H%M%S')))
"""
    cmd("runuser","-u","claude","--","/usr/bin/python3","-I","-B","-c",code,check=False)

def handle(q):
    op=q["op"]
    if op=="pair":return pair(q)
    if isinstance(op,str) and op.startswith("desktop-"):
        import desktop_update
        return desktop_update.handle(op)
    if op=="unmount":
        dev=Path("/dev/disk/by-label/CVMFILES")
        if dev.exists():
            cmd("sync")
            for target in cmd("findmnt","-rn","-S",str(dev.resolve()),"-o","TARGET",check=False).splitlines():
                cmd("umount",target)
        return {"safe":True}
    if op=="ping":
        log=Path("/run/cvm-ws-boot-stages")
        phases=log.read_text().splitlines() if log.exists() else []
        return {"role":"workstation","wsRevision":1,"bootStages":[p for p in phases[-8:] if p in ("ws-cloud-init","ws-media","ws-agent")]}
    if op=="resume-apps":
        registered=Path("/var/lib/cvm-ws-registered").exists()
        unit="cvm-apps.service" if registered else "cvm-ws-bootstrap.service"
        if not Path("/var/lib/cvm-apps-ready").exists():
            state=cmd("systemctl","show","-p","ActiveState","--value",unit)
            if state in ("failed","inactive"):
                if state=="failed":cmd("systemctl","reset-failed",unit)
                cmd("systemctl","start","--no-block",unit)
        return {"ok":True}
    if op=="inspect":
        ready=Path("/var/lib/cvm-apps-ready").is_file()
        record=Path("/var/lib/cvm-ws-stage")
        phase=record.read_text().strip() if record.exists() else "ws-agent"
        if not re.fullmatch(r"(?:FAILED-)?ws-[a-z-]+(?:-line-[0-9]+-rc-[0-9]+)?",phase):phase="unknown"
        unit="cvm-apps" if Path("/var/lib/cvm-ws-registered").exists() else "cvm-ws-bootstrap"
        state=cmd("systemctl","show","-p","ActiveState","--value",unit)
        # The packages are complete, the login and the folders of the desktop are still being set up.
        if state=="activating" and Path("/run/cvm-first-desktop").exists():ready=False
        result={"ready":ready,"stage":phase,"unit":unit,"state":state,"desktop":Path("/var/lib/cvm-first-desktop").is_file()}
        now=None if ready else apt_progress()
        if now:result["progress"]=now
        try:result["stock"]=json.loads(Path("/var/lib/cvm-ws-packages").read_text())
        except (OSError,ValueError):pass # nothing came on the disc, or it has not been looked at yet
        if ready:
            result.update(packages=cmd("dpkg-query","-W","-f=${binary:Package}=${Version}\n","claude-desktop","fcitx5","cinnamon","nemo","firefox","xrdp"),route=cmd("ip","-4","route"),doh=json.loads(Path("/etc/firefox/policies/policies.json").read_text()),xrdp=cmd("systemctl","is-active","xrdp",check=False))
        return result
    if op=="password":
        pw=q["password"]
        if len(pw)<8 or any(c in pw for c in "\r\n:\x00"):raise ValueError("password format rejected")
        fresh_keyring(pw)
        cmd("chpasswd",data="claude:"+pw+"\n");return {"updated":True}
    if op=="dns":
        name=q["value"]
        if len(name)>250 or not re.fullmatch("[a-zA-Z0-9.-]+",name):raise ValueError("invalid DNS name")
        try:r=socket.gethostbyname(name)
        except OSError:r="unresolved"
        return {"address":r}
    if op=="public":
        # Preserve both independent observations, even when TCP is filtered.
        from concurrent.futures import ThreadPoolExecutor
        def direct():
            try:
                with socket.create_connection(("1.1.1.1",443),3):return True
            except OSError:return False
        with ThreadPoolExecutor(max_workers=1) as pool:
            raw=pool.submit(direct)
            v=cmd("curl","-q","--noproxy","*","-4fsS","--max-time","8","https://api.ipify.org",check=False)
        return {"ipv4":v,"tcp":raw.result()}
    if op=="transfer":
        token=q["value"]
        if not re.fullmatch("[0-9a-f]{32}",token):raise ValueError("invalid transfer id")
        dev=Path("/dev/disk/by-label/CVMFILES")
        if dev.exists():
            target=Path("/run/cvm-files");target.mkdir(exist_ok=True)
            cmd("mount","-o","nosuid,nodev,noexec",str(dev),str(target))
            try:return exchange(token,target)
            finally:cmd("umount",str(target))
        code="""from work import exchange
from pathlib import Path
import json,sys
for p in Path('/home/claude/thinclient_drives').glob('*'):
 if (p/('host-'+sys.argv[1]+'.bin')).is_file():
  print(json.dumps(exchange(sys.argv[1],p)));break
else:raise SystemExit(1)
"""
        return json.loads(cmd("runuser","-u","claude","--","env","PYTHONPATH=/opt/cvm","python3","-B","-c",code,token))
    raise ValueError("unknown operation")
if __name__=="__main__":serve(handle)
