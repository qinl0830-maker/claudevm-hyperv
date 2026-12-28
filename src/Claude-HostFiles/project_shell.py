"""Isolated Windows Sandbox project command runner for ClaudeVM.

Runs commands/PowerShell scripts for explicitly registered projects inside a
network-disabled Windows Sandbox container with read-only project mapping and
a dedicated writable output folder. Asynchronous job-based API to avoid VSOCK
bridge timeouts.
"""
import collections
import contextlib
import ctypes
import json
import os
import re
import shutil
import subprocess
import threading
import time
import uuid
import unicodedata
from pathlib import Path

import files as f
import project_profile
import classic
import commands
import jobs
import offline
import offline_tasks, verified_fetch, portable_tools, grants, tool_ready

BASE = f.BASE
SHELL_DIR = BASE / "project-shell"
JOBS_DIR = SHELL_DIR / "jobs"
TOOLS_DIR = SHELL_DIR / "tools"
WIN = Path(os.environ.get("SystemRoot", r"C:\Windows"))


def _find_wsb():
    for path in (WIN / "System32/wsb.exe", Path.home() / "AppData/Local/Microsoft/WindowsApps/wsb.exe"):
        if path.is_file():
            return path
    return None


def _backend():
    if _find_wsb():
        return "cli"
    return "classic" if (WIN / "System32/WindowsSandbox.exe").is_file() else None


def _missing_sandbox():
    return "未找到 wsb.exe 和 WindowsSandbox.exe。请由机主检查 Windows 沙盒功能。项目命令已停用。"


MAX_CMD_LEN = 32 * 1024
MAX_CHUNK = 16 * 1024
DEFAULT_TIMEOUT = 300
MAX_TIMEOUT = 600
HOST_MAX_TIMEOUT = 3600
SERVER_TIMEOUT, SERVER_MAX_TIMEOUT, SERVERS = 8*3600, 12*3600, 8  # previews go on until they are stopped
NEAR = 20000, 1024**3, 25  # what is kept of a project before a command in the standard mode
_large = {}  # projects too large for that, so the next command does not look through all of it again

def _visible(command):
    if any(unicodedata.category(c) in ("Cc", "Cf", "Cs", "Zl", "Zp") and c not in "\t\n" for c in command.replace("\r\n", "\n")):
        raise f.access.Refusal("name", "命令含有看不见的控制符，屏幕上看到的和实际执行的可能不同。", "去掉这些字符后重新提交。")


def _check_host_command(command, shell="powershell", folder=None):
    """A check for accidents. The boundary is the owner's approval and a user without administrator rights."""
    _visible(command)
    commands.check(command, shell, folder or f.PROJECTS, (f.BASE, f.VM), lambda path: f.records.allowed(path) or f.records.mine(path))


def _host_folder(root, rel):
    if rel in (None, ""):
        return root
    if not isinstance(rel, str) or len(rel)>512 or rel != rel.strip():
        raise ValueError("invalid relative cwd")
    full = None if f.access.strict() else f.places.full(rel)
    path = f.check(f.PROJECTS, rel, True) if full else f.check(root, rel, True)
    if not path.is_relative_to(root) or not path.is_dir():
        raise ValueError("invalid project directory")
    return path


def _confirm_host(info, folder, command):
    from dev.review import confirm
    root = f.places.root(info["project"]) or f.PROJECTS/info["project"]
    spared = info.get("no_copy") or []
    # Ordinary work whose changes can all be undone. For this the owner may skip the question for two hours.
    plain = bool(info.get("keeps_originals")) and not spared and not (info.get("pc_network") and not f.access.strict()) and commands.ordinary(command, info["shell"], folder, root, (f.BASE, f.VM))
    if plain and f.records.trusted(info["project_ref"]):
        info["approval"] = "standing"
        f.records.note("owner", info["project"], "按两小时授权运行", "")
        return True
    offer = ("接下来 2 小时，不再逐条询问这个项目的普通命令\n"
             "包括编译、测试、运行项目里的程序、查看文件和本地 Git。命令里写明的删除、下载、安装和项目外操作仍会先问。"
             "项目里的程序运行后做什么不受这个限制，请只对信任的项目勾选。可以随时在「授权与工具」里收回。",
             lambda: f.records.trust(info["project_ref"], info["project"])) if plain else None
    detail = ("当前 Windows 用户权限，能改动其他目录并使用本机网络。"
              "本机流量不受虚拟机出口保护。\n"
              f"解释器  {info['shell']}      超时  {info['timeout_sec']} 秒      仅限这一次\n"
              + ("运行前会保存原版，改动可以在审阅窗口撤销。" + (
                    f"\n注意：有 {info['no_copy_count']} 个文件存不了原版（太大，或记着密码），命令如果改动它们就不能撤销：" + "、".join(spared[:4])
                    + (" 等" if info["no_copy_count"] > 4 else "") if spared else "") if info.get("keeps_originals") else
                 "注意：这个项目的文件太多或太大，不能保存原版。命令造成的改动无法一键撤销，重要文件请先备份。"))
    if info.get("title"):
        detail = f"任务  {info['title']}\n" + detail
    about = [f"工作目录    {folder}", *(["网络    会用这台电脑自己的网络和 DNS 联网，不经过固定出口"] if info.get("pc_network") else []), *commands.summary(command, info["shell"], folder, root, (f.BASE, f.VM))]
    return confirm("在 Windows 本机运行", detail, "\n".join(about)+f"\n\n{command}", offer)


def _local_directory(project, cwd, *, inspect=False):
    """Resolve an absolute Windows working directory to the grant that actually owns it."""
    if f.access.strict():
        return project, cwd
    actual = isinstance(cwd, str) and f.places.full(cwd)
    full_project = isinstance(project, str) and f.places.full(project)
    if not actual and not full_project:
        return project, cwd
    if actual and project and not full_project:
        _resolve_project(project)  # never silently replace a stale named project
    folder = f.check(f.PROJECTS, cwd if actual else project, True)
    if not folder.is_dir():
        raise f.access.Refusal("missing", "找不到这个文件夹。", "用 search_files 查到准确的位置。")
    relative = f.places.rel(folder) if inspect else f.may_change(folder, folder)
    if relative.is_absolute() or not relative.parts:
        raise f.access.Refusal("needs-folder", "该位置还没有登记为工作目录。", "只读查找可直接用 search_files。")
    name, _, inner = relative.as_posix().partition("/")
    return name, "/".join(x for x in (inner, None if actual else cwd) if x) or None


def _destinations(command, shell, directory, root):
    """Resolve literal writes outside cwd before scheduling. Never request access to a textual match."""
    import changes, review_batches
    targets, removals = [], []
    for path, gone in commands.abroad(command, shell, directory, [], (f.BASE, f.VM)):
        if not path.is_absolute() or len(path.drive)!=2:
            raise f.access.Refusal("place", "目标必须是本机磁盘上的普通路径。")
        f.access.ordinary(path)  # no redirected destination for an unrestricted program
        # New files in the current directory are already covered by its snapshot.
        if path.is_relative_to(directory) and not path.is_file():
            continue
        if len(targets) >= 32:
            raise ValueError("这次命令涉及的目标目录太多，请按项目分开处理。")
        isdir = path.is_dir()
        target = f.check(f.PROJECTS, str(path), isdir)
        if target != path or f.places.zone(target):
            raise f.access.Refusal("place", "写入目标与实际位置不符，未执行。")
        if gone and not path.is_relative_to(root):
            removals.append(str(path))
        if not isdir and path.exists() and path.stat().st_size>f.fmt.MAX:
            raise f.access.Refusal("too-large", "目标文件超过自动备份上限，未覆盖原件。")
        parent = path if isdir and not gone else path.parent
        point = f.may_change(path, parent, make=True)
        if point.is_absolute() or not point.parts:
            raise ValueError("请先在 Windows 选择目标文件夹。")
        title = point.parts[0]
        other = _resolve_project(title)["resolved_path"]
        if not path.is_relative_to(other) or gone and path==other or grants.review_only(other):
            raise f.access.Refusal("review-only", "目标需要审阅或指向项目根目录，不能直接修改。")
        if not isdir and path.exists() and changes._spared(other,path.relative_to(other).as_posix(),path.stat().st_size):
            raise f.access.Refusal("no-undo","该目标不能保留原件，未执行。")
        with review_batches.exclusive():
            review_batches.no_pending(other)
        while not parent.is_dir() and parent!=other:
            parent = parent.parent
        if not parent.is_relative_to(other) or not parent.is_dir():
            raise ValueError("目标文件夹已变化。")
        if parent==other and not other.name:
            raise ValueError("请使用工作盘内的一个子文件夹作目标。")
        area = parent.relative_to(other).as_posix() if parent!=other else ""
        targets.append(dict(project=title,project_ref=grants.record(other).stem,area=area,
                            path=point.as_posix(),directory=isdir))
    return targets, removals


def _target_roots(info, require=True):
    """Re-evaluate registrations, identities, review policy and path immediately before use."""
    roots = {}
    for row in info.get("destinations",()):
        ref = row["project_ref"]
        if ref not in roots:
            other = _root_of(row)
            if (f.access.strict() or grants.review_only(other) or require and other!=_root_of(info)
                    and not grants.may_run(other)):
                raise ValueError("目标项目授权已变更，未执行。")
            roots[ref] = other
        p = f.check(f.PROJECTS,row["path"],row["directory"])
        if (not p.is_relative_to(roots[ref]) or f.places.rel(p).as_posix().casefold()!=row["path"].casefold()
                or f.access.ordinary(p)!=p or f.places.zone(p)):
            raise ValueError("目标项目已变化，未执行。")
    return roots


def _covers(info):
    return [(t["project_ref"], t["area"]) for t in info.get("destinations",())]


@contextlib.contextmanager
def _command_turn(info, root):
    if info.get("server") and not info.get("destinations"):
        yield
        return
    targets = {info["project_ref"]:root}
    for item in info.get("destinations",()):
        targets[item["project_ref"]] = _root_of(item)
    with contextlib.ExitStack() as stack:
        for ref, folder in sorted(targets.items()):
            stack.enter_context(_project_turn(folder,ref))
        yield


