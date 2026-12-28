"""Download consent belongs to the Windows owner and a specific project directory."""
import ctypes
import hashlib, json
import os
import threading
import time
import sys
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parent))
import files as f


def record(root):
    root = f.access.ordinary(root)
    name = f.name_of(root)
    if name == "工作台源码" or not root.is_dir():
        raise ValueError("Invalid project")
    if f.check(f.PROJECTS, name, True) != root:
        raise ValueError("Invalid path")
    st = root.stat()
    if not st.st_ino:
        raise ValueError("Missing directory ID")
    data = f"{root.name}\0{st.st_dev}\0{st.st_ino}\0{st.st_birthtime_ns}"
    token = hashlib.sha256(data.encode()).hexdigest()
    return f.policy.local(f.BASE/"project-shell"/"permissions"/(token+".grant"))


def current_file():
    # Windows-only bookmark outside all projects. This file is not a grant.
    return f.policy.local(f.BASE/"project-shell"/"permissions"/"current.v1")


def read_current():
    import re
    path = current_file()
    try:
        stat = path.lstat()
    except FileNotFoundError:
        return None
    if stat.st_nlink == 1 and stat.st_size == 64 and path.is_file():
        key = path.read_bytes()
        if re.fullmatch(b"[a-f0-9]{64}", key):
            return key.decode("ascii")
    raise ValueError("当前项目标记异常。请指定项目名称。")


def current_name(projects, key):
    if key:
        for name, item in projects.items():
            try:
                if record(item["path"]).stem == key:
                    return name
            except (OSError, ValueError):
                continue
    return None


def select_current(root, identity, expected_key, enabled):
    import review_batches, tempfile
    with review_batches.exclusive():
        if (type(enabled) is not bool or record(root) != identity or
                read_current() != expected_key or enabled == (identity.stem == expected_key)):
            raise ValueError("项目或选择已变化，请刷新后再试。")
        path = current_file()
        if not enabled:
            path.unlink()
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = None
        try:
            with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as stream:
                temp = Path(stream.name)
                stream.write(identity.stem.encode("ascii"))
                stream.flush()
                os.fsync(stream.fileno())
            if record(root) != identity or read_current() != expected_key:
                raise ValueError("项目已变化，请刷新后再试。")
            f.access.settled(lambda: os.replace(temp, path))
            temp = None
        finally:
            if temp is not None:
                temp.unlink(missing_ok=True)


def allowed(root):
    try:
        file = record(root)
        return (file.is_file() and file.stat().st_nlink == 1 and file.stat().st_size == 2
                and file.read_bytes() == b"v1")
    except (ValueError, OSError):
        return False


def _review_flag(root):
    # A directory ID also covers case aliases. An unrelated replacement directory
    # receives no existing permissions. This setting lives outside all projects.
    record(root)
    st=root.stat()
    key=f"review-v1\0{st.st_dev}\0{st.st_ino}\0{st.st_birthtime_ns}"
    return f.policy.local(f.BASE/"project-shell"/"permissions"/(hashlib.sha256(key.encode()).hexdigest()+".review"))


def review_only(root):
    try:
        marker=_review_flag(root)
        try:
            marker.lstat()
        except FileNotFoundError:
            return False
        return True
    except (OSError,ValueError):
        # A policy that cannot be inspected cannot grant a direct write.
        return True


def set_review(root, enabled, identity, expected):
    import review_batches
    with review_batches.exclusive():
        if (type(enabled) is not bool or enabled==expected or record(root)!=identity
                or review_only(root)!=expected):
            raise ValueError("项目或审阅状态已变化，请刷新后再试。")
        marker=_review_flag(root)
        f.records.distrust(f.name_of(root))
        if enabled:
            marker.parent.mkdir(parents=True,exist_ok=True)
            with marker.open("xb") as out:
                out.write(b"v1")
                out.flush()
                os.fsync(out.fileno())
        else:
            if marker.stat().st_nlink!=1 or marker.stat().st_size!=2 or marker.read_bytes()!=b"v1":
                raise ValueError("审阅标记异常，请先检查安装目录。")
            marker.unlink()


