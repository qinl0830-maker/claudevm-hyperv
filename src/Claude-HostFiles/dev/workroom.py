#!/usr/bin/python3
"""Projects of the Windows PC on this workstation: a copy to work in, commands that run there, and the way back.

The files on Windows stay the original. A copy is brought up to date before work, and its changes go back together or not
at all. What somebody else changed in the meantime is merged, never overwritten.

Commands run confined. They read the system and the tools, and change the copy and a private folder of the project. They have no
way to the sign-in of Claude, to the other programs of this desktop or to Windows. Their network is the one of this
workstation, so a connection leaves through the protected gateway or not at all."""
import base64, contextlib, ctypes, hashlib, json, os, re, secrets, shutil, signal, struct, subprocess, sys, time, zlib
from pathlib import Path
try:
    import fcntl
except ImportError:
    fcntl = None  # Windows only checks this file and never opens a copy

PART = 2*1024*1024
BIG = 30*1024*1024
SETTLED = 2_000_000_000  # size and time prove nothing before a file is this old, in nanoseconds
TOGETHER = 3  # commands at the same time, this is a small machine
# The same names Windows leaves out: packages, caches and what a build makes anew. They stay where they were made.
BULK = {"node_modules", "__pycache__", ".venv", "venv", ".next", ".cache", ".gradle", ".vs", ".idea", ".svn", ".hg", ".tox", ".mypy_cache", ".pytest_cache", ".git", ".ruff_cache"}
BUILT = {"dist", "build", "target", "out", "bin", "obj"}
BUILDS = re.compile(r"package\.json|.+\.(cs|vb|vcx|fs)proj|.+\.sln|cargo\.toml|pom\.xml|build\.gradle.*|cmakelists\.txt|makefile|pyproject\.toml|setup\.py", re.I)
MARKS = re.compile("(?m)^(<<<<<<< 工作机|>>>>>>> Windows)\r?$".encode())
THEIRS = ".windows-version"  # next to a file that was changed on both sides and is not text


class Problem(Exception):
    """A reason for people, with a way to go on."""


def _home():
    return Path.home()/".local/share/claudevm-work"


def _name(place):
    if not isinstance(place, str) or not place.strip():
        raise Problem("请写明项目名。用 project_command(action='projects') 查看有哪些项目。")
    parts = [x for x in place.replace("\\", "/").split("/") if x]
    if not parts or len(place) > 400 or any(x.startswith(".") or x != x.strip() or not x.isprintable() for x in parts):
        raise Problem("项目名或文件夹的写法不对。")
    return "/".join(parts)


def _files(place):
    folder = _home()/"copies"/hashlib.sha256(place.encode()).hexdigest()[:16]
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    return folder


def room(place):
    """Where the copy is. A folder of a large project gets a room of its own."""
    return Path.home()/"项目"/" - ".join(place.split("/"))


def _write(path, data):
    draft = path.with_name(f".{path.name}-{secrets.token_hex(4)}")
    draft.write_bytes(data if isinstance(data, bytes) else json.dumps(data, ensure_ascii=False).encode())
    os.replace(draft, path)


def _read(path, other=None):
    try:
        return json.loads(path.read_bytes())
    except (OSError, ValueError):
        return other


@contextlib.contextmanager
def _lock(path, limit=None, stop=lambda: False):
    """One at a time has it. Yields False when it stayed taken."""
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    end = None if limit is None else time.monotonic()+limit
    with open(path, "a") as file:
        while True:
            try:
                fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if stop() or end is not None and time.monotonic() > end:
                    yield False
                    return
                time.sleep(.1)
        yield file


def _sha(data):
    return hashlib.sha256(data).hexdigest()


# ---------- what is in the copy ----------
def _walk(root):
    found = {}
    for base, dirs, names in os.walk(root):
        made = any(BUILDS.fullmatch(n) for n in names)
        dirs[:] = [d for d in dirs if d.lower() not in BULK and not (made and d.lower() in BUILT) and not os.path.islink(os.path.join(base, d))]
        for name in names:
            path = Path(base, name)
            if name.endswith(THEIRS) or path.is_symlink() or not path.is_file():
                continue
            info = path.stat()
            found[path.relative_to(root).as_posix()] = (info.st_size, info.st_mtime_ns)
    return found


def _changes(place, doc):
    """What differs from the version Windows handed out: changed, new and removed files."""
    root, now = room(place), {}
    changed, new = [], []
    found = _walk(root) if root.is_dir() else {}
    for name, stamp in found.items():
        row = doc["files"].get(name)
        if row and row["at"] == list(stamp):
            continue
        sha = _sha((root/name).read_bytes()) if stamp[0] <= BIG else "large"
        if not row:
            new.append(name)
            now[name] = sha
        elif sha != row["given"]:
            changed.append(name)
            now[name] = sha
        elif time.time_ns()-stamp[1] > SETTLED:
            row["at"] = list(stamp)
    return changed, new, [name for name in doc["files"] if name not in found], now


def _document(place):
    return _read(_files(place)/"copy.json", dict(format=1, place=place, files={}, left=[], conflicts=[]))


def _keep(place, doc):
    _write(_files(place)/"copy.json", doc)


def _original(place, sha):
    return _files(place)/"originals"/sha