def _verify_paths(info, row):
    return {item["path"].partition("/")[2].casefold() for item in info.get("destinations",())
            if item["project_ref"]==row["project_ref"] and not item["directory"]}


def _extra_originals(info, primary):
    """A running index for every additional, disjoint destination. Restore it when adopting a job."""
    import changes
    captures = []
    areas = [(info["project_ref"],primary.scope)]
    try:
        for row in sorted(info.get("destinations",()),key=lambda t:len(t["area"])):
            ref, scope = row["project_ref"], row["area"]
            if any(ref==r and (not s or (scope.casefold()+"/").startswith(s.casefold()+"/")) for r,s in areas):
                continue
            other = _root_of(row)
            key = f.digest((info["job_id"]+":"+ref+":"+scope).encode())[:32]
            kept = changes.remember(row["project"],other,scope,NEAR,key,False,_verify_paths(info,row))
            if kept is None:
                raise ValueError("目标文件夹太大，没能保留原件，命令未启动。请选择更小的目标文件夹。")
            row["index"] = key
            captures.append((row,other,kept))
            areas.append((ref,scope))
        return captures
    except BaseException:
        for _,_,kept in captures:
            changes.let_go(kept)
        raise


def _gather(info, root, primary, extra):
    import changes
    amounts, lost, complete = {}, [], True
    for row, folder, before in [(info,root,primary),*extra]:
        if before is None:
            complete = False
            continue
        try:
            if _root_of(row)!=folder:
                raise ValueError("项目已更换。")
            absent = []
            count = changes.collect(row["project"],folder,before,absent,before.scope,_verify_paths(info,row))
            if count is None:
                complete = False
            else:
                title=row["project"]
                if info.get("reads_only") and before.shared:
                    count=0
                amounts[title]=amounts.get(title,0)+count
                lost.extend((title+"/"+s if extra else s) for s in absent)
        except (OSError,ValueError):
            complete = False
        finally:
            changes.let_go(before)
    if complete:
        info["changed_files"] = sum(amounts.values())
        if extra:
            info["changes_by_project"] = amounts
    else:
        info["undo"]="unavailable"
    if lost:
        info["no_original"] = lost[:10]
    if any(amounts.values()) and info.get("reads_only"):
        info["hint"] = "登记为只读的命令改动了文件。改动已记录，可以撤销。同类命令请不要再标为只读。"


def _host_worker(job_dir, info, entry, command, shell, host_cwd, timeout_sec):
    t0 = time.monotonic()
    in_dir = job_dir / "in"
    out_dir = job_dir / "out"
    proc = earlier = None
    secondary = []
    live = _host[info["job_id"]]
    try:
        if ctypes.windll.shell32.IsUserAnAdmin():
            raise RuntimeError("普通用户权限限定")
        root = entry["resolved_path"]
        # Without network and without a question, or as the ordinary user after a question.
        alone, scope, title, reads = info["execution"] == "offline", info.get("scope", ""), info["project"], info.get("reads_only")
        # In the standard mode: as the ordinary user, after one question for the whole project. Each time only when it reaches out of it.
        near, server = info["execution"] == "local", bool(info.get("server"))
        each = bool(info.get("outside"))
        allowed = grants.autonomous if alone else (lambda root: info.get("looks") or each or grants.may_run(root)) if near else grants.host_requests if f.access.strict() else (
            lambda root: not grants.review_only(root))
        def validate(given=True):
            if (given and not allowed(root) or grants.record(root).stem != info["project_ref"]
                    or host_cwd != _host_folder(root, info["cwd"]) or not host_cwd.is_dir()):
                raise ValueError("本机请求已撤销或项目发生变化。")
            if near and (f.access.strict() or not info.get("looks") and grants.review_only(root)):
                raise ValueError("工作模式或项目授权已变化，请重新核对。")
            _target_roots(info, given)
        validate(not alone and not near)
        import changes
        if (alone or near and not each) and allowed(root):
            accepted = True
        else:
            info.update(state="awaiting_approval", stage="local_review")
            _save_state(job_dir, info)
            if not alone and (not near or each):
                try:
                    spared = changes.unkept(root)
                except (OSError, ValueError):
                    spared = None
                info["keeps_originals"] = spared is not None
                if spared:
                    info.update(no_copy=spared[:10], no_copy_count=len(spared))
            # One question at a time on the owner's screen. A command that waits for an answer takes no running place.
            with _confirm_lock:
                accepted = not live.get("cancel_requested") and (
                    grants.ask_work(root) if alone else grants.ask_work(root, True) if near and not each else _confirm_host(info, host_cwd, command))
        if near and accepted:
            for ref, other in _target_roots(info, False).items():
                if ref!=info["project_ref"] and not grants.may_run(other):
                    if live.get("cancel_requested") or not grants.ask_work(other, True):
                        accepted = False
                        break
        if not accepted or live.get("cancel_requested"):
            info.update(state="cancelled" if live.get("cancel_requested") else "declined",
                        stage="done", finished_at=_now(), hint="未取得本次本机确认，未执行。")
            return
        validate()
        info.update(state="queued", stage="waiting")
        _save_state(job_dir, info)
        if not server and not _line.enter(live):
            info.update(state="cancelled", stage="done", finished_at=_now(), hint="排队时已取消，没有执行。")
            return
        validate()
        t0 = time.monotonic()
        in_dir.mkdir(parents=True, exist_ok=True)
        out_dir.mkdir(parents=True, exist_ok=True)
        scratch = job_dir / "tmp"
        scratch.mkdir(exist_ok=True)
        info.update(state="running", stage=info["mode"], running_since=_now(), deadline=time.time() + timeout_sec)
        _save_state(job_dir, info)

        env = {k: v for k, v in os.environ.items() if k.upper() in {
            "PATH","SYSTEMROOT","WINDIR","COMSPEC","TEMP","TMP","PATHEXT","PSMODULEPATH",
            "LOCALAPPDATA","APPDATA","USERPROFILE","PROGRAMFILES","PROGRAMDATA","SYSTEMDRIVE"}}
        env["PROJECT_ROOT"] = str(host_cwd)
        env["PROJECTS_ROOT"] = str(f.PROJECTS)
        env["PYTHONUTF8"] = "1"
        env["TEMP"] = env["TMP"] = str(scratch)  # no two jobs share temporary files
        if TOOLS_DIR.is_dir():
            env["PATH"] = str(TOOLS_DIR) + os.pathsep + env.get("PATH", "")
        if near:
            env = dict(offline.everyday(scratch, TOOLS_DIR, host_cwd, command), PROJECT_ROOT=str(root), PROJECTS_ROOT=str(f.PROJECTS))
        if alone:
            env = offline.surroundings(root, scope, scratch, TOOLS_DIR)
        if reads:
            env["GIT_OPTIONAL_LOCKS"] = "0"  # git status would lock out a commit that runs at the same time

        if shell == "cmd":
            payload = in_dir / "payload.cmd"
            payload.write_bytes(("@echo off\r\nchcp 65001 >nul\r\n" + command + "\r\n").encode("utf-8"))
        else:
            payload = in_dir / "payload.ps1"
            ps_prefix = (
                "$OutputEncoding = [System.Text.UTF8Encoding]::new($false)\r\n"
                "[Console]::OutputEncoding = $OutputEncoding\r\n"
            )
            payload.write_bytes((ps_prefix + (offline.enclosed.POWERSHELL.replace("\n", "\r\n") if alone else "") + command + "\r\n").encode("utf-8-sig"))

        stdout_file = out_dir / "stdout.txt"
        stderr_file = out_dir / "stderr.txt"
        import changes, review_batches
        # Never run an unrestricted local shell in a project with an outstanding review.
        # A preview goes on for hours. It holds up neither other commands nor the owner's review window.
        with _command_turn(info, root), stdout_file.open("wb") as fout, stderr_file.open("wb") as ferr:
            validate()
            if live.get("cancel_requested"):
                info.update(state="cancelled", stage="done", finished_at=_now())
                return
            info["undo"], start = "unavailable", None
            if alone:
                keys = offline.prepare(root, info["project_ref"], scope, reads)
                own = offline.enclosed.room(info["job_id"])
                for folder, right in ((in_dir, "RX"), (out_dir, "F"), (scratch, "F")):
                    offline.enclosed.allow(folder, own, right)
                if TOOLS_DIR.is_dir():
                    offline.enclosed.allow(TOOLS_DIR, offline.enclosed.TOOLS, "RX")
                offline.repositories(command, shell, host_cwd, root/scope)
                start = lambda *how: offline.enclosed.start(info["job_id"], keys, *how)
            if alone and reads or info.get("looks"):
                info["undo"] = "not_needed"
            elif near:
                earlier = _originals(info, root, bool(reads))
                if earlier is None:
                    raise ValueError("未能保留工作目录的原件，命令未启动。请把 cwd 设为实际工作子文件夹。")
                scope = info["scope"]
                secondary = _extra_originals(info, earlier)
                info["undo"] = "ready"
            else:
                try:
                    earlier = changes.remember(title, root, scope, changes.WIDE if alone else None, info["job_id"], bool(reads))
                    info["undo"] = "too_large" if earlier is None else "ready"
                except (OSError, ValueError):
                    if alone:
                        raise ValueError("没能保存原版，所以没有运行。请检查磁盘空间后重试。") from None
                if alone and earlier is None:
                    raise ValueError("这个文件夹的文件太多，来不及保存原版，所以没有运行。请把 cwd 设为要改动的子文件夹。只查看不改动时用 reads_only=true。")
            validate()
            _save_state(job_dir, info)  # a later run of the service must know that the originals are kept
            began = time.time()
            proc, tree = jobs.launch(info["job_id"], job_dir, shell, host_cwd, env, fout, ferr, start)
            live["tree"] = tree
            if live.get("cancel_requested"):
                tree.stop()
            try:
                code = proc.wait(timeout=timeout_sec)
            except subprocess.TimeoutExpired:
                tree.stop()
                proc.wait(10)
                info.update(
                    state="timed_out",
                    stage="done",
                    finished_at=_now(),
                    elapsed_sec=round(time.monotonic() - t0, 2),
                    error=f"超过 {timeout_sec} 秒没有结束，已连同它启动的程序一起停止。已经产生的输出和改动保留。",
                )
                return
            finally:
                if alone:
                    tree.stop()  # nothing of it goes on after the answer
                for _ in range(20):
                    left, info["cpu_sec"], peak = tree.usage()
                    if not left:
                        break
                    time.sleep(.02)  # the console of the command itself takes a moment to go
                info.update(cpu_sec=round(info["cpu_sec"], 2), peak_mb=round(peak/1048576))
                if left:
                    info["left_running"] = left  # programs the command started on purpose, such as a preview
                live.pop("tree", None)
                tree.close()
                if alone and not reads:
                    offline.after(root, scope, began)
                if earlier is not None:
                    _gather(info,root,earlier,secondary)

        if info.get("cancel_requested") or live.get("cancel_requested"):
            info.update(
                state="cancelled",
                stage="done",
                finished_at=_now(),
                elapsed_sec=round(time.monotonic() - t0, 2),
            )
            return

        info.update(
            state="completed" if code == 0 else "failed",
            stage="done",
            exit_code=code,
            finished_at=_now(),
            elapsed_sec=round(time.monotonic() - t0, 2),
        )
        if (alone or near) and code and (words := offline.hint(out_dir, near)):
            info["hint"] = words
        elif near and info["undo"] == "too_large" and not reads:
            info.setdefault("hint", "这个文件夹太大，来不及保存原版，所以这条命令造成的改动不能一键撤销。改用较小的 cwd 就能保存。")
    except Exception as exc:
        info.update(
            state="error",
            stage="done",
            finished_at=_now(),
            elapsed_sec=round(time.monotonic() - t0, 2),
            error=str(exc)[:1000],
        )
    finally:
        shutil.rmtree(job_dir / "tmp", ignore_errors=True)
        try:
            if earlier is not None:
                changes.let_go(earlier)
            for _,_,kept in secondary:
                changes.let_go(kept)
            _save_state(job_dir, info)
        finally:
            _line.drop(info["job_id"])

