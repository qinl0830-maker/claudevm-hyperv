"""Is the code in the packages, and on a computer after installing or updating, really the committed code?

verify_packages.py [--commit <commit>] <source> <earlier commit> <source zip or -> <folder with the installer or -> <folder with the updater or -> [installed folder ...]
Only reads. Compares bytes, not names or version numbers. Packages of an earlier version are compared with --commit, the commit they
were made from. Programs that the computer compiled itself are only checked against its own register, because compiling the same
source twice does not give the same bytes."""
import ast
import base64
import csv
import hashlib
import io
import json
import os
import re
import subprocess
import sys
import zipfile
import zlib
from pathlib import Path

INSTALLER = ("Wizard.cs", "Update.cs")
VERSION = "/app/version.txt"
_LITERAL = re.compile(r"""//[^\n]*|/\*.*?\*/|'(?:[^'\\\r\n]|\\.)+'|@"((?:[^"]|"")*)"|"((?:[^"\\\r\n]|\\.)*)\"""", re.S)
_ESCAPE = re.compile(r"\\(?:u([0-9a-fA-F]{4})|(.))", re.S)
_SIGNS = {"n": "\n", "r": "\r", "t": "\t", "0": "\0"}
# What configure.py writes into the committed files on the computer. Folders and endings, then the digests of single files.
FOLDERS = ("{f}", "{f}/clipboard", "{f}/dev", "{f}/quick", "{f}/review", "{f}/view", "{h}/host", "{h}/app")
ENDINGS = {".in", ".cs", ".ps1", ".xaml", ".py"}
DIGESTS = {"{f}/quick/Bridge.cs": {"@RELAY@": "{f}/relay.py"},
           "{f}/dev/review.py": {"@REVIEW_SHA256@": "{f}/dev/Review.exe"},
           "{f}/review_local.py": {"@BATCH_SHA256@": "{f}/BatchWindow.exe", "@WINDOW_SHA256@": "{f}/review/ReviewWindow.exe"},
           "{f}/copy_desk.py": {"@DESK_SHA256@": "{f}/CopyDesk.exe"},
           "{f}/owner_desk.py": {"@ACCESS_SHA256@": "{f}/AccessDesk.exe"},
           "{h}/app/Worker.ps1": {"@CLIP@": "{f}/clipboard/ClipboardRecovery.exe", "@PASTE@": "{f}/clipboard/paste_host.py"}}


