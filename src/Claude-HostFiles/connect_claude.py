#!/usr/bin/python3
"""Register the verified MCP client after the sample check."""
import hashlib, os, subprocess, sys, threading
from pathlib import Path
import gi
gi.require_version("Gtk","3.0")
from gi.repository import Gtk, GLib

def run_setup():
    p=Path(__file__).absolute().with_name("windows_files.py")
    try:
        if not (Path.home()/".config/Claude").is_dir():
            return "未检测到 Claude 配置目录，未修改配置。请核对桌面端的配置文件位置。"
        if hashlib.sha256(p.read_bytes()).hexdigest()!="@CLIENT@":
            return "测试文件与发送时的版本不一致，已停止。"
        r=subprocess.run(["/usr/bin/python3","-I","-B",str(p),"--install"],capture_output=True,timeout=120)
        if r.returncode==0:
            return "测试通过，已登记 windows-files。\n保存工作后，完全关闭并重新打开 Claude 桌面端。无需注销。\n请在 Windows 启动项目读写服务。"
        last=r.stderr.decode("utf8","replace").strip().splitlines()
        msg=last[-1][:180] if last else "退出码 "+str(r.returncode)
        return "接入未完成。\n"+msg
    except FileNotFoundError:return "请将测试程序与 windows_files.py 放在同一目录。"
    except subprocess.TimeoutExpired:return "连接超时，请检查 Windows 样本服务。"
    except OSError as e:return "启动失败，系统错误码 "+str(e.errno)

def main():
    win=Gtk.Window(title="Claude 文件接入")
    win.set_default_size(460,150)
    win.set_border_width(20)
    win.connect("destroy",Gtk.main_quit)
    label=Gtk.Label(label="正在复测样本，验证通过后登记本地文件工具…")
    label.set_line_wrap(True);label.set_selectable(True)
    win.add(label);win.show_all()
    def work():
        GLib.idle_add(label.set_text,run_setup())
    threading.Thread(target=work,daemon=True).start()
    Gtk.main()
if __name__=="__main__":main()