def _originals(info, root, reads):
    """Keep the project or a bounded working directory. Never walk an entire work drive."""
    import changes
    scopes = ("", info["area"]) if root.name else (info["area"],) if info["area"] else ()
    for scope in dict.fromkeys(scopes):
        key = (info["project_ref"], scope)
        if time.monotonic() < _large.get(key, 0):
            continue
        try:
            earlier = changes.remember(info["project"], root, scope, NEAR, info["job_id"], reads, _verify_paths(info,info))
        except (OSError, ValueError):
            earlier = None
        if earlier is not None:
            info["scope"] = scope
            return earlier
        _large[key] = time.monotonic()+1800
    return None

# Windows Sandbox allows a single instance: _gate and _active belong to that one job.
_gate = threading.Lock()
_active = {}
# Commands the owner approved for Windows itself run side by side. jobs.py decides who is next.
WAITING_MOST = 40
_line = jobs.Line()
_host = _line.rows
_sandbox_line = []
_admission = threading.Lock()
_confirm_lock = threading.Lock()
_readers, _readers_lock = {}, threading.Lock()


def _live(job_id):
    if not job_id:
        return None
    return (_host.get(job_id) or (_active if _active.get("job_id") == job_id else None)
            or next((row for row in list(_sandbox_line) if row["job_id"] == job_id), None))


def _admit(record, queue):
    """Older clients keep their own waiting line and expect a refusal. Its wording is part of the protocol."""
    with _admission:
        if queue:
            if len(_host) + len(_sandbox_line) >= WAITING_MOST:
                raise ValueError(f"已有 {WAITING_MOST} 个任务在运行或排队，这个任务没有提交。请等一些任务结束后再试。")
        else:
            blocker = _line.blocker(record)  # short memory is no reason to refuse: the job waits in line
            if blocker:
                raise ValueError("another command job is currently running: " + blocker["job_id"])
        _line.add(record)


@contextlib.contextmanager
def _project_turn(root, ref):
    """Reviews of a project wait while commands run in it. Commands that run side by side share one turn."""
    import review_batches
    with _readers_lock:
        entry = _readers.setdefault(ref, [0, None])
        if entry[0]:
            with review_batches.exclusive():
                review_batches.no_pending(root)  # a suggestion may have come in since the first of them began
        else:
            entry[1] = contextlib.ExitStack()
            try:
                entry[1].enter_context(review_batches.command(root))
            except BaseException:
                _readers.pop(ref)
                raise
        entry[0] += 1
    try:
        yield
    finally:
        with _readers_lock:
            entry[0] -= 1
            if not entry[0]:
                _readers.pop(ref)
                entry[1].close()


def _await_sandbox(row, *work):
    """Windows runs one sandbox at a time. The jobs behind it wait here, in order, also when their session is closed."""
    while True:
        if row.get("cancel_requested"):
            _sandbox_line.remove(row)
            work[1].update(state="cancelled", stage="done", finished_at=_now(), hint="排队时已取消，没有执行。")
            _save_state(work[0], work[1])
            return
        if _sandbox_line[0] is row and _gate.acquire(timeout=.5):
            _active.update(row)
            _sandbox_line.remove(row)
            if row.get("cancel_requested"):
                _active["cancel_requested"] = True
            return _worker(*work)
        time.sleep(.2)

RUNNER_PS1 = r'''param(
    [Parameter(Mandatory=$true)][string]$ShellKind,
    [Parameter(Mandatory=$true)][string]$WorkDir
)
$ErrorActionPreference = 'Stop'
$utf8NoBom = New-Object System.Text.UTF8Encoding($false)
$env:PROJECT_ROOT = 'C:\work\project'
$env:OUTPUT_DIR = 'C:\work\out'
$env:WORKSPACE_DIR = 'C:\work\workspace'
$env:TOOLS_DIR = 'C:\work\tools'
if (Test-Path -LiteralPath 'C:\work\tools') {
    $env:PATH = 'C:\work\tools;' + $env:PATH
}

if (-not (Test-Path -LiteralPath $WorkDir)) {
    [IO.File]::WriteAllText('C:\work\out\stdout.txt', '', $utf8NoBom)
    [IO.File]::WriteAllText('C:\work\out\stderr.txt', "Working directory not found: $WorkDir`n", $utf8NoBom)
    [IO.File]::WriteAllText('C:\work\out\exitcode.txt', '2', $utf8NoBom)
    [IO.File]::WriteAllText('C:\work\out\done.flag', 'done', $utf8NoBom)
    exit 2
}

$psi = $null
if ($ShellKind -eq 'cmd') {
    $exe = 'cmd.exe'
    $argList = '/d /c "chcp 65001 >nul && call C:\work\in\payload.cmd"'
} else {
    $exe = 'powershell.exe'
    $argList = '-NoProfile -NonInteractive -ExecutionPolicy Bypass -File C:\work\in\payload.ps1'
}

$proc = Start-Process -FilePath $exe -ArgumentList $argList -WorkingDirectory $WorkDir -NoNewWindow -Wait -PassThru -RedirectStandardOutput 'C:\work\out\stdout.txt' -RedirectStandardError 'C:\work\out\stderr.txt'
$code = $proc.ExitCode

[IO.File]::WriteAllText('C:\work\out\exitcode.txt', ([string]$code), $utf8NoBom)
[IO.File]::WriteAllText('C:\work\out\done.flag', 'done', $utf8NoBom)
exit $code
'''


def _now():
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime())


def _load_registry():
    # Only the fixed Projects root. The host installation and VM are never mapped.
    root = f.policy.local(f.PROJECTS)
    projects = {}
    try:
        children = list(root.iterdir())
    except OSError:
        raise ValueError("项目目录登记读取失败。请检查 Projects 路径及访问权限。") from None
    for child in children:
        try:
            path = f.check(root, child.name, True)
            if path.is_dir() and path.parent == root and path.name != "工作台源码":  # a link is not a project of its own
                projects[path.name] = {"path": path, "mode": "readonly"}
        except (OSError, ValueError):
            continue
    try:
        added = f.places.names()
    except (OSError, ValueError):
        added = {}
    for name, path in added.items():
        projects[name] = {"path": path, "mode": "readonly"}
    return projects


# Classify only files already present in the read-only tool folder.
_TOOL_GROUPS = {
    **{item["label"]: (name,) for name,item in verified_fetch.CATALOG.items()},
    "文件搜索与代码检索 ripgrep grep": ("rg",),
    "JavaScript 语法检查 Node.js": ("node",),
    "脚本运行与统计 Python": ("python",),
    "压缩与解压 ZIP 7-Zip": ("7z", "7za"),
    "图片转换与压缩 WebP PNG JPEG GIF": ("cwebp", "dwebp", "gif2webp", "img2webp"),
    "图片信息与动画检查 WebP": ("webpinfo", "webpmux", "webp_quality", "get_disto", "anim_dump", "anim_diff", "vwebp"),
    "音频视频转换与分析 MP3 MP4": ("ffmpeg", "ffprobe"),
    "字体裁剪与压缩 WOFF2": ("fonttools", "pyftsubset", "woff2_compress"),
}


def _tool_index():
    root = f.policy.local(TOOLS_DIR)
    files = []
    if root.is_dir():
        for p in root.iterdir():
            if p.suffix.lower() not in (".exe", ".cmd", ".bat", ".ps1"):
                continue
            try:
                if p.is_file() and not p.lstat().st_file_attributes & 0x400:
                    files.append(p.name)
            except OSError:
                continue
    files.sort(key=str.casefold)
    groups = {}
    for name in files:
        stem = Path(name).stem.casefold()
        label = next((label for label, stems in _TOOL_GROUPS.items() if stem.removeprefix("local-") in stems), "其他工具")
        groups.setdefault(label, []).append(name)
    return files, groups