def _put(place, doc, name, row, data):
    """One file as Windows has it."""
    path = room(place)/name
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_symlink() or not path.resolve().is_relative_to(room(place).resolve()):
        raise Problem(f"副本里的「{name}」是一个链接，没有写入。请先删除这个链接。")
    draft = path.with_name(f".cvm-{secrets.token_hex(4)}")
    draft.write_bytes(data)
    if data[:2] == b"#!":
        draft.chmod(0o755)
    os.replace(draft, path)
    _know(place, doc, name, row, data)


def _know(place, doc, name, row, data):
    given = _sha(data)
    if b"\0" not in data[:8000]:
        kept = _original(place, given)
        kept.parent.mkdir(exist_ok=True)
        if not kept.exists():
            _write(kept, data)
    doc["files"][name] = dict(sha=row["sha"], given=given, masked=bool(row.get("masked")), at=None)  # looked at again next time, a change in the same moment has the same time


# ---------- from Windows ----------
def _tree(ask, place):
    while True:  # Windows reads in portions and remembers what it has read
        answer = ask("tree", path=place)
        if not answer.get("more"):
            return json.loads(zlib.decompress(base64.b64decode(answer["pack"])))


def _fetch(ask, place, names, left):
    """(name, row, bytes) for each file, many small ones in one message. left gets the ones that stay on Windows, with the reason."""
    names = list(names)
    while names:
        answer = ask("many", path=place, names=names[:1000])
        body, at = base64.b64decode(answer["body"]), 0
        for name, row in answer["files"].items():
            yield name, row, zlib.decompress(body[at:at+row["packed"]])
            at += row["packed"]
        left += [[name, why] for name, why in answer["left"].items()]
        done = set(answer["files"]) | set(answer["left"])
        for name in answer["large"]:
            data, row = b"", None
            done.add(name)
            try:
                while True:
                    part = ask("fetch", path=place+"/"+name, offset=len(data), **(dict(expected=row["sha256"]) if row else {}))
                    row, data = part, data+base64.b64decode(part["data"])
                    if part["next_offset"] is None:
                        break
            except Problem as problem:
                left.append([name, str(problem)])
                continue
            if _sha(data) != row["sha256"]:
                raise Problem("传输不完整，请重试。副本里原来的文件没有变化。")
            yield name, dict(sha=row["sha256"]), data
        if not done:
            raise Problem("Windows 没有给出这些文件，请重试。")
        names = [n for n in names if n not in done]


def _merged(mine, base, theirs):
    """(text, clean). diff3 belongs to every Ubuntu."""
    done = subprocess.run(["/usr/bin/diff3", "-m", "-L", "工作机", "-L", "原来", "-L", "Windows", str(mine), str(base), str(theirs)], capture_output=True)
    if done.returncode > 1:
        raise OSError("diff3")
    return done.stdout, done.returncode == 0


def _built(root):
    """Folders a build makes. They are not handed to Windows, so the answer names them."""
    rows = []
    for base, dirs, names in os.walk(root):
        made = any(BUILDS.fullmatch(n) for n in names)
        rows += [Path(base, d).relative_to(root).as_posix() for d in dirs if made and d.lower() in BUILT]
        dirs[:] = [d for d in dirs if d.lower() not in BULK and not (made and d.lower() in BUILT)]
    return rows[:8]


def _open_conflicts(place, doc):
    """Conflicts nobody has settled yet. Text is settled when the marks are gone, other files when the second version is gone."""
    root, left = room(place), []
    for name in doc["conflicts"]:
        path = root/name
        beside = path.with_name(path.name+THEIRS)
        if beside.exists() or path.is_file() and path.stat().st_size < BIG and MARKS.search(path.read_bytes()):
            left.append(name)
    doc["conflicts"] = left
    return left


def refresh(ask, place):
    """Brings the copy up to date. Own changes stay, both are put together, and what does not fit is marked."""
    doc, root = _document(place), room(place)
    if doc["files"] and not root.is_dir():
        doc["files"] = {}  # the whole copy was removed. That is no order to remove the files on Windows
    root.mkdir(parents=True, exist_ok=True)
    answer = _tree(ask, place)
    theirs = answer["files"]
    changed, new, gone, now = _changes(place, doc)
    touched, result = set(changed) | set(new) | set(gone), dict(new=0, updated=0, merged=[], removed=0)
    wanted = [n for n, row in theirs.items() if n not in doc["files"] or doc["files"][n]["sha"] != row["sha"]]
    room_left = shutil.disk_usage(root).free
    if sum(theirs[n]["size"] for n in wanted)*2+500_000_000 > room_left:
        raise Problem("工作机的磁盘空间不够放这个项目的副本。请先清理空间，或只打开项目里的一个文件夹。")
    try:
        for name, row, data in _fetch(ask, place, wanted, answer["left"]):
            path = root/name
            if name not in touched or not path.exists() and name in gone:
                result["new" if name not in doc["files"] else "updated"] += 1
                _put(place, doc, name, row, data)  # a file removed here and changed there comes back
                continue
            if _sha(path.read_bytes()) == _sha(data):
                _know(place, doc, name, row, data)
                continue
            before = _original(place, doc["files"][name]["given"]) if name in doc["files"] else None
            fits = b"\0" not in data[:8000] and b"\0" not in path.read_bytes()[:8000]
            beside = path.with_name(path.name+THEIRS)
            if fits:
                draft = _files(place)/("theirs-"+secrets.token_hex(4))
                empty = _files(place)/"nothing"
                empty.touch()
                try:
                    draft.write_bytes(data)
                    text, clean = _merged(path, before if before and before.exists() else empty, draft)
                finally:
                    draft.unlink(missing_ok=True)
                _write(path, text)
                (result["merged"] if clean else doc["conflicts"]).append(name)
            else:
                _write(beside, data)
                doc["conflicts"].append(name)
            _know(place, doc, name, row, data)
        for name in [n for n in doc["files"] if n not in theirs]:
            if name not in touched:
                (root/name).unlink(missing_ok=True)
                result["removed"] += 1
            del doc["files"][name]  # changed here, removed there: it stays as a new file
    finally:
        doc["conflicts"] = list(dict.fromkeys(doc["conflicts"]))
        doc["left"], doc["checked"] = answer["left"][:200], round(time.time())
        doc["left_count"] = len(answer["left"])
        _keep(place, doc)
    result["conflicts"] = _open_conflicts(place, doc)
    _keep(place, doc)
    return doc, {k: v for k, v in result.items() if v}


