"""Download consent belongs to the Windows owner and a specific project directory."""
import ctypes
import hashlib, json
import os
import sys
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parent))
import files as f


def record(root):
    root = f.policy.local(root)
    if root.parent != f.PROJECTS or root.name == "工作台源码" or not root.is_dir():
        raise ValueError("Invalid project")
    if f.check(f.PROJECTS, root.name, True) != root:
        raise ValueError("Invalid path")
    st = root.stat()
    if not st.st_ino:
        raise ValueError("Missing directory ID")
    data = f"{root.name}\0{st.st_dev}\0{st.st_ino}\0{st.st_birthtime_ns}"
    token = hashlib.sha256(data.encode()).hexdigest()
    return f.policy.local(f.BASE/"project-shell"/"permissions"/(token+".grant"))


def allowed(root):
    try:
        file = record(root)
        return (file.is_file() and file.stat().st_nlink == 1 and file.stat().st_size == 2
                and file.read_bytes() == b"v1")
    except (ValueError, OSError):
        return False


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
    options = [dict(name=k, kind=info["kind"], allowed=info["download_allowed"],
                    tasks=len(info["tasks"]), task_names=info["tasks"])
               for k, info in sorted(raw["projects"].items()) if k in projects]
    return dict(sandbox=raw["sandbox_available"],backend=raw.get("sandbox_backend"),projects=options,tools=rows)


def create_project(name):
    import re
    if (not isinstance(name, str) or not re.fullmatch(r"[\w\u4e00-\u9fff][\w\u4e00-\u9fff .()-]{0,63}", name)
            or name == "工作台源码"):
        raise ValueError("invalid project name")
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
        data["selected"] = selected_name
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
        if response["action"] == "toggle":
            if record(projects[selected_name]["path"]) != identities[selected_name]:
                raise ValueError("Project changed")
            toggle(box, title, projects[selected_name]["path"], selected, verified_fetch.CATALOG)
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
        file.unlink()
    else:
        with file.open("xb") as out:
            out.write(b"v1")
    box(None,"已撤销下载授权。" if revoke else "已允许清单下载。无需重启。",title,64)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        ctypes.windll.user32.MessageBoxW(None,"操作未完成。请检查项目目录和当前用户权限。","ClaudeVM",16)