def _find_tools(project, query):
    if not isinstance(project, str) or project not in _load_registry():
        raise ValueError("Use action=projects to select a registered project.")
    if len(query) > 80 or len(query.splitlines()) > 1:
        raise ValueError("Use @tools followed by a tool name or purpose.")
    files, groups = _tool_index()
    key = query.casefold()
    # Chinese uses both 文档转换 and 文档格式转换. Allow mixed language queries.
    def words(text):
        return text.casefold().replace("格式", "").removesuffix("工具")
    tokens = re.findall(r"[a-z0-9]+|[\u4e00-\u9fff]+", words(key))

    def matches(text):
        return key in text.casefold() or (bool(tokens) and all(word in words(text) for word in tokens))

    options = portable_tools.lookup("", (n for items in groups.values() for n in items))
    candidates = {}
    for name, item in options.items():
        stem = name.removeprefix("local-")
        label = next((group for group, stems in _TOOL_GROUPS.items() if stem in stems), "")
        if matches(name + ".exe " + item["purpose"] + " " + label):
            candidates[name] = item
    tools = [name for label, names in groups.items() for name in names
             if matches(name + " " + label)]
    tasks = [name for name in offline_tasks.names(SHELL_DIR, project, f.policy.local)
             if matches(name)]
    hint = "工具目录已加入沙箱 PATH。使用 @show 任务名 核对脚本，按用户要求用 @task 任务名 运行。"
    if not tools and not tasks:
        hint = "离线工具库无匹配项。先检查已有工具和 PowerShell 的等效方案。无法完成时说明所缺工具，禁止联网获取。"
    via_guest = {}
    cached = []
    if _backend():
        for name,spec in verified_fetch.CATALOG.items():
            if name+".exe" not in {p.casefold() for p in files} and matches(name+".exe "+spec["label"]):
                if spec["member"] and os.path.lexists(verified_fetch._archive(TOOLS_DIR,spec)):
                    cached.append(name)
                via_guest[name]=dict(version=spec["version"], purpose=spec["label"],command="@fetch "+name)
    allowed = grants.allowed(_resolve_project(project)["resolved_path"])
    if not _backend():
        hint = _missing_sandbox() + "可查清单，不能安装或运行。"
    elif cached or candidates:
        hint = "有本地候选。用 @ensure 工具名 核验、准备并启动沙箱版本检查，按 job_id 查询结果。"
    elif via_guest and not (candidates or tools or tasks) and not allowed:
        hint = "清单下载默认关闭。需要下载时，请机主在安装目录打开「授权与工具」并选择项目。"
    elif via_guest and not (tools or tasks):
        hint = "优先使用已安装或离线工具。确需下载并获用户授权后，用 @ensure 工具名 准备并验证。失败时停止，不切换下载渠道。"
    return dict(project=project, available_tools=tools, saved_tasks=tasks, offline_installable=candidates,
                verified_guest=via_guest, cache_candidates=cached, download_allowed=allowed,
                hint=hint, executed=False)


def project_kind(root):
    return project_profile.profile(root)["kind"]


def _inspect(project, cwd, extension):
    registry = _load_registry()
    selection = "explicit"
    key = None
    if project is None:
        key = grants.read_current()
        project = grants.current_name(registry, key)
        if project:
            selection = "current"
        elif not key and len(registry) == 1:
            project, = registry
            selection = "only_project"
        else:
            return dict(selection="stale" if key else "choose",
                        choose_project=sorted(registry, key=str.casefold)[:60],
                        project_count=len(registry),
                        next="Ask which project to inspect. Do not infer a replacement from its name.")
    if not isinstance(project,str) or project not in registry:
        raise ValueError("未登记项目。请用 action=projects 查看可用目录。")
    root = registry[project]["path"]
    identity = grants.record(root)
    if key and identity.stem != key:
        raise ValueError("当前项目已变化，请重新选择。")
    summary = project_profile.details(root,cwd,extension)
    backend = _backend()
    tools, _ = _tool_index()
    result = dict(
        project=project, selection=selection, **summary,
        scope="Local visible regular files allowed by project search, this directory only. No contents read.",
        tasks=offline_tasks.names(SHELL_DIR,project,f.policy.local),
        available_tools=(["powershell","cmd"]+tools) if backend else [],
        **offline.desktop_tools(inspect=True),
        sandbox_available=bool(backend), sandbox_backend=backend,
        default_execution=("offline sandbox, read-only snapshot; specify project for each run" if f.access.strict() else
                           "local Windows, regular user; absolute cwd selects its own authorized project"),
        download_allowed=grants.allowed(root), review_only=grants.review_only(root),
        host_requests=grants.host_requests(root))
    if (identity != grants.record(root) or
            (selection != "explicit" and key != grants.read_current())):
        raise ValueError("目录或选择已变化，请重新查询。")
    return result


def _resolve_project(project):
    if not isinstance(project, str) or project not in _load_registry():
        raise ValueError("未登记项目。请用 action=projects 查看可用目录。")
    return dict(resolved_path=f.check(f.PROJECTS, project, True), mode="readonly")


def _snapshot(source, dest):
    """What the sandbox sees: the ordinary files of the project. Passwords and keys inside text files are replaced."""
    dest.mkdir()
    count = total = skipped = 0
    masked, started = [], time.monotonic()
    for folder, dirs, files in os.walk(source):
        if time.monotonic() - started > 60:
            raise f.access.Refusal("too-large", "项目太大，60 秒内没有复制完。", "用 cwd 之外的较小项目，或请机主同意后在本机运行。")
        current = Path(folder)
        safe_dirs = []
        for name in dirs:
            try:
                if f.deny(name):
                    raise ValueError(name)
                f.check(f.PROJECTS, str(f.rel(current/name)), True)
                safe_dirs.append(name)
            except (ValueError, OSError):
                skipped += 1
        dirs[:] = safe_dirs
        for name in files:
            path = current/name
            try:
                data = f.fmt.raw(f.check(f.PROJECTS, str(f.rel(path))))
                if f.access.readable(data) is None:
                    if path.suffix.lower() not in f.fmt.BINARY:
                        f.access.whole_file(data, name)
                else:
                    text, notes = f.access.mask(data.decode("utf8"), name)
                    if notes:
                        data = text.encode()
                        masked.append(path.relative_to(source).as_posix())
            except (OSError, ValueError):
                skipped += 1
                continue
            count += 1
            total += len(data)
            if total > 256*1024*1024 or count > 8000:
                raise f.access.Refusal("too-large", "项目超过沙盒可以带入的 256 MB 或 8000 个文件。", "把要处理的部分放进较小的项目，或请机主同意后在本机运行。")
            out = dest / path.relative_to(source)
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(data)
    return dict(files=count, bytes=total, skipped=skipped, **(dict(masked=masked[:20]) if masked else {}))


def _resolve_cwd(host_root, rel_cwd):
    if not rel_cwd:
        return r"C:\work\project"
    if not isinstance(rel_cwd, str) or len(rel_cwd) > 512:
        raise ValueError("invalid cwd")
    parts = [p for p in re.split(r"[/\\]", rel_cwd.strip()) if p]
    if any(p in (".", "..") or ":" in p for p in parts):
        raise ValueError("invalid relative cwd")
    target = f.check(f.PROJECTS, "/".join([f.name_of(host_root), *parts]), True)
    if not target.is_dir():
        raise ValueError("cwd directory not found in project")
    return "C:\\work\\project\\" + "\\".join(parts)


def _xml_escape(s):
    return (
        s.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
        .replace("'", "&apos;")
    )


def _sandbox_config(host_project, host_in, host_out, host_tools, host_workspace, read_only, memory_mb):
    if not read_only:raise ValueError("Read-only project required")
    ro_flag = "true"
    return (
        "<Configuration>"
        "<vGPU>Disable</vGPU>"
        "<Networking>Disable</Networking>"
        "<AudioInput>Disable</AudioInput>"
        "<VideoInput>Disable</VideoInput>"
        "<ProtectedClient>Enable</ProtectedClient>"
        "<PrinterRedirection>Disable</PrinterRedirection>"
        "<ClipboardRedirection>Disable</ClipboardRedirection>"
        f"<MemoryInMB>{int(memory_mb)}</MemoryInMB>"
        "<MappedFolders>"
        "<MappedFolder>"
        f"<HostFolder>{_xml_escape(str(host_project))}</HostFolder>"
        "<SandboxFolder>C:\\work\\project</SandboxFolder>"
        f"<ReadOnly>{ro_flag}</ReadOnly>"
        "</MappedFolder>"
        "<MappedFolder>"
        f"<HostFolder>{_xml_escape(str(host_in))}</HostFolder>"
        "<SandboxFolder>C:\\work\\in</SandboxFolder>"
        "<ReadOnly>true</ReadOnly>"
        "</MappedFolder>"
        "<MappedFolder>"
        f"<HostFolder>{_xml_escape(str(host_out))}</HostFolder>"
        "<SandboxFolder>C:\\work\\out</SandboxFolder>"
        "<ReadOnly>false</ReadOnly>"
        "</MappedFolder>"
        "<MappedFolder>"
        f"<HostFolder>{_xml_escape(str(host_tools))}</HostFolder>"
        "<SandboxFolder>C:\\work\\tools</SandboxFolder>"
        "<ReadOnly>true</ReadOnly>"
        "</MappedFolder>"
        "<MappedFolder>"
        f"<HostFolder>{_xml_escape(str(host_workspace))}</HostFolder>"
        "<SandboxFolder>C:\\work\\workspace</SandboxFolder>"
        "<ReadOnly>false</ReadOnly>"
        "</MappedFolder>"
        "</MappedFolders>"
        "</Configuration>"
    )


_state_lock = threading.Lock()


def _save_state(job_dir, info):
    # Windows readers can briefly deny replacement of a file that is still open.
    with _state_lock:
        tmp = job_dir / "state.tmp"
        tmp.write_text(json.dumps(info, ensure_ascii=False, indent=2), encoding="utf-8")
        for delay in (0.02, 0.04, 0.08, 0.16, 0.32, None):
            try:
                tmp.replace(job_dir / "state.json")
                return
            except PermissionError:
                if delay is None:
                    raise
                time.sleep(delay)


def _load_state(job_dir):
    with _state_lock:
        return json.loads((job_dir / "state.json").read_bytes().decode("utf-8"))


def _run_wsb(args, timeout):
    wsb = _find_wsb()
    if not wsb:
        raise ValueError("Windows Sandbox CLI (wsb.exe) not found")
    return subprocess.run(
        [str(wsb), *args],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=timeout,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )


def _stop_sandbox(sandbox_id):
    if not sandbox_id:
        return
    try:
        _run_wsb(["stop", "--id", sandbox_id], timeout=30)
    except Exception:
        pass


