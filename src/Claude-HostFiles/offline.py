"""Commands on Windows without a question for each one: they have no network and reach nothing but their project.

enclosed.py has the means, this file the order of steps. What a project folder was given is written down, so all of it can
be taken back."""
import contextlib
import ctypes
import json
import msvcrt
import os
import re
import shutil
import subprocess
import threading
import time
from pathlib import Path

import commands
import enclosed
import files as f

access = f.access
SECONDS = 15
_turn, _seen, _programs = threading.Lock(), {}, (0, [])
WHERE = {"sandbox": "Windows 沙盒：没有网络，项目只读，结果写到 out", "host": "Windows 本机：当前用户的权限，用这台电脑自己的网络和 DNS，不经过受保护的出口",
         "offline": "Windows 本机：没有网络，只能访问这个项目", "local": "Windows 本机：当前用户的权限，能用这台电脑装好的工具、其他普通文件夹和 localhost 预览。要联网的步骤放在工作机里"}


@contextlib.contextmanager
def _alone():
    """The owner's window is another program and may take a permission back at the same moment."""
    folder = f.policy.local(f.BASE/"access")
    folder.mkdir(exist_ok=True)
    with _turn, open(folder/"offline.lock", "a+b") as file:
        stop = time.monotonic()+60
        while True:
            file.seek(0)
            try:
                msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
                break
            except OSError:
                if time.monotonic() > stop:
                    raise ValueError("项目权限正在调整，请稍后再试。") from None
                time.sleep(.05)
        try:
            yield
        finally:
            file.seek(0)
            msvcrt.locking(file.fileno(), msvcrt.LK_UNLCK, 1)


def _book():
    try:
        path = f.policy.local(f.BASE/"access/offline.json")
        rows = json.loads(path.read_bytes())["projects"] if path.stat().st_nlink == 1 else {}
        return {ref: dict(folder=str(r["folder"]), keys=dict(r["keys"]), shut=dict(r["shut"])) for ref, r in rows.items()}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {}


def _write(book):
    f.records._store("offline.json", dict(format=1, projects=book))


def _look(root):
    """(files that stay closed, all files), or None when there are too many to look at."""
    closed, names, stop = [], [], time.monotonic()+SECONDS
    above = f.rel(root).parts
    for base, dirs, files in os.walk(root):
        if time.monotonic() > stop:
            return None
        inside = Path(base).relative_to(root)
        private = [d for d in inside.parts if d.casefold() in access.KEY_FOLDERS]
        dirs[:] = [d for d in dirs if d.casefold() not in access.BULK | {".git"} and not os.lstat(os.path.join(base, d)).st_file_attributes & 0x400]
        for name in files:
            path, inner = Path(base, name), (inside/name).as_posix()
            why = access.closed(name, False) or access.listed((*above, *inside.parts), name)
            if private or why and not f.records.allowed(path) and not f.records.known(path, why):
                closed.append(inner)
            else:
                names.append(inner)
    return closed, names