def _remove(path):
    """Taking a permission back must not fail because something is reading the marker at that moment."""
    end = time.monotonic()+2
    while True:
        try:
            return path.unlink(missing_ok=True)
        except PermissionError:
            if time.monotonic() > end:
                raise ValueError("暂时没能撤销，请再试一次。") from None
            time.sleep(.02)


def stop_downloads(root):
    """Takes back the permission to fetch new tools for the sandbox. What is installed stays."""
    _remove(record(root))
    f.records.note("owner", f.name_of(root), "停止下载工具", "")


def _host_file(root):
    return f.policy.local(record(root).with_suffix(".host-request"))


def host_requests(root):
    """Allow requests for local review, never permission to execute a command."""
    try:
        if review_only(root):
            return False
        flag = _host_file(root)
        return (flag.is_file() and flag.stat().st_nlink == 1 and flag.stat().st_size == 2
                and flag.read_bytes() == b"v1")
    except (ValueError, OSError):
        return False


def set_host_requests(root, enabled):
    if enabled and review_only(root):
        raise ValueError("此项目要求先审阅，本机执行申请已暂停。")
    flag = _host_file(root)
    f.records.note("owner", f.name_of(root), "允许申请本机命令" if enabled else "停止申请本机命令", "")
    f.records.distrust(f.name_of(root))  # starts with a question for every command again
    if not enabled:
        _remove(flag)
        return
    flag.parent.mkdir(exist_ok=True, parents=True)
    with flag.open("xb") as out:
        out.write(b"v1")


# ---------- working without a question for each step ----------
# Given once for a project folder. It covers what can be taken back and what cannot reach anything else: new, changed, moved
# and removed files, and commands that have no network and see only this project. Folders in it belong to it.
_work_turn, _work_asking, _work_asked = threading.Lock(), threading.Lock(), {}


def _work_file(root):
    return f.policy.local(record(root).with_suffix(".work"))


def _work_all():
    """For every project in the folder of projects, also those that are made later."""
    return f.policy.local(f.BASE/"project-shell"/"permissions"/"work.v1")


def _mark(path):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    return path.read_bytes() if path.is_file() and info.st_nlink == 1 and info.st_size == 2 else b"no"


def _word():
    """v1: commands are closed in. v2: they have the rights of the Windows user, which is a different promise."""
    return b"v1" if f.access.strict() else b"v2"


def _given(root):
    try:
        if review_only(root):
            return None
        own = _mark(_work_file(root))
        if own is None and f.places.root(f.name_of(root)) is None:
            own = _mark(_work_all())
        return own if own in (b"v1", b"v2") else None
    except (OSError, ValueError):
        return None


def autonomous(root):
    return _given(root) is not None


def may_run(root):
    """Whether commands may run here without a question. A permission for closed-in commands does not cover the others,
    so after the change to the standard mode the owner is asked once more."""
    return _given(root) in ((b"v1", b"v2") if f.access.strict() else (b"v2",))


def _strict_file():
    return f.policy.local(f.BASE/"project-shell"/"permissions"/"strict.v1")


def strict():
    """The owner wants the narrow rules: shared folders only, and commands on Windows without network or a view of other folders.
    Off at first. A mark that cannot be read counts as on."""
    try:
        return _mark(_strict_file()) is not None
    except (OSError, ValueError):
        return True


def set_strict(enabled):
    if enabled:
        _put_mark(_strict_file(), b"v1")
    else:
        _remove(_strict_file())
    f._mode.clear()
    f.records.note("owner", "所有项目", "打开严格隔离模式" if enabled else "关闭严格隔离模式", "")


def every_project():
    try:
        return _mark(_work_all()) in (b"v1", b"v2")
    except (OSError, ValueError):
        return False


def _put_mark(path, word):
    path.parent.mkdir(exist_ok=True, parents=True)
    draft = path.with_name(f"mark-{os.getpid()}-{time.time_ns()}")
    draft.write_bytes(word)
    f.access.settled(lambda: os.replace(draft, path))


def _save_work(root, mark, word):
    # Bind the answer to the original identity and mode, even if a directory
    # is replaced after the final check and before the atomic write.
    _put_mark(mark, word)
    with _work_turn:
        _work_asked.pop(mark.stem, None)
    enabled = word != b"no"
    f.records.note("owner", f.name_of(root), "允许自主开发" if enabled else "停止自主开发", "")
    if not enabled:
        import offline
        offline.take_back(mark.stem)


