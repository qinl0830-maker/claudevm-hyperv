"""Folders the Windows owner added as projects without moving or copying them.

Only a window the owner answers writes this list. Claude knows a project by its name. Other ordinary folders of this PC are
known by their full path, unless the owner chose the strict mode. Looking at them is free. Before the first change there, the
owner is asked once for that folder, and it is on the list from then on."""
import ctypes
import json
import os
import re
import sys
import tempfile
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import files as f

LIMIT = 40
NAME = re.compile(r"[\w\u4e00-\u9fff][\w\u4e00-\u9fff .()（）-]{0,63}")
_seen = {}


def _file():
    return f.policy.local(f.BASE/"places.json")


def _identity(path):
    st = path.stat()
    if not st.st_ino:
        raise ValueError("这个磁盘不能记录文件夹身份，请换一个本机磁盘。")
    return f"{st.st_dev}:{st.st_ino}:{st.st_birthtime_ns}"


def load():
    """{name: {"path", "id"}}. A damaged list grants nothing."""
    path = _file()
    try:
        st = path.stat()
    except FileNotFoundError:
        return {}
    key = (str(path), st.st_mtime_ns, st.st_size, st.st_ino)
    if _seen.get("key") != key:
        if st.st_nlink != 1 or st.st_size > 256*1024:
            raise ValueError("项目文件夹清单异常，请在 Windows 重新添加。")
        try:
            doc = json.loads(path.read_bytes())
            rows = {k: dict(path=str(v["path"]), id=str(v["id"])) for k, v in doc["places"].items()}
        except (ValueError, KeyError, TypeError, AttributeError):
            raise ValueError("项目文件夹清单异常，请在 Windows 重新添加。") from None
        _seen.update(key=key, rows=rows)
    return _seen["rows"]


def _find(name):
    if not isinstance(name, str):
        return None
    for known, row in load().items():
        if known.casefold() == name.casefold():
            return known, row
    return None


def root(name):
    """The real folder of an added project, or None for an ordinary one."""
    found = _find(name)
    if not found:
        return None
    path = f.access.ordinary(found[1]["path"])
    try:
        same = path.is_dir() and _identity(path) == found[1]["id"]
    except OSError:
        same = False
    if not same:
        # A different folder at the same place never inherits the permission.
        raise ValueError(f"项目「{found[0]}」的文件夹已移动、更换或不在线。请在 Windows 重新添加。")
    return path


def names():
    result = {}
    for name in sorted(load(), key=str.casefold):
        try:
            result[name] = root(name)
        except (ValueError, OSError):
            continue
    return result


def resolve(parts):
    if parts:
        path = root(parts[0])
        if path is not None:
            return path.joinpath(*parts[1:])
    return f.PROJECTS.joinpath(*parts)


def rel(path):
    """The name Claude knows a file by, such as 合同/报价.xlsx. Outside all projects this is the full path."""
    path, best = Path(path), None
    if path.is_relative_to(f.PROJECTS):
        return path.relative_to(f.PROJECTS)
    for name, row in load().items():
        if path.is_relative_to(row["path"]) and (best is None or len(row["path"]) > len(best[1])):
            best = name, row["path"]  # a folder that was added by itself comes before the larger one around it
    if best:
        return Path(best[0])/path.relative_to(best[1])
    if path.is_absolute() and not f.access.strict():
        return path
    raise ValueError("invalid path")


def inside(path):
    """Whether a real place belongs to a project."""
    try:
        return not rel(path).is_absolute()
    except ValueError:
        return False


# ---------- the rest of this PC ----------
WINDOWS = {"windows", "windows.old", "program files", "program files (x86)", "programdata", "recovery", "perflogs", "msocache", "documents and settings"}
_edge = {}


def full(text):
    """The place a complete Windows path names, or None for a path that begins with a project."""
    text = text.strip().strip('"')
    start = re.match(r"(?:~|%(USERPROFILE|OneDrive|OneDriveConsumer|OneDriveCommercial|PUBLIC)%)(?=[\\/]|$)", text, re.I)
    if start:
        text = os.environ.get(start[1].upper() if start[1] else "USERPROFILE", "")+text[start.end():]
    if not re.match(r"[A-Za-z]:([\\/]|$)", text):
        return None
    parts = [part for part in re.split(r"[\\/]+", text[2:]) if part]
    for part in parts:
        if f.access.odd(part):
            raise f.access.closed(part, True)
    return Path(text[0].upper()+":\\", *parts)


