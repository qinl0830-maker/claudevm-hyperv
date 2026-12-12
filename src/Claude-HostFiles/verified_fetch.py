"""Windows half of the verified tool catalog. No HTTP, DNS, or process launch."""
import base64, io, stat, zipfile
import ctypes
import hashlib
import hmac
import ipaddress
import json
import os
import re
import secrets
import sys
import tempfile
import time
from pathlib import Path

import files as f
import portable_tools as portable

CATALOG = {'fd': {'version': '10.5.2', 'url': 'https://github.com/sharkdp/fd/releases/download/v10.5.2/fd-v10.5.2-x86_64-pc-windows-msvc.zip', 'sha': '7edac75ef96b7e9a01ebb251a21ee86ea365a09adcfb865f1ec3346a906153b6', 'label': '文件搜索 文件查找 文件名检索 按扩展名查找 find fd', 'member': 'fd-v10.5.2-x86_64-pc-windows-msvc/fd.exe'},
           'hyperfine': {'version': '2.0.0', 'url': 'https://github.com/sharkdp/hyperfine/releases/download/v2.0.0/hyperfine-v2.0.0-x86_64-pc-windows-msvc.zip', 'sha': '3dec51acee1060908e67948838d6bc0a7aacde0774acebfa4afb220dcf0bc078', 'label': '命令耗时 性能测试 基准测试 benchmark hyperfine', 'member': 'hyperfine-v2.0.0-x86_64-pc-windows-msvc/hyperfine.exe'},
           'oxipng': {'version': '10.2.1', 'url': 'https://github.com/oxipng/oxipng/releases/download/v10.2.1/oxipng-10.2.1-x86_64-pc-windows-msvc.zip', 'sha': '7e940f83ee46874b73f53031f96a15834cb70b220af27391fb06fe7b4dd798e1', 'label': 'PNG 压缩 PNG优化 无损压缩 图片压缩 图像优化 oxipng', 'member': 'oxipng-10.2.1-x86_64-pc-windows-msvc/oxipng.exe'},
           'dust': {'version': '1.2.8', 'url': 'https://github.com/bootandy/dust/releases/download/v1.2.8/dust-v1.2.8-x86_64-pc-windows-msvc.zip', 'sha': 'adfbdab0765c72e5e3a8c43ae9e92f4076cdb30c6364b68817301fb85fe44ecd', 'label': '磁盘占用 空间统计 目录大小 文件大小 文件夹大小 磁盘空间分析 体积统计 du disk usage dust', 'member': 'dust-v1.2.8-x86_64-pc-windows-msvc/dust.exe'},
           'jpegoptim': {'version': '1.5.6', 'url': 'https://github.com/tjko/jpegoptim/releases/download/v1.5.6/jpegoptim-1.5.6-x64-windows.zip', 'sha': 'db2d8caee88f2665b772c4591cba223b8b729500b88266dc06d4bf79d28fe11a', 'label': 'JPEG JPG 压缩 JPEG优化 无损压缩 图片压缩 图像优化 jpegoptim', 'member': 'jpegoptim.exe'},
           'jq': {'version': '1.8.2', 'url': 'https://github.com/jqlang/jq/releases/download/jq-1.8.2/jq-windows-amd64.exe', 'sha': 'a6fc67fedaf9128a3309a1e2ebb8b986aeccf70122ee46d2cb4849e423f0c627', 'label': 'JSON 查询与解析 jq', 'member': None}}
LIMIT = 2 * 1024**2
_session = None


def watch(pid):
    # Read only. Never acquire or change the desktop watch mutex.
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.OpenMutexW.restype = ctypes.c_void_p
    handle = k.OpenMutexW(0x100000, False, "Local\\ClaudeHyperVNetworkWatch-" + str(pid))
    if not handle:
        raise ValueError("原有网络监控未运行，已停止。")
    k.CloseHandle(ctypes.c_void_p(handle))
    root = f.VM
    log = f.policy.local(root / "logs/network-watch.log").read_text("utf8").splitlines()[-1]
    if not log.endswith(" healthy"):
        raise ValueError("原有监控未确认正常，已停止。")
    active = f.policy.local(root / "state/active.txt").read_text("utf-8-sig").strip()
    if not re.fullmatch("[A-Za-z0-9_-]{1,42}", active):
        raise ValueError("未找到已验证的配置。")
    data = f.policy.local(root / "profiles" / (active + ".json")).read_bytes()
    ip = ipaddress.IPv4Address(json.loads(data)["expectedIPv4"])
    if not ip.is_global or ip.is_multicast:
        raise ValueError("缺少静态出口。")
    return (log, active, hashlib.sha256(data).digest()), str(ip)


def _context():
    if len(sys.argv) != 3 or sys.argv[1] != "--workbench":
        raise ValueError("仅支持从原桌面入口启动的工作机。")
    try:
        return watch(os.getppid())
    except Exception:
        raise ValueError("监控状态或出口配置无法确认。已停止，不使用 Windows 直连。") from None


def _validate(s):
    identity, ip = _context()
    if s["identity"] != identity or time.monotonic() >= s["expires"]:
        raise ValueError("会话已失效或线路状态发生变化。")
    return ip