def set_autonomous(root, enabled):
    mark = _work_file(root)
    if enabled and review_only(root):
        raise ValueError("此项目要求先审阅，不能允许自主开发。")
    _save_work(root, mark, _word() if enabled else b"no")


def set_every_project(enabled):
    if enabled:
        _put_mark(_work_all(), _word())
    else:
        _remove(_work_all())
    f.records.note("owner", "所有项目", "允许自主开发" if enabled else "新项目不再自动允许", "")
    if not enabled:
        import offline
        offline.tidy()


WORK = """允许后，Claude 可以在这个文件夹里自己做完这些事，不再逐条询问：

  新建、修改、改名、移动和删除文件
  编译、测试、运行项目里的程序，使用本地 Git
  在工作机里处理这个项目的副本，再把改好的文件写回这个文件夹

工作机里的命令可以联网下载依赖，只走受保护的固定出口。
在 Windows 上运行的命令有两条界限，由系统强制执行，不靠 Claude 自觉：

  这些命令没有网络
  这些命令打不开这个文件夹以外的个人文件，也打不开里面专门存放密钥的文件

每次改动之前都会保存原版，可以在「项目与改动」里撤销。

下面的事仍然每次先问你：
  需要用到这台电脑的网络或其他位置的命令
  打开记着密码的文件

以后新建的子文件夹自动包括在内。随时可以在「授权与工具」里收回。"""


WORK_HERE = """允许后，Claude 可以在这个文件夹里自己做完这些事，不再逐条询问：

  新建、修改、改名、移动和删除文件
  编译、测试、运行项目里的程序，启动本机预览，使用本地 Git
  调用这台电脑上装好的工具，例如 Node、Python、FFmpeg

这些命令用你平时的 Windows 权限运行，没有管理员权限。
运行之前会保存这个文件夹里的原版，可以在「项目与改动」里撤销。
项目里的程序运行起来以后做什么，系统不会拦。请只对信任的项目允许。

下面的事仍然每次先问你：
  删除、移动或改写这个文件夹以外的文件
  用这台电脑自己的网络下载或上传

虚拟机、网络设置和 ClaudeVM 自己的程序不能碰，存放密钥和登录信息的文件也不能碰。
想让系统把每条命令都关在项目里，可以在「授权与工具」里打开严格隔离模式。"""


EVERY = "以后新建的项目也一样\n只包括 ClaudeVM 项目文件夹里的项目。你从别处添加的文件夹，每个会单独问一次。"


def ask_work(root, commands=False):
    """One answer per project identity, including commands waiting behind a file question."""
    from dev.review import confirm
    mark = _work_file(root)
    with _work_asking:
        if mark != _work_file(root) or review_only(root):
            return False
        allowed = may_run if commands else autonomous
        if allowed(root):
            return True
        with _work_turn:
            state, at = _work_asked.get(mark.stem, (None, 0))
            if state == "declined" and time.time() - at < 3600:
                return False
        word = _word()
        previous = _mark(mark)
        managed = f.places.root(f.name_of(root)) is None
        ordinary = managed and not (every_project() and (word == b"v1" or _mark(_work_all()) == b"v2"))
        # The optional grant must wait for the same identity check as the individual one.
        checked = []
        offer = (EVERY, lambda: checked.append(True)) if ordinary else None
        yes = confirm("允许 Claude 在这个项目里自主工作？", f"项目  {f.name_of(root)}\n位置  {root}", WORK if word == b"v1" else WORK_HERE, offer)
        if not yes:
            with _work_turn:
                _work_asked[mark.stem] = ("declined", time.time())
            return False
        if (mark != _work_file(root) or word != _word() or _mark(mark) != previous
                or review_only(root) or managed != (f.places.root(f.name_of(root)) is None)):
            return False
        _save_work(root, mark, word)
        if checked and ordinary:
            _put_mark(_work_all(), word)
            f.records.note("owner", "所有项目", "允许自主开发", "")
        return mark == _work_file(root) and allowed(root)


