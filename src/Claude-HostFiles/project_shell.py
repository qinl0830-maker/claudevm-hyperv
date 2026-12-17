"""Isolated Windows Sandbox project command runner for ClaudeVM.

Runs commands/PowerShell scripts for explicitly registered projects inside a
network-disabled Windows Sandbox container with read-only project mapping and
a dedicated writable output folder. Asynchronous job-based API to avoid VSOCK
bridge timeouts.
"""
import ctypes
import json
import os
import re
import shutil
import subprocess
import threading
import time
import uuid
from pathlib import Path

import files as f
import classic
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

_HOST_DENY_PATTERNS = [
    (r"claude-hyperv|claude-novproxy|antigravity-novproxy|claude-hostfiles", "protected VM/proxy/bridge directory"),
    (r"pair\.bin|claude-routes\.yaml|deploy_key|\.ssh[\\/]|\\.gnupg[\\/]|\\.aws[\\/]", "protected credential/key file"),
    (r"\bnetsh\b|\b(set|new|remove|disable|enable|restart)-net\w*|\broute\s+(add|change|delete)\b|\brasdial\b", "network/IP/DNS modification blocked"),
    (r"\b(start|stop|restart|set|remove|new|checkpoint)-vm\b|\bvmms\b|\bvmwp\b", "Hyper-V VM control blocked"),
    (r"internet\s+settings|proxyenable|proxyserver", "system proxy modification blocked"),
    (r"-verb\s+runas|\brunas(\.exe)?\b|\bbcdedit\b|\bdiskpart\b|\bformat\s+[a-z]:", "elevation or disk-level command blocked"),
    (r"(stop-process|taskkill|tskill|stop-service|restart-service|set-service|\bsc(\.exe)?\s+(stop|delete|config))[\s\S]{0,160}(novproxy|mihomo|guard|clash|claudeview|claudevm|clipboardrecovery|host\.py|relay\.py)", "stopping protected proxy/VM/bridge process blocked"),
]
_HOST_DENY_RES = [(re.compile(pat, re.I), msg) for pat, msg in _HOST_DENY_PATTERNS]


def _check_host_command(command):
    for rx, msg in _HOST_DENY_RES:
        if rx.search(command):
            raise ValueError("host command rejected: " + msg)


def _resolve_host_cwd(rel_cwd):
    if not rel_cwd:
        return f.policy.local(f.PROJECTS) if f.PROJECTS.is_dir() else Path.home()
    if not isinstance(rel_cwd, str) or len(rel_cwd) > 512:
        raise ValueError("invalid cwd")
    _check_host_command(rel_cwd)
    if "工作台源码" in rel_cwd:
        raise ValueError("protected directory: 工作台源码")
    p = Path(rel_cwd.strip())
    if not p.is_absolute():
        p = f.PROJECTS / p
    target = f.policy.local(p)
    if not target.is_dir():
        raise ValueError("cwd directory not found: " + str(rel_cwd))
    return target