def _names(rows, most=40):
    return rows[:most]+([f"… 另外 {len(rows)-most} 个"] if len(rows) > most else [])


def _conflict(place, names):
    return dict(state="conflict", conflicts=_names(names), hint="这些文件在 Windows 和工作机上都改过，还没有写回。文字文件里用 <<<<<<< 工作机 和 >>>>>>> Windows 标出了两边的内容，"
                "改成最终内容并删掉标记。其他文件旁边放着 Windows 的版本（"+THEIRS+"），选定后删掉它。然后再保存一次。")


def hand_in(ask, place, title=None):
    """Everything that changed in the copy goes to Windows, together or not at all."""
    for attempt in range(3):
        doc, news = refresh(ask, place)
        if news.get("conflicts"):
            return dict(_conflict(place, news["conflicts"]), updated=news)
        changed, new, gone, now = _changes(place, doc)
        root, here, rows = room(place), {}, []
        for name in changed+new:
            if now[name] == "large":
                here[name] = "超过 30 MB"
            else:
                rows.append(name)
        while True:
            if not rows and not gone:
                return dict(state="saved", saved=0, **(dict(left_here=here) if here else {}), **(dict(updated=news) if news else {}))
            answer = _hand_over(ask, place, doc, rows, gone, now, title)
            if answer.get("state") == "changed":
                break
            refused = answer.get("refused") or {}
            if not refused:
                for name in rows:
                    path = root/name
                    data = path.read_bytes()
                    if _sha(data) == now[name]:
                        _know(place, doc, name, dict(sha=answer["files"][name], masked=doc["files"].get(name, {}).get("masked")), data)
                for name in gone if answer.get("removed") else ():
                    doc["files"].pop(name, None)
                _keep(place, doc)
                kept = [] if answer.get("removed") else gone
                return dict(state="saved", saved=len(rows), files=_names(rows), **(dict(removed=_names(gone)) if gone and not kept else {}),
                            **(dict(not_removed=_names(kept), hint="这些文件在副本里删掉了，但这个项目还没有自主开发授权，Windows 上的原件保留。") if kept else {}),
                            **(dict(left_here=here) if here else {}), **(dict(updated=news) if news else {}), **({k: answer[k] for k in ("missing", "backup", "undo", "hint") if answer.get(k)}))
            stuck = {n: why for n, why in refused.items() if n not in new}
            if stuck:
                return dict(state="refused", refused=stuck, hint="没有写回任何文件，Windows 上的原件都没有变化。处理好这些文件后再保存。")
            here.update(refused)  # new files that may not leave, such as built programs. The others can
            rows = [n for n in rows if n not in refused]
    raise Problem("Windows 上的文件一直在变化，这次没有写回。请稍后再保存一次，两边的内容都在。")


def _hand_over(ask, place, doc, rows, gone, now, title):
    tickets, changes, packet, size = [], [], [], 0

    def send():
        nonlocal packet, size
        if not packet:
            return
        ticket, at, whole = secrets.token_hex(16), 0, b"".join(packet)
        for at in range(0, len(whole), PART) if whole else ():
            ask("part", ticket=ticket, offset=at, data=base64.b64encode(whole[at:at+PART]).decode())
        tickets.append(dict(id=ticket, sha256=_sha(whole), size=len(whole)))
        packet, size = [], 0
    for name in rows:
        data = (room(place)/name).read_bytes()
        if _sha(data) != now[name]:
            raise Problem(f"「{name}」正在被别的程序改写，这次没有保存。请等它写完再试。")
        if size+len(data) > BIG:
            send()
        known = doc["files"].get(name)
        changes.append(dict(path=name, expected=known["sha"] if known else "new", sha256=now[name], size=len(data), ticket=len(tickets), offset=size, masked=bool(known and known["masked"])))
        packet.append(data)
        size += len(data)
    send()
    order = secrets.token_hex(16)  # asking again with the same number never does it twice
    while (answer := ask("apply", order=order, path=place, tickets=tickets, changes=changes, remove=[dict(path=n, expected=doc["files"][n]["sha"]) for n in gone], **(dict(title=title) if title else {}))).get("more"):
        pass
    return answer


