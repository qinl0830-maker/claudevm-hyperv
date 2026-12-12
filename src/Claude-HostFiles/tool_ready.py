"""Select one pinned program. No network calls or host process execution."""
from pathlib import Path
import hashlib
import os
import re
import tempfile
import files as f
import portable_tools as local
import verified_fetch as catalog


def _restore(folder, dest, binary):
    # Keep staging outside the folder mapped into the sandbox. Never replace a file.
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(dir=f.policy.local(folder.parent), delete=False) as out:
            tmp = f.policy.local(Path(out.name))
            out.write(binary)
            out.flush()
            os.fsync(out.fileno())
        if tmp.read_bytes() != binary:
            raise ValueError("缓存恢复校验未通过。")
        os.rename(tmp, f.policy.local(dest))
        tmp = None
    finally:
        if tmp:
            tmp.unlink(missing_ok=True)


def prepare(command, folder, allowed):
    match = re.fullmatch(r"@(ensure|verify)[ \t]+([a-z0-9][a-z0-9_-]{0,46})(?:\.exe)?",
                         command.strip(), re.ASCII | re.I)
    if not match:
        raise ValueError("只接受一个工具名，例如 @ensure jq。")
    operation, name = (v.lower() for v in match.groups())
    offline = local._catalog()
    spec = catalog.CATALOG.get(name)
    folder = f.policy.local(folder)
    dest = f.policy.local(folder / (name + ".exe"))
    local_name = name if name.startswith("local-") else "local-" + name
    if folder.exists():
        local._plain(folder)
    if spec:
        cached = spec["member"] and os.path.lexists(catalog._archive(folder, spec))
        found = os.path.lexists(dest)
        if found or cached:
            if spec["member"] and not cached:
                raise ValueError("缺少清单原包，无法校验现有工具。已保留原件并停止。")
            if cached:
                binary = catalog._cached(folder, spec)
                digest = hashlib.sha256(binary).hexdigest()
            else:
                digest = spec["sha"]
            if not found:
                if operation == "verify":
                    raise ValueError("工具不存在。未执行安装。")
                folder.mkdir(parents=True, exist_ok=True)
                _restore(folder, dest, binary)
            local._check_file(dest)
            with dest.open("rb") as stream:
                if hashlib.file_digest(stream, "sha256").hexdigest() != digest:
                    raise ValueError("已装程序摘要不符，已停止。未覆盖或重新下载。")
            return dict(executable=dest.name, sha256=digest, version=spec["version"],
                        source="installed" if found else "verified_cache")
    if operation == "ensure" and local_name in offline:
        result = local.install(local_name, folder, f.policy.local)
        return dict(executable=result["executable"], sha256=result["sha256"],
                    source="installed" if result["reused"] else "offline_library")
    if not spec or operation == "verify":
        raise ValueError("没有可核验的对应工具。请用 @tools 查找替代工具或已保存任务。")
    # An incomplete or invalid local pair must not silently turn into a remote request.
    if any(os.path.lexists(local.LIBRARY / (name + ext)) for ext in (".exe", ".exe.sha256")):
        raise ValueError("离线库副本或摘要不完整，已停止。未启动下载。")
    if not allowed:
        raise ValueError("本机无可用副本，项目未授权清单下载。未联网。")
    return dict(needs_guest=name, executed=False)


def version_script(info):
    # Fixed inputs only, recheck the actual mapped file. Do not resolve via PATH.
    exe, digest = info["executable"], info["sha256"]
    if not re.fullmatch(r"[a-z0-9_-]+\.exe", exe) or not re.fullmatch(r"[a-f0-9]{64}", digest):
        raise ValueError("工具信息无效。")
    return (
        "$ErrorActionPreference='Stop'\n"
        f"$program=Join-Path $env:TOOLS_DIR '{exe}'\n"
        f"if((Get-FileHash -LiteralPath $program -Algorithm SHA256).Hash -ne '{digest}'){{exit 14}}\n"
        "Set-Location -LiteralPath $env:WORKSPACE_DIR\n"
        "& $program --version\nexit $LASTEXITCODE"
    )
