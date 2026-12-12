from pathlib import Path
import hashlib, json, os, re, secrets, socket, subprocess
from control import cmd, serve

def exchange(token, path):
    if not re.fullmatch("[a-f0-9]{32}",token):raise ValueError("invalid transfer id")
    src=path/("host-"+token+".bin");dst=path/("guest-"+token+".bin")
    data=src.read_bytes()
    with dst.open("xb") as f:f.write(secrets.token_bytes(16384))
    return {"hostHash":hashlib.sha256(data).hexdigest(),"guestHash":hashlib.sha256(dst.read_bytes()).hexdigest()}

def handle(q):
    op=q["op"]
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
        result={"ready":ready,"stage":phase,"unit":unit,"state":state}
        if ready:
            result.update(packages=cmd("dpkg-query","-W","-f=${binary:Package}=${Version}\n","claude-desktop","fcitx5","cinnamon","nemo","firefox","xrdp"),route=cmd("ip","-4","route"),doh=json.loads(Path("/etc/firefox/policies/policies.json").read_text()),xrdp=cmd("systemctl","is-active","xrdp",check=False))
        return result
    if op=="password":
        pw=q["password"]
        if len(pw)<8 or any(c in pw for c in "\r\n:\x00"):raise ValueError("password format rejected")
        cmd("chpasswd",data="claude:"+pw+"\n");return {"updated":True}
    if op=="dns":
        name=q["value"]
        if len(name)>250 or not re.fullmatch("[a-zA-Z0-9.-]+",name):raise ValueError("invalid DNS name")
        try:r=socket.gethostbyname(name)
        except OSError:r="unresolved"
        return {"address":r}
    if op=="public":
        v=cmd("curl","-q","--noproxy","*","-4fsS","--max-time","8","https://api.ipify.org",check=False)
        # Literal address tests direct TCP as well as DNS-dependent HTTPS.
        try:
            with socket.create_connection(("1.1.1.1",443),3):direct=True
        except OSError:direct=False
        return {"ipv4":v,"tcp":direct}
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