def _low(path):
    return os.path.normcase(str(path)).rstrip("\\")+"\\"


def _edges():
    names = "SystemRoot", "ProgramFiles", "ProgramFiles(x86)", "ProgramW6432", "ProgramData", "USERPROFILE"
    key = (*(os.environ.get(name) or "" for name in names), str(f.BASE), str(f.VM))
    if _edge.get("key") != key:
        _edge.update(key=key, system=[_low(k) for k in key[:5] if k], home=_low(key[5]) if key[5] else "", own=[_low(k) for k in key[6:]])
    return _edge["system"], _edge["home"], _edge["own"]


def zone(path):
    """Why a place stays closed wherever it is reached from, or None: Windows itself, what programs keep for this user, other
    people of this PC, and the programs of ClaudeVM."""
    system, home, own = _edges()
    here = _low(path)
    parts = here.split("\\")[1:-1]
    if not parts:
        return None
    if parts[0] in WINDOWS or parts[0].startswith("$") or any(here.startswith(x) for x in system):
        return f.access.Refusal("system", "这里是 Windows 或已安装程序的文件夹，文件工具不打开。", "想知道程序的位置、版本或用法，用 project_command 查询。")
    if any(here.startswith(x) for x in own):
        return f.access.Refusal("program", "这里是 ClaudeVM 自己正在使用的程序目录，不对 Claude 开放。", "如果要改源码，请使用另外存放的开发副本。")
    person = parts[2:] if parts[0] == "users" else []
    if home and here.startswith(home):
        person = here[len(home):].split("\\")[:-1]
    elif home:
        people = home.rstrip("\\").rpartition("\\")[0]+"\\"
        if here.startswith(people) and here != people and here[len(people):].split("\\")[0] != "public":
            return f.access.Refusal("person", "这是另一个 Windows 用户的文件夹，不对 Claude 开放。")
    if person and (person[0] == "appdata" or person[0].startswith((".", "ntuser"))):
        return f.access.Refusal("private", "这里是程序存放登录信息和个人设置的地方，不对 Claude 开放。", "需要里面的某个普通文件时，请用户把它复制到别的文件夹。")
    return None


def _known(number):
    """One of the folders Windows keeps for a user. It may have been moved to another disk or into OneDrive."""
    import uuid
    found = ctypes.c_wchar_p()
    shell, ole = ctypes.WinDLL("shell32"), ctypes.WinDLL("ole32")
    shell.SHGetKnownFolderPath.argtypes = [ctypes.c_char_p, ctypes.c_uint32, ctypes.c_void_p, ctypes.POINTER(ctypes.c_wchar_p)]
    ole.CoTaskMemFree.argtypes = [ctypes.c_wchar_p]
    if shell.SHGetKnownFolderPath(uuid.UUID(number).bytes_le, 0x4000, None, ctypes.byref(found)):  # does not create it
        return None
    try:
        return Path(found.value)
    finally:
        ole.CoTaskMemFree(found)


def common():
    """[(what people call it, folder)] for desktop, documents and downloads."""
    rows = []
    for words, number in (("桌面", "b4bfcc3a-db2c-424c-b029-7fe99a87c641"), ("文档", "fdd39ad0-238f-46af-adb4-6c85480369c7"),
                          ("下载", "374de290-123f-4565-9164-39c4925e467b")):
        try:
            path = _known(number)
            if path and path.is_dir() and not zone(path):
                rows.append((words, f.access.followed(path)))
        except (OSError, ValueError):
            continue
    return rows


def drives():
    k = ctypes.windll.kernel32
    mask = k.GetLogicalDrives()
    found = [Path(chr(65+i)+":\\") for i in range(26) if mask >> i & 1]
    return [path for path in found if k.GetDriveTypeW(str(path)) in (2, 3) and os.path.isdir(path)]


# ---------- the first change in a folder ----------
WAIT = 18  # seconds one request waits for the answer. Then it is asked to come back
WAITERS = threading.BoundedSemaphore(3)  # the others come back at once, so reading goes on in all sessions meanwhile
_cards, _card_turn, _one_card = {}, threading.Lock(), threading.Lock()