def _worker(job_dir, info, entry, command, shell, sandbox_cwd, timeout_sec):
    sandbox_id = None
    t0 = time.monotonic()
    in_dir = job_dir / "in"
    out_dir = job_dir / "out"
    read_only = entry.get("mode", "readonly") != "readwrite"
    memory_mb = int(entry.get("memory_mb", 2048))

    try:
        in_dir.mkdir(parents=True, exist_ok=True)
        out_dir.mkdir(parents=True, exist_ok=True)

        info.update(state="preparing", stage="snapshot")
        _save_state(job_dir, info)
        snapshot = job_dir / "project"
        if grants.record(entry["resolved_path"]).stem != info["project_ref"]:
            raise ValueError("项目目录已更换。")
        if info.get("tool_check"):
            snapshot.mkdir()
            info["snapshot"] = dict(files=0, bytes=0, skipped=0, version_only=True)
        else:
            info["snapshot"] = _snapshot(entry["resolved_path"], snapshot)
        workspace = job_dir / "workspace"
        workspace.mkdir()
        if _active.get("cancel_requested"):
            info.update(state="cancelled", stage="done")
            return

        (in_dir / "runner.ps1").write_bytes(RUNNER_PS1.encode("utf-8"))
        if shell == "cmd":
            (in_dir / "payload.cmd").write_bytes(("@echo off\r\n" + command + "\r\n").encode("utf-8"))
        else:
            ps_prefix = (
                "$OutputEncoding = [System.Text.UTF8Encoding]::new($false)\r\n"
                "[Console]::OutputEncoding = $OutputEncoding\r\n"
            )
            (in_dir / "payload.ps1").write_bytes((ps_prefix + command + "\r\n").encode("utf-8-sig"))

        info.update(state="starting_sandbox", stage="classic_start" if info["sandbox_backend"]=="classic" else "wsb_start")
        _save_state(job_dir, info)

        f.policy.local(TOOLS_DIR).mkdir(parents=True, exist_ok=True)
        cfg = _sandbox_config(
            snapshot,
            in_dir,
            out_dir,
            TOOLS_DIR,
            workspace,
            read_only,
            memory_mb,
        )
        if info["sandbox_backend"] == "classic":
            result, code = classic.run(
                WIN / "System32/WindowsSandbox.exe", job_dir, cfg, shell, sandbox_cwd,
                timeout_sec, info, f.policy.local, _save_state, lambda: _active.get("cancel_requested"))
            info.update(state=result, stage="done", finished_at=_now(),
                        elapsed_sec=round(time.monotonic() - t0, 2))
            if result == "timed_out":
                info["error"] = f"command timed out after {timeout_sec}s"
            if code is not None:
                info["exit_code"] = code
                info["output_files"] = sorted(
                    p.name for p in out_dir.iterdir()
                    if p.name not in ("stdout.txt", "stderr.txt", "done.flag", "exitcode.txt")
                    and not re.fullmatch(r"(?:final|ready)-[0-9a-f]{32}",p.name)
                    and p.is_file() and p.stat().st_nlink==1 and not p.is_symlink())[:50]
            return
        start_proc = _run_wsb(["start", "--raw", "--config", cfg], timeout=60)
        if start_proc.returncode != 0:
            err_text = (start_proc.stderr or start_proc.stdout).decode("utf-8", "replace").strip()
            raise RuntimeError("wsb start failed: " + err_text[:500])

        start_obj = json.loads(start_proc.stdout.decode("utf-8", "replace"))
        sandbox_id = start_obj.get("Id")
        if not sandbox_id:
            raise RuntimeError("wsb start returned no sandbox Id")

        info.update(state="running", stage="wsb_exec", sandbox_id=sandbox_id)
        _active["sandbox_id"] = sandbox_id
        if _active.get("cancel_requested"):
            info.update(state="cancelled", stage="done")
            return
        _save_state(job_dir, info)

        exec_cmd = (
            "powershell.exe -NoProfile -NonInteractive -ExecutionPolicy Bypass "
            f'-File C:\\work\\in\\runner.ps1 -ShellKind {shell} -WorkDir "{sandbox_cwd}"'
        )
        try:
            exec_proc = _run_wsb(
                ["exec", "--raw", "--id", sandbox_id, "-r", "System", "-d", sandbox_cwd, "-c", exec_cmd],
                timeout=timeout_sec,
            )
        except subprocess.TimeoutExpired:
            _stop_sandbox(sandbox_id)
            sandbox_id = None
            info.update(
                state="timed_out",
                stage="done",
                finished_at=_now(),
                elapsed_sec=round(time.monotonic() - t0, 2),
                error=f"command timed out after {timeout_sec}s",
            )
            return

        if info.get("cancel_requested") or _active.get("cancel_requested"):
            info.update(
                state="cancelled",
                stage="done",
                finished_at=_now(),
                elapsed_sec=round(time.monotonic() - t0, 2),
            )
            return

        exit_code = None
        code_file = out_dir / "exitcode.txt"
        if f.policy.local(code_file).is_file() and code_file.stat().st_size < 64 and code_file.stat().st_nlink == 1:
            try:
                exit_code = int(code_file.read_text(encoding="utf-8").strip())
            except ValueError:
                exit_code = None

        if exit_code is None:
            try:
                exec_obj = json.loads(exec_proc.stdout.decode("utf-8", "replace"))
                exit_code = exec_obj.get("ExitCode")
            except Exception:
                exit_code = exec_proc.returncode

        if (exec_proc.returncode != 0 or not (out_dir / "done.flag").is_file()) and exit_code == 0:
            raise ValueError("Sandbox did not report completion")
        extra_files = sorted(
            p.name
            for p in out_dir.iterdir()
            if p.is_file() and p.name not in ("stdout.txt", "stderr.txt", "exitcode.txt", "done.flag")
        )
        info.update(
            state="completed" if exit_code == 0 else "failed",
            stage="done",
            exit_code=exit_code,
            finished_at=_now(),
            elapsed_sec=round(time.monotonic() - t0, 2),
            output_files=extra_files[:50],
        )
        if exec_proc.returncode != 0 and not (out_dir / "done.flag").is_file():
            err_msg = (exec_proc.stderr or exec_proc.stdout).decode("utf-8", "replace").strip()
            info["error"] = "wsb exec error: " + err_msg[:500]
    except Exception as exc:
        info.update(
            state="error",
            stage="done",
            finished_at=_now(),
            elapsed_sec=round(time.monotonic() - t0, 2),
            error=str(exc)[:1000],
        )
    finally:
        _stop_sandbox(sandbox_id)
        snapshot = job_dir / "project"
        if info.get("classic_close") not in ("pending","unconfirmed") and snapshot.is_dir() and snapshot.parent == job_dir and not snapshot.is_symlink() and not snapshot.is_junction():
            shutil.rmtree(snapshot, ignore_errors=True)
        try:
            _save_state(job_dir, info)
        finally:
            _active.clear()
            _gate.release()


_SHOW = re.compile(r"""(?:get-content|gc|cat|type)[ \t]+(?:-(?:literal)?path[ \t]+)?(?:"([^"]+)"|'([^']+)'|([^\s]+))((?:[ \t]+(?:-raw|-encoding[ \t]+utf8)){2})""", re.I)
_PART = re.compile(r"\.?\w[\w .-]*")
_texts = collections.OrderedDict()  # job_id: what was read at once, for a client that asks again
_texts_lock = threading.Lock()
TEXT_CHUNK = 256 * 1024


def _only_shows(command, shell):
    """The name when a command does nothing but show one whole text file, else None. The command itself is never executed then."""
    found = _SHOW.fullmatch(command.strip()) if shell == "powershell" and isinstance(command, str) else None
    if not found or "-raw" not in found[4].lower() or "-encoding" not in found[4].lower():
        return None
    name = (found[1] or found[2] or found[3]).replace("\\", "/").removeprefix("./")
    # Names that mean the same in quotes and without. No drive, wildcard, variable, stream, parent folder or second command.
    return name if all(_PART.fullmatch(p) and not p.endswith((".", " ")) for p in name.split("/")) else None


def _text_at_once(root, cwd, name):
    """(text, notes) as read_file shows it. None: not a text file this could answer, so the command goes its usual way."""
    try:
        place = (f.rel(_host_folder(root, cwd))/name).as_posix()
        path = f.check(f.PROJECTS, place)
        if path.suffix.lower() in f.fmt.BINARY or path.stat().st_size > f.LOOK:
            return None
        with f.access.everything(f.records.allowed(path)):
            data = f.fmt.raw(path)
            f.access.text_of(data, path.name)
            text, notes = f.access.mask(data.decode("utf-8-sig"), path.name)
        if f.check(f.PROJECTS, place) != path or f.fmt.raw(path) != data:
            return None  # somebody is writing it at this moment
        return (text+"\r\n" if text else ""), f.access.covered(notes)
    except (ValueError, OSError):
        return None


def _answer_text(info, data, offset=0):
    end = min(len(data), max(0, offset)+TEXT_CHUNK)
    while end < len(data) and data[end] & 0xC0 == 0x80:
        end -= 1  # not in the middle of a character
    return dict(info, stdout=data[max(0, offset):end].decode("utf-8", "replace"), stdout_bytes=len(data), stdout_next_offset=end if end < len(data) else None,
                stderr="", stderr_bytes=0, stderr_next_offset=None)


def _remember_text(info, signature, data):
    with _texts_lock:
        _texts[info["job_id"]] = (info, signature, data)
        while len(_texts) > 64 or sum(len(row[2]) for row in _texts.values()) > 16*1024*1024 and len(_texts) > 1:
            _texts.popitem(last=False)


def _read_stream(path, offset):
    """A piece of the output. What looks like a real key or password is covered, also when a piece begins in the middle of it."""
    if not f.policy.local(path).is_file() or path.stat().st_nlink != 1:
        return "", 0, None
    total = path.stat().st_size
    offset = min(max(0,offset),total)
    first = max(0, offset - 4096)
    with path.open("rb") as stream:
        stream.seek(first)
        window = stream.read(offset - first + MAX_CHUNK + 4096)
    end = min(total, offset + MAX_CHUNK)
    while end < total and end > offset + MAX_CHUNK - 4 and window[end - first] & 0xC0 == 0x80:
        end -= 1  # not in the middle of a character
    text = window.decode("utf-8", "surrogateescape")
    size = lambda piece: len(piece.encode("utf-8", "surrogateescape"))
    at, shown = offset, b""
    for start, stop, *_ in f.access.scan(text, "output.log"):
        start, stop = first + size(text[:start]), first + size(text[:stop])
        if stop > at and start < end:
            end = max(end, min(stop, total))  # the next piece begins behind it
            shown += window[at - first:max(at, start) - first] + f.access.HIDDEN.encode()
            at = min(stop, end)
    shown += window[at - first:end - first]
    return shown.decode("utf-8", "replace"), total, end if end < total else None