# ---------- commands ----------
TOOLS = (("node", r"node|npm|npx|yarn|pnpm|tsc|vite|webpack"), ("build", r"gcc|g\+\+|cc|c\+\+|clang|clang\+\+|make|cmake|ninja|zig|meson"), ("git", r"git"),
         ("video", r"ffmpeg"), ("document", r"pandoc"))
MODULES = {"docx": "office", "openpyxl": "office", "pptx": "office", "xlsxwriter": "office", "lxml": "office", "PIL": "image", "pypdf": "pdf", "pypdfium2": "pdf", "reportlab": "pdf",
           "numpy": "data", "pandas": "data", "matplotlib": "data", "py7zr": "archive"}


CUT = re.compile(r"UNEXPECTED_EOF_WHILE_READING|connection reset by peer|connection aborted|connection timed out|read timed out|ECONNRESET|ETIMEDOUT|EAI_AGAIN|ENETUNREACH|"
                 r"temporary failure in name resolution|could not resolve host|network is unreachable", re.I)


def _needs(command, box):
    """The sets of tools whose programs are named and not there."""
    begins = r"(?:^|[\s;&|(`'\"/])"
    named = [name for name, words in TOOLS if name in box.LIST["sets"] and re.search(begins+"(?:"+words+r")(?=$|[\s;&|)`'\"])", command)]
    return [name for name in named if not (name == "git" and os.path.exists("/usr/bin/git"))]


def _venv(place, box):
    """Python packages of one project live in a folder of the copy and in no other project."""
    folder = room(place)/".venv"
    if (folder/"bin/python").exists() and (folder/"bin/pip").exists():
        return folder
    box._one("pip", lambda count: None)
    subprocess.run([sys.executable, "-I", "-m", "venv", "--without-pip", str(folder)], check=True, capture_output=True, timeout=120)
    site = next(folder.glob("lib/python3*/site-packages"))
    (site/"claudevm-pip.pth").write_text(f"{box._pack('pip')}\n", "utf8")
    for name in ("pip", "pip3"):
        (folder/"bin"/name).write_text('#!/bin/sh\nexec "$(dirname "$0")/python" -m pip "$@"\n')
        (folder/"bin"/name).chmod(0o755)
    return folder


def _surroundings(place, box, scratch):
    root, private = room(place), _files(place)/"home"
    private.mkdir(exist_ok=True, mode=0o700)
    if hasattr(box, "warm") and box.warm().is_dir() and not (private/".cache/zig").exists():
        shutil.copytree(box.warm(), private/".cache/zig")
    paths = [str(root/".venv/bin")] if (root/".venv/bin/python").exists() else []
    if (box.place()/"current/bin").is_dir():
        paths.append(str(box.place()/"current/bin"))
    env = dict(PATH=":".join([*paths, "/usr/local/bin", "/usr/bin", "/bin"]), HOME=str(private), TMPDIR=str(scratch), LANG="C.UTF-8", TERM="dumb", USER="claude", LOGNAME="claude",
               SHELL="/bin/bash", PROJECT_ROOT=str(root), PYTHONUTF8="1", PYTHONUNBUFFERED="1", PIP_DISABLE_PIP_VERSION_CHECK="1", PIP_NO_INPUT="1", npm_config_prefix=str(private/"npm"),
               npm_config_ignore_scripts="false", npm_config_update_notifier="false", npm_config_fund="false", npm_config_audit="false", GIT_TERMINAL_PROMPT="0", GIT_AUTHOR_NAME="Claude",
               GIT_AUTHOR_EMAIL="claude@localhost", GIT_COMMITTER_NAME="Claude", GIT_COMMITTER_EMAIL="claude@localhost")
    if (root/".venv/bin/python").exists():
        env["VIRTUAL_ENV"] = str(root/".venv")
    env.update({k: str(v) for k, v in (box.surroundings() if hasattr(box, "surroundings") else {}).items()})
    return env


def network():
    """Whether this machine has exactly the one way out that the gateway protects."""
    try:
        if {p.name for p in Path("/sys/class/net").iterdir()} != {"lo", "cvmws0"} or Path("/proc/sys/net/ipv6/conf/all/disable_ipv6").read_text().strip() != "1":
            return False
        ways = [line.split() for line in Path("/proc/net/route").read_text().splitlines()[1:]]
        ways = [w for w in ways if w[1] == "00000000"]
        if len(ways) != 1 or ways[0][0] != "cvmws0" or ways[0][2] != "01FC1DAC":  # 172.29.252.1
            return False
        servers = [line.split()[1] for line in Path("/run/systemd/resolve/resolv.conf").read_text().splitlines() if line.startswith("nameserver")]
        return servers == ["172.29.252.1"]
    except (OSError, IndexError):
        return False


# Landlock: what a command may do with files. Bits of <linux/landlock.h>
_READ, _FILE, _ALL = 0b1101, 0b100000000000111, 0b111111111111111


def _syscall(*args):
    libc = ctypes.CDLL(None, use_errno=True)
    result = libc.syscall(*[ctypes.c_long(x) if isinstance(x, int) else x for x in args])
    if result < 0:
        raise OSError(ctypes.get_errno(), os.strerror(ctypes.get_errno()))
    return result