def _spot(folder):
    """The folder the question is about: the program project a place belongs to, otherwise just the folder."""
    import changes
    at = spot = folder
    while not at.is_dir():
        at, spot = at.parent, at  # of folders that are still to be made, the outermost
    limits = {_low(path) for _, path in common()} | {_edges()[1]}
    for up in (at, *at.parents):
        if len(up.parts) < 2 or _low(up) in limits:
            break
        try:
            if any(name.casefold() == ".git" or changes.BUILDS.fullmatch(name) for name in os.listdir(up)):
                spot = up
                break
        except OSError:
            break
    if len(spot.parts) < 2:
        raise f.access.Refusal("needs-folder", "这个位置直接在磁盘的最外层。", "放进一个文件夹里。机主也可以在「授权与工具」里把整个磁盘加进来。")
    try:
        _allowed(spot)
    except ValueError as error:
        raise f.access.Refusal("needs-folder", "这个文件夹不能修改。"+str(error)) from None
    return spot


CARD = """允许后会一直记住，这个文件夹不会再问：

  Claude 可以在这里和子文件夹里新建、修改文件
  每次改动之前都会保存原版，可以在「项目与改动」里撤销

查看其他普通文件夹不需要允许，修改别的文件夹时会另外问你。
专门存放密钥和登录信息的文件仍然打不开。随时可以在「授权与工具」里停止共享。"""
WORK_TOO = "也允许在这里自主工作\n编译、测试、运行这里的程序，改名、移动和删除文件时也不再逐条询问。"


def _card_identity(spot):
    # The first missing directory is proposed by _spot. Its parent must stay put.
    f.access.ordinary(spot)
    return _identity(spot.parent), _identity(spot) if spot.is_dir() else None


def _question(card, spot, path):
    import grants
    ticked = []
    try:
        with _one_card:
            from dev.review import confirm
            if f.access.strict():
                raise ValueError("隔离模式已变化。")
            # Another question, or an explicit choice by the owner, may have
            # covered this request while it was waiting for the single card.
            if inside(path):
                card["said"] = "yes"
                return
            if _card_identity(spot) != card["identity"]:
                raise ValueError("文件夹已经变化，请重新选择。")
            new = "" if spot.is_dir() else "（还不存在，允许后新建）"
            if confirm("允许 Claude 修改这个文件夹？", f"文件夹  {spot}{new}\n这次要改  {path}", CARD, (WORK_TOO, lambda: ticked.append(True))):
                if f.access.strict() or _card_identity(spot) != card["identity"]:
                    raise ValueError("文件夹或隔离模式已经变化。")
                if inside(path):
                    card["said"] = "yes"
                    return
                expected = card["identity"][1]
                if expected is None:
                    spot.mkdir()
                    expected = _identity(spot)
                name = add(spot, approved=(spot, expected))
                if ticked:
                    grants.set_autonomous(root(name), True)
                card["said"] = "yes"
            else:
                card["said"] = "no"
                f.records.note("owner", str(spot), "没有允许", "")
    except Exception as error:
        card["said"] = "没有加进来。"+(str(error) if re.search(r"[\u4e00-\u9fff]", str(error)) else "请机主在「授权与工具」里添加这个文件夹。")
    finally:
        card["at"] = time.time()
        card["done"].set()


def select_folder(folder, *, confirmed=False):
    """Only called for a folder chosen in the Windows picker. Never widen it to a parent."""
    path = f.access.ordinary(folder)
    if f.access.strict() or not path.is_dir():
        raise ValueError("只能选择标准模式下的本机文件夹。")
    if not inside(path):
        _allowed(path)
        if confirmed:
            # Only the Windows picker with the explicit read/write button can
            # provide this consent. Do not infer a project root or grant tools.
            add(path, approved=(path, _identity(path)))
            return rel(path)
    return need(path, path, exact=True)