def blob(data):
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def sha(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def literals(source):
    """The texts in a C# source as the compiler stores them. Not what is written in comments."""
    found = set()
    for verbatim, plain in _LITERAL.findall(source):
        if verbatim or plain:
            found.add(verbatim.replace('""', '"') if verbatim else _ESCAPE.sub(lambda m: chr(int(m[1], 16)) if m[1] else _SIGNS.get(m[2], m[2]), plain))
    return found


def telling(texts):
    return {t for t in texts if len(t) >= 4 and re.search("[\u4e00-\u9fff]", t)}


def compiled_text(data):
    """Everything the compiler put into a program. Its place differs, so both alignments are read."""
    return data.decode("utf-16-le", "ignore") + "\0" + data[1:].decode("utf-16-le", "ignore")


def unpacked(package):
    return sum(i.file_size for i in package.infolist())


def left_over(text, now, then):
    """Removed texts that are still in a program. One that is only a part of a current text there is not left over:
    a file name that is recognised on purpose may contain the former name of a menu entry."""
    found = []
    for old in sorted(telling(then) - now):
        rest = text
        for longer in sorted((n for n in now if old in n), key=len, reverse=True):
            rest = rest.replace(longer, "\0")
        if old in rest:
            found.append(old)
    return found


def parts(product):
    """The two program folders, taken from the list of files."""
    return dict(h=next(n for n in product if n.endswith(VERSION)).split("/")[0], f=next(n for n in product if n.endswith("/relay.py")).split("/")[0])


def on_computer(name, data, root, where):
    """What configure.py makes of a committed file in this folder, byte for byte. None: it leaves the file as it is."""
    folder, _, short = name.rpartition("/")
    marks = {}
    if folder in {f.format(**where) for f in FOLDERS} and "." + short.rpartition(".")[2] in ENDINGS:
        home = root/where["h"]
        marks = {"@ROOT@": str(root), "@ESCAPED@": str(root).replace("\\", "\\\\"), "@PROJECTS@": (root/"Projects").as_posix(), "@PYTHON@": str(home/"tools/setup-python/python.exe")}
    digests = next((d for n, d in DIGESTS.items() if n.format(**where) == name), {})
    text = data.decode("utf-8-sig", "replace") if marks or digests else ""
    if not digests and not any(m in text for m in marks):
        return None
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    for mark, value in marks.items():
        text = text.replace(mark, value)
    for mark, program in digests.items():
        path = root/program.format(**where)
        text = text.replace(mark, sha(path).upper() if path.is_file() else "missing " + path.name)
    return text.encode("utf-8-sig" if name.endswith(".ps1") else "utf-8")


def compare(root, product, read):
    """(files as committed, files as configure.py writes them from the committed ones, anything else)."""
    same, made, wrong = [], [], []
    where = parts(product)
    for name in product:
        path = root/name
        there = path.read_bytes() if path.is_file() else None
        data = read(name)
        # The replacement decides first. A file with an open placeholder is as committed, but it was not set up.
        fitting = on_computer(name, data, root, where)
        (wrong if there is None or there != (data if fitting is None else fitting) else same if fitting is None else made).append(name)
    return same, made, wrong


class Check:
    def __init__(self, source, commit="HEAD"):
        self.source, self.commit, self.failed, self.inside = source, commit, 0, {}
        self.head = self.tree(commit)
        self.names = [n for n in self.show(commit, "sources.txt").decode("utf-8").splitlines() if n]
        self.product = [n for n in self.names if n not in INSTALLER]
        self.want = {n: self.head["src/" + n] for n in self.names}
        self.data = self.blobs([self.want[n] for n in self.names])
        self.version = self.read(next(n for n in self.product if n.endswith(VERSION))).decode("utf-8-sig").strip()

    def git(self, *args, **more):
        # Windows can drop empty GIT_CONFIG_VALUE_n entries from the native
        # environment while restoring a test context. Pass the complete mapping.
        more.setdefault("env", os.environ.copy())
        return subprocess.run(["git", "-c", "core.quotepath=false", "-C", str(self.source), *args], check=True, capture_output=True, **more).stdout

    def blobs(self, wanted):
        """All committed files at once. A git process for each of them takes minutes on Windows."""
        out, found = io.BytesIO(self.git("cat-file", "--batch", input="".join(w + "\n" for w in wanted).encode())), {}
        for w in wanted:
            name, kind, size = out.readline().split()
            found[w] = out.read(int(size))
            out.read(1)
            if (name.decode(), kind, blob(found[w])) != (w, b"blob", w):
                raise ValueError("git: " + w)
        return found

    def show(self, commit, name):
        return self.git("show", f"{commit}:{name}")

    def read(self, name):
        return self.data[self.want[name]]

    def tree(self, commit):
        rows = self.git("ls-tree", "-r", "-z", commit).decode().strip("\0").split("\0")
        return {name: info.split()[2] for info, name in (row.split("\t", 1) for row in rows)}

    def say(self, ok, text, more=""):
        self.failed += not ok
        print(("一致    " if ok else "不一致  ") + text + (f"  {more}" if more else ""), flush=True)

    def words(self, commit):
        """Texts of the installer and updater, to recognise them inside the compiled program."""
        return set().union(*(literals(self.show(commit, "src/" + n).decode("utf-8-sig")) for n in INSTALLER))

    def archive(self, path):
        with zipfile.ZipFile(path) as z:
            packed = {n.split("/", 1)[1]: blob(z.read(n)) for n in z.namelist() if not n.endswith("/")}
        self.say(packed == self.head, f"源码压缩包的 {len(packed)} 个文件和提交逐字节相同", path.name)

    def portal_payload(self):
        """Read the two manifests at the requested revision without executing that revision."""
        script = "Claude-HyperV/workstation/portal_install.py"
        if script not in self.product:
            return {}
        tree = ast.parse(self.read(script))
        assignment, = [n for n in tree.body if isinstance(n, ast.Assign)
                       and any(isinstance(t, ast.Name) and t.id == "PACKAGES" for t in n.targets)]
        pins = ast.literal_eval(assignment.value)
        rows = self.show(self.commit, "ws-packages.txt").decode("utf-8-sig").splitlines()
        expected = {}
        for row in rows:
            if not row or row.startswith("#"):
                continue
            package, version, arch, size, digest, url = row.split("\t")
            name = url.rsplit("/", 1)[-1]
            if name in pins:
                if (name != f"{package}_{version}_{arch}.deb" or pins[name] != digest
                        or not re.fullmatch("[0-9a-f]{64}", digest) or name in expected):
                    raise ValueError("门户软件包清单不一致 " + name)
                expected[name] = int(size), digest
        if not expected or expected.keys() != pins.keys() or len(assignment.value.keys) != len(pins):
            raise ValueError("门户软件包缺少来源或重复声明")
        return {"Claude-HyperV/workstation/picker-packages/" + n: v for n, v in expected.items()}

    def check_extras(self, z, extra, disc):
        expected = self.portal_payload()
        self.say(set(extra) == {disc, *expected}, "更新包附加文件与离线盘和门户清单完全一致")
        for name, (size, digest) in expected.items():
            good = (name in extra and z.getinfo(name).file_size == size
                    and hashlib.sha256(z.read(name)).hexdigest() == digest)
            self.say(good, "门户依赖大小和 SHA-256 与 Ubuntu 清单相同", name)

    def package(self, folder, kind, before):
        exe, = folder.glob("*Setup.exe" if kind == "完整安装包" else "*Update.exe")
        said = next(line for line in (folder/"SHA256.txt").read_text("utf-8").splitlines() if line.endswith(exe.name)).split()[0].lower()
        self.say(sha(exe) == said, f"{kind}的校验值和记录相同", said)
        with zipfile.ZipFile(exe) as z:
            entries = set(z.namelist())
            self.say(len(entries) == len(z.infolist()), f"{kind}没有重复条目")
            got = {n: blob(z.read(n)) for n in self.product if n in entries}
            size, whole = min((i.header_offset for i in z.infolist()), default=0), unpacked(z)
        self.inside[kind] = got
        wrong = [n for n in self.product if got.get(n) != self.want[n]]
        self.say(not wrong, f"{kind}里的 {len(got)} 个源码文件和提交逐字节相同", wrong[:5] or "")
        extra = sorted(entries - set(self.product))
        if kind == "更新包":
            if "client_media.py" in self.head:
                import runpy, shutil, tempfile
                client = runpy.run_path(str(Path(__file__).with_name("client_media.py")))
                disc = client["DISC"]
                with zipfile.ZipFile(exe) as z:
                    self.check_extras(z, extra, disc)
                if disc in extra:
                    with tempfile.TemporaryDirectory() as tmp:
                        iso = Path(tmp)/"desktop.iso"
                        with zipfile.ZipFile(exe) as z, z.open(disc) as src, iso.open("xb") as out:
                            shutil.copyfileobj(src, out, 1024*1024)
                        client["verify"](iso, client["expected"](self.read))
                    self.say(True, "离线盘的签名材料、客户端和维护脚本逐项匹配", client["VERSION"])
            else:
                self.say(not extra, "更新包里没有别的文件", extra[:5] or "")
        else:
            kinds = sorted({re.sub(r"^[^/]+/", "", n).split("/")[0] for n in extra})
            self.say(set(kinds) <= {"tools", "media", "state"}, f"另有 {len(extra)} 个文件，只属于自带的运行环境和系统镜像", " ".join(kinds))
            told = re.search(r"const long Expanded=(\d+)L\*MiB;", self.show(self.commit, "src/Wizard.cs").decode("utf-8-sig"))
            if told:
                room = int(told[1]) << 20
                self.say(0 <= room - whole < 512 << 20, f"安装程序 {exe.stat().st_size} 字节，展开后 {whole} 字节，检查工具按 {room} 字节估算磁盘空间，够用而且没有多报")
        with exe.open("rb") as file:
            text = compiled_text(file.read(size))  # the program alone, not the files behind it
        now, then = self.words(self.commit), self.words(before)
        missing, stale = sorted(w for w in telling(now) if w not in text), left_over(text, now, then)
        self.say(not missing, f"{kind}程序本身由 {self.version} 的安装和更新代码编译：{len(telling(now))} 句文字都在，其中 {len(telling(now) - then)} 句是新的", missing[:3] or "")
        self.say(not stale, "已经删掉的旧文字不在里面", stale[:3] or "")

    def installed(self, root):
        same, made, wrong = compare(root, self.product, self.read)
        self.say(not wrong, f"装好的文件夹 {root.parent.name}：{len(same)} 个文件和提交逐字节相同，{len(made)} 个是提交的内容填上本机路径和组件校验值，也逐字节相同", wrong[:5] or "")
        files = root/parts(self.product)["f"]
        ledger = [line.split("\t") for line in (files/"original/entry-check.txt").read_text("utf-8-sig").splitlines()]
        off = [n for d, n in ledger if not (root/n).is_file() or sha(root/n).upper() != d]
        self.say(ledger and not off, f"本机编译出的程序和登记的 {len(ledger)} 个校验值相同（登记只说明装好后没有变过）", off[:5] or "")
        # Only the version of the installation itself. The backup of an update holds an earlier one.
        path = root/next(n for n in self.product if n.endswith(VERSION))
        there = path.read_text("utf-8-sig").strip() if path.is_file() else "没有"
        self.say(there == self.version, "版本号是 " + self.version, "" if there == self.version else "装着的是 " + there)
        shared = json.loads(zlib.decompress((files/"view/guest-helpers.bin").read_bytes()))
        helper = shared["files"]
        own = {n.rsplit("/", 1)[-1]: root/n for n in self.product}
        plain = [n for n in helper if n in own and own[n].is_file() and own[n].read_text("utf-8-sig") == helper[n]]
        rest = sorted(set(helper) - set(plain))
        client = (root/next(n for n in self.product if n.endswith("/client.in"))).read_text("utf-8")
        number = re.search(r'VERSION\s*=\s*"([^"]+)"', client)[1]
        self.say(shared["release"] == self.version and rest == ["windows_files.py"] and f'"{number}"' in helper["windows_files.py"],
                 f"要送进工作机的助手包是 {self.version}，助手 {number}，{len(helper)} 个文件：" + "、".join(sorted(helper)), f"由模板生成 {rest}")
        connect = re.search(r'BUNDLE = "([^"]+)"', (root/"首次接入/connect.py").read_text("utf-8"))[1]
        first = json.loads(zlib.decompress(base64.b64decode(connect)))
        self.say(all(first[n] == helper[n] for n in plain) and set(first) == set(helper), "首次接入用的助手和它相同")

    def changes(self, before):
        print("\n相对上一版改过的文件")
        old = self.tree(before)
        rows = {"两个包里都有": [], "编译进安装和更新程序": [], "测试、说明和构建脚本，不进安装包": [], "问题": []}
        for name in sorted(n for n in self.head if self.head[n] != old.get(n)):
            short = name.removeprefix("src/")
            if name.startswith("src/") and short in self.product:
                there = all(got.get(short) == self.want[short] for got in self.inside.values())
                rows["两个包里都有" if there else "问题"].append(short.split("/", 1)[-1])
            elif name.startswith("src/") and short in INSTALLER:
                rows["编译进安装和更新程序"].append(short)
            else:
                rows["问题" if name.startswith("src/") else "测试、说明和构建脚本，不进安装包"].append(name)
        for title, found in rows.items():
            if found or title != "问题":
                print(f"- {title}（{len(found)}）：" + "、".join(found))
        self.say(not rows["问题"], "产品源码的每一处改动都在两个包里")

    def issues(self):
        for table in (n for n in self.head if n.startswith("docs/") and n.endswith("-问题与回归测试清单.csv")):
            issues = list(csv.DictReader(io.StringIO(self.show(self.commit, table).decode("utf-8-sig"), newline="")))
            lost = []
            for issue in issues:
                if issue["在完整安装包里"] != "是":
                    continue
                for name in issue["源码文件"].split("、"):
                    found = [n for n in self.names if n == name or n.endswith("/" + name)]
                    if not found or issue["在更新包里"] == "是" and any(n not in INSTALLER and self.inside.get("更新包", {}).get(n) != self.want[n] for n in found):
                        lost.append((issue["编号"], name))
            self.say(not lost, f"问题清单里 {len(issues)} 个问题所列的源码文件都在包里", lost or "")


def main(args):
    commit = "HEAD"
    if args[:1] == ["--commit"]:
        commit, args = args[1], args[2:]
    if len(args) < 5:
        raise SystemExit(__doc__)
    source, before = Path(args[0]).resolve(strict=True), args[1]
    archive, setup, update = (None if a == "-" else Path(a).resolve(strict=True) for a in args[2:5])
    check = Check(source, commit)
    print("版本", check.version, "提交", check.git("rev-parse", commit).decode().strip())
    print(f"源码清单 {len(check.names)} 个文件，其中 {len(check.product)} 个会放到用户电脑上，{len(check.names) - len(check.product)} 个编译进安装和更新程序\n")
    if commit == "HEAD":
        check.say(not check.git("status", "--porcelain").strip(), "开发目录没有未提交的改动")
    if archive:
        check.archive(archive)
    for folder, kind in ((setup, "完整安装包"), (update, "更新包")):
        if folder:
            print()
            check.package(folder, kind, before)
    for root in args[5:]:
        print()
        check.installed(Path(root).resolve(strict=True))
    check.changes(before)
    if check.inside:
        check.issues()
    print("\n全部一致" if not check.failed else f"\n{check.failed} 项不一致")
    return check.failed


if __name__ == "__main__":
    sys.exit(bool(main(sys.argv[1:])))
