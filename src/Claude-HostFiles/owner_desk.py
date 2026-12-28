"""The owner's window: which folders Claude may use, what it did, and the tools in the workstation. Everything can be taken back here.

Runs as the ordinary Windows user and is never reachable for Claude."""
import ctypes
import importlib.util
import json
import os
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import files as f
import grants
import places

WINDOW_SHA256 = "@ACCESS_SHA256@"


def projects():
    rows = []
    for row in places.listing():
        if row["name"] == "工作台源码":
            continue
        root = Path(row["folder"])
        rows.append(dict(row, offline=False, downloads=grants.allowed(root), host=f.access.strict() and grants.host_requests(root), work=grants.autonomous(root), run=grants.may_run(root), standing=f.records.trusted(grants.record(root).stem), review=grants.review_only(root)))
    here = {row["name"].casefold() for row in rows}
    # A folder on a drive that is not connected stays in the list, so it can be taken back as well.
    rows += [dict(name=name, folder=str(row["path"]), added=True, offline=True, downloads=False, host=False, work=False, review=False) for name, row in places.load().items() if name.casefold() not in here]
    return sorted(rows, key=lambda row: row["name"].casefold())


def disks():
    """Whole disks that can be shared with one click: not the one with Windows, and none that is shared already."""
    if f.access.strict():
        return []
    rows, shared = [], {os.path.normcase(str(row["path"])) for row in places.load().values()}
    for path in places.drives():
        try:
            if os.path.normcase(str(path)) not in shared:
                places._allowed(path)
                rows.append(dict(name=path.drive[:1]+" 盘", path=str(path)))
        except ValueError:
            continue
    return rows


def view(message=""):
    import video_review
    return dict(state="view", message=message, strict=f.access.strict(), video_set=not f.access.strict() and video_review.owner_file().is_file(), disks=disks(), every=grants.every_project(), projects=projects(), opened=f.records.opened(), lines=f.records.lines(300))


def _root(name):
    import project_shell
    return project_shell._load_registry()[name]["path"]


def workstation(ask):
    """The tools are inside the workstation, so its helper answers."""
    spec = importlib.util.spec_from_file_location("window_host", f.BASE/"view/window_host.py")
    host = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(host)
    try:
        return host.workstation(ask)
    except host.Older:
        return dict(offline="工作机里的助手还是旧版，更新后才能在这里查看工具。请在 Windows 上重新打开一次 Claude，助手会自动更新。")
    except (OSError, EOFError, ValueError):
        return dict(offline="没有连上工作机。打开 Claude 后再来查看。")


def handle(message):
    action, name = message.get("action"), message.get("name")
    if action == "tools":
        ask = message.get("ask")
        if not isinstance(ask, dict) or ask.get("action") not in ("status", "prepare", "repair", "remove", "tidy"):
            raise ValueError("该操作不可用。")
        return dict(state="tools", tools=workstation(dict(action=ask["action"], name=ask.get("name"))))
    if action == "view":
        return view()
    if action in ("video-pick", "video-reset"):
        import video_review
        selected = message["path"] if action=="video-pick" else None
        if action=="video-pick" and (not isinstance(selected,str) or not selected):
            raise ValueError("请选择 ffmpeg.exe。")
        video_review.select_on_windows(selected)
        return view("已记住这套 FFmpeg 和 FFprobe，接下来可直接审阅视频。" if selected else "已恢复自动查找视频工具。")
    if action == "add":
        return view(f"已把「{places.add(message['path'])}」交给 Claude。在对话里说出这个名字就能用。")
    if action == "remove":
        places.remove(name)
        return view(f"已停止共享「{name}」。文件夹和里面的文件都没有变化。")
    if action == "host-off":
        grants.set_host_requests(_root(name), False)
        return view(f"「{name}」不能再申请运行本机命令。")
    if action in ("work-on", "work-off"):
        grants.set_autonomous(_root(name), action == "work-on")
        return view(f"Claude 可以在「{name}」里自主工作了。改动都能撤销。" if action == "work-on" else f"「{name}」里的命令、改名和删除又会先问你。")
    if action in ("strict-on", "strict-off"):
        grants.set_strict(action == "strict-on")
        return view("严格隔离模式已打开。正在运行的命令会继续到结束。" if action == "strict-on" else "严格隔离模式已关闭。Claude 可以查看本机普通文件，也能使用本机工具。")
    if action == "every-off":
        grants.set_every_project(False)
        return view("以后会先问你。你单独允许过的项目不变。")
    if action == "ask-again":
        f.records.distrust(name)
        return view(f"「{name}」的每条命令又会先问你。")
    if action == "downloads-off":
        grants.stop_downloads(_root(name))
        return view(f"「{name}」不能再下载新的沙箱工具，已经装好的会保留。")
    if action == "close":
        f.records.close(name, message["path"])
        return view("已收回。Claude 再打开这个文件时，需要重新问你。")
    if action == "settings":
        subprocess.Popen([sys.executable, "-I", "-B", "-X", "utf8", str(f.BASE/"grants.py")], cwd=f.BASE, creationflags=subprocess.CREATE_NO_WINDOW)
        return view()
    raise ValueError("该操作不可用。")


def serve(reader, writer):
    def reply(data):
        writer.write(json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8")+b"\n")
        writer.flush()
    reply(view())
    while True:
        line = reader.readline(65537)
        if not line or len(line) > 65536 or not line.endswith(b"\n"):
            return
        try:
            answer = handle(json.loads(line))
        except Exception as error:
            text = str(error)
            answer = dict(view(), error=text if isinstance(error, ValueError) and re.search(r"[\u4e00-\u9fff]", text) else "没有完成，请刷新后再试。")
        reply(answer)


def main():
    if len(sys.argv) != 1 or ctypes.windll.shell32.IsUserAnAdmin():
        raise ValueError("ordinary local user only")
    window = f.BASE/"AccessDesk.exe"
    if f.digest(f.fmt.raw(window)).upper() != WINDOW_SHA256:
        raise ValueError("window integrity")
    with subprocess.Popen([str(window)], cwd=f.BASE, creationflags=subprocess.CREATE_NO_WINDOW, stdout=subprocess.PIPE, stdin=subprocess.PIPE, stderr=subprocess.DEVNULL) as child:
        try:
            serve(child.stdout, child.stdin)
        except BrokenPipeError:
            pass
        finally:
            child.stdin.close()
        if child.wait() != 0:
            raise ValueError("local window failed")


if __name__ == "__main__":
    try:
        main()
    except Exception:
        ctypes.windll.user32.MessageBoxW(None, "没有打开「授权与工具」。请用普通用户打开，或重新运行一次更新程序。", "ClaudeVM", 16)
        raise SystemExit(2)