def need_work(root):
    """Before a step that needs this permission. Asks the owner without waiting, and says so."""
    if autonomous(root):
        return
    if review_only(root):
        raise ValueError("这个项目要求先审阅。改名、移动和删除请机主自己做，修改内容请用 review_changes 提交。")
    ref = record(root).stem
    with _work_turn:
        state, at = _work_asked.get(ref, (None, 0))
        if state == "declined" and time.time()-at < 3600:
            raise f.access.Refusal("needs-work", "机主刚才没有同意让 Claude 在这个项目里自主工作。", "一小时内不会再问。改用新建和修改文件的办法，或请机主自己做这一步。")
        if state != "asked" or time.time()-at > 180:
            _work_asked[ref] = ("asked", time.time())
            threading.Thread(target=ask_work, args=(root,), daemon=True).start()
    raise f.access.Refusal("needs-work", "这一步需要机主允许 Claude 在这个项目里自主工作。", "已经在 Windows 上询问，每个项目只问一次。先做别的事，过一会儿重试同一个操作。")


def describe(shell,catalog,projects):
    raw=shell.dispatch("projects")
    installed={name.casefold() for name in raw["available_tools"]}
    labels={"fd":"查找文件","dust":"统计目录大小","jq":"查询 JSON",
            "jpegoptim":"优化 JPEG","oxipng":"优化 PNG","hyperfine":"测试命令耗时"}
    rows=[]
    for name,spec in catalog.items():
        state = "清单"
        if name + ".exe" in installed:
            state = "已检测到"
        elif "local-" + name + ".exe" in installed:
            state = "已有离线版"
        elif "local-" + name in raw["offline_installable"]:
            state = "离线库可用"
        elif spec["member"] and os.path.lexists(shell.verified_fetch._archive(shell.TOOLS_DIR, spec)):
            state = "缓存待核验"
        rows.append(dict(name=name,use=labels.get(name,name),version=spec["version"],
                         state=state))
    for name in sorted(installed):
        if name not in ("powershell","cmd") and name.removesuffix(".exe") not in catalog:
            stem = name.removeprefix("local-").removesuffix(".exe")
            rows.append(dict(name=name,use=labels.get(stem,"本机工具"),version="—",state="已检测到"))
    for name in raw["offline_installable"]:
        rows.append(dict(name=name,use="机主提供",version="—",state="离线库"))
    options = [dict(name=k, kind=info["kind"], allowed=info["download_allowed"], host=info["host_requests"],review=info.get("review_only",False),
                    tasks=len(info["tasks"]), task_names=info["tasks"])
               for k, info in sorted(raw["projects"].items()) if k in projects]
    return dict(current=raw.get("current_project"),sandbox=raw["sandbox_available"],backend=raw.get("sandbox_backend"),projects=options,tools=rows)


def create_project(name):
    import re
    if (not isinstance(name, str) or not re.fullmatch(r"[\w\u4e00-\u9fff][\w\u4e00-\u9fff .()-]{0,63}", name)
            or name == "工作台源码"):
        raise ValueError("invalid project name")
    if f.deny(name) or f.access.strict() and f.access.LIST_FOLDER.search(name):
        raise ValueError("这个名字像是专门存放账号、密码或工具文件的地方，请换一个名称。")
    if name.casefold() in {known.casefold() for known in f.places.load()}:
        raise FileExistsError(name)
    root = f.check(f.PROJECTS, name, True)
    if root.parent != f.PROJECTS:
        raise ValueError("invalid parent")
    root.mkdir(exist_ok=False)
    return root