def _kill_pid_tree(pid):
    if not pid:
        return
    try:
        subprocess.run(
            ["taskkill", "/PID", str(pid), "/T", "/F"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=10,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
    except Exception:
        pass


def _host_worker(job_dir, info, host_cwd, command, shell, timeout_sec):
    t0 = time.monotonic()
    in_dir = job_dir / "in"
    out_dir = job_dir / "out"
    proc = None
    try:
        if ctypes.windll.shell32.IsUserAnAdmin():
            raise RuntimeError("普通用户权限限定")
        in_dir.mkdir(parents=True, exist_ok=True)
        out_dir.mkdir(parents=True, exist_ok=True)
        info.update(state="running", stage="host_exec")
        _save_state(job_dir, info)

        env = dict(os.environ)
        env["PROJECT_ROOT"] = str(host_cwd)
        env["PROJECTS_ROOT"] = str(f.PROJECTS)
        env["PYTHONUTF8"] = "1"
        if TOOLS_DIR.is_dir():
            env["PATH"] = str(TOOLS_DIR) + os.pathsep + env.get("PATH", "")

        if shell == "cmd":
            payload = in_dir / "payload.cmd"
            payload.write_bytes(("@echo off\r\nchcp 65001 >nul\r\n" + command + "\r\n").encode("utf-8"))
            cmd_args = ["cmd.exe", "/d", "/c", str(payload)]
        else:
            payload = in_dir / "payload.ps1"
            ps_prefix = (
                "$OutputEncoding = [System.Text.UTF8Encoding]::new($false)\r\n"
                "[Console]::OutputEncoding = $OutputEncoding\r\n"
            )
            payload.write_bytes((ps_prefix + command + "\r\n").encode("utf-8-sig"))
            ps_exe = str(WIN / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe")
            cmd_args = [ps_exe, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(payload)]

        stdout_file = out_dir / "stdout.txt"
        stderr_file = out_dir / "stderr.txt"
        with stdout_file.open("wb") as fout, stderr_file.open("wb") as ferr:
            proc = subprocess.Popen(
                cmd_args,
                cwd=str(host_cwd),
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=fout,
                stderr=ferr,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
            _active["host_pid"] = proc.pid
            try:
                code = proc.wait(timeout=timeout_sec)
            except subprocess.TimeoutExpired:
                _kill_pid_tree(proc.pid)
                info.update(
                    state="timed_out",
                    stage="done",
                    finished_at=_now(),
                    elapsed_sec=round(time.monotonic() - t0, 2),
                    error=f"host command timed out after {timeout_sec}s",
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

        info.update(
            state="completed" if code == 0 else "failed",
            stage="done",
            exit_code=code,
            finished_at=_now(),
            elapsed_sec=round(time.monotonic() - t0, 2),
        )
    except Exception as exc:
        info.update(
            state="error",
            stage="done",
            finished_at=_now(),
            elapsed_sec=round(time.monotonic() - t0, 2),
            error=str(exc)[:1000],
        )
    finally:
        try:
            _save_state(job_dir, info)
        finally:
            _active.clear()
            _gate.release()

_gate = threading.Lock()
_active = {}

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
    for child in root.iterdir():
        try:
            path = f.check(root, child.name, True)
            if path.is_dir() and path.name != "工作台源码":
                projects[path.name] = {"path": path, "mode": "readonly"}
        except (OSError, ValueError):
            continue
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
        hint = "清单下载默认关闭。需要下载时，请机主在安装目录打开「项目工具授权」并选择项目。"
    elif via_guest and not (tools or tasks):
        hint = "优先使用已安装或离线工具。确需下载并获用户授权后，用 @ensure 工具名 准备并验证。失败时停止，不切换下载渠道。"
    return dict(project=project, available_tools=tools, saved_tasks=tasks, offline_installable=candidates,
                verified_guest=via_guest, cache_candidates=cached, download_allowed=allowed,
                hint=hint, executed=False)


def project_kind(root):
    # Names only. Do not load build configs, run project hooks or follow links.
    names=set()
    try:
        for i,child in enumerate(root.iterdir()):
            if i>=256:break
            if child.name.startswith(".") or child.is_symlink() or not child.is_file():continue
            names.add(child.name.casefold())
    except OSError:
        return "未识别"
    kinds=[]
    for kind,markers,ext in [
            ("Python",{"pyproject.toml","requirements.txt","setup.py"},(".py",)),
            ("JavaScript / TypeScript",{"package.json","tsconfig.json"},(".js",".ts",".jsx",".tsx")),
            ("C#",set(),(".csproj",".cs",".sln")),
            ("Rust",{"cargo.toml"},(".rs",)),
            ("Go",{"go.mod"},(".go",))]:
        if markers & names or any(n.endswith(ext) for n in names):kinds.append(kind)
    return "、".join(kinds) or "普通项目"


def _resolve_project(project):
    if not isinstance(project, str) or project not in _load_registry():
        raise ValueError("Unknown project. Use action=projects to list available projects.")
    return dict(resolved_path=f.check(f.PROJECTS, project, True), mode="readonly")


def _snapshot(source, dest):
    # Copy only regular text files that the existing Windows file tool can read.
    dest.mkdir()
    count = total = skipped = 0
    started = time.monotonic()
    for folder, dirs, files in os.walk(source):
        if time.monotonic() - started > 30:
            raise ValueError("Project scan took too long")
        current = Path(folder)
        safe_dirs = []
        for name in dirs:
            try:
                f.check(f.PROJECTS, str((current/name).relative_to(f.PROJECTS)), True)
                safe_dirs.append(name)
            except (ValueError, OSError):
                skipped += 1
        dirs[:] = safe_dirs
        for name in files:
            path = current/name
            try:
                checked = f.check(f.PROJECTS, str(path.relative_to(f.PROJECTS)))
                if checked.suffix.lower() not in f.TEXT:
                    raise ValueError("text only")
                data = f.read(checked)
            except (OSError, ValueError):
                skipped += 1
                continue
            count += 1
            total += len(data)
            if total > 64*1024*1024 or count > 5000:
                raise ValueError("Select a smaller project (64 MiB, 5000 files maximum)")
            out = dest / path.relative_to(source)
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(data)
    return dict(files=count, bytes=total, skipped=skipped)


def _resolve_cwd(host_root, rel_cwd):
    if not rel_cwd:
        return r"C:\work\project"
    if not isinstance(rel_cwd, str) or len(rel_cwd) > 512:
        raise ValueError("invalid cwd")
    parts = [p for p in re.split(r"[/\\]", rel_cwd.strip()) if p]
    if any(p in (".", "..") or ":" in p for p in parts):
        raise ValueError("invalid relative cwd")
    target = f.policy.local(host_root.joinpath(*parts))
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


def _read_stream(path, offset):
    if not f.policy.local(path).is_file() or path.stat().st_nlink != 1:
        return "", 0, None
    total = path.stat().st_size
    offset = min(max(0,offset),total)
    with path.open("rb") as stream:
        stream.seek(offset)
        chunk = stream.read(MAX_CHUNK)
    end = offset + len(chunk)
    return chunk.decode("utf-8", "replace"), total, end if end < total else None


_RUN_ID = uuid.uuid4().hex
_PENDING = {"queued", "preparing", "starting_sandbox", "running"}


def _reported(info):
    # A lost worker is not proof that a task finished, failed or stopped.
    result = {k:v for k,v in info.items() if k not in ("sandbox_id", "owner", "project_ref")}
    if info.get("state") in _PENDING and (info.get("owner") != _RUN_ID or info.get("job_id") != _active.get("job_id")):
        result.update(state="unknown", hint="原任务会话已中断。结果未知，请核对输出，不要自动重复执行。")
    return result


def _recent(root):
    folder = f.policy.local(JOBS_DIR)
    if not folder.is_dir():
        return []
    identity = grants.record(root).stem
    jobs = []
    # Limit reads, omit paths, command text, error details and all output.
    for path in folder.iterdir():
        if not re.fullmatch("[a-f0-9]{32}", path.name):
            continue
        try:
            path = f.policy.local(path)
            jobs.append((path.stat().st_mtime_ns, path))
        except (ValueError, OSError):
            continue
    rows = []
    for _, path in sorted(jobs, reverse=True)[:100]:
        try:
            state = f.policy.local(path / "state.json")
            st = state.stat()
            if st.st_nlink != 1 or st.st_size > 65536:
                continue
            info = _load_state(path)
            if (not isinstance(info, dict) or info.get("project_ref") != identity
                    or info.get("job_id") != path.name or info.get("project") != root.name):
                continue
            reported = _reported(info)
            rows.append({k:reported[k] for k in ("job_id","started_at","state","exit_code","hint")
                         if k in reported})
            if len(rows) == 5:
                break
        except (ValueError, TypeError, OSError):
            continue
    return rows


def project_status(root):
    backend = _backend()
    available = bool(backend)
    recent = _recent(root)
    return dict(kind=project_kind(root), sandbox_available=available, sandbox_backend=backend, recent=recent,
                download_allowed=grants.allowed(root), busy=_gate.locked(),
                saved_tasks=offline_tasks.names(SHELL_DIR, root.name, f.policy.local),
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
):
    if ctypes.windll.shell32.IsUserAnAdmin():
        raise ValueError("普通用户权限限定")
    if action in ("pkg_begin","pkg_check","pkg_commit"):
        root = _resolve_project(project)["resolved_path"]
        if not _backend() or not grants.allowed(root):
            raise ValueError("请在 Windows 的「项目工具授权」中确认项目，并检查 Windows Sandbox。")
        if not _gate.acquire(False):
            raise ValueError("请先等待当前沙箱任务结束。")
        try:
            return verified_fetch.serve(action,project,command,TOOLS_DIR)
        finally:
            _gate.release()
    if action == "projects":
        available, groups = _tool_index()
        projects = _load_registry()
        backend = _backend()
        items = {name: dict(mode="readonly", kind=project_kind(projects[name]["path"]), download_allowed=grants.allowed(projects[name]["path"]), tasks=offline_tasks.names(SHELL_DIR, name, f.policy.local))
                 for name in projects}
        items["host"] = {
            "mode": "host_exec",
            "description": "All-drive normal-user host command execution (pass any non-protected directory path as cwd). Blocks IP/DNS/proxy/Hyper-V VM/workbench source/credential tampering and elevation.",
            "max_timeout_sec": HOST_MAX_TIMEOUT,
            "networking": "host_normal_user",
        }
        return {
            "sandbox_available": bool(backend),
            "sandbox_backend": backend,
            "projects": items,
            "guide": dict(offline_tasks.GUIDE, lookup="Use @doctor for readiness and @recent for lost job IDs. Reuse tasks and available tools. @ensure name checks installed files, verified cache and offline tools first. Only approved projects can request verified guest downloads. Poll returned job_id to confirm --version. Never replay unknown results."),
            "tool_groups": groups,
            "offline_installable": portable_tools.lookup("",available),
            "available_tools": (["powershell", "cmd"] + available) if backend else ["powershell", "cmd"],
            "project": r"C:\work\project (filtered text snapshot for sandbox projects; direct path for project='host')",
            "output": r"C:\work\out (temporary outputs for sandbox projects)",
            "active": bool(_active),
        }

    if action == "status":
        if not job_id or not re.fullmatch(r"[0-9a-f]{32}", job_id):
            raise ValueError("invalid job_id")
        job_dir = f.policy.local(JOBS_DIR / job_id)
        try:
            info = _load_state(job_dir)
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
        if _active.get("job_id") != job_id:
            raise ValueError("job is not currently running")
        _active["cancel_requested"] = True
        sid = _active.get("sandbox_id")
        if sid:
            threading.Thread(target=_stop_sandbox, args=(sid,), daemon=True).start()
        hpid = _active.get("host_pid")
        if hpid:
            threading.Thread(target=_kill_pid_tree, args=(hpid,), daemon=True).start()
        return {"job_id": job_id, "state": "cancelling"}

    if action == "run":
        if not isinstance(command, str) or not command.strip():
            raise ValueError("command is required")
        if len(command) > MAX_CMD_LEN:
            raise ValueError("command too long")
        cmd_head = command.strip().split()[0].lower()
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
        if project == "host":
            if shell not in ("powershell", "cmd"):
                raise ValueError("shell must be powershell or cmd")
            _check_host_command(command)
            host_cwd = _resolve_host_cwd(cwd)
            t_sec = DEFAULT_TIMEOUT if timeout_sec is None else int(timeout_sec)
            if not (5 <= t_sec <= HOST_MAX_TIMEOUT):
                raise ValueError(f"timeout_sec must be between 5 and {HOST_MAX_TIMEOUT}")
            if not _gate.acquire(False):
                raise ValueError("another job is currently running: " + str(_active.get("job_id")))
            launched = False
            try:
                f.policy.local(JOBS_DIR).mkdir(parents=True, exist_ok=True)
                jid = uuid.uuid4().hex
                job_dir = JOBS_DIR / jid
                job_dir.mkdir()
                info = {
                    "job_id": jid,
                    "project": "host",
                    "mode": "host_exec",
                    "shell": shell,
                    "cwd": str(host_cwd),
                    "timeout_sec": t_sec,
                    "state": "queued",
                    "stage": "queued",
                    "started_at": _now(),
                    "networking": "host_normal_user",
                }
                _save_state(job_dir, info)
                _active.update(job_id=jid, project="host", state="queued")
                threading.Thread(
                    target=_host_worker,
                    args=(job_dir, info, host_cwd, command, shell, t_sec),
                    daemon=True,
                ).start()
                launched = True
                return {
                    "job_id": jid,
                    "project": "host",
                    "mode": "host_exec",
                    "cwd": str(host_cwd),
                    "state": "queued",
                    "hint": "Poll with action='status' and this job_id until state is completed, failed, timed_out, cancelled, or error.",
                }
            finally:
                if not launched:
                    _active.clear()
                    _gate.release()
        backend = _backend()
        if not backend:
            raise ValueError(_missing_sandbox() + "不会在宿主机执行。")
        if shell not in ("powershell", "cmd"):
            raise ValueError("shell must be powershell or cmd")
        entry = _resolve_project(project)
        sandbox_cwd = _resolve_cwd(entry["resolved_path"], cwd)
        max_t = min(int(entry.get("timeout_sec", MAX_TIMEOUT)), MAX_TIMEOUT)
        t_sec = DEFAULT_TIMEOUT if timeout_sec is None else int(timeout_sec)
        if not (5 <= t_sec <= max_t):
            raise ValueError(f"timeout_sec must be between 5 and {max_t}")

        if not _gate.acquire(False):
            raise ValueError("another sandbox command job is currently running: " + str(_active.get("job_id")))

        launched = False
        try:
            f.policy.local(JOBS_DIR).mkdir(parents=True, exist_ok=True)
            jid = uuid.uuid4().hex
            job_dir = JOBS_DIR / jid
            job_dir.mkdir()
            info = {
                "job_id": jid,
                "project": project,
                "owner": _RUN_ID,
                "project_ref": grants.record(entry["resolved_path"]).stem,
                "mode": entry.get("mode", "readonly"),
                "shell": shell,
                "cwd": sandbox_cwd,
                "timeout_sec": t_sec,
                "state": "queued",
                "stage": "queued",
                "started_at": _now(),
                "networking": "disabled",
                "sandbox_backend": backend,
            }
            if ready:
                info["tool_check"] = ready
            _save_state(job_dir, info)
            _active.update(job_id=jid, project=project, state="queued")
            threading.Thread(
                target=_worker,
                args=(job_dir, info, entry, command, shell, sandbox_cwd, t_sec),
                daemon=True,
            ).start()
            launched = True
            return {
                "job_id": jid,
                "project": project,
                "mode": info["mode"],
                **({"tool_check": ready} if ready else {}),
                "state": "queued",
                "hint": "Poll with action='status' and this job_id until state is completed, failed, timed_out, cancelled, unknown, or error. Never repeat a job with an unknown outcome.",
            }
        finally:
            if not launched:
                _active.clear()
                _gate.release()

    raise ValueError("unknown action: " + str(action))