def _filter(offline):
    """No local sockets (sign-in, desktop, sound, key rings), no line to Windows, and with offline no network either."""
    rows, refuse = [], 0x00050000 | 1
    one, pair = 41, 53  # the calls that make a connection end, and two that belong together
    ld = lambda at: rows.append((0x20, 0, 0, at))
    closed = [250, 248, 249, 321, 298, 323, 425, 426, 427, 165, 166, 101, 310, 311]  # keys, bpf, perf, io_uring, mounts, looking into other programs
    families = [1, 40]+([2, 10, 17] if offline else [])
    ld(4)
    rows.append((0x15, 1, 0, 0xC000003E))
    rows.append((0x06, 0, 0, refuse))
    ld(0)
    rows.append((0x35, 0, 1, 0x40000000))
    rows.append((0x06, 0, 0, refuse))
    for number in closed:
        rows += [(0x15, 0, 1, number), (0x06, 0, 0, refuse)]
    rows.append((0x15, 0, 1+2*len(families)+1, one))
    ld(16)
    for family in families:
        rows += [(0x15, 0, 1, family), (0x06, 0, 0, 0x00050000 | 13)]
    rows.append((0x06, 0, 0, 0x7fff0000))
    rows.append((0x15, 0, 4, pair))  # a pair of connected ends is how programs talk to their own children
    ld(24)
    rows.append((0x54, 0, 0, 0xf))
    rows += [(0x15, 0, 1, 2), (0x06, 0, 0, 0x00050000 | 13)]
    rows.append((0x06, 0, 0, 0x7fff0000))
    return rows


def confine(change, look, offline=False):
    """For this process and everything it starts, for good. Raises when the kernel cannot do it, then nothing is started."""
    libc = ctypes.CDLL(None, use_errno=True)
    abi = _syscall(444, None, 0, 1)
    rights = _ALL if abi >= 3 else _ALL & ~(1 << 14) if abi == 2 else _ALL & ~(3 << 13)
    ruleset = _syscall(444, ctypes.create_string_buffer(struct.pack("Q", rights)), 8, 0)
    for paths, right in ((look, _READ), (change, rights)):
        for path in paths:
            try:
                fd = os.open(path, os.O_PATH | os.O_CLOEXEC)
            except OSError:
                continue
            here = right if os.path.isdir(path) else right & _FILE
            _syscall(445, ruleset, 1, ctypes.create_string_buffer(struct.pack("=Qi", here & rights, fd)), 0)
            os.close(fd)
    if libc.prctl(38, 1, 0, 0, 0):
        raise OSError("no_new_privs")
    _syscall(446, ruleset, 0)
    os.close(ruleset)
    rows = _filter(offline)
    code = ctypes.create_string_buffer(b"".join(struct.pack("HBBI", *row) for row in rows))
    if libc.prctl(22, 2, ctypes.create_string_buffer(struct.pack("H6xQ", len(rows), ctypes.addressof(code)))):
        raise OSError("seccomp")


LOOK = ("/usr", "/bin", "/sbin", "/lib", "/lib64", "/lib32", "/etc", "/opt", "/proc", "/sys", "/run/systemd/resolve", "/var/cache/fontconfig", "/var/lib/dpkg/alternatives")
DEVICES = ("/dev/null", "/dev/zero", "/dev/full", "/dev/random", "/dev/urandom", "/dev/tty", "/dev/ptmx", "/dev/pts", "/dev/shm")


def inside(spec):
    """The last step before the command: this process gives up everything it does not need."""
    import resource
    os.umask(0o022)
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    with contextlib.suppress(OSError):
        Path("/proc/self/oom_score_adj").write_text("600")  # when memory runs out, this goes before the desktop
    os.nice(5)
    os.chdir(spec["cwd"])
    confine([*spec["change"], *DEVICES], [*LOOK, *spec["look"]], spec["offline"])
    os.execve("/bin/bash", ["bash", "-c", spec["command"]], spec["env"])


def _job(job_id):
    if not isinstance(job_id, str) or not re.fullmatch("ws-[0-9a-f]{24}", job_id):
        raise Problem("没有这个任务。工作机里的任务编号以 ws- 开头。")
    return _home()/"jobs"/job_id


def _alive(folder):
    with _lock(folder/"alive", limit=0) as free:
        return not free


def _list():
    jobs = _home()/"jobs"
    return sorted(jobs.glob("ws-*"), key=lambda p: p.stat().st_mtime, reverse=True) if jobs.is_dir() else []


def start(place, command, timeout=600, title=None, reads_only=False, sync=True, offline=False, folder="", bridge=None):
    place = _name(place)
    if not isinstance(command, str) or not command.strip() or len(command) > 64000 or "\0" in command:
        raise Problem("请写明要运行的命令。")
    if type(timeout) is not int or not 1 <= timeout <= 14400:
        raise Problem("timeout_sec 在 1 到 14400 秒之间。")
    if len([p for p in _list()[:80] if (_read(p/"state.json") or {}).get("state") in PENDING and _alive(p)]) >= 30:
        raise Problem("已有 30 个任务在运行或排队，这个任务没有提交。请等一些任务结束。")
    job_id = "ws-"+secrets.token_hex(12)
    path = _home()/"jobs"/job_id
    path.mkdir(parents=True, mode=0o700)
    _write(path/"spec.json", dict(place=place, command=command, timeout=timeout, title=title, reads_only=bool(reads_only), sync=bool(sync), offline=bool(offline), folder=folder))
    _write(path/"state.json", dict(job_id=job_id, project=place, title=title, state="queued", created=time.time(), reads_only=bool(reads_only)))
    for old in _list()[300:]:
        if not _alive(old):
            shutil.rmtree(old, ignore_errors=True)
    subprocess.Popen([sys.executable, "-I", "-B", str(bridge), "--work", job_id], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True, close_fds=True, cwd="/")
    return job_id


