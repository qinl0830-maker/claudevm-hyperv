"""Unprivileged preparation inside an empty, private job of the Windows bootstrapper."""
import hashlib
import importlib
import lzma
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import zipfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
from download import Cancelled, Store, clean_name, manifest, ordinary, sha

APT = "https://downloads.claude.ai/claude-desktop/apt/stable/dists/stable/"
MOZ = "https://packages.mozilla.org/apt/dists/mozilla/"
MIB = 1024**2
PHASES = {
    "repo.py": (78, "核对 Debian 软件包与索引"),
    "desktop-package.py": (80, "验证 Claude Desktop 发布方签名和版本"),
    "media.py": (82, "校验 Ubuntu 镜像，生成网关和工作机系统盘"),
    "session_media.py": (87, "生成桌面和文件通道组件"),
    "bloom_media.py": (89, "生成工作机传输介质"),
}


def say(progress, message):
    print(f"CVM\t{progress}\t{message}", flush=True)


def progress(done, total, count, num, name):
    say(5 + int(64 * done / total),
        f"下载并校验  {done / MIB:,.1f} / {total / MIB:,.1f} MiB    已核验 {count} / {num} 项")


def checked_name(name):
    name = clean_name(name)
    if any(c in name for c in '<>"|?*') or any(ord(c) < 32 for c in name):
        raise ValueError("依赖包文件名异常")
    if any(part.split(".")[0].upper() in {"AUX", "NUL", "CON", "PRN"} or
           re.match(r"(?i)^(COM|LPT)\d(\.|$)", part) for part in name.split("/")):
        raise ValueError("依赖包文件名异常")
    return name


def save(stream, target):
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("xb") as out:
        shutil.copyfileobj(stream, out, MIB)


def extract_library(path, name, dest):
    # Only the exact archives in downloads.json. No pip, setup.py, .pth or install hooks.
    if name == "wheels/PGPy-0.6.0.tar.gz":
        with tarfile.open(path, "r:gz") as tar:
            for entry in tar:
                if not entry.isfile():
                    continue
                rel = checked_name(entry.name).removeprefix("PGPy-0.6.0/")
                if rel == "LICENSE":
                    rel = "pgpy/LICENSE"
                elif not (rel.startswith("pgpy/") and rel.endswith(".py")):
                    continue
                with tar.extractfile(entry) as stream:
                    save(stream, dest/rel)
        if not (dest/"pgpy/__init__.py").is_file():
            raise ValueError("PGPy 文件不全")
        return
    if not name.endswith(".whl"):
        raise ValueError("无法识别的依赖包")
    with zipfile.ZipFile(path) as z:
        for entry in z.infolist():
            if entry.is_dir():
                continue
            rel = checked_name(entry.filename)
            if stat.S_ISLNK(entry.external_attr >> 16) or rel.lower().endswith(".pth"):
                raise ValueError("依赖包内包含链接或启动脚本")
            if ".data/" in rel:
                section, _, rest = rel.split(".data/", 1)[1].partition("/")
                if section not in ("platlib", "purelib"):
                    continue
                rel = checked_name(rest)
            with z.open(entry) as stream:
                save(stream, dest / rel)


def prepare_inputs(inputs, paths, items, store):
    for name, entry in items.items():
        store.check()
        path = paths[name]
        if not ordinary(path) or path.stat().st_size != entry["bytes"] or sha(path) != entry["sha256"]:
            raise ValueError("下载完成后文件发生变化，请重新校验")
        if name == "python.zip":
            with zipfile.ZipFile(path) as z:
                for member in z.infolist():
                    if member.is_dir():
                        continue
                    with z.open(member) as stream:
                        save(stream, inputs/"tools/setup-python"/checked_name(member.filename))
        elif name == "mihomo.zip":
            with zipfile.ZipFile(path) as z:
                if z.namelist() != ["mihomo-windows-amd64-compatible.exe"]:
                    raise ValueError("Windows 中继包目录发生变化")
                with z.open(z.namelist()[0]) as stream:
                    save(stream, inputs/"tools/relay/mihomo.exe")
        elif name.startswith("wheels/"):
            if entry["dest"] not in ("py", "bootstrap-reader"):
                raise ValueError("依赖库目标无效")
            extract_library(path, name, inputs/"tools"/entry["dest"])
        else:
            with path.open("rb") as stream:
                save(stream, inputs/"media"/checked_name(name))


