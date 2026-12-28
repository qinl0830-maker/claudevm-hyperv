#!/usr/bin/python3
"""Keeps the small ClaudeVM programs inside the workstation at the version Windows expects.

Every change is backed up first and can be undone. Files somebody edited by hand are left alone
unless the owner agrees to replace them. Nothing here reads chats, accounts or project files."""
import contextlib
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import zlib

HELPERS = (
    ("paste_guest.py", "cvm-manual-paste.desktop", "工作机手动粘贴", "--listen"),
    ("ctrl_v.py", "cvm-ctrl-v.desktop", "Claude 粘贴快捷键", "--start"),
    ("claude_window.py", "cvm-window.desktop", "Claude 窗口入口", "--listen"),
    ("native_ime.py", "cvm-input.desktop", "Windows 输入法", "--start"),
)
GROUPS = ({"paste_guest.py", "ctrl_v.py"}, {"claude_window.py", "native_ime.py"})
BRIDGE = "bridge.py"
CLIENT = "windows_files.py"
LIBRARIES = ("toolbox.py", "workroom.py", "drive_link.py", "drive_mount.py")
KEY = re.compile(rb'KEY=bytes\.fromhex\("(PAIR_KEY|[0-9a-f]{64})"\)')
BLANK = b'KEY=bytes.fromhex("PAIR_KEY")'
LIMIT = 3 * 1024 * 1024
KEEP = 5
# Released versions from before this file kept its own list. Digests are taken without the pairing key.
EARLIER = frozenset((
    "e2b17e3811e166433fd42443a8ac0ac5200c417aa7137243fb99cdf92315cb6b",  # bridge 1.1
    "62831ce9583981d6fbb2122e525c59acacfc1c91bbe38b01c55e1948f83148ba",  # paste_guest 1.1
    "ea3f65d77dca4c9215df21ac89f423d55e1f3c30ec8799dac1dde07fb7c25b56",  # ctrl_v 1.1
    "739e47a0ae55385784b6ed9dd6e116ece428575261d443dd4646093e5bdecbf1",  # claude_window 1.1
    "212d6993de4da27f5b3f2c538ede41571f01d0e7a3c728263cb4b224772b6b8a",  # native_ime 1.2
    "d38e995f6e32a1981dda12fa363644094c8dafdcd99e7b7244ef2f3ad00e5263",  # claude_window 1.2
    "d7e0b1a37db71b94ff3af374c876b4f1fba3c244c19f8918404423c258280543",  # bridge before 1.1
    "e4b72867b1b7a1de45b95d77cb9ea381759d6f654687987e640cf8df0759d729",  # bridge before 1.1
    "7ecd6a0e70cdca6f92e9029a20cee1452b4128666185223b5a1cf8c9d80078c0",  # claude_window before 1.1
    "cad2b48dbdb67b08eb2e5e70045fb88b99ee1375047b8fd82dbe2d17847e9af8",  # ctrl_v before 1.1
))


class Edited(ValueError):
    """Somebody changed these files. They are replaced only when the owner says so."""


def digest(data):
    return hashlib.sha256(KEY.sub(BLANK, data.replace(b"\r\n", b"\n"))).hexdigest()


def exact(data):
    return hashlib.sha256(data).hexdigest()


def base(home):
    return home / ".local/share/cvm-hostfiles"


def entry(home, name, title, arg):
    return ("[Desktop Entry]\nType=Application\nName=" + title + '\nExec=/usr/bin/python3 -I -B "' +
            str(base(home) / name) + '" ' + arg + "\nX-GNOME-Autostart-enabled=true\n").encode()


def checked(home, path):
    """A plain file of our own at a plain place, or nothing yet."""
    if path.resolve() != path or path.is_symlink() or not path.is_relative_to(home):
        raise ValueError("助手路径包含链接，已停止。")
    if not path.exists():
        return None
    info = path.lstat()
    if not path.is_file() or info.st_nlink != 1 or info.st_size > LIMIT:
        raise ValueError("助手位置被其他内容占用，已停止。")
    return path.read_bytes()


