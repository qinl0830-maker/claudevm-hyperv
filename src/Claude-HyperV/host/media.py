import hashlib, io, json, shutil, struct, sys, tarfile, time, uuid
from pathlib import Path
import pycdlib
ROOT=Path(__file__).resolve().parents[1]
M=ROOT/"media"
def hashfile(p,alg="sha256"):
    with p.open("rb") as f:return hashlib.file_digest(f,alg).hexdigest()
def fixed_footer(size):
    sectors=size//512;spt=17;heads=max(4,(sectors//spt+1023)//1024)
    if heads>16 or sectors//spt>=heads*1024:spt=31;heads=16
    if sectors//spt>=heads*1024:spt=63;heads=16
    footer=bytearray(512)
    struct.pack_into(">8sIIQI4sI4sQQHBBII16sB",footer,0,b"conectix",2,0x10000,2**64-1,int(time.time()-946684800),b"cvm ",0x10000,b"Wi2k",size,size,sectors//spt//heads,heads,spt,2,0,uuid.uuid4().bytes,0)
    struct.pack_into(">I",footer,64,(~sum(footer))&0xffffffff)
    return footer

def fixed():
    p=M/"gateway-base.vhd"
    if p.exists():return
    tmp=M/"gateway-base.build"
    with tarfile.open(M/"debian.tar.xz","r|xz") as t,tmp.open("wb") as out:
        m=next(iter(t))
        if m.name!="disk.raw" or not m.isfile():raise ValueError("unexpected Debian archive")
        size=m.size;shutil.copyfileobj(t.extractfile(m),out,1024*1024)
        out.write(fixed_footer(size))
    tmp.replace(p)
def make_iso(path,label,files):
    iso=pycdlib.PyCdlib();iso.new(interchange_level=3,rock_ridge="1.09",joliet=3,vol_ident=label)
    dirs={"":""};streams=[]
    def mk(d):
        if d in dirs:return
        parent,_,leaf=d.rpartition("/");mk(parent)
        dest=dirs[parent]+"/D"+str(len(dirs)).zfill(6);dirs[d]=dest
        iso.add_directory(iso_path=dest,rr_name=leaf,joliet_path="/"+d)
    for i,(name,data) in enumerate(files.items()):
        parent,_,leaf=name.rpartition("/");mk(parent)
        kwargs=dict(iso_path=dirs[parent]+"/F"+str(i).zfill(6)+".;1",rr_name=leaf)
        if len(leaf)<60:kwargs["joliet_path"]="/"+name
        if isinstance(data,Path):iso.add_file(str(data),**kwargs)
        else:
            stream=io.BytesIO(data.encode());streams.append(stream);iso.add_fp(stream,len(stream.getvalue()),**kwargs)
    tmp=path.with_suffix(".building");iso.write(str(tmp));iso.close();tmp.replace(path)
GW_SEED = "gateway-seed-v7.iso"

def gateway_seed():
    files = {
        "user-data": "#cloud-config\nssh_pwauth: false\nssh_deletekeys: false\ndisable_root: true\nusers: []\nruncmd:\n  - [mkdir, -p, /mnt/cvmmedia]\n  - [sh, -ec, 'mountpoint -q /mnt/cvmmedia || mount -o ro /dev/disk/by-label/CIDATA /mnt/cvmmedia']\n  - [/bin/bash, /mnt/cvmmedia/gateway/register.sh]\n",
        "meta-data": "instance-id: claude-hyperv-gw-07\nlocal-hostname: cvm-gw\n",
        "network-config": "version: 2\nethernets: {}\n",
        "mihomo.gz": M/"mihomo.gz",
    }
    for p in (M/"repo").rglob("*"):
        if p.is_file():files[p.relative_to(M).as_posix()]=p
    for p in (ROOT/"gateway").iterdir():
        if p.is_file() and not p.name.startswith("."):files["gateway/"+p.name]=p
    make_iso(M/GW_SEED,"CIDATA",files)

def write_manifest(digests):
    manifest=ROOT/"state/media.json"
    staging=manifest.with_suffix(".json.new")
    staging.write_text(json.dumps(digests,indent=2)+"\n",encoding="utf-8")
    staging.replace(manifest)

def main():
    from ws_media import BASE, SEED, build
    options=sys.argv[1:]
    if options==["--workstation-only"]:
        current=json.loads((ROOT/"state/media.json").read_text())
        retained={f:current[f] for f in ("gateway-base.vhd", GW_SEED)}
        write_manifest({**retained,**build()})
        return
    if options==["--gateway-only"]:
        current=json.loads((ROOT/"state/media.json").read_text())
        retained=current.copy()
        gateway_seed()
        write_manifest({**retained,GW_SEED:hashfile(M/GW_SEED)})
        return
    if options:raise SystemExit("Usage: media.py [--gateway-only|--workstation-only]")
    checks={"mihomo.gz":("sha256","2763f5b414527f7baf6dc57e3f82f3ab561eedf34bfd7c2f2cde1f7e592efe06"),"debian.tar.xz":("sha512","1cf1c4659aab62d84b784151dbe42d43263a183fef0115a39c7658a47e96f8149bbc5447a9d56ca3a9229188668578ed5b0868be4dacd46f7d232d5cbf77f4a3")}
    for f,(alg,digest) in checks.items():
        if hashfile(M/f,alg)!=digest:raise ValueError("integrity: "+f)
    fixed()
    gateway_seed()
    write_manifest({**{f:hashfile(M/f) for f in ("gateway-base.vhd",GW_SEED)},**build()})
if __name__=="__main__":main()
