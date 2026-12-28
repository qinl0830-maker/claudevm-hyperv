"""Build only the workstation media from Canonical's signed generic Noble image."""
import json
import re
import shutil
import struct
import sys
import uuid
import warnings
from pathlib import Path

import pgpy
import yaml

ROOT=Path(__file__).resolve().parents[1]
M=ROOT/"media"
sys.path.insert(0,str(ROOT/"tools/bootstrap-reader"))
from dissect.hypervisor.disk.qcow2 import QCow2
from dissect.hypervisor.disk.c_vhdx import FILE_PARAMETERS_GUID, c_vhdx
from dissect.hypervisor.disk.vhdx import VHDX
from dissect.extfs import ExtFS
from dissect.util.hash.crc32c import crc32c
from dissect.util.stream import RangeStream

UBUNTU_FP="D2EB44626FDDC30B513D5BB71A5D6C4C7DB87C81"
MOZILLA_FP="35BAA0B33E9EB396F59CA838C0BA5CE6DC6315A3"
BASE="ws-noble-base.vhd"
SEED="ws-noble-seed.iso"

def signed_source():
    from media import hashfile
    warnings.filterwarnings("ignore",module="pgpy")
    key,_=pgpy.PGPKey.from_blob((M/"ubuntu-cloud-signing.asc").read_bytes())
    sums=(M/"ubuntu-sums").read_bytes()
    sig=pgpy.PGPSignature.from_blob((M/"ubuntu-sums.gpg").read_bytes())
    if str(key.fingerprint)!=UBUNTU_FP or not key.verify(sums,sig):raise ValueError("Ubuntu manifest signature")
    digest=re.findall(rb"^([0-9a-f]{64}) +\*?ubuntu-24\.04-server-cloudimg-amd64\.img$",sums,re.M)
    if len(digest)!=1 or hashfile(M/"ws-ubuntu-noble.img")!=digest[0].decode():raise ValueError("Ubuntu image integrity")
    return digest[0].decode()

def boot_evidence(disk):
    disk.seek(512);h=disk.read(512)
    if h[:8]!=b"EFI PART":raise ValueError("Ubuntu image has no GPT")
    lba,count,size=struct.unpack_from("<QII",h,72)
    if not 0<count<=1024 or size!=128:raise ValueError("invalid Ubuntu GPT")
    disk.seek(lba*512);entries=disk.read(count*size)
    result={}
    for i in range(count):
        part=entries[i*size:(i+1)*size];kind=str(uuid.UUID(bytes_le=part[:16]))
        a,b=struct.unpack_from("<QQ",part,32)
        if kind=="c12a7328-f81f-11d2-ba4b-00a0c93ec93b":
            disk.seek(a*512);esp=disk.read((b-a+1)*512)
            result["efiFallback"]=b"BOOTX64 EFI" in esp
        if kind=="0fc63daf-8483-4772-8e79-3d69d8477de4":
            fs=ExtFS(RangeStream(disk,a*512,(b-a+1)*512))
            result["noCloud"]=b"NoCloud" in fs.get("/etc/cloud/cloud.cfg.d/90_dpkg.cfg").open().read()
            result["serialDefault"]=b"console=ttyS0" in fs.get("/etc/default/grub.d/50-cloudimg-settings.cfg").open().read()
            result["noble"]=b"VERSION_CODENAME=noble" in fs.get("/usr/lib/os-release").open().read()
        if kind=="bc13c2ff-59e6-4262-a352-b275fd6f7172":
            fs=ExtFS(RangeStream(disk,a*512,(b-a+1)*512))
            files={x.filename for x in fs.get("/").iterdir()}
            pairs=[n[8:] for n in files if n.startswith("vmlinuz-") and "initrd.img-"+n[8:] in files]
            result["bootKernelAndInitrd"]=bool(pairs)
            # Noble stores pre-compressed kernel modules in an uncompressed newc archive.
            for version in pairs:
                initrd=fs.get("/initrd.img-"+version).open().read()
                if all(b"/"+name+b".ko.zst\0" in initrd for name in (b"hv_vmbus",b"hv_storvsc",b"hv_netvsc",b"scsi_transport_fc")):
                    result["hypervBusStorageNetworkInInitrd"]=True
                    break
    if len(result)!=6 or not all(result.values()):raise ValueError("Incomplete Ubuntu EFI/cloud-init boot chain: "+str(result))
    return result

def legacy_blank(path):
    target=ROOT/"vm/WS/system.vhdx"
    if Path(path).resolve()!=target:raise ValueError("unexpected legacy workstation disk")
    with target.open("rb") as f:
        # Dissect does not replay the VHDX log. Check the active header before reading the BAT.
        headers = []
        for offset in (65536, 131072):
            f.seek(offset)
            header = f.read(4096)
            if (len(header) != 4096 or header[:4] != b"head" or
                    crc32c(header[:4] + bytes(4) + header[8:]) != int.from_bytes(header[4:8], "little")):
                raise ValueError("legacy WS VHDX header integrity check failed")
            headers.append((int.from_bytes(header[8:16], "little"), header[48:64]))
        if headers[0][0] == headers[1][0] or any(max(headers)[1]):
            raise ValueError("legacy WS VHDX has ambiguous headers or requires log replay")

        size = f.seek(0, 2)
        # An anonymous stream prevents the reader from opening any referenced parent file.
        v = VHDX(RangeStream(f, 0, size))
        if v.has_parent or v.metadata.get(FILE_PARAMETERS_GUID).leave_block_allocated or v.size != 48 * 1024**3:
            raise ValueError("legacy WS disk must be a standalone dynamic 48 GiB disk")
        count = (v.size + v.block_size - 1) // v.block_size
        zero_blocks = 0
        for i in range(count):
            entry = v.bat.pb(i)
            if (entry.state not in (c_vhdx.PAYLOAD_BLOCK_NOT_PRESENT, c_vhdx.PAYLOAD_BLOCK_ZERO)
                    or entry.file_offset_mb or entry.reserved):
                raise ValueError(f"legacy WS payload block {i} has state {entry.state} or unexpected BAT fields")
            zero_blocks += entry.state == c_vhdx.PAYLOAD_BLOCK_ZERO
        return {"virtualBytes": v.size, "fileBytes": size, "totalPayloadBlocks": count,
                "allocatedPayloadBlocks": 0, "absentPayloadBlocks": count - zero_blocks,
                "zeroPayloadBlocks": zero_blocks}

