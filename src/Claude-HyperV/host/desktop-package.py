"""Verify the offline copy through Anthropic's apt signature, index and package digest."""
import hashlib, json, re, subprocess, sys, warnings
from pathlib import Path
import pgpy
from debian.debian_support import Version
ROOT=Path(__file__).resolve().parents[1]
apt=ROOT/"media/claude-apt"
warnings.filterwarnings("ignore",module="pgpy")
key,_=pgpy.PGPKey.from_blob((apt/"key.asc").read_bytes())
sig=pgpy.PGPSignature.from_blob((apt/"Release.gpg").read_bytes())
release=(apt/"Release").read_bytes()
if str(key.fingerprint)!="31DDDE24DDFAB679F42D7BD2BAA929FF1A7ECACE":raise ValueError("unrecognized apt key")
if not key.verify(release,sig):raise ValueError("invalid Anthropic apt signature")
data=(apt/"Packages").read_bytes()
if not re.search(rb"^ "+hashlib.sha256(data).hexdigest().encode()+rb"\s+\d+ main/binary-amd64/Packages$",release,re.M):raise ValueError("invalid index digest")
rows=[dict(l.split(": ",1) for l in row.splitlines() if ": " in l and not l.startswith(" ")) for row in data.decode().split("\n\n")]
p=max((r for r in rows if r.get("Package")=="claude-desktop" and r.get("Architecture")=="amd64"),key=lambda r:Version(r["Version"]))
if not re.fullmatch(r"pool/main/c/claude-desktop/claude-desktop_[\d.]+_amd64.deb",p["Filename"]):raise ValueError("unexpected package filename")
dest=apt/"claude-desktop.deb"
def valid():
    if not dest.exists():return False
    with dest.open("rb") as f:return hashlib.file_digest(f,"sha256").hexdigest()==p["SHA256"]
if not valid():
    if "--offline" in sys.argv:raise ValueError("Missing or invalid Claude Desktop package")
    subprocess.run(["curl.exe","-fsSL","--retry","3","--connect-timeout","15","--max-time","240","https://downloads.claude.ai/claude-desktop/apt/stable/"+p["Filename"],"-o",str(dest)],check=True)
    if not valid():raise ValueError("invalid .deb hash")
meta={"package":p["Package"],"version":p["Version"],"sha256":p["SHA256"],"aptKey":str(key.fingerprint)}
(apt/"verified.json").write_text(json.dumps(meta));print(json.dumps(meta))
