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
import offline_tasks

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


MAX_CMD_LEN = 32 * 1024
MAX_CHUNK = 16 * 1024
DEFAULT_TIMEOUT = 300
MAX_TIMEOUT = 600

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


def _tools():
    folder = f.policy.local(TOOLS_DIR)
    if not folder.exists():
        return []
    return sorted(p.name for p in folder.iterdir() if p.is_file() and not p.is_symlink()
                  and p.suffix.lower() in {".cmd", ".exe", ".ps1", ".bat"})[:100]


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


def _save_state(job_dir, info):
    tmp = job_dir / "state.tmp"
    tmp.write_text(json.dumps(info, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(job_dir / "state.json")


def _load_state(job_dir):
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

        info.update(state="starting_sandbox", stage="wsb_start")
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
        if snapshot.is_dir() and snapshot.parent == job_dir and not snapshot.is_symlink() and not snapshot.is_junction():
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
    if action == "projects":
        projects = _load_registry()
        return {
            "sandbox_available": bool(_find_wsb()),
            "projects": {name: dict(mode="readonly", tasks=offline_tasks.names(SHELL_DIR, name, f.policy.local))
                         for name in projects},
            "guide": offline_tasks.GUIDE,
            "available_tools": (["powershell", "cmd"] + _tools()) if _find_wsb() else [],
            "project": r"C:\work\project (filtered text snapshot)",
            "output": r"C:\work\out (temporary outputs, no automatic import)",
            "active": bool(_active),
        }

    if action == "status":
        if not job_id or not re.fullmatch(r"[0-9a-f]{32}", job_id):
            raise ValueError("invalid job_id")
        job_dir = f.policy.local(JOBS_DIR / job_id)
        if not (job_dir / "state.json").is_file():
            raise ValueError("job not found")
        info = _load_state(job_dir)
        out_dir = job_dir / "out"
        stdout_text, stdout_bytes, stdout_next = _read_stream(out_dir / "stdout.txt", int(stdout_offset or 0))
        stderr_text, stderr_bytes, stderr_next = _read_stream(out_dir / "stderr.txt", int(stderr_offset or 0))
        reply = dict(info)
        reply.pop("sandbox_id", None)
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
        return {"job_id": job_id, "state": "cancelling"}

    if action == "run":
        if not isinstance(command, str) or not command.strip():
            raise ValueError("command is required")
        if len(command) > MAX_CMD_LEN:
            raise ValueError("command too long")
        cmd_head = command.strip().split()[0].lower()
        if cmd_head in ("@tools","@help"):
            return dispatch("projects")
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
        if not _find_wsb():
            raise ValueError("Windows Sandbox CLI unavailable. No fallback to the host shell.")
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
                "mode": entry.get("mode", "readonly"),
                "shell": shell,
                "cwd": sandbox_cwd,
                "timeout_sec": t_sec,
                "state": "queued",
                "stage": "queued",
                "started_at": _now(),
                "networking": "disabled",
            }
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
                "state": "queued",
                "hint": "Poll with action='status' and this job_id until state is completed, failed, timed_out, cancelled, or error.",
            }
        finally:
            if not launched:
                _active.clear()
                _gate.release()

    raise ValueError("unknown action: " + str(action))