def pair_key(home):
    data = checked(home, base(home) / BRIDGE)
    found = KEY.search(data or b"")
    return found[1] if found and found[1] != b"PAIR_KEY" else None


def with_key(data, key):
    return KEY.sub(b'KEY=bytes.fromhex("' + key + b'")', data)


def recorded(home):
    try:
        data = json.loads((base(home) / "installed.json").read_bytes())
        return {k: v for k, v in data["files"].items() if isinstance(v, str)}
    except (OSError, ValueError, KeyError, AttributeError, TypeError):
        return {}


def installed(home):
    """The helper files that exist now, by digest without the key."""
    result = {}
    for name in [BRIDGE, *LIBRARIES] + [row[0] for row in HELPERS]:
        data = checked(home, base(home) / name)
        if data is not None:
            result[name] = digest(data)
    return result


def in_use(home):
    """Groups the owner switched on earlier, including a part that joined the group later."""
    have = set(installed(home))
    return set().union(*(group for group in GROUPS if group & have))


def wanted(home, files, selected, key):
    if any(c in home.as_posix() for c in '"\n\r\\%$`'):
        raise ValueError("当前用户路径包含不支持的字符。")
    result = {}
    if CLIENT in files and (key or KEY.search(files[CLIENT])[1] != b"PAIR_KEY"):
        result[base(home) / BRIDGE] = with_key(files[CLIENT], key) if key else files[CLIENT]
        result.update({base(home) / name: files[name] for name in LIBRARIES if name in files})
    for name, shortcut, title, arg in HELPERS:
        if name in selected:
            result[base(home) / name] = files[name]
            result[home / ".config/autostart" / shortcut] = entry(home, name, title, arg)
    return result


def compare(home, plan):
    """What each file needs: new, same, older or edited."""
    known = recorded(home)
    state = {}
    for path, data in plan.items():
        old = checked(home, path)
        if old is None:
            state[path] = "new"
        elif old == data:
            state[path] = "same"
        elif path.suffix == ".desktop":
            # Our own start entry with another title or a switch the desktop added is still ours.
            run = [row for row in data.splitlines() if row.startswith(b"Exec=")]
            state[path] = "older" if run == [r for r in old.splitlines() if r.startswith(b"Exec=")] else "edited"
        else:
            now = digest(old)
            state[path] = "older" if now in EARLIER or now == known.get(path.name) or now == digest(data) else "edited"
    return state


def replace(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".cvm-", delete=False) as out:
        out.write(data)
        out.flush()
        os.fsync(out.fileno())
        os.fchmod(out.fileno(), 0o600)
    os.replace(out.name, path)


