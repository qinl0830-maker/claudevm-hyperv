#!/usr/bin/python3
"""Generated locally. Keep this paired setup file private."""
import base64
import json
import os
from pathlib import Path
import subprocess
import tempfile
import threading
import zlib

BUNDLE = "LOCAL_BUNDLE"
HELPERS = (
    ("paste_guest.py", "cvm-manual-paste.desktop", "工作机手动粘贴", "--listen"),
    ("ctrl_v.py", "cvm-ctrl-v.desktop", "Claude 粘贴快捷键", "--start"),
    ("claude_window.py", "cvm-window.desktop", "Claude 窗口入口", "--listen"),
)


def unpack():
    return {k:v.encode() for k,v in json.loads(zlib.decompress(base64.b64decode(BUNDLE))).items()}


def plan(home, files, selected):
    folder = home/".local/share/cvm-hostfiles"
    auto = home/".config/autostart"
    result = {}
    if any(c in home.as_posix() for c in ('"', chr(10), chr(13), chr(92), '%', '$', chr(96))):
        raise ValueError("当前用户路径包含不支持的字符。")
    for name, shortcut, title, arg in HELPERS:
        if name not in selected:
            continue
        target = folder/name
        entry = ('[Desktop Entry]\nType=Application\nName='+title+
                 '\nExec=/usr/bin/python3 -I -B "'+str(target)+'" '+arg+
                 '\nX-GNOME-Autostart-enabled=true\n').encode()
        result[target] = files[name]
        result[auto/shortcut] = entry
    for path,data in result.items():
        if path.resolve()!=path or path.is_symlink():
            raise ValueError("助手路径包含链接，安装已停止。")
        if path.exists() and (not path.is_file() or path.stat().st_nlink!=1 or
                              path.stat().st_size!=len(data) or path.read_bytes()!=data):
            raise ValueError("已有其他版本的助手或启动项，已保留原文件。")
    return result


def install(home, selected):
    if os.getuid()==0 or not (home/".config/Claude").is_dir():
        raise ValueError("请在普通工作机桌面打开一次 Claude，然后重新运行。")
    os.umask(0o077)
    files = unpack()
    entries = plan(home,files,selected)
    with tempfile.TemporaryDirectory(dir=home) as folder:
        client = Path(folder)/"windows_files.py"
        client.write_bytes(files["windows_files.py"])
        check = subprocess.run(["/usr/bin/python3","-I","-B",str(client),"--install"],
                               timeout=125,capture_output=True)
        if check.returncode:
            raise ValueError("文件接入未完成。请检查接入工作台的文件服务和现有配对，再重试。")
    # Only create new helpers. Leave existing matching processes alone.
    created = []
    started = []
    try:
        for path,data in entries.items():
            if path.exists():
                continue
            path.parent.mkdir(parents=True,exist_ok=True)
            with path.open("xb") as out:
                created.append(path)
                out.write(data)
        for name,shortcut,_,arg in HELPERS:
            if name not in selected or (home/".config/autostart"/shortcut not in created and home/".local/share/cvm-hostfiles"/name not in created):
                continue
            target = home/".local/share/cvm-hostfiles"/name
            proc = subprocess.Popen(["/usr/bin/python3","-I","-B",str(target),arg],
                                    cwd=target.parent,stdin=subprocess.DEVNULL,
                                    stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
                                    start_new_session=True)
            started.append(proc)
            try:
                proc.wait(timeout=.6)
            except subprocess.TimeoutExpired:
                continue
            raise RuntimeError("Helper failed")
    except Exception:
        for proc in started:
            if proc.poll() is None:
                proc.terminate()
        for path in reversed(created):
            if path.is_file() and not path.is_symlink() and path.read_bytes()==entries[path]:
                path.unlink()
        raise ValueError("文件桥已登记，助手启动未完成。已保留原有助手。可取消勾选后重试。") from None


def helper_status(home):
    files = unpack()
    result = []
    for name, _, title, _ in HELPERS:
        try:
            entries = plan(home, files, {name})
            state = "已配置" if all(p.is_file() for p in entries) else "待补齐"
        except (ValueError, OSError):
            state = "存在冲突，保留原文件"
        result.append(title+"  ·  "+state)
    return "\n".join(result)


def main():
    import gi
    gi.require_version("Gtk","3.0")
    from gi.repository import Gtk,GLib
    win=Gtk.Window(title="ClaudeVM · 首次接入")
    win.set_border_width(24)
    win.set_default_size(500,250)
    win.connect("destroy",Gtk.main_quit)
    box=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=14)
    label=Gtk.Label(label="先测试样本读写，再登记 windows-files。助手随桌面登录启动。仅在主动粘贴时传送内容。")
    label.set_line_wrap(True)
    paste=Gtk.CheckButton(label="启用 Ctrl+V 附件粘贴和备用文字粘贴")
    window=Gtk.CheckButton(label="启用 Claude 独立窗口")
    submit=Gtk.Button(label="验证并接入")
    paste.set_active(True)
    window.set_active(True)
    status=Gtk.Label(label=helper_status(Path.home()),xalign=0)
    status.set_line_wrap(True)
    for item in (label,status,paste,window,submit):
        box.pack_start(item,False,False,0)
    win.add(box)
    def finish(message,success):
        status.set_text(helper_status(Path.home()))
        label.set_text(message)
        for widget in (paste,window,submit):
            if success: widget.hide()
            else: widget.set_sensitive(True)
        win.set_deletable(True)
        return False
    def work(selected):
        try:
            install(Path.home(),selected)
        except Exception as exc:
            msg=str(exc) if type(exc) is ValueError else "接入未完成，请检查工作台连接和文件权限。"
            GLib.idle_add(finish,msg,False)
        else:
            GLib.idle_add(finish,"接入完成。请完全退出再打开 Claude，无需退出登录。已安装的助手会在下次桌面登录时自动启动。",True)
    def apply(_):
        selected=set()
        if paste.get_active():selected.update(["paste_guest.py","ctrl_v.py"])
        if window.get_active():selected.add("claude_window.py")
        win.set_deletable(False)
        for widget in (paste,window,submit):widget.set_sensitive(False)
        label.set_text("正在核对文件桥及所选助手，请稍候…")
        threading.Thread(target=work,args=(selected,),daemon=True).start()
    submit.connect("clicked",apply)
    win.show_all()
    Gtk.main()


if __name__=="__main__":
    main()