def prepare(root, ref, scope, reads_only):
    """The keys for one command. scope is the folder it may change, empty for the whole project."""
    if any(p.is_relative_to(root) for p in (f.BASE, f.VM)):
        raise ValueError("这个文件夹里有 ClaudeVM 自己的程序，严格隔离模式下不能在这里运行命令。请机主把其中具体的项目文件夹单独添加进来。")
    found = _look(root)
    if found is None:
        raise ValueError("这个项目的文件太多，来不及检查里面有没有存放密钥的文件。请机主把要处理的子文件夹单独添加为项目。")
    closed, names = found
    read, write = enclosed.reads(ref), enclosed.writes(ref, scope)
    with _alone():
        book = _book()
        row = book.setdefault(ref, dict(folder=str(root), keys={}, shut={}))
        wanted = {read: ("", "RX"), **({} if reads_only else {write: (scope, "F")})}
        if set(wanted)-set(row["keys"]):
            row["keys"].update({sid: inner for sid, (inner, _) in wanted.items()})
            _write(book)
        for sid, (inner, right) in wanted.items():
            enclosed.allow(root/inner, sid, right)
        for inner in [n for n in row["shut"] if n not in closed]:
            with contextlib.suppress(OSError):
                if (root/inner).is_file():
                    enclosed.unshut(root/inner, row["shut"][inner])
            del row["shut"][inner]
            _write(book)
        for inner in closed:
            try:
                before = enclosed.rights(root/inner)
                if any(sid in before for sid in row["keys"]):
                    row["shut"].setdefault(inner, before)
                    _write(book)
                    enclosed.shut(root/inner, list(row["keys"]))
            except FileNotFoundError:
                continue
            except (OSError, ValueError):
                raise ValueError(f"「{Path(inner).name}」存放着密钥，又不能单独锁上，所以没有运行。请机主把它移出项目，或检查它的权限。") from None
        # A file that was moved here from elsewhere brought its old permissions along.
        fresh = set(names)-_seen.get((ref, read), set())
        for inner in {x for n in fresh for x in (n, *(p.as_posix() for p in Path(n).parents if p != Path(".")))}:
            with contextlib.suppress(OSError):
                if read not in enclosed.rights(root/inner):
                    enclosed.renew(root/inner)
        _seen[ref, read] = set(names)
    return [enclosed.TOOLS, read]+([] if reads_only else [write])