PENDING = ("queued", "updating", "preparing", "running", "saving")
SAYS = dict(queued="在排队，轮到时自动开始。", updating="正在从 Windows 取最新的文件。", preparing="正在准备缺少的工具。", running="正在运行。", saving="正在把改动写回 Windows。")


def status(job_id, out=0, err=0, wait=0):
    path, end = _job(job_id), time.monotonic()+min(max(wait, 0), 50)
    while True:
        state = _read(path/"state.json")
        if state is None:
            raise Problem("没有这个任务，或记录已过期。")
        if state["state"] not in PENDING:
            break
        if not _alive(path) and time.time()-state["created"] > 5:
            state = _read(path/"state.json")
            if state["state"] in PENDING:
                state.update(state="interrupted", hint="工作机重启过，或负责这个任务的程序被结束。副本里的改动都在。可以用 action=again 重跑。")
                _write(path/"state.json", state)
            break
        if time.monotonic() >= end:
            break
        time.sleep(.15)
    result = {k: v for k, v in state.items() if k not in ("created",) and v not in (None, [], {}, "")}
    if state["state"] == "queued":
        earlier = [s for s in (_read(p/"state.json") or {} for p in _list()[:80]) if s.get("state") in PENDING and s["job_id"] != job_id and s["created"] < state["created"]]
        result["ahead"] = 0 if state["reads_only"] else len([s for s in earlier if s["project"] == state["project"] and not s["reads_only"]]) or len(earlier)
    if state["state"] in SAYS:
        result["hint"] = SAYS[state["state"]]+"用这个 job_id 再查，不要重复提交。"
    for key, name, at in (("stdout", "out.txt", out), ("stderr", "err.txt", err)):
        with contextlib.suppress(OSError):
            size = (path/name).stat().st_size
            with (path/name).open("rb") as file:
                file.seek(min(max(0, at), size))
                data = file.read(16384)
            if len(data) == 16384:
                while data and data[-1] & 0xC0 == 0x80:
                    data = data[:-1]
                data = data[:-1] if data and data[-1] & 0xC0 == 0xC0 else data
            result.update({key: data.decode("utf8", "replace"), key+"_bytes": size, key+"_next_offset": at+len(data) if at+len(data) < size else None})
    return result


def cancel(job_id):
    path = _job(job_id)
    if not _alive(path):
        raise Problem("这个任务已经结束，不需要取消。")
    (path/"cancel").touch()
    return dict(job_id=job_id, state="cancelling")


def again(job_id, bridge):
    spec = _read(_job(job_id)/"spec.json")
    if spec is None:
        raise Problem("没有这个任务，或记录已过期。")
    if _alive(_job(job_id)):
        raise Problem("这个任务还在运行，不需要重跑。")
    return start(spec["place"], spec["command"], spec["timeout"], spec["title"], spec["reads_only"], spec["sync"], spec["offline"], spec["folder"], bridge)


def jobs():
    rows = []
    for path in _list()[:40]:
        state = _read(path/"state.json") or {}
        if state.get("state") in PENDING:
            state = status(path.name)
        rows.append({k: state[k] for k in ("job_id", "project", "title", "state", "ahead", "exit_code", "seconds", "started_at", "hint") if state.get(k) is not None})
    busy = [r for r in rows if r.get("state") in PENDING]
    return dict(active=busy, finished=[r for r in rows if r not in busy][:12])


def _children():
    parents = {}
    for entry in os.scandir("/proc"):
        if entry.name.isdigit():
            with contextlib.suppress(OSError, ValueError, IndexError):
                text = Path(entry.path, "stat").read_text()
                rest = text[text.rindex(")")+2:].split()
                if rest[0] != "Z":
                    parents.setdefault(int(rest[1]), []).append(int(entry.name))
    found, todo = [], [os.getpid()]
    while todo:
        mine = parents.get(todo.pop(), [])
        found += mine
        todo += mine
    return found


def _end(patience=3):
    """Everything the command started, however it was started."""
    stop = time.monotonic()+patience
    while rows := _children():
        for pid in rows:
            with contextlib.suppress(OSError):
                os.kill(pid, signal.SIGTERM if time.monotonic() < stop else signal.SIGKILL)
        time.sleep(.1)
        with contextlib.suppress(ChildProcessError):
            while os.waitpid(-1, os.WNOHANG)[0]:
                pass
        if time.monotonic() > stop+10:
            break


INSTALLS = re.compile(r"\b(pip3?|python3? -m pip)\s+(install|uninstall|sync)|\bnpm\s+(i|install|ci|add|update|uninstall|remove|rm)\b|\b(yarn|pnpm)\b")