@contextlib.contextmanager
def alone(home):
    import fcntl
    base(home).mkdir(parents=True, exist_ok=True, mode=0o700)
    with (base(home) / "update.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError("另一次更新正在进行，请稍后再试。") from None
        yield


def running(target):
    """Our own helper processes only: this user, this exact script."""
    found = []
    for folder in Path("/proc").glob("[0-9]*"):
        try:
            if folder.stat().st_uid != os.getuid():
                continue
            args = (folder / "cmdline").read_bytes().split(b"\0")
        except OSError:
            continue
        if args and args[0].startswith(b"/usr/bin/python3") and os.fsencode(target) in args[1:5]:
            found.append(int(folder.name))
    return found


def stop(target):
    pids = running(target)
    for sig, limit in ((signal.SIGTERM, 3), (signal.SIGKILL, 2)):
        for pid in pids:
            with contextlib.suppress(ProcessLookupError):
                os.kill(pid, sig)
        end = time.monotonic() + limit
        while time.monotonic() < end:
            pids = [pid for pid in pids if pid in running(target)]
            if not pids:
                return
            time.sleep(.05)
    if pids:
        raise RuntimeError("helper did not stop")


def backup_order(folder):
    # Old names ended in a random value. Within the same second that was not creation order.
    match = re.fullmatch(r"[0-9]{8}-[0-9]{6}-v([0-9]{1,24})-[0-9a-f]{6}", folder.name)
    if match:
        return (1, int(match[1]))
    return (0, (folder / "list.json").stat().st_mtime_ns)


def backups(home):
    root = base(home) / "backup"
    if root.is_symlink() or not root.is_dir():
        return []
    return sorted((p for p in root.glob("[0-9]*") if not p.is_symlink()
                   and not (p / "list.json").is_symlink() and (p / "list.json").is_file()), key=backup_order)


def put_back(home, folder, rows):
    """Return every file to how it was. A file that changed again since then stays as it is."""
    kept = []
    for row in reversed(rows):
        path = home / row["path"]
        now = checked(home, path)
        if now is not None and exact(now) not in (row["after"], row["before"]):
            kept.append(path.name)
        elif row["before"] is None:
            path.unlink(missing_ok=True)
        elif now is None or exact(now) != row["before"]:
            data = (folder / row["copy"]).read_bytes()
            if exact(data) != row["before"]:
                raise ValueError("备份文件不完整，已停止。")
            replace(path, data)
    return kept


def restart(home, names):
    """Replace the running helpers, all at once so pasting and typing pause only for a moment."""
    rows = [(base(home) / name, arg) for name, _, _, arg in HELPERS if name in names]
    for target, _ in rows:
        stop(target)
    started = [subprocess.Popen(["/usr/bin/python3", "-I", "-B", str(target), arg], cwd=target.parent,
                                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                start_new_session=True) for target, arg in rows if target.is_file()]
    time.sleep(.6 if started else 0)
    if any(proc.poll() is not None for proc in started):
        raise RuntimeError("helper did not start")


def apply(home, files, selected, key=None, release="", replace_edited=False, run=True):
    """Install or update in one step. Either everything is new afterwards or everything is as before."""
    with alone(home):
        old_key = pair_key(home)
        if key and old_key and old_key != key:
            raise ValueError("这台工作机已和另一套 ClaudeVM 配对，原文件已保留。")
        plan = wanted(home, files, selected, key or old_key)
        state = compare(home, plan)
        edited = sorted(path.name for path, value in state.items() if value == "edited")
        if edited and not replace_edited:
            raise Edited("这些助手被改动过，已保留：" + "、".join(edited))
        todo = [path for path, value in state.items() if value != "same"]
        names = {path.name for path in todo} & {row[0] for row in HELPERS}
        if any(path.name in ("drive_mount.py", "drive_link.py") for path in todo) and "claude_window.py" in selected:
            names.add("claude_window.py")
        if todo:
            root = base(home) / "backup"
            if root.is_symlink():
                raise ValueError("助手路径包含链接，已停止。")
            root.mkdir(mode=0o700, exist_ok=True)
            # The update lock serializes writers. A sequence also survives a clock correction.
            previous = backups(home)
            sequence = 1
            if previous:
                modern, last = backup_order(previous[-1])
                if modern:
                    sequence = last + 1
            folder = root / (time.strftime("%Y%m%d-%H%M%S-") + f"v{sequence:019d}-" + secrets.token_hex(3))
            folder.mkdir(mode=0o700)
            rows = []
            for i, path in enumerate(todo):
                old = checked(home, path)
                row = {"path": path.relative_to(home).as_posix(), "before": None, "after": exact(plan[path])}
                if old is not None:
                    row.update(before=exact(old), copy=str(i) + ".old")
                    replace(folder / row["copy"], old)
                rows.append(row)
            note = {"release": release, "at": time.strftime("%Y-%m-%d %H:%M:%S"), "files": rows}
            replace(folder / "list.json", json.dumps(note, ensure_ascii=False).encode())
            before = (base(home) / "installed.json").read_bytes() if recorded(home) else None
            try:
                for path in todo:
                    replace(path, plan[path])
                known = recorded(home)
                known.update({p.name: digest(plan[p]) for p in plan if p.suffix == ".py"})
                replace(base(home) / "installed.json", json.dumps({"release": release, "files": known}).encode())
                if run:
                    restart(home, names)
            except Exception:
                put_back(home, folder, rows)
                if before is None:
                    (base(home) / "installed.json").unlink(missing_ok=True)
                else:
                    replace(base(home) / "installed.json", before)
                shutil.rmtree(folder)
                if run:
                    with contextlib.suppress(Exception):
                        restart(home, names)
                raise ValueError("更新没有完成，已恢复为原来的助手。") from None
            for extra in backups(home)[:-KEEP]:
                shutil.rmtree(extra)
        return [path.name for path in todo]


def undo(home, run=True):
    """Go back to the helpers from before the latest update."""
    with alone(home):
        saved = backups(home)
        if not saved:
            raise ValueError("没有可以退回的版本。")
        folder = saved[-1]
        rows = json.loads((folder / "list.json").read_bytes())["files"]
        kept = put_back(home, folder, rows)
        (base(home) / "installed.json").unlink(missing_ok=True)
        known = {Path(row["path"]).name: digest((folder / row["copy"]).read_bytes())
                 for row in rows if row["before"] and row["path"].endswith(".py")}
        replace(base(home) / "installed.json", json.dumps({"release": "", "files": known}).encode())
        names = {Path(row["path"]).name for row in rows}
        shutil.rmtree(folder)
        if run:
            restart(home, names)
        return kept


def report(home, **row):
    replace(base(home) / "update-result.json", json.dumps(row, ensure_ascii=False).encode())


def cold_picker(home, package):
    """Offline upgrade before the desktop session. Pairing never leaves this user."""
    if not pair_key(home) or "claude_window.py" not in in_use(home):
        return False
    files = {name: text.encode() for name, text in package["files"].items()}
    if KEY.findall(files[CLIENT]) != [b"PAIR_KEY"]:
        raise ValueError("Offline helpers must not contain a key")
    if not {"drive_mount.py", "drive_link.py", "claude_window.py"} <= set(files):
        raise ValueError("Incomplete picker helpers")
    apply(home, files, in_use(home), release=package["release"], run=False)
    return True


def main(folder):
    """Started by the window helper after it checked the signature of the whole package."""
    os.umask(0o077)
    home = Path.home()
    release = ""
    try:
        package = json.loads(zlib.decompress((folder / "package").read_bytes()))
        files = {k: v.encode() for k, v in package["files"].items()}
        release = str(package["release"])[:20]
        time.sleep(.6)  # the window helper still has to answer Windows before it is replaced
        changed = apply(home, files, in_use(home), release=release)
        report(home, ok=True, release=release, changed=changed)
    except Edited as error:
        report(home, ok=False, release=release, reason="edited", text=str(error))
    except Exception as error:
        report(home, ok=False, release=release, reason="failed", text=str(error) if type(error) is ValueError else "")
    finally:
        shutil.rmtree(folder, ignore_errors=True)


if __name__ == "__main__":
    if sys.argv[1:] == ["--cold-picker"]:
        import pwd
        if (os.getuid() == 0 or os.geteuid() != os.getuid() or pwd.getpwuid(os.getuid()).pw_name != "claude"
                or Path.home() != Path("/home/claude") or Path.home().resolve() != Path.home()):
            raise SystemExit(2)
        os.umask(0o077)
        data = Path(__file__).with_name("guest-helpers.bin").read_bytes()
        try:
            cold_picker(Path.home(), json.loads(zlib.decompress(data)))
        except (OSError, ValueError, KeyError):
            raise SystemExit(1)
        raise SystemExit(0)
    if os.getuid() == 0 or len(sys.argv) != 3 or sys.argv[1] != "--apply":
        raise SystemExit(2)
    main(Path(sys.argv[2]))