def repositories(command, shell, cwd, scope):
    """git looks at the folders above when it makes a repository, and they are closed. So this one step happens before."""
    if not re.search(r"\bgit(\.exe)?[\"']?\s+(-\S+\s+)*init\b", command):
        return
    git = shutil.which("git", path=os.pathsep.join(_paths()))
    for row in commands.words(command, shell) if git else ():
        words = [w for w, _ in row]
        if Path(words[0]).stem.casefold() != "git" or "init" not in words:
            continue
        rest, branch, place = words[words.index("init")+1:], "main", ""
        for i, word in enumerate(rest):
            if word in ("-b", "--initial-branch"):
                branch = rest[i+1] if i+1 < len(rest) else branch
            elif word.startswith("--initial-branch="):
                branch = word.split("=", 1)[1]
            elif not word.startswith("-") and (not i or rest[i-1] not in ("-b", "--initial-branch")):
                place = word
        folder = Path(os.path.abspath(cwd/place))
        if "--bare" in rest or not folder.is_relative_to(scope) or (folder/".git").exists() or not re.fullmatch(r"[\w./-]{1,80}", branch) or branch.startswith("-"):
            continue
        folder.mkdir(parents=True, exist_ok=True)
        f.check(f.PROJECTS, f.rel(folder).as_posix(), True)
        subprocess.run([git, "init", "-q", "-b", branch, str(folder)], cwd=folder, stdin=subprocess.DEVNULL, capture_output=True, timeout=30, creationflags=subprocess.CREATE_NO_WINDOW,
                       env={**{k: v for k, v in os.environ.items() if k.upper() in ("SYSTEMROOT", "PATH", "TEMP", "TMP")}, "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "NUL", "HOME": str(f.BASE)})


def after(root, scope, began):
    """Programs that were built become ordinary files, so they start like any other program of the owner."""
    stop = time.monotonic()+20
    for base, dirs, names in os.walk(root/scope):
        dirs[:] = [d for d in dirs if d.casefold() not in {"node_modules", ".git"} and not os.lstat(os.path.join(base, d)).st_file_attributes & 0x400]
        for name in names:
            path = Path(base, name)
            if path.suffix.casefold() in (".exe", ".dll", ".com", ".scr", ".pyd", ".node"):
                with contextlib.suppress(OSError):
                    info = path.lstat()
                    if max(info.st_mtime, info.st_birthtime) >= began-2 and info.st_nlink == 1 and not info.st_file_attributes & 0x400:
                        enclosed.settle(path)
        if time.monotonic() > stop:
            return


def take_back(ref):
    """Everything the project folder was given goes away again."""
    with _alone():
        book = _book()
        row = book.get(ref)
        if not row:
            return
        root = Path(row["folder"])
        for inner, before in list(row["shut"].items()):
            with contextlib.suppress(OSError):
                if (root/inner).is_file():
                    enclosed.unshut(root/inner, before)
        for sid, inner in list(row["keys"].items()):
            if not (root/inner).is_dir() or enclosed.close(root/inner, sid):
                del row["keys"][sid]
        if row["keys"]:
            _write(book)
            raise ValueError("授权已收回。文件夹上的权限记录没有清理完，请关闭正在使用它的程序后再收回一次。")
        del book[ref]
        _write(book)


def tidy():
    """Folders whose permission came from the general one and ended with it."""
    import grants
    left = None
    for ref, row in _book().items():
        if not grants.autonomous(Path(row["folder"])):
            try:
                take_back(ref)
            except ValueError as error:
                left = error
    if left:
        raise left


# ---------- what there is on this PC ----------
def _framework():
    return next((str(p) for name in ("Framework64", "Framework") if (p := Path(os.environ.get("SystemRoot", r"C:\Windows"))/"Microsoft.NET"/name/"v4.0.30319").is_dir()), None)


def _studio():
    for name in ("ProgramFiles", "ProgramFiles(x86)"):
        for path in sorted(Path(os.environ.get(name) or r"C:\Program Files").glob("Microsoft Visual Studio/*/*/MSBuild/Current/Bin/MSBuild.exe"), reverse=True):
            yield str(path.parent)


def _paths():
    rows = [x for x in os.environ.get("PATH", "").split(os.pathsep) if x and enclosed.readable(x) and os.path.isdir(x)]
    return list(dict.fromkeys([*rows, *_studio(), *filter(None, [_framework()])]))


def surroundings(root, inner, scratch, tools):
    env = enclosed.surroundings(root, scratch, tools)
    env.update(PATH=os.pathsep.join([str(tools), *_paths()]), PROJECT_INNER=inner.replace("/", "\\"))
    return env


# ---------- in the standard mode ----------
PRIVATE = re.compile(r"token|secret|passw|pwd$|api_?key|access_?key|private_?key|credential|^cvm_|^python|_proxy$", re.I)
NOWHERE = "http://127.0.0.1:9"  # nothing listens there


def _registered():
    """PATH as Windows has it now, so a program that was installed a minute ago is found as well."""
    import winreg
    rows = []
    for hive, name in ((winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment"), (winreg.HKEY_CURRENT_USER, "Environment")):
        with contextlib.suppress(OSError), winreg.OpenKey(hive, name) as key:
            rows += os.path.expandvars(winreg.QueryValueEx(key, "Path")[0]).split(os.pathsep)
    return rows


def _everywhere(local_only=False):
    """Every folder with programs this user can start from a command line, without those of ClaudeVM."""
    rows, seen = [], set()
    for x in (*os.environ.get("PATH", "").split(os.pathsep), *_registered(), *_studio(), *filter(None, [_framework()])):
        x = x.strip().strip('"')
        key = os.path.normcase(x).rstrip("\\")
        if local_only and (len(Path(x).drive) != 2 or ctypes.windll.kernel32.GetDriveTypeW(Path(x).anchor) not in (2, 3)):
            continue
        if x and key not in seen and os.path.isabs(x) and os.path.isdir(x) and not any(commands._within(x, own) for own in (f.BASE, f.VM)):
            seen.add(key)
            rows.append(x)
    return rows


SAVES = re.compile(r"\bgit(\.exe)?\b[^|;&\n]*\b(commit|merge|rebase|cherry-pick|revert|am|stash|tag)\b", re.I)


def _signed(folder, env, new):
    git = shutil.which("git", path=env["PATH"])
    if not git:
        return True
    try:
        done = subprocess.run([git, "config", *(["--global"] if new else []), "--get-regexp", r"^user\.(name|email)$"], cwd=folder, env=env, stdin=subprocess.DEVNULL, capture_output=True, timeout=10, creationflags=subprocess.CREATE_NO_WINDOW)
    except (OSError, subprocess.SubprocessError):
        return True
    said = done.stdout.decode("utf-8", "replace").casefold()
    return "user.name" in said and "user.email" in said


def _blender():
    """Find a recent system installation, never a program named by the project or its PATH."""
    base = Path(os.environ.get("ProgramFiles", ""))
    if not base.is_absolute() or len(base.drive) != 2 or ctypes.windll.kernel32.GetDriveTypeW(base.anchor) != 3:
        return None
    folder = base / "Blender Foundation"
    options = {}
    with contextlib.suppress(OSError):
        if not folder.is_dir() or folder.resolve(strict=True) != folder:
            return None
        for item in folder.iterdir():
            match = re.fullmatch(r"Blender (\d{1,3}\.\d{1,3}(?:\.\d{1,3})?)", item.name, re.ASCII)
            if match and (version := tuple(map(int, match[1].split(".")))) >= (4, 2):
                app = item / "blender.exe"
                with contextlib.suppress(OSError):
                    if not item.is_junction() and not item.is_symlink() and app.is_file() and app.resolve(strict=True) == app:
                        options[version] = app
    return options[max(options)] if options else None


def _video_names():
    """Local display names only. This says nothing about availability of a render backend."""
    class Display(ctypes.Structure):
        _fields_ = [("cb", ctypes.c_uint32), ("name", ctypes.c_wchar * 32),
                    ("model", ctypes.c_wchar * 128), ("flags", ctypes.c_uint32),
                    ("device", ctypes.c_wchar * 128), ("key", ctypes.c_wchar * 128)]
    models = []
    for index in range(32):
        item = Display(ctypes.sizeof(Display))
        if not ctypes.windll.user32.EnumDisplayDevicesW(None, index, ctypes.byref(item), 0):
            break
        model = item.model.strip()
        if (not item.flags & 8 and model not in models
                and re.fullmatch(r"(?:NVIDIA|AMD|Intel|Radeon|Qualcomm)[ A-Za-z0-9().+_-]{1,80}", model)):
            models.append(model)
    return models[:8]


def desktop_tools(inspect=False):
    """Expose names on the signed project reply only. No application paths or hardware identifiers."""
    if access.strict():
        return {} if inspect else dict(offline_programs=programs())
    info = dict(offline_programs=list(programs()), display_adapters=[])
    with contextlib.suppress(OSError, AttributeError):
        info["display_adapters"] = _video_names()
    if _blender():
        info["offline_programs"].append("blender")
        info["blender_background"] = "& $env:CVM_BLENDER --background --factory-startup --offline-mode --disable-autoexec"
    return info if not access.strict() else ({} if inspect else dict(offline_programs=programs()))


def everyday(scratch, tools, folder=None, command=""):
    """What a program of the user finds when it is started: the usual settings, without what could be a key.

    The addresses of a proxy lead nowhere. So a tool that would go to the internet through the network of this PC without
    anybody noticing stops at once and says so. This is a reminder and no lock: a program can ignore it."""
    env = {k: v for k, v in os.environ.items() if not PRIVATE.search(k)}
    env.update(PATH=os.pathsep.join([str(tools), *_everywhere()]), TEMP=str(scratch), TMP=str(scratch), PYTHONUTF8="1",
               HTTP_PROXY=NOWHERE, HTTPS_PROXY=NOWHERE, ALL_PROXY=NOWHERE, NO_PROXY="localhost,127.0.0.1,::1", GIT_TERMINAL_PROMPT="0")
    if "cvm_blender" in command.lower() and not access.strict() and (exe := _blender()):
        env["CVM_BLENDER"] = str(exe)
        for key in ("BLENDER_USER_CONFIG", "BLENDER_USER_SCRIPTS", "BLENDER_USER_DATAFILES",
                    "BLENDER_USER_EXTENSIONS", "CUDA_CACHE_PATH", "OPTIX_CACHE_PATH"):
            env[key] = str(Path(scratch)/key)
    if folder and SAVES.search(command) and not _signed(folder, env, re.search(r"\bgit(\.exe)?\s[^|;&\n]*\b(init|clone)\b", command, re.I)):
        env.update(GIT_AUTHOR_NAME="Claude", GIT_AUTHOR_EMAIL="claude@localhost", GIT_COMMITTER_NAME="Claude", GIT_COMMITTER_EMAIL="claude@localhost")
    return env


NAMES = "git node npm python py dotnet msbuild csc cl cmake ninja make gcc g++ clang java javac mvn gradle go cargo rustc php ruby perl R pandoc ffmpeg 7z rg gh docker".split()


def programs():
    """Development tools found on local drives. Return names only."""
    global _programs
    strict, prior = access.strict(), _programs
    if time.monotonic()-prior[0] > 300 or not prior[0] or prior[2:] != (strict,):
        paths, rows = _paths() if strict else _everywhere(local_only=True), []
        for name in NAMES:
            found = next((Path(p, name+ext) for p in paths for ext in (".exe", ".cmd", ".bat") if os.path.isfile(os.path.join(p, name+ext))), None)
            if found:
                rows.append(name)
        _programs = (time.monotonic(), rows, strict)
        return rows
    return prior[1]


HINTS = ((r"cannot lock ref 'HEAD'|unable to create directory for .*\.git", "在这里新建仓库请单独写成 git init 或 git init 文件夹名。"),
         (r"resolve host|ENOTFOUND|EAI_AGAIN|getaddrinfo|NameResolution|无法解析|无法连接到远程|NETUNREACH|WSAEACCES|WinError 10013|NU1301|ECONNREFUSED",
          "这里没有网络。下载依赖和联网步骤放到工作机里做：workstation_run。"),
         (r"not recognized as|不是内部或外部命令|无法将.{1,80}项识别为|CommandNotFoundException", "这里找不到这个程序，或它只装在个人文件夹里。projects 的回答里有能用的程序。Python、Node 和 C/C++ 可以直接用 workstation_run。"),
         (r"denied|拒绝访问|被拒绝|UnauthorizedAccess|EPERM|EACCES|PermissionError", "这条命令只能访问这个项目，而且只能改动 cwd 这个文件夹。要改动整个项目时不要填 cwd，在命令里进入子文件夹。reads_only=true 时什么都不能改。"))


HERE = ((r"127\.0\.0\.1:9\b|port 9\b|resolve host|ENOTFOUND|EAI_AGAIN|NameResolution|NU1301",
         "本机命令不直接上网。下载依赖和联网步骤放到工作机里做：workstation_run，结果会写回项目。"),
        (r"not recognized as|不是内部或外部命令|无法将.{1,80}项识别为|CommandNotFoundException", "这台电脑上找不到这个程序。projects 的回答里有能用的程序，也可以改用工作机：workstation_run。"),
        (r"EADDRINUSE|address already in use|WinError 10048|通常每个套接字地址", "这个端口已经有程序在用。换一个端口，或先用 action=jobs 找到之前的预览服务并停止它。"),
        (r"denied|拒绝访问|被拒绝|UnauthorizedAccess|EPERM|EACCES|PermissionError", "Windows 拒绝了这次访问：文件可能正被别的程序占用，或这一步需要管理员权限。需要管理员权限的步骤请机主自己做。"))


def hint(folder, near=False):
    text = ""
    for name in ("stderr.txt", "stdout.txt"):
        with contextlib.suppress(OSError), open(folder/name, "rb") as file:
            file.seek(max(0, os.path.getsize(folder/name)-8000))
            raw = file.read()
            text += raw.decode("utf8") if access.readable(raw) is not None else raw.decode("mbcs", "replace")
    return next((words for pattern, words in (HERE if near else HINTS) if re.search(pattern, text, re.I)), None)