def need(path, folder=None, make=False, *, exact=False):
    """Before something is changed: its name in a project. In a folder that is in none yet, the owner is asked in place, once.

    folder is where the change happens, make says that it may be new."""
    path = Path(path)
    if f.access.strict() or inside(path):
        return rel(path)
    folder = Path(folder or path.parent)
    if not make and not folder.is_dir():
        raise f.access.Refusal("missing", "上级文件夹不存在。", "先用 create_directory 建好文件夹。")
    spot = folder if exact else _spot(folder)
    key = _low(spot)
    with _card_turn:
        card = _cards.get(key)
        if not card or card["done"].is_set() and not (card["said"] == "no" and time.time()-card["at"] < 3600):
            if inside(path):
                return rel(path)
            card = _cards[key] = dict(done=threading.Event(), said=None, at=0, identity=_card_identity(spot))
            threading.Thread(target=_question, args=(card, spot, path), daemon=True).start()
    seat = WAITERS.acquire(blocking=False)
    try:
        done = card["done"].wait(WAIT if seat else .5)
    finally:
        if seat:
            WAITERS.release()
    if not done:
        raise f.access.Refusal("needs-folder", f"要先请机主允许修改「{spot}」。", "已经在 Windows 上询问，允许一次就会记住。先做别的事，过一会儿重试同一个操作。")
    if card["said"] == "yes" and inside(path):
        return rel(path)
    if card["said"] == "no":
        raise f.access.Refusal("needs-folder", f"机主没有同意修改「{spot}」。", "一小时内不会再问。可以把结果放进已有的项目，或在对话里说明原因。")
    raise f.access.Refusal("needs-folder", card["said"] if card["said"] != "yes" else "这个文件夹刚刚被停止共享。")


def name_of(folder):
    parts = rel(folder).parts
    if len(parts) != 1:
        raise ValueError("Invalid project")
    return parts[0]


def _ordinary(path):
    """Plain reasons, because the owner reads them."""
    if len(path.parts) < 2 and f.access.strict():
        raise ValueError("请选择具体的文件夹，不要选整个磁盘。")
    env = {k: Path(os.environ[k]) for k in ("SystemRoot", "ProgramFiles", "ProgramFiles(x86)", "ProgramData", "USERPROFILE") if os.environ.get(k)}
    home = env.get("USERPROFILE")
    if len(path.parts) < 2 and any(folder.is_relative_to(path) for folder in env.values()):
        raise ValueError("这个磁盘上有 Windows 或你的账号资料，不能整个交给 Claude。请选择里面的文件夹，或选另一个磁盘。")
    for key, folder in env.items():
        if key != "USERPROFILE" and (path.is_relative_to(folder) or folder.is_relative_to(path)):
            raise ValueError("系统和程序文件夹不能交给 Claude。")
    if home and (home.is_relative_to(path) or path.is_relative_to(home/"AppData")):
        raise ValueError("这里存有账号、浏览器等资料，请选择里面某个具体的项目文件夹。")


def _allowed(path):
    _ordinary(path)
    strict = f.access.strict()
    if strict and f.PROJECTS.is_relative_to(path) or path.is_relative_to(f.PROJECTS):
        raise ValueError("这个文件夹已经在项目目录里，不用再添加。")
    # A folder around the programs of ClaudeVM can be shared, they stay closed inside it.
    for guarded in (f.BASE.parent, f.VM) if strict else (f.BASE, f.VM):
        if path.is_relative_to(guarded) or strict and guarded.is_relative_to(path):
            raise ValueError("工作台自己的文件夹不能交给 Claude。")
    closed = f.access.closed(path.name, True) if path.name else None
    if closed:
        raise ValueError(closed.reason+"请换一个文件夹。")
    if not strict and zone(path):
        raise ValueError(zone(path).reason)
    if strict and f.access.LIST_FOLDER.search(path.name):
        raise ValueError("从名字看，这个文件夹专门存放账号或密码，请换一个文件夹。")
    for name, row in load().items():
        other = Path(row["path"])
        if path == other:
            raise ValueError(f"已经添加过了，项目名是「{name}」。")
        if strict and (path.is_relative_to(other) or other.is_relative_to(path)):
            raise ValueError(f"和项目「{name}」的文件夹互相包含，请只保留一个。")


def _save(rows):
    path = _file()
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False, prefix="places-") as out:
        temp = Path(out.name)
        out.write(json.dumps(dict(format=1, places=rows), ensure_ascii=False, indent=1).encode())
        out.flush()
        os.fsync(out.fileno())
    try:
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)
    _seen.clear()


