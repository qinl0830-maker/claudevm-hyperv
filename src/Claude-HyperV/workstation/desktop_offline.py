"""Explicit local maintenance of a disconnected workstation copy, never a serial action.

Run the reviewed scripts and the pinned archive from the same read-only repair disc.
Keep the powered-off original disk until the updated child disk has passed verification.
"""
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import hashlib
import importlib.util
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile


def need(condition):
    if not condition:
        raise ValueError("maintenance precondition")


def version(text):
    need(re.fullmatch(r"[0-9]{1,10}\.[0-9]{1,10}\.[0-9]{1,10}",text))
    return tuple(map(int,text.split(".")))


def single(body,key):
    values=re.findall(r"^"+re.escape(key)+r": ([^\r\n]+)$",body,re.M)
    need(len(values)==1)
    return values[0]


def candidate(release,index,deb,now):
    """Call only after gpgv checks the original bytes using the project's pinned signer."""
    text=release.decode("ascii")
    need(single(text,"Origin")=="Anthropic" and single(text,"Suite")==single(text,"Codename")=="stable")
    need(parsedate_to_datetime(single(text,"Date"))<=now<parsedate_to_datetime(single(text,"Valid-Until")))
    section,=re.findall(r"(?m)^SHA256:\n((?: [^\n]+\n?)+)",text)
    entry,=[x.split() for x in section.splitlines() if x.split()[-1]=="main/binary-amd64/Packages"]
    need(entry==[hashlib.sha256(index).hexdigest(),str(len(index)),"main/binary-amd64/Packages"])
    rows={}
    for row in index.decode("utf8").strip().split("\n\n"):
        need(single(row,"Package")=="claude-desktop" and single(row,"Architecture")=="amd64")
        v=single(row,"Version")
        need(version(v) not in rows)
        rows[version(v)]=(v,row)
    need(rows)
    target,body=rows[max(rows)]
    need(single(body,"Filename")==f"pool/main/c/claude-desktop/claude-desktop_{target}_amd64.deb")
    need(deb.stat().st_size==int(single(body,"Size")))
    with deb.open("rb") as f:
        need(hashlib.file_digest(f,"sha256").hexdigest()==single(body,"SHA256"))
    return target


def verify(u,media):
    key=media/"key.asc"
    need(hashlib.sha256(key.read_bytes().strip()).hexdigest()==u.SIGNER_SHA256)
    with tempfile.TemporaryDirectory(dir="/var/tmp" if os.name=="posix" else None) as directory:
        ring=str(Path(directory)/"publisher.gpg")
        u.call("gpg","--no-options","--batch","--homedir",directory,"--dearmor","-o",ring,str(key))
        u.call("gpgv","--homedir",directory,"--keyring",ring,str(media/"Release.gpg"),str(media/"Release"))
    deb=media/"claude-desktop.deb"
    target=candidate((media/"Release").read_bytes(),(media/"Packages").read_bytes(),deb,datetime.now(timezone.utc))
    for field,value in (("Package",u.APP),("Architecture","amd64"),("Version",target)):
        need(u.call("dpkg-deb","-f",str(deb),field)==value)
    return target


def quiet(u,names):
    need(set(names)=={"lo"})
    u.assert_inactive()


def allowed(old,target,approval):
    need(version(old)<=version(target))
    need(approval is None or approval==target)
    return old!=target and approval is not None


def main(args):
    need(args==["--check"] or len(args)==2 and args[0]=="--install" and version(args[1]))
    need(sys.flags.isolated and os.geteuid()==0)
    here=Path(__file__).resolve().parent
    media=here.parent/"media/claude-apt"
    files=[here/"desktop_update.py",Path(__file__).resolve()]+[
        media/name for name in ("key.asc","Release","Release.gpg","Packages","claude-desktop.deb")]
    for p in files:
        need(p==p.resolve(strict=True) and p.is_file() and p.stat().st_uid==0)
        need(os.statvfs(p).f_flag & os.ST_RDONLY)
    spec=importlib.util.spec_from_file_location("desktop_update",files[0])
    u=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(u)
    def stopped():
        quiet(u,os.listdir("/sys/class/net"))
        need(not u.call("dpkg","--audit"))
    stopped()
    old=u.installed()
    target=verify(u,media)
    proceed=allowed(old,target,None if args==["--check"] else args[1])
    if old==target:
        need(os.access("/usr/bin/claude-desktop",os.X_OK) and not u.call("dpkg","--verify",u.APP,timeout=180))
        print("CURRENT",old)
        return
    need(shutil.disk_usage("/var").free>1800*1024*1024)
    package=str(media/"claude-desktop.deb")
    options=["-o","Dir::Etc::sourcelist=/dev/null","-o","Dir::Etc::sourceparts=-",
             "--only-upgrade","--no-remove","--no-install-recommends"]
    u.validate_plan(u.call("apt-get",*options,"--simulate","install",package,timeout=120))
    print("VERIFIED",old,target,flush=True)
    if not proceed:return
    stopped()
    need(u.installed()==old)
    # One local, signed package only. No resolver, service restart request or fallback download.
    u.call("dpkg","--install",package,timeout=None)
    stopped()
    need(u.installed()==target and os.access("/usr/bin/claude-desktop",os.X_OK))
    need(not u.call("dpkg","--verify",u.APP,timeout=180))
    print("UPDATED",old,target)


if __name__=="__main__":
    try:
        main(sys.argv[1:])
    except Exception:
        sys.exit("Unverified state. Do not switch disks. Keep the powered-off original.")
