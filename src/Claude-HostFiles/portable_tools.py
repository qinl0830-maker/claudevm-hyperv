"""Only publish pinned single-file tools to the read-only sandbox tool folder."""
import hashlib
import os
from pathlib import Path
import re
import tempfile
from dataclasses import dataclass


@dataclass(frozen=True)
class Tool:
    label: str
    version: str
    source: str
    sha256: str


LIBRARY = Path(__file__).resolve().parent / "project-shell" / "离线工具库"
# Refuse reparse points, offline files, and cloud placeholders that could trigger a download.
_UNSAFE = 0x400 | 0x1000 | 0x40000 | 0x400000


def _plain(path):
    for component in (*reversed(path.parents), path):
        if component.lstat().st_file_attributes & _UNSAFE:
            raise ValueError("只允许离线、本机、非链接的工具文件。")


def _catalog():
    entries = {}
    try:
        _plain(LIBRARY)
        if not LIBRARY.is_dir():
            return entries
        for pin in LIBRARY.glob("*.exe.sha256"):
            if len(entries) >= 100:
                break
            try:
                if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,39}\.exe\.sha256", pin.name):
                    continue
                exe = pin.with_suffix("")
                if os.path.isreserved(exe.name):
                    continue
                _check_file(pin)
                _check_file(exe)
                if pin.stat().st_size > 128:
                    continue
                checksum = pin.read_text("ascii").strip().lower()
                if re.fullmatch("[a-f0-9]{64}", checksum):
                    entries["local-" + exe.stem] = Tool("本地便携工具", "本地固定版本", str(exe), checksum)
            except (ValueError, OSError):
                continue
    except (OSError, ValueError):
        pass
    return entries


def lookup(key, available):
    key = key.strip().casefold().removesuffix(".exe")
    installed = {name.casefold() for name in available}
    return {name: dict(purpose=tool.label, version=tool.version, source="本机离线副本",
                       command="@install " + name)
            for name, tool in _catalog().items()
            if name + ".exe" not in installed and key in (name + " " + tool.label).casefold()}


def identify(command):
    match = re.fullmatch(r"@install[ \t]+([a-z0-9][a-z0-9_-]{0,47})(?:\.exe)?",
                         command.strip(), flags=re.I | re.ASCII)
    if not match or match[1].lower() not in _catalog():
        raise ValueError("仅接受已登记的工具名称。使用 @tools 关键词 查看可安装项。")
    return match[1].lower()


def _check_file(path):
    _plain(path)
    if not path.is_file() or path.stat().st_nlink != 1:
        raise ValueError("工具文件缺失，或文件为链接。")


def _copy_checked(source, out, limit):
    digest = hashlib.sha256()
    count = 0
    while True:
        block = source.read(1024 * 512)
        if not block:
            return digest.hexdigest()
        count += len(block)
        if count > limit:
            raise ValueError("工具超出文件大小上限。")
        digest.update(block)
        out.write(block)


def install(name, folder, local):
    specs = _catalog()
    if name not in specs:
        raise ValueError("工具未登记。")
    spec = specs[name]
    folder = local(folder)
    _plain(folder.parent)
    if folder.exists():
        _plain(folder)
    target = local(folder / (name + ".exe"))
    target_info = dict(tool=name, version=spec.version, executable=target.name, sha256=spec.sha256,
                       scope="仅限禁网沙箱工具目录，后续任务可直接调用。")
    if os.path.lexists(target):
        _check_file(target)
        with target.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != spec.sha256:
                raise ValueError("同名工具校验不一致，已保留原文件。")
        return dict(target_info, installed=False, reused=True)
    folder.mkdir(parents=True, exist_ok=True)
    tmp = None
    try:
        # Stage outside the mapped directory, on the same volume as the target.
        with tempfile.NamedTemporaryFile(dir=local(folder.parent), prefix=".portable-", delete=False) as out:
            tmp = Path(out.name)
            src = local(Path(spec.source))
            _check_file(src)
            with src.open("rb") as source:
                if source.read(2) != b"MZ":
                    raise ValueError("仅支持独立的 Windows 便携程序。")
                source.seek(0)
                actual = _copy_checked(source, out, 256 * 1024**2)
            if actual != spec.sha256:
                raise ValueError("SHA-256 校验失败，工具未安装。")
            out.flush()
            os.fsync(out.fileno())
        # os.rename on Windows refuses to replace an existing target.
        os.rename(tmp, local(target))
        tmp = None
        return dict(target_info, installed=True, reused=False)
    finally:
        if tmp:
            tmp.unlink(missing_ok=True)