@contextlib.contextmanager
def _recoverable(place, command):
    """Packages of the project as they were, in case installing goes wrong half way."""
    kept = []
    if INSTALLS.search(command):
        for name in (".venv", "node_modules"):
            folder, spare = room(place)/name, _files(place)/("before-"+name.strip("."))
            shutil.rmtree(spare, ignore_errors=True)
            if folder.is_dir() and not folder.is_symlink() and sum(p.lstat().st_size for p in folder.rglob("*")) < 400_000_000:
                shutil.copytree(folder, spare, symlinks=True)
                kept.append((folder, spare))
    outcome = dict(ok=True)
    try:
        yield outcome
    finally:
        for folder, spare in kept:
            if not outcome["ok"]:
                shutil.rmtree(folder, ignore_errors=True)
                os.rename(spare, folder)
                outcome["restored"] = True
            shutil.rmtree(spare, ignore_errors=True)


def work(job_id, ask, box):
    """A process of its own does the whole job, so it goes on when Claude is closed."""
    path = _job(job_id)
    spec, state = _read(path/"spec.json"), _read(path/"state.json")
    place, stopped = spec["place"], (path/"cancel").exists
    ctypes.CDLL(None).prctl(36, 1, 0, 0, 0)  # what loses its parent comes to this process

    def say(**more):
        state.update(more)
        _write(path/"state.json", state)
    with _lock(path/"alive"):
        try:
            _work(path, spec, state, say, ask, box, place, stopped)
        except Problem as problem:
            say(state="failed", stage=state["state"], error=str(problem))
        except Exception as error:
            say(state="failed", stage=state["state"], error=f"没有完成（{type(error).__name__}: {str(error)[:200]}）。副本里的改动都在，Windows 上没有写到一半的文件。")
        finally:
            _end()
            shutil.rmtree(path/"tmp", ignore_errors=True)


def _work(path, spec, state, say, ask, box, place, stopped):
    files, began = _files(place), time.monotonic()
    reads = spec["reads_only"]
    if spec["sync"]:
        # Whoever only reads waits for nobody. While another command changes the copy, it sees the files as they are, like in a second window.
        with _lock(files/"turn", stop=stopped, limit=0 if reads and _document(place)["files"] else None) as mine:
            if mine:
                say(state="updating", started_at=time.strftime("%Y-%m-%d %H:%M:%S"))
                _, news = refresh(ask, place)
                if news:
                    say(updated=news)
                if news.get("conflicts") and not reads:
                    return say(**dict(_conflict(place, news["conflicts"]), state="failed", reason="conflict"))
                say(state="queued")
    if not room(place).is_dir():
        raise Problem("工作机里还没有这个项目的副本。请先用 workstation_project(action='open')。")
    with contextlib.ExitStack() as held:
        if not reads and not held.enter_context(_lock(files/"turn", stop=stopped)):
            return say(state="cancelled", hint="排队时已取消，没有运行。")
        slot = None
        while not slot:  # a free place among all projects
            if stopped():
                return say(state="cancelled", hint="排队时已取消，没有运行。")
            for number in range(TOGETHER+2*reads):  # there is always room for a quick look
                slot = held.enter_context(_lock(_home()/f"slot-{number}", limit=0))
                if slot:
                    break
            else:
                time.sleep(.3)
        missing = _needs(spec["command"], box)
        if missing:
            say(state="preparing", tools=missing)
            while box.prepare(missing)["state"] != "ready":
                if stopped():
                    return say(state="cancelled", hint="已取消，没有运行。工具会继续准备完。")
        if not reads and (re.search(r"\bpip3?\b", spec["command"]) or any((room(place)/n).is_file() for n in ("requirements.txt", "pyproject.toml", "setup.py"))):
            _venv(place, box)
        say(state="running", started_at=time.strftime("%Y-%m-%d %H:%M:%S"))
        code, took, more = _run(path, spec, place, box, stopped)
        saved = {}
        if spec["sync"] and not reads and code == 0:
            say(state="saving", exit_code=code)
            saved = dict(handed_in=hand_in(ask, place, spec["title"]))
        elif not reads:
            doc = _document(place)
            changed, new, gone, _ = _changes(place, doc)
            if changed or new or gone:
                saved = dict(kept_here=_names(changed+new+gone), kept_note="命令没有成功，这些改动留在工作机的副本里，没有写回 Windows。改好后再运行一次，或用 workstation_project(action='save') 写回。"
                             if spec["sync"] else "改动留在工作机的副本里。用 workstation_project(action='save') 写回 Windows。")
        if code == 0 and not reads and (built := _built(room(place))):
            more.update(built=built, built_note="构建产物留在工作机的副本里，不会自动写回 Windows。要交付时把需要的文件放到项目的其他文件夹，再保存。")
    outcome = "cancelled" if stopped() and code is None else "timed_out" if code is None else "completed" if code == 0 else "failed"
    say(state=outcome, exit_code=code, seconds=round(took, 1), **more, **saved)