def main():
    box = ctypes.windll.user32.MessageBoxW
    title = "ClaudeVM · 项目工具授权"
    if ctypes.windll.shell32.IsUserAnAdmin():
        box(None,"请用普通 Windows 用户打开此入口。",title,16)
        return
    import project_shell as shell
    import verified_fetch
    import subprocess
    script = Path(__file__).with_name("choose_project.ps1")
    selected_name = None
    while True:
        projects = shell._load_registry()
        identities = {k:record(v["path"]) for k,v in projects.items()}
        data = describe(shell, verified_fetch.CATALOG, projects)
        try:
            previous = read_current()
            data["current"] = current_name(projects, previous)
            data["stale"] = bool(previous and not data["current"])
        except (OSError, ValueError):
            previous = None
            data["invalid"] = True
        data["selected"] = selected_name or data["current"]
        result = subprocess.run([Path(os.environ["SystemRoot"])/"System32/WindowsPowerShell/v1.0/powershell.exe",
                                 "-NoProfile","-STA","-ExecutionPolicy","Bypass","-File",script],
                                input=json.dumps(data).encode("ascii"),
                                stdout=subprocess.PIPE,creationflags=subprocess.CREATE_NO_WINDOW,check=True)
        if not result.stdout.strip():
            return
        response = json.loads(result.stdout.decode("utf-8-sig"))
        if response.get("action") == "create":
            try:
                selected_name = create_project(response["name"]).name
            except (ValueError, OSError):
                box(None,"无法创建。请使用未占用的普通项目名，避开系统和敏感目录。",title,48)
            continue
        if response["action"] == "refresh" and not data["projects"]:
            continue
        index = response["index"]
        if type(index) is not int or not 0 <= index < len(data["projects"]):
            return
        selected = data["projects"][index]
        selected_name = selected["name"]
        if response["action"] == "current":
            try:
                select_current(projects[selected_name]["path"], identities[selected_name], previous,
                               selected_name != data["current"])
            except (OSError, ValueError):
                box(None,"当前项目未变更。请刷新并检查项目目录。",title,48)
        elif response["action"] == "toggle":
            if record(projects[selected_name]["path"]) != identities[selected_name]:
                raise ValueError("Project changed")
            toggle(box, title, projects[selected_name]["path"], selected, verified_fetch.CATALOG)
        elif response["action"] == "review":
            root = projects[selected_name]["path"]
            enabled=not selected["review"]
            msg=("开启先审阅模式？\n\n文件工具只能读取或提交改动建议。保存和撤销须由你确认。"
                 "本项目的新建、直接写入、还原备份和本机命令申请将暂停。"
                 "其他本机程序和你在其他项目批准的本机命令仍按 Windows 权限运行。"
                 if enabled else
                 "关闭先审阅模式？\n\n文件工具将恢复直接写入、创建目录和还原备份。"
                 "此前开启的本机命令申请也将恢复，执行时仍须逐条确认。")
            if box(None,str(root)+"\n\n"+msg,title,0x124 if enabled else 0x134)==6:
                try:
                    set_review(root,enabled,identities[selected_name],selected["review"])
                except (ValueError,OSError):
                    box(None,"未切换。请核对项目目录和当前状态，等待现有任务完成后重试。",title,48)
        elif response["action"] == "host":
            root = projects[selected_name]["path"]
            if selected["host"]:
                if record(root) == identities[selected_name]:
                    set_host_requests(root, False)
            elif box(None, str(root)+"\n\n允许这个项目申请本机执行？每次执行前仍须逐条确认。"
                     "本机命令具有当前 Windows 用户权限，可以访问其他目录和本机网络，"
                     "不受虚拟机出口保护。普通任务仍在禁网沙盒运行。", title, 0x134) == 6:
                if record(root) != identities[selected_name]:
                    raise ValueError("Project changed")
                set_host_requests(root, True)
        elif response["action"] != "refresh":
            return


def toggle(box, title, root, selected, catalog):
    if allowed(root)!=selected["allowed"]:raise ValueError("State changed")
    file = record(root)
    if allowed(root):
        msg = "停止此项目下载新工具？已安装的沙箱工具会保留。"
        revoke = True
    else:
        msg = ("允许此项目通过工作机的静态出口下载已校验的工具？\n"+
               "、".join(sorted(catalog))+
               "\n会访问出口检测服务及 GitHub。工具安装后可供所有项目在禁网沙箱内使用。可在这里撤销。")
        revoke = False
    if box(None,str(root)+"\n\n"+msg,title,0x124)!=6:
        return
    if record(root)!=file:
        raise ValueError("Project changed")
    if revoke:
        stop_downloads(root)
    else:
        file.parent.mkdir(exist_ok=True, parents=True)
        with file.open("xb") as out:
            out.write(b"v1")
        f.records.note("owner", f.name_of(root), "允许下载工具", "")
    box(None,"已撤销下载授权。" if revoke else "已允许清单下载。无需重启。",title,64)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        ctypes.windll.user32.MessageBoxW(None,"操作未完成。请检查项目目录和当前用户权限。","ClaudeVM",16)