def _proof(ticket, ip, name):
    key = (f.BASE / "pair.bin").read_bytes()
    return hmac.digest(key, (name + "-v1/" + ticket + "/" + ip).encode("ascii"), "sha256").hex()


def _unpack(pkg, data):
    if len(data)>LIMIT or hashlib.sha256(data).hexdigest()!=pkg["sha"]:
        raise ValueError("发布包摘要不匹配。")
    if not pkg["member"]:
        binary=data
    else:
        # Read one exact member into memory. Never extract paths supplied by the archive.
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                entries=[i for i in archive.infolist() if i.filename==pkg["member"]]
                if len(entries)!=1:
                    raise ValueError("未找到唯一的指定工具。")
                entry=entries[0]
                if entry.file_size>16*1024**2 or entry.flag_bits&1 or stat.S_ISLNK(entry.external_attr>>16):
                    raise ValueError("工具条目不符合要求。")
                binary=archive.read(entry)
        except (zipfile.BadZipFile,RuntimeError,NotImplementedError):
            raise ValueError("工具压缩包无效。") from None
    if not binary.startswith(b"MZ"):
        raise ValueError("工具格式不正确。")
    return binary


def _new_file(dest,data,current):
    tmp=None
    try:
        with tempfile.NamedTemporaryFile(dir=f.policy.local(current["tools"].parent),prefix=".verified-",delete=False) as out:
            tmp=Path(out.name)
            out.write(data)
            out.flush()
            os.fsync(out.fileno())
        with tmp.open("rb") as stream:
            if hashlib.file_digest(stream,"sha256").digest()!=hashlib.sha256(data).digest():
                raise ValueError("落盘校验失败。")
        _validate(current)
        os.rename(tmp,f.policy.local(dest))  # Windows refuses replacement.
        tmp=None
    finally:
        if tmp:tmp.unlink(missing_ok=True)


def _archive(tools,pkg):
    return f.policy.local(tools.parent/("verified-"+pkg["sha"]+".zip"))


def _cached(tools,pkg):
    path=_archive(tools,pkg)
    portable._check_file(path)
    if path.stat().st_size>LIMIT:raise ValueError("缓存文件过大。")
    return _unpack(pkg,path.read_bytes())


def serve(action,project,command,tools):
    global _session
    if not isinstance(command,str) or not isinstance(project,str) or not project:
        raise ValueError("Invalid tool request.")
    tools=f.policy.local(tools)
    portable._plain(tools)
    if action=="pkg_begin":
        if command not in CATALOG:
            raise ValueError("工具未列入可下载清单，不接受自定义地址。")
        pkg=CATALOG[command]
        dest=f.policy.local(tools/(command+".exe"))
        if os.path.lexists(dest):
            portable._check_file(dest)
            expected=hashlib.sha256(_cached(tools,pkg)).hexdigest() if pkg["member"] else pkg["sha"]
            with dest.open("rb") as fobj:
                if hashlib.file_digest(fobj,"sha256").hexdigest()!=expected:
                    raise ValueError("同名文件校验失败，已保留原件。")
            return dict(reused=True,tool=dest.name,version=pkg["version"],sha256=expected,downloaded=False)
        identity,_=_context()
        nonce=secrets.token_hex(16)
        _session=dict(project=project,identity=identity,ticket=nonce,expires=time.monotonic()+90,step=0,tool=command,tools=tools)
        return dict(ticket=nonce,package_sha256=pkg["sha"])
    s=_session
    ticket,_,payload=command.partition(" ")
    if not s or project!=s["project"] or tools!=s["tools"] or not re.fullmatch("[a-f0-9]{32}",ticket) or not hmac.compare_digest(ticket,s["ticket"]):
        raise ValueError("下载请求已过期。")
    _session=None
    ip=_validate(s)
    name=s["tool"]
    pkg=CATALOG[name]
    if action=="pkg_check" and s["step"]<2:
        if not re.fullmatch("[a-f0-9]{64}",payload) or not hmac.compare_digest(_proof(ticket,ip,name),payload):
            raise ValueError("出口核对失败，已拒绝下载或写入。")
        s["step"]+=1
        _session=s
        return dict(checked=s["step"])
    if action!="pkg_commit" or s["step"]!=2 or len(payload)>2800000:
        raise ValueError("下载顺序或大小不匹配。")
    data=base64.b64decode(payload,validate=True)
    binary=_unpack(pkg,data)
    if pkg["member"]:
        archive=_archive(tools,pkg)
        if not os.path.lexists(archive):
            _new_file(archive,data,s)
        if _cached(tools,pkg)!=binary:
            raise ValueError("缓存内容不匹配。")
    dest=f.policy.local(tools/(name+".exe"))
    _new_file(dest,binary,s)
    return dict(tool=dest.name,version=pkg["version"],sha256=hashlib.sha256(binary).hexdigest(),
                package_sha256=pkg["sha"],installed=True,executed=False,source=pkg["url"].split("/releases/")[0],
                checks="工作机下载前后均核对双出口观测值和原有监控。",bytes=len(binary))