def _run(path, spec, place, box, stopped):
    root = room(place)
    where = (root/spec["folder"]).resolve()
    if not where.is_relative_to(root.resolve()) or not where.is_dir():
        raise Problem("找不到这个文件夹。cwd 要写成项目里的相对路径。")
    scratch = path/"tmp"
    scratch.mkdir(exist_ok=True, mode=0o700)
    protected = network()
    offline = spec["offline"] or not protected
    private = _files(place)/"home"
    env = _surroundings(place, box, scratch)
    change = [str(private), str(scratch)]+([] if spec["reads_only"] else [str(root)])
    if spec["reads_only"]:
        env.update(PYTHONDONTWRITEBYTECODE="1", PYTEST_ADDOPTS="-p no:cacheprovider")
    look = [str(box.place()), str(root)]
    order = dict(cwd=str(where), command=spec["command"], env=env, change=change, look=look, offline=offline)
    more = dict(place="工作机", network="已断网" if offline else "工作机的固定出口", **({} if protected else dict(network_note="工作机的网络和受保护的出口不一致，这次在断网状态下运行。")))
    began = time.monotonic()
    with _recoverable(place, spec["command"]) as outcome, (path/"out.txt").open("wb") as out, (path/"err.txt").open("wb") as err, (path/"order.json").open("w+b") as given:
        given.write(json.dumps(order).encode())
        given.seek(0)
        child = subprocess.Popen([sys.executable, "-I", "-B", str(Path(__file__).resolve()), "--inside"], stdin=given, stdout=out, stderr=err, env={"LANG": "C.UTF-8"}, start_new_session=True)
        code = None
        while True:
            code = child.poll()
            if code is not None:
                break
            if stopped() or time.monotonic()-began > spec["timeout"]:
                break
            time.sleep(.05)
        left = len([pid for pid in _children() if pid != child.pid])
        if left and code is not None:
            more["left_stopped"] = left  # nothing goes on in the background after the job is reported as done
        _end(3 if left or code is None else 0)
        outcome["ok"] = code == 0
    if outcome.get("restored"):
        more["packages"] = "安装没有完成，项目的依赖已恢复到安装前。"
    if code is None and not stopped():
        more["error"] = f"超过 {spec['timeout']} 秒没有结束，已停止。已经产生的输出和改动保留。"
    with contextlib.suppress(OSError):
        tail = (path/"err.txt").read_bytes()[-6000:].decode("utf8", "replace")
        module = re.findall(r"No module named ['\"]([\w.]+)", tail)
        if code and module:
            name = module[-1].split(".")[0]
            more["hint"] = (f"缺少 Python 包 {name}。" + (f"用 workstation_tools(action='prepare', sets=['{MODULES[name]}']) 准备后重跑。" if name in MODULES else "在这个项目里运行 pip install 安装它，不影响其他项目。"))
        elif code and (lost := re.findall(r"(\S+): command not found", tail)):
            more["hint"] = f"工作机里没有 {lost[-1]}。先用 workstation_tools(action='status') 查看可以准备的工具，不需要用户安装。"
        elif code and CUT.search(tail):
            more["hint"] = ("这条命令运行时没有网络，所以连不上。" if offline else
                            "联网时连接断开了。工作机只走受保护的固定出口，出口断开时不会改走别的网络。直接重跑一次；连续失败就请用户检查固定出口，不要改到 Windows 本机上下载。")
    return code, time.monotonic()-began, more


# ---------- what sessions call ----------
@contextlib.contextmanager
def _mine(place):
    with _lock(_files(place)/"turn", limit=20) as free:
        if not free:
            raise Problem("这个副本里正在运行命令。请用 workstation_run(action='jobs') 查看，等它结束后再试。")
        yield


def _shown(place, doc):
    changed, new, gone, _ = _changes(place, doc)
    return dict(project=place, local_path=str(room(place)), files=len(doc["files"]), **{k: _names(v) for k, v in (("changed", changed), ("new", new), ("removed", gone)) if v})


def project(ask, action, place):
    place = _name(place)
    if action == "status":
        doc = _document(place)
        if not doc["files"] and not room(place).is_dir():
            return dict(project=place, state="none", hint="工作机里还没有这个项目的副本。用 action=open 打开。")
        return dict(_shown(place, doc), conflicts=_open_conflicts(place, doc), last_checked=time.strftime("%m-%d %H:%M", time.localtime(doc.get("checked", 0))))
    with _mine(place):
        if action in ("open", "update"):
            doc, news = refresh(ask, place)
            left = doc["left"]
            return dict(_shown(place, doc), updated=news, **(dict(left_out=left[:30], left_out_count=doc["left_count"]) if left else {}),
                        **(_conflict(place, news["conflicts"]) if news.get("conflicts") else {}),
                        note="在 local_path 里直接编辑和运行。改完用 action=save 写回 Windows。遮住的密码显示为 ●●●●●●，保留原样就不会被改动。" if action == "open" else "已是最新。")
        if action == "save":
            return hand_in(ask, place)
    raise Problem("action 只能是 open、update、status 或 save。")


def describe():
    """For the list of tools a new session sees."""
    rows = [_read(p) for p in (_home()/"copies").glob("*/copy.json")] if (_home()/"copies").is_dir() else []
    return [r["place"] for r in rows if r and r.get("files")][:20]


if __name__ == "__main__" and sys.argv[1:] == ["--inside"]:
    order = json.loads(sys.stdin.buffer.read())
    with open(os.devnull, "rb") as nothing:
        os.dup2(nothing.fileno(), 0)
    try:
        inside(order)
    except OSError as error:
        print(f"没有运行：这台工作机的系统不能把命令限制在项目里（{error}）。", file=sys.stderr)
        raise SystemExit(126)
