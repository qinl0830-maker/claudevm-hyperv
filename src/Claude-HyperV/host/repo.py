"""Mirror only dependency closure; apt authenticates original InRelease inside Debian."""
import concurrent.futures, hashlib, lzma, re, shutil, subprocess, sys
from pathlib import Path
from debian.deb822 import Packages
ROOT=Path(__file__).resolve().parents[1]
repo=ROOT/"media/repo"
dist=repo/"dists/trixie";index=dist/"main/binary-amd64/Packages.xz"
index.parent.mkdir(parents=True,exist_ok=True)
shutil.copyfile(ROOT/"tmp/InRelease",dist/"InRelease")
shutil.copyfile(ROOT/"tmp/Packages.xz",index)
sha=hashlib.sha256(index.read_bytes()).hexdigest()
if not re.search(r"^ "+sha+r"\s+\d+ main/binary-amd64/Packages.xz$", (dist/"InRelease").read_text(),re.M):
    raise ValueError("Debian index digest mismatch")
all_digest=re.search(r"^ ([0-9a-f]{64})\s+\d+ main/binary-all/Packages.xz$", (dist/"InRelease").read_text(),re.M)
if not all_digest:raise ValueError("Debian architecture-all index digest missing")
all_index=dist/"main/binary-all/Packages.xz"
if not all_index.is_file() or hashlib.sha256(all_index.read_bytes()).hexdigest()!=all_digest[1]:
    if "--offline" in sys.argv:raise ValueError("Missing or invalid binary-all index")
    all_index.parent.mkdir(parents=True,exist_ok=True)
    staging=all_index.with_suffix(".partial")
    subprocess.run(["curl.exe","-fsSL","--retry","2","--max-time","180",
                    "https://deb.debian.org/debian/dists/trixie/main/binary-all/by-hash/SHA256/"+all_digest[1],
                    "-o",str(staging)],check=True)
    if hashlib.sha256(staging.read_bytes()).hexdigest()!=all_digest[1]:raise ValueError("Debian architecture-all index digest mismatch")
    staging.replace(all_index)
entries={};providers={}
with lzma.open(index,"rt",encoding="utf-8") as f:
    for para in f.read().split("\n\n"):
        fields={}
        for line in para.splitlines():
            if ": " in line and not line.startswith(" "):
                k,v=line.split(": ",1)
                if k in ("Package","Provides","Filename","SHA256","Depends","Pre-Depends"):fields[k]=v
        if "Package" not in fields:continue
        name=fields["Package"];entries[name]=fields
        for p in fields.get("Provides","").split(","):
            if p.strip():providers.setdefault(p.strip().split()[0],name)
todo="nftables unbound tcpdump curl ca-certificates".split();seen=set()
while todo:
    name=todo.pop()
    if name in seen:continue
    seen.add(name);f=entries[name]
    for k in ("Depends","Pre-Depends"):
        for group in f.get(k,"").split(","):
            if not group.strip():continue
            choices=[a.strip().split()[0].split(":")[0] for a in group.split("|")]
            for n in choices:
                candidate=n if n in entries else providers.get(n)
                if candidate:
                    todo.append(candidate);break
            else:raise ValueError("unresolved dependency "+group)
def get(n):
    f=entries[n]
    if not re.fullmatch(r"pool/[a-zA-Z0-9+._~/-]+\.deb",f["Filename"]) or ".." in Path(f["Filename"]).parts:
        raise ValueError("invalid package path")
    p=repo/f["Filename"]
    p.parent.mkdir(parents=True,exist_ok=True)
    def valid():return p.exists() and hashlib.sha256(p.read_bytes()).hexdigest()==f["SHA256"]
    if not valid():
        if "--offline" in sys.argv:raise ValueError("Missing or invalid Debian package "+n)
        subprocess.run(["curl.exe","-fsSL","--retry","3","--connect-timeout","15","--max-time","180","https://deb.debian.org/debian/"+f["Filename"],"-o",str(p)],check=True)
        if not valid():raise ValueError("package integrity failure "+n)
with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:list(pool.map(get,sorted(seen)))
print("verified Debian packages",len(seen))