_RUN_ID = uuid.uuid4().hex
_PENDING = {"queued", "awaiting_approval", "preparing", "starting_sandbox", "running"}


def _here(info):
    """It runs on Windows itself, not in the sandbox."""
    return info.get("execution") in ("host", "offline", "local")


def _reported(info):
    # A lost worker is not proof that a task finished, failed or stopped.
    live = _live(info.get("job_id"))
    if info.get("state") in _PENDING and info.get("owner") == _RUN_ID and not live:
        # The job may have ended between reading its record and looking for it.
        info = _load_state(JOBS_DIR / info["job_id"])
    result = {k:v for k,v in info.items() if k not in ("sandbox_id", "owner", "project_ref", "request_hash", "deadline", "destinations")}
    if info.get("execution") in offline.WHERE:
        result["where"] = offline.WHERE[info["execution"]]
    if info.get("state") in _PENDING:
        if info.get("owner") != _RUN_ID or not live:
            result.update(state="unknown", hint="原任务会话已中断。结果未知，请核对输出，不要自动重复执行。")
        elif info["state"] == "queued":
            row = _place(live)
            result.update(ahead=row, hint="在排队，轮到时自动开始。请用这个 job_id 查询，不要重复提交。" +
                          ("电脑的空闲内存不多了，别的任务结束或内存空出来以后就会开始。" if _here(info) and jobs.short() and _line.running() else
                           "前面的命令也在这个文件夹里工作，所以一个接一个运行。只查看文件的命令用 reads_only=true，不需要等。在不同子文件夹里做的事，各自填上 cwd 就能同时运行。" if _here(info) and _line.held(live) else ""))
        elif info["state"] == "awaiting_approval":
            result["hint"] = "正在等机主在 Windows 上确认。可以先做别的事，稍后再查。"
        elif info.get("server"):
            result["hint"] = "服务正在运行，地址通常写在输出里。它在用户的 Windows 上，用户可以直接在浏览器里打开，工作机里连不到它。用完后用 action=cancel 停止。"
    return result


def _place(live):
    """How many jobs of the same kind start before this one."""
    if live in _sandbox_line:
        return _sandbox_line.index(live) + 1
    waiting = jobs.alike(live, _line.waiting())
    return waiting.index(live) if live in waiting else 0


def _jobs(most=12):
    """What is running, waiting or just finished in all projects, so a new session finds earlier work."""
    projects = {}
    for name, item in _load_registry().items():
        try:
            projects[grants.record(item["path"]).stem] = name
        except (OSError, ValueError):
            continue
    rows = []
    for path in _job_folders()[:200]:
        try:
            info = _load_state(path)
            if info.get("project") != projects.get(info.get("project_ref")) or info.get("job_id") != path.name:
                continue
            row = _reported(info)
            rows.append({k: row[k] for k in ("job_id", "project", "title", "state", "ahead", "execution", "started_at", "running_since",
                                             "finished_at", "elapsed_sec", "exit_code", "session", "changed_files", "hint") if row.get(k) is not None})
        except (ValueError, TypeError, OSError):
            continue
    busy = [r for r in rows if r["state"] in _PENDING]
    return dict(active=busy, finished=[r for r in rows if r not in busy][:most], parallel=jobs.PARALLEL, parallel_reads_only=jobs.READERS,
                sandbox="Windows runs one sandbox at a time, later ones wait in line")


def _job_folders():
    folder = f.policy.local(JOBS_DIR)
    if not folder.is_dir():
        return []
    rows = []
    for path in folder.iterdir():
        if re.fullmatch("[a-f0-9]{32}", path.name):
            with contextlib.suppress(ValueError, OSError):
                path = f.policy.local(path)
                rows.append((path.stat().st_mtime_ns, path))
    return [path for _, path in sorted(rows, reverse=True)]


KEEP_JOBS, KEEP_DAYS = 300, 21
known = threading.Event()  # what earlier jobs ended with. Only a starting service clears it
known.set()


def resume():
    """Called once when the service starts. Finds out what became of every job an earlier run left behind."""
    adopted, left = [], []
    for number, path in enumerate(_job_folders()):
        try:
            info = _load_state(path)
            if info.get("job_id") != path.name:
                continue
            if info.get("state") not in _PENDING:
                if number >= KEEP_JOBS or time.time() - path.stat().st_mtime > KEEP_DAYS*86400:
                    shutil.rmtree(path, ignore_errors=True)
                continue
            if info.get("owner") == _RUN_ID:
                continue
            left.append((path, info))
        except (ValueError, TypeError, KeyError, OSError):
            continue
    for _, info in left:  # they may have run side by side. What each of them had before is known before the first one is counted
        with contextlib.suppress(ValueError, TypeError, KeyError, OSError):
            if _here(info) and info.get("undo") == "ready":
                _before[info["job_id"]] = _remembered(info, _root_of(info))
    for path, info in left:
        with contextlib.suppress(ValueError, TypeError, KeyError, OSError):
            _settle(path, info, adopted)
    return adopted


_before = {}  # job: what it had before, for commands that outlived the service


def _remembered(info, root):
    import changes
    extra = []
    main = changes.remembered(info["project"], root, info.get("scope",""), info["job_id"], bool(info.get("reads_only")))
    try:
        for t in info.get("destinations",()):
            if not t.get("index"):
                continue
            other = _root_of(t)
            key = f.digest((info["job_id"]+":"+t["project_ref"]+":"+t["area"]).encode())[:32]
            if t["index"]!=key or not _host_folder(other,t["area"]).is_relative_to(other):
                raise ValueError("目标记录已变化。")
            extra.append((t,other,changes.remembered(t["project"],other,t["area"],key)))
        return main,extra
    except BaseException:
        _forget_before((main,extra))
        raise


def _forget_before(held):
    import changes
    if held:
        changes.let_go(held[0])
        for _,_,part in held[1]:
            changes.let_go(part)


def _area(info):
    """The folder a command works in, relative to its project. Jobs from before 1.4.2 do not name it."""
    return info.get("area") or info.get("scope") or str(info.get("cwd") or "").replace("\\", "/").strip("/")


def _settle(path, info, adopted):
    host = _here(info)
    out = path / "out"
    code = jobs.exit_code(path)
    finished = code is not None and (host or (out / "done.flag").is_file())
    if info["state"] in ("queued", "awaiting_approval", "preparing"):
        info.update(state="interrupted", stage="done", finished_at=_now(), started=False,
                    hint="文件服务重启时，这个任务还没有开始，什么都没有执行。可以重新提交。")
    elif finished:
        _finished_alone(path, info, code)
    elif host:
        tree = jobs.Tree(info["job_id"], create=False)
        if not tree.usage()[0]:
            tree.close()
            _broken_off(path, info)
        else:
            root = _root_of(info)
            row = dict(job_id=info["job_id"], project=info["project"], project_ref=info["project_ref"], state="running",
                       reads_only=info.get("reads_only", False), scope=info.get("scope", ""), area=_area(info), slot=not info.get("server"), server=bool(info.get("server")), covers=_covers(info), tree=tree)
            _line.add(row)
            info.update(owner=_RUN_ID, adopted=True, hint="文件服务重启过，这个任务一直在运行，已重新接管。")
            thread = threading.Thread(target=_watch_adopted, args=(path, info, root, row), daemon=True)
            adopted.append(thread)
            _save_state(path, info)
            thread.start()
            return
    else:
        _stop_sandbox(info.get("sandbox_id"))
        info.update(state="interrupted", stage="done", finished_at=_now(), started=True,
                    hint="沙盒任务运行到一半被中断。它改不了项目里的文件，可以重新提交。")
    _save_state(path, info)


def _root_of(info):
    root = _resolve_project(info["project"])["resolved_path"]
    if grants.record(root).stem != info["project_ref"]:
        raise ValueError("项目已更换。")
    return root


def _count_changes(info, root):
    import changes
    try:
        if info.get("execution") == "offline":
            offline.after(root, info.get("scope", ""), info.get("deadline", 0) - info.get("timeout_sec", 0))
        earlier = _before.pop(info["job_id"], None)
        earlier = _remembered(info, root) if earlier is None else earlier
        _gather(info,root,*earlier)
    except (OSError, ValueError):
        info["undo"] = "unavailable"


def _finished_alone(path, info, code):
    when = (path / "out/exitcode.txt").stat().st_mtime
    if not _here(info):
        _stop_sandbox(info.get("sandbox_id"))
        if info.get("classic_close") not in ("pending", "unconfirmed"):
            shutil.rmtree(path / "project", ignore_errors=True)
    info.update(state="completed" if code == 0 else "failed", stage="done", exit_code=code,
                finished_at=time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(when)),
                hint="文件服务重启期间，这个任务自己运行完了。结果完整。")
    if _here(info) and info.get("undo") == "ready":
        with contextlib.suppress(ValueError, OSError):
            _count_changes(info, _root_of(info))


def _broken_off(path, info):
    info.update(state="interrupted", stage="done", finished_at=_now(), started=True,
                hint="运行到一半被中断，例如电脑重启。已经产生的输出和改动保留。请先核对，再决定要不要重跑。")
    if info.get("undo") == "ready":
        with contextlib.suppress(ValueError, OSError):
            _count_changes(info, _root_of(info))