def add(folder, *, approved=None):
    """Called by the local window after the owner picked a folder. Returns the project name."""
    import review_batches
    try:
        if not f.access.strict() and re.match(r"[A-Za-z]:[\\/]", str(folder)):
            folder = f.access.followed(folder)  # the owner may choose a link, what counts is the real folder
        path = f.access.ordinary(folder)
    except f.access.Refusal as error:
        if error.code != "link" and re.match(r"[A-Za-z]:[\\/]", str(folder)):
            _ordinary(Path(os.path.abspath(folder)))
        raise ValueError("云端同步的占位文件夹、链接和网络位置不能添加，请选择本机磁盘上的普通文件夹。"
                         if error.code == "link" else "这个位置不能添加，请选择本机磁盘上的普通文件夹。") from None
    if not path.is_dir():
        raise ValueError("找不到这个文件夹。")
    with review_batches.exclusive():
        _allowed(path)
        rows = dict(load())
        if len(rows) >= LIMIT:
            raise ValueError("最多添加 40 个文件夹，请先移除不用的。")
        base = re.sub(r"[^\w\u4e00-\u9fff .()（）-]", " ", path.name or path.drive[:1]+" 盘").strip(" .")[:56] or "项目"
        if not NAME.fullmatch(base):
            base = "项目 "+base
        name, count = base, 2
        taken = {n.casefold() for n in rows}
        while name.casefold() in taken or os.path.lexists(f.PROJECTS/name) or f.access.closed(name, True):
            name = f"{base} ({count})"
            count += 1
            if count > 99:
                raise ValueError("这个名字用不了，请给文件夹换个名字。")
        token = _identity(path)
        if approved is not None and (f.access.strict() or (path, token) != approved):
            raise ValueError("文件夹或隔离模式已经变化。")
        rows[name] = dict(path=str(path), id=token)
        _save(rows)
    f.records.note("owner", name, "共享文件夹", "")
    return name


def remove(name):
    """Stops sharing. The folder and everything in it stay where they are."""
    import review_batches
    with review_batches.exclusive():
        found = _find(name)
        if not found:
            raise ValueError("这个项目不在清单里。")
        rows = dict(load())
        rows.pop(found[0])
        _save(rows)
    f.records.close(found[0])
    f.records.distrust(found[0])
    f.records.note("owner", found[0], "停止共享文件夹", "")


def listing():
    """Everything the owner's window shows. Claude never gets the real folders."""
    import project_shell
    added = {name.casefold() for name in load()}
    return [dict(name=name, folder=str(row["path"]), added=name.casefold() in added)
            for name, row in sorted(project_shell._load_registry().items(), key=lambda item: item[0].casefold())]


def shown():
    """The list in the management window. A folder on a drive that is not connected stays visible."""
    rows = [dict(row, offline=False) for row in listing() if row["name"] != "工作台源码"]
    here = {row["name"].casefold() for row in rows}
    return rows+[dict(name=name, folder=str(row["path"]), added=True, offline=True)
                 for name, row in sorted(load().items(), key=lambda item: item[0].casefold()) if name.casefold() not in here]


def main():
    """The owner's windows request an overview, the full list, or a change with the folder/name on stdin."""
    import ctypes
    try:
        if ctypes.windll.shell32.IsUserAnAdmin():
            raise ValueError("请以普通用户打开。")
        value = sys.stdin.buffer.read(4096).decode("utf-8").strip()
        if sys.argv[1:] == ["--add"]:
            reply = dict(name=add(value))
        elif sys.argv[1:] == ["--remove"]:
            remove(value)
            reply = dict(name=value)
        elif sys.argv[1:] == ["--overview"]:
            # Only strict mode needs a directory inventory on the home screen.
            strict = f.strict()
            reply = dict(strict=strict, projects=shown() if strict else [])
        elif sys.argv[1:] == ["--list"]:
            reply = dict(projects=shown())
        else:
            raise ValueError("没有完成，请重试。")
        if "projects" not in reply:
            reply["projects"] = listing()
    except ValueError as error:
        text = str(error)
        reply = dict(error=text if re.search(r"[\u4e00-\u9fff]", text) else "这个文件夹不能添加，请换一个本机磁盘上的普通文件夹。")
    except OSError:
        reply = dict(error="读不到这个文件夹，请检查它是否在线、是否有权限。")
    sys.stdout.buffer.write(json.dumps(reply, ensure_ascii=False).encode())


if __name__ == "__main__":
    sys.modules["places"] = sys.modules["__main__"]
    main()