def signed_lists(media, store):
    """Refresh publisher metadata as a set. Signatures are required by the media builder."""
    apt = media/"claude-apt"
    mozilla = media/"ws-packages/lists/mozilla"
    mozilla.mkdir(parents=True)
    shutil.copyfile(media/"mozilla-desktop-signing.asc",
                    media/"ws-packages/keys/mozilla-desktop-signing.asc")
    for base, directory, title, signed, index in (
        (APT, apt, "Claude Desktop", "Release", "Packages"),
        (MOZ, mozilla, "Mozilla", "InRelease", "main.xz"),
    ):
        for attempt in range(2):
            release = store.catalog(base+signed, 2*MIB)
            data = store.catalog(base+"main/binary-amd64/Packages", 32*MIB)
            expected = re.findall(rb"(?m)^ ([0-9a-f]{64}) +([0-9]+) main/binary-amd64/Packages\r?$", release)
            if expected == [(hashlib.sha256(data).hexdigest().encode(), str(len(data)).encode())]:
                break
        else:
            raise ValueError(title + " 软件源索引不一致，请稍后重试")
        (directory/signed).write_bytes(release)
        if base == APT:
            (apt/"Release.gpg").write_bytes(store.catalog(base+"Release.gpg", 128*1024))
        else:
            data = lzma.compress(data)
        (directory/index).write_bytes(data)


def prepare(job):
    if (job.resolve() != job or ROOT != job/"source" or
            not re.fullmatch(r"job-[0-9a-f]{16}", job.name) or not sys.flags.isolated):
        raise ValueError("请从联网安装器开始准备")
    store = Store(job.parent/"cache", job/"cancel", progress)
    inputs = job/"inputs"
    output = job/"output"
    items = manifest()
    say(5, "正在核对已有的下载文件")
    files = store.batch(items)
    say(70, "正在展开已验证的安装工具和系统文件")
    prepare_inputs(inputs, files, items, store)
    say(73, "正在下载 Claude Desktop 和 Mozilla 的签名索引")
    signed_lists(inputs/"media", store)
    store.check()
    say(75, "正在准备本地编译环境")
    sys.path.insert(0, str(ROOT))
    build = importlib.import_module("build")
    output.mkdir()
    stage = output/"stage"
    py = build.prepare(inputs, stage)

    def status(script):
        store.check()
        say(*PHASES[script])

    build.media(inputs, stage/"Claude-HyperV", py, online_setup=True, report=status)
    store.check()
    say(91, "正在压缩并校验完整安装包。这一步可能需要几分钟。")
    build.package(stage, output)
    store.check()
    setup = output/"ClaudeVM-Setup.exe"
    if not ordinary(setup):
        raise ValueError("本地安装程序文件异常")
    digest = sha(setup)
    if (output/"SHA256.txt").read_text("ascii") != digest+"  "+setup.name+"\n":
        raise ValueError("本地安装文件校验失败")
    say(99, "本地安装向导已通过校验")
    print("READY\t" + digest, flush=True)


def main():
    try:
        prepare(Path(sys.argv[1]))
    except Cancelled:
        say(-2, "已取消。再次打开安装器时将复用已校验的文件。")
        return 2
    except subprocess.CalledProcessError as exc:
        script = next((Path(a).name for a in exc.cmd if str(a).endswith(".py")), "向导编译或校验")
        if script == "verify_apt.py":
            say(-1, "Claude Desktop 20.3155.1 的签名、版本或有效期检查失败。请核对系统时间及发行页。")
            return 1
        say(-1, f"本机准备失败（{script}）。请核对系统时间、剩余空间及软件源版本。")
        return 1
    except Exception as exc:
        # Do not expose local paths, credentials or redirect queries to the UI.
        if isinstance(exc, OSError) and exc.errno == 28:
            reason = "工作目录空间不足"
        elif isinstance(exc, ValueError) and not isinstance(exc, UnicodeError):
            reason = str(exc).splitlines()[0][:160] if str(exc) else "校验失败"
        else:
            reason = type(exc).__name__
        say(-1, f"准备失败。{reason}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