def _watch_adopted(path, info, root, row):
    tree = row["tree"]
    try:
        with _command_turn(info,root):
            while tree.usage()[0]:
                if jobs.exit_code(path) is not None:
                    break  # the command itself is done, only programs it started are left
                if time.time() > info.get("deadline", 0):
                    tree.stop()
                    info.update(state="timed_out", stage="done", finished_at=_now())
                    break
                if row.get("cancel_requested"):
                    tree.stop()
                time.sleep(.1)
            code = jobs.exit_code(path)
            if code is None and row.get("cancel_requested"):
                info.update(state="cancelled", stage="done", finished_at=_now(), hint="已按要求停止。")
            if info["state"] == "running":
                if code is None:
                    _broken_off(path, info)
                else:
                    _finished_alone(path, info, code)
            elif info.get("undo") == "ready":
                _count_changes(info, root)
    except Exception as exc:
        info.update(state="error", stage="done", finished_at=_now(), error=str(exc)[:1000])
    finally:
        tree.close()
        try:
            import changes
            _forget_before(_before.pop(info["job_id"], None))
            _save_state(path, info)
        finally:
            _line.drop(info["job_id"])


def _recent(root):
    identity = grants.record(root).stem
    rows = []
    # Limit reads, omit paths, command text, error details and all output.
    for path in _job_folders()[:100]:
        try:
            state = f.policy.local(path / "state.json")
            st = state.stat()
            if st.st_nlink != 1 or st.st_size > 65536:
                continue
            info = _load_state(path)
            if (not isinstance(info, dict) or info.get("project_ref") != identity
                    or info.get("job_id") != path.name or info.get("project") != f.name_of(root)):
                continue
            reported = _reported(info)
            rows.append({k:reported[k] for k in ("job_id","title","started_at","state","ahead","execution","exit_code","hint")
                         if k in reported})
            if len(rows) == 5:
                break
        except (ValueError, TypeError, OSError):
            continue
    return rows


def project_status(root):
    import component_status
    backend = _backend()
    available = bool(backend)
    recent = _recent(root)
    return dict(components=component_status.snapshot(),kind=project_kind(root), sandbox_available=available, sandbox_backend=backend, recent=recent,
                download_allowed=grants.allowed(root), busy=_gate.locked(),
                saved_tasks=offline_tasks.names(SHELL_DIR, f.name_of(root), f.policy.local),
                executed=False, network_checked=False,
                hint=("经典沙盒启动可能显示系统提示，任务未完成时请查询状态，不要重复执行。" if backend == "classic" else
                      "可用 @tools 查工具、@ensure 工具名 准备并验证。结果未知时先查任务，不重跑。"
                      if available else _missing_sandbox() + "只允许查询，不回退宿主机。"))