def seed_files():
    w=ROOT/"workstation"
    cloud=yaml.safe_load((w/"cloud-config.yaml").read_text("utf-8"))
    network=yaml.safe_load((w/"network-config.yaml").read_text("utf-8"))
    files={"meta-data":"instance-id: cvm-ws-noble-01\nlocal-hostname: cvm-work\n",
           "user-data":"#cloud-config\n"+yaml.safe_dump(cloud,sort_keys=False),
           "network-config":yaml.safe_dump(network,sort_keys=False),"control.py":ROOT/"gateway/control.py"}
    for n in ("bootstrap.sh","session-guard.sh","install-apps.sh","first-desktop.sh","first_packages.py","first_look.py","picker_portal.py","portal_install.py","work.py","cvm-work.service","cvm-apps.service","cvm-ws-bootstrap.service"):
        files[n]=w/n
    # Pin the updater to the exact deployment network. Do not generate or change network settings.
    link=network["ethernets"]["cvmws0"]
    gateway=link["routes"][0]["via"]
    import ipaddress
    if not ipaddress.IPv4Address(gateway).is_private or link["nameservers"]["addresses"]!=[gateway]:
        raise ValueError("unexpected workstation network")
    update=(w/"desktop_update.py").read_text("utf-8")
    if update.count("__GATE_ADDR__")!=1:
        raise ValueError("missing update policy reference")
    files["desktop_update.py"]=update.replace("__GATE_ADDR__",gateway)
    compile(files["desktop_update.py"],"desktop_update.py","exec")
    for n in ("key.asc","claude-desktop.deb","verified.json"):files[n]=M/"claude-apt"/n
    moz,_=pgpy.PGPKey.from_blob((M/"mozilla-desktop-signing.asc").read_bytes())
    if str(moz.fingerprint)!=MOZILLA_FP:raise ValueError("Mozilla apt key fingerprint")
    files["mozilla.asc"]=M/"mozilla-desktop-signing.asc"
    files.update(desktop_files())
    # The desktop packages, compared here with the signed lists. The workstation does it again with the lists of its own day.
    from ws_packages import check,file_name
    store=M/"ws-packages"
    for row in check(store):files["packages/"+file_name(row)]=store/"files"/file_name(row)
    return files

def desktop_files():
    """What the session disc and the transfer disc would set up later, each with a restart. Their own commands and files, unchanged."""
    from bloom_media import contents
    from session_media import files as session
    transfer=contents(True);steps=yaml.safe_load(transfer["user-data"])["bootcmd"]
    if [step[:-1] for step in steps]!=[["sh","-ec"]]*2:raise ValueError("unexpected steps of the transfer disc")
    files={name:step[2]+"\n" for name,step in zip(("first-theme.sh","first-folders.sh"),steps)}
    for source,names in ((session(),("repair-session.sh","session_io.py","exfat-fuse.deb","cvm-xrdp-desktop","desktop-home.py")),
                         (transfer,("cvm-background.svg","desktop_clipboard.py"))):
        for name in names:files[name]=source[name]
    return files

def build():
    from media import fixed_footer,hashfile,make_iso
    source=signed_source()
    target=M/BASE
    with (M/"ws-ubuntu-noble.img").open("rb") as f:
        disk=QCow2(f).open()
        evidence=boot_evidence(disk)
        disk.seek(0);tmp=target.with_suffix(".building")
        with tmp.open("wb") as out:
            shutil.copyfileobj(disk,out,1024*1024)
            if out.tell()!=disk.size:raise ValueError("incomplete Ubuntu root disk")
            out.write(fixed_footer(disk.size))
        tmp.replace(target)
    make_iso(M/SEED,"CIDATA",seed_files())
    hashes={name:hashfile(M/name) for name in (BASE,SEED)}
    report={"source":"https://cloud-images.ubuntu.com/releases/noble/release/ubuntu-24.04-server-cloudimg-amd64.img",
            "sourceSHA256":source,"signingKey":UBUNTU_FP,"virtualBytes":disk.size,"boot":evidence,"media":hashes}
    (ROOT/"logs/ws-noble-image.json").write_text(json.dumps(report,indent=2)+"\n",encoding="utf8")
    return hashes

if __name__=="__main__" and sys.argv[1:2]==["--verify-blank"]:
    try:print(json.dumps(legacy_blank(sys.argv[2])))
    except Exception as exc:sys.exit(str(exc))