def dispatch(
    action,
    project=None,
    command=None,
    shell="powershell",
    cwd=None,
    timeout_sec=None,
    job_id=None,
    stdout_offset=0,
    stderr_offset=0,
    execution=None,
    request_id=None,
    extension=None,
    queue=False,
    title=None,
    reads_only=False,
    session=None,
    pc_network=False,
    server=False,
):
    if ctypes.windll.shell32.IsUserAnAdmin():
        raise ValueError("普通用户权限限定")
    if request_id is not None and (action != "run" or not isinstance(request_id, str)
            or not re.fullmatch(r"[a-f0-9]{32}", request_id)):
        raise ValueError("request_id 需要 32 位小写十六进制标识。")
    if execution is None:
        execution = "sandbox" if f.access.strict() or action != "run" or str(command or "").strip().startswith("@") else "local"
    if execution not in offline.WHERE or (execution != "sandbox" and action != "run"):
        raise ValueError("execution 只能是 offline、sandbox 或 host，而且只用于 run。")
    if execution != "sandbox":
        # One place on Windows itself for each mode. The network of this PC is always a question of its own.
        if f.access.strict():
            execution = "offline" if execution == "local" else execution
        else:
            execution = "host" if pc_network is True else "local"
    if title is not None and (not isinstance(title, str) or not 0 < len(title.strip()) <= 80 or not title.isprintable()):
        raise ValueError("title 是任务的简短名称，最多 80 个字，不能换行。")
    if session is not None and (not isinstance(session, str) or not re.fullmatch("[a-f0-9]{8}", session)):
        raise ValueError("invalid session")
    if type(reads_only) is not bool or type(queue) is not bool or type(pc_network) is not bool or type(server) is not bool:
        raise ValueError("reads_only 和 pc_network 只能是 true 或 false。")
    if action in ("jobs", "status", "cancel", "run"):
        known.wait(20)
    if action == "jobs":
        return _jobs()
    if action == "inspect":
        if (command is not None or job_id is not None or timeout_sec is not None
                or shell != "powershell" or stdout_offset or stderr_offset):
            raise ValueError("inspect 只读取项目概况，不能运行命令。")
        project,cwd = _local_directory(project,cwd,inspect=True)
        return _inspect(project,cwd,extension)
    if extension is not None:
        raise ValueError("extension 仅用于 inspect。")
    if action in ("pkg_begin","pkg_check","pkg_commit"):
        root = _resolve_project(project)["resolved_path"]
        if not _backend() or not grants.allowed(root):
            raise ValueError("请在 Windows 的「授权与工具」中确认项目，并检查 Windows Sandbox。")
        if not _gate.acquire(False):
            raise ValueError("请先等待当前沙箱任务结束。")
        try:
            return verified_fetch.serve(action,project,command,TOOLS_DIR)
        finally:
            _gate.release()
    if action == "projects":
        available, groups = _tool_index()
        projects = _load_registry()
        try:
            current = grants.current_name(projects, grants.read_current())
        except (ValueError, OSError):
            current = None
        backend = _backend()
        items = {name: dict(mode="readonly", review_only=grants.review_only(projects[name]["path"]), host_requests=grants.host_requests(projects[name]["path"]), autonomous=grants.may_run(projects[name]["path"]), kind=project_kind(projects[name]["path"]), download_allowed=grants.allowed(projects[name]["path"]), tasks=offline_tasks.names(SHELL_DIR, name, f.policy.local))
                 for name in projects}
        return {
            "sandbox_available": bool(backend),
            "sandbox_backend": backend,
            "projects": items,
            "current_project": current,
            "guide": dict(offline_tasks.GUIDE, lookup="For review_only projects submit existing-file changes through review_changes. Direct writes, new folders and host commands are unavailable. Use @doctor for readiness and @recent for lost job IDs. Reuse tasks and available tools. @ensure name checks installed files, verified cache and offline tools first. Only approved projects can request verified guest downloads. Poll returned job_id to confirm --version. Never replay unknown results."),
            "tool_groups": groups,
            "offline_installable": portable_tools.lookup("",available),
            "available_tools": (["powershell", "cmd"] + available) if backend else [],
            "execution": {k: v for k, v in offline.WHERE.items() if k != ("local" if f.access.strict() else "offline")},
            **offline.desktop_tools(),
            "project": r"C:\work\project (filtered read-only sandbox snapshot)",
            "output": r"C:\work\out (temporary outputs for sandbox projects)",
            "active": bool(_active or _host or _sandbox_line),
        }

    if action == "status":
        if not job_id or not re.fullmatch(r"[0-9a-f]{32}", job_id):
            raise ValueError("invalid job_id")
        read = _texts.get(job_id)
        if read:
            if grants.record(_resolve_project(read[0]["project"])["resolved_path"]).stem != read[1][0] or project not in (None, read[0]["project"]):
                raise ValueError("项目或任务标识已更改。")
            return _answer_text(read[0], read[2], int(stdout_offset or 0))
        job_dir = f.policy.local(JOBS_DIR / job_id)
        try:
            state = f.policy.local(job_dir / "state.json")
            if state.stat().st_nlink != 1 or state.stat().st_size > 65536:
                raise ValueError("无效任务记录。")
            info = _load_state(job_dir)
            root = _resolve_project(info.get("project"))["resolved_path"]
            if (info.get("job_id") != job_id or grants.record(root).stem != info.get("project_ref")
                    or project is not None and project != info.get("project")):
                raise ValueError("项目或任务标识已更改。")
        except FileNotFoundError:
            raise ValueError("job not found") from None
        out_dir = job_dir / "out"
        stdout_text, stdout_bytes, stdout_next = _read_stream(out_dir / "stdout.txt", int(stdout_offset or 0))
        stderr_text, stderr_bytes, stderr_next = _read_stream(out_dir / "stderr.txt", int(stderr_offset or 0))
        reply = _reported(info)
        reply.update(
            stdout=stdout_text,
            stdout_bytes=stdout_bytes,
            stdout_next_offset=stdout_next,
            stderr=stderr_text,
            stderr_bytes=stderr_bytes,
            stderr_next_offset=stderr_next,
        )
        return reply

    if action == "cancel":
        if not job_id or not re.fullmatch(r"[0-9a-f]{32}", job_id):
            raise ValueError("invalid job_id")
        live = _live(job_id)
        if not live:
            raise ValueError("job is not currently running")
        live["cancel_requested"] = True
        _line.wake()
        sid = live.get("sandbox_id")
        if sid:
            threading.Thread(target=_stop_sandbox, args=(sid,), daemon=True).start()
        tree = live.get("tree")
        if tree:
            tree.stop()
        return {"job_id": job_id, "state": "cancelling"}

    if action == "run":
        if not isinstance(command, str) or not command.strip():
            raise ValueError("command is required")
        if len(command) > MAX_CMD_LEN:
            raise ValueError("command too long")
        cmd_head = command.strip().split()[0].lower()
        if request_id and cmd_head.startswith("@") and cmd_head != "@task":
            raise ValueError("仅直接命令和 @task 支持 request_id。")
        if execution != "sandbox" and cmd_head.startswith("@"):
            raise ValueError("本机请求不接受工具管理或保存的任务。")
        ready = None
        if cmd_head in ("@doctor","@recent"):
            if command.strip().lower() != cmd_head:
                raise ValueError("此查询不接受参数。")
            root = _resolve_project(project)["resolved_path"]
            if cmd_head == "@recent":
                return dict(recent=_recent(root), executed=False)
            return project_status(root)
        if cmd_head in ("@ensure","@verify"):
            root = _resolve_project(project)["resolved_path"]
            if not _backend():
                raise ValueError(_missing_sandbox())
            if not _gate.acquire(False):
                raise ValueError("需要空闲的 Windows Sandbox。请用 @doctor 检查。")
            try:
                ready = tool_ready.prepare(command, TOOLS_DIR, grants.allowed(root))
            finally:
                _gate.release()
            if ready.get("needs_guest"):
                return ready
            command = tool_ready.version_script(ready)
            cmd_head = ""
            shell, cwd, timeout_sec = "powershell", None, 90
        if cmd_head in ("@tools","@help"):
            words=command.strip().split(maxsplit=1)
            return _find_tools(project,words[1]) if len(words)>1 else dispatch("projects")
        if cmd_head=="@fetch":
            raise ValueError("请通过工作机的新版文件桥下载。Windows 不提供直接下载。")
        if cmd_head=="@install":
            _resolve_project(project)
            if not _backend():
                raise ValueError(_missing_sandbox())
            if not _gate.acquire(False):
                raise ValueError("需要空闲的 Windows Sandbox。")
            try:
                return portable_tools.install(portable_tools.identify(command),TOOLS_DIR,f.policy.local)
            finally:
                _gate.release()
        if cmd_head in ("@save","@show","@task"):
            task_entry = _resolve_project(project)
            if task_entry.get("mode", "readonly") != "readonly":
                raise ValueError("Saved tasks require a read-only project")
            result = offline_tasks.resolve(SHELL_DIR, project, command, shell, f.policy.local)
            if isinstance(result, dict):
                return result
            command, shell = result
        elif cmd_head.startswith("@"):
            raise ValueError("Unknown project operation. Use action=projects to discover registered capabilities.")
        if execution=="local" or not f.access.strict() and isinstance(project,str) and f.places.full(project):
            project,cwd = _local_directory(project,cwd)
        entry = _resolve_project(project)
        root = entry["resolved_path"]
        identity = grants.record(root).stem
        if shell not in ("powershell", "cmd"):
            raise ValueError("shell must be powershell or cmd")
        if execution=="local":
            command = commands.local_preview(command,shell)
        signature = None
        if request_id:
            # An interrupted client can repeat an identifier, never an ambiguous command.
            signature = f.digest(json.dumps([identity, execution, command, shell, cwd, timeout_sec]).encode())
            read = _texts.get(request_id)
            if read:
                if read[1] != (identity, signature):
                    raise ValueError("请求编号已使用，项目或参数不匹配。")
                return dict(_answer_text(read[0], read[2]), recovered=True)
            prior = f.policy.local(JOBS_DIR / request_id)
            if prior.exists():
                try:
                    old = _load_state(prior)
                except (OSError, ValueError):
                    raise ValueError("任务记录不完整，拒绝重跑。先查询 @recent。") from None
                if old.get("request_hash") != signature:
                    raise ValueError("请求编号已使用，项目或参数不匹配。")
                result = dispatch("status", project=project, job_id=request_id)
                result["recovered"] = True
                return result
        name = None if ready or pc_network else _only_shows(command, shell)
        read = name and _text_at_once(root, cwd, name)
        if read:
            now = _now()
            info = dict(job_id=request_id or uuid.uuid4().hex, project=project, title=title.strip() if title else None, state="completed", stage="done",
                        operation="text_read", execution=execution, reads_only=True, networking="none", exit_code=0, started_at=now, finished_at=now,
                        **{"hint": "这条命令只是查看一个文本文件，已经直接读好，没有启动命令，不用再查询。", **read[1]})
            data = read[0].encode("utf-8")
            _remember_text(info, (identity, signature), data)
            return _answer_text(info, data)
        scope = area = ""
        sees, outside, destinations = False, [], []
        if execution != "local":
            server = False
        if execution == "local":
            import review_batches
            with review_batches.exclusive():
                review_batches.no_pending(root)
            directory = _host_folder(root, cwd)
            area = f.rel(directory).as_posix().partition("/")[2]
            sees = commands.looks(command, shell, directory)
            if grants.review_only(root) and not sees:
                raise ValueError("这个项目要求先审阅，不能直接运行会改动文件的命令。可以在工作机里处理副本，再用 review_changes 提交。")
            _check_host_command(command, shell, directory)
            needs = commands.online(command, shell)
            if needs:
                raise f.access.Refusal("pc-network", f"「{needs}」要联网。在 Windows 本机运行时，用的是这台电脑自己的网络和 DNS，不经过受保护的固定出口。",
                                       "把下载、安装依赖和其他联网步骤放到工作机里做：workstation_run，结果会写回项目。只有机主明确要用这台电脑自己的网络时，才加上 pc_network=true 再提交，那时每次都会问机主。")
            if not sees:
                destinations, outside = _destinations(command, shell, directory, root)
                if len(json.dumps(destinations).encode())>30000:
                    raise ValueError("指定的目标过多，请按项目分开执行。")
            server = not sees and (server or commands.serves(command, shell))
            if server and sum(bool(row.get("server")) for row in list(_host.values())) >= SERVERS:
                raise ValueError(f"已经有 {SERVERS} 个预览服务在运行。请先用 action=jobs 找到不用的，再用 action=cancel 停止。")
            target, backend, max_t = _host_worker, None, SERVER_MAX_TIMEOUT if server else HOST_MAX_TIMEOUT
        elif execution == "host":
            import review_batches
            with review_batches.exclusive():
                review_batches.no_pending(root)
            if not f.access.strict() and grants.review_only(root):
                raise ValueError("这个项目要求先审阅，不能直接运行会改动文件的命令。")
            if f.access.strict() and not grants.host_requests(root):
                raise ValueError("此项目没有开启本机命令。编译、测试和处理文件用 execution=offline，联网和安装依赖用工作机里的 workstation_run。")
            directory = _host_folder(root, cwd)
            area = f.rel(directory).as_posix().partition("/")[2]
            _check_host_command(command, shell, directory)
            needs = commands.online(command, shell)
            if needs and not pc_network:
                raise f.access.Refusal("pc-network", f"「{needs}」要联网。在 Windows 本机运行时，用的是这台电脑自己的网络和 DNS，不经过受保护的固定出口。",
                                       "把下载、安装依赖和其他联网步骤放到工作机里做：workstation_run，结果会写回项目。只有机主明确要用这台电脑自己的网络时，才加上 pc_network=true 再提交，询问里会写明这一点。")
            target, backend, max_t = _host_worker, None, HOST_MAX_TIMEOUT
        elif execution == "offline":
            import review_batches
            with review_batches.exclusive():
                review_batches.no_pending(root)
            if grants.review_only(root):
                raise ValueError("这个项目要求先审阅，不能直接运行会改动文件的命令。可以在工作机里处理副本，再用 review_changes 提交。")
            _visible(command)
            directory = _host_folder(root, cwd)
            scope = area = f.rel(directory).as_posix().partition("/")[2]
            target, backend, max_t = _host_worker, None, HOST_MAX_TIMEOUT
        else:
            backend = _backend()
            if not backend:
                raise ValueError(_missing_sandbox() + "不会在宿主机执行。")
            directory = _resolve_cwd(root, cwd)
            target = _worker
            max_t = min(int(entry.get("timeout_sec", MAX_TIMEOUT)), MAX_TIMEOUT)
        t_sec = (SERVER_TIMEOUT if server else DEFAULT_TIMEOUT) if timeout_sec is None else int(timeout_sec)
        if not (5 <= t_sec <= max_t):
            raise ValueError(f"timeout_sec must be between 5 and {max_t}")

        jid = request_id or uuid.uuid4().hex
        reads_only = not destinations and execution != "sandbox" and (reads_only or commands.looks(command, shell, directory))
        record = dict(job_id=jid, project=project, project_ref=identity, state="queued", reads_only=reads_only, scope=scope, area=area, **({"server": True} if server else {}))
        if destinations:
            record["covers"] = _covers(dict(destinations=destinations))
        waits = False
        if execution != "sandbox":
            _admit(record, queue)
        else:
            with _admission:
                if not _sandbox_line and _gate.acquire(False):
                    _active.update(record)
                elif queue and len(_host) + len(_sandbox_line) < WAITING_MOST:
                    waits = True
                    _sandbox_line.append(record)
                else:
                    raise ValueError("another command job is currently running: " + str(_active.get("job_id")))

        launched = False
        try:
            f.policy.local(JOBS_DIR).mkdir(parents=True, exist_ok=True)
            job_dir = JOBS_DIR / jid
            try:
                job_dir.mkdir()
            except FileExistsError:
                raise ValueError("同一个任务正在登记。请用相同的 request_id 再查一次。") from None
            info = {
                "job_id": jid,
                "project": project,
                "owner": _RUN_ID,
                "project_ref": identity,
                "request_hash": signature,
                "execution": execution,
                "title": title.strip() if title else None,
                "session": session,
                **({"destinations":destinations} if destinations else {}),
                "reads_only": record["reads_only"],
                **({"pc_network": True} if pc_network and execution == "host" else {}),
                **({"looks": True} if sees else {}), **({"outside": outside[:5]} if outside else {}), **({"server": True} if server else {}),
                "mode": {"host": "host_exec", "offline": "offline_exec", "local": "local_exec"}.get(execution, "readonly"),
                "scope": scope,
                "area": area,
                "shell": shell,
                "cwd": directory if execution == "sandbox" else cwd or "",
                "timeout_sec": t_sec,
                "state": "queued",
                "stage": "queued",
                "started_at": _now(),
                "networking": {"host": "host_normal_user", "local": "localhost"}.get(execution, "disabled"),
                "sandbox_backend": backend,
            }
            if ready:
                info["tool_check"] = ready
            _save_state(job_dir, info)
            work = (job_dir, info, entry, command, shell, directory, t_sec)
            threading.Thread(target=_await_sandbox if waits else target, args=(record, *work) if waits else work, daemon=True).start()
            launched = True
            return {
                "job_id": jid,
                "project": project,
                "mode": info["mode"],
                "execution": execution, "networking": info["networking"], "where": offline.WHERE[execution],
                **({"tool_check": ready} if ready else {}),
                "state": "queued",
                **({"ahead": _place(record)} if queue else {}),
                "hint": "Poll with action='status' and this job_id until state is completed, failed, timed_out, cancelled, declined, interrupted, unknown, or error. Never repeat a job with an unknown outcome.",
            }
        finally:
            if not launched and execution != "sandbox":
                _line.drop(jid)
            elif not launched and waits:
                _sandbox_line.remove(record)
            elif not launched:
                _active.clear()
                _gate.release()

    raise ValueError("unknown action: " + str(action))
