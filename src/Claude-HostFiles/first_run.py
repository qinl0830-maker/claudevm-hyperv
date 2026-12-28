#!/usr/bin/python3
"""Generated locally. Keep this paired setup file private."""
import base64
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import types
import zlib

BUNDLE = "LOCAL_BUNDLE"
RELEASE = "LOCAL_RELEASE"


def unpack():
    return {k: v.encode() for k, v in json.loads(zlib.decompress(base64.b64decode(BUNDLE))).items()}


def setup():
    """The same module that later keeps the helpers up to date."""
    try:
        source = unpack()["helpers.py"]
    except ValueError:  # the source tree, before the package is generated
        source = Path(__file__).with_name("helpers.py").read_bytes()
    module = types.ModuleType("helpers")
    exec(compile(source, "helpers.py", "exec"), module.__dict__)
    return module


helpers = setup()
HELPERS = helpers.HELPERS


def connection(home, files, flag):
    """Runs the packaged client once. It tests a sample file, and with --register registers the tools instead."""
    with tempfile.TemporaryDirectory(dir=home) as folder:
        client = Path(folder) / "windows_files.py"
        client.write_bytes(files["windows_files.py"])
        done = subprocess.run(["/usr/bin/python3", "-I", "-B", str(client), flag], timeout=125, capture_output=True)
    return done.returncode == 0


def install(home, selected, replace_edited=False):
    if os.getuid() == 0 or not (home / ".config/Claude").is_dir():
        raise ValueError("请在普通工作机桌面打开一次 Claude，然后重新运行。")
    os.umask(0o077)
    files = unpack()
    key = helpers.KEY.search(files["windows_files.py"])[1]
    broken = "文件接入没有完成。请确认 Windows 上的 ClaudeVM 已经打开，再重试。"
    if not connection(home, files, "--probe"):
        raise ValueError(broken)
    changed = helpers.apply(home, files, selected, key, RELEASE, replace_edited)
    if not connection(home, files, "--register"):
        if changed:
            helpers.undo(home)
        raise ValueError(broken)
    return changed


def first(home):
    """Without a window, for the first setup of a new workstation. The PC hands this file over on the private line of the machine.

    Nobody has opened the desktop or Claude yet, so there is nothing to test and nothing to restart: it all starts with them."""
    os.umask(0o077)
    files = unpack()
    key = helpers.KEY.search(files["windows_files.py"])[1]
    changed = helpers.apply(home, files, {row[0] for row in HELPERS}, key, RELEASE, run=False)
    if not connection(home, files, "--register"):
        if changed:
            helpers.undo(home, run=False)
        raise ValueError("文件工具没有登记成功。")
    return changed


def situation(home):
    """One plain sentence, what the main button does, and files somebody changed."""
    files = unpack()
    chosen = helpers.in_use(home)
    everything = {row[0] for row in HELPERS}
    try:
        state = helpers.compare(home, helpers.wanted(home, files, chosen or everything, None))
    except ValueError as error:
        return str(error), None, []
    edited = [path.name for path, value in state.items() if value == "edited"]
    values = set(state.values())
    if edited:
        return "有助手被改动过：" + "、".join(edited), "更新", edited
    if values == {"new"}:
        return "这台工作机还没有接入。", "测试并接入", []
    if values - {"same"}:
        return "可以更新到 " + RELEASE + "。更新前会自动备份。", "更新", []
    return "已经是最新版 " + RELEASE + "。", "重新测试连接", []


def main():
    import gi
    gi.require_version("Gtk", "3.0")
    from gi.repository import Gtk, GLib
    home = Path.home()
    win = Gtk.Window(title="ClaudeVM · 接入工作机")
    win.set_border_width(24)
    win.set_default_size(500, 250)
    win.connect("destroy", Gtk.main_quit)
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
    title = Gtk.Label(xalign=0)
    title.set_markup("<span size='x-large'>让 Claude 使用 Windows 上的文件</span>")
    label = Gtk.Label(label="会先用一个样本文件测试读写，再启用粘贴、中文输入和独立窗口。", xalign=0)
    paste = Gtk.CheckButton(label="粘贴文字、截图和附件")
    window = Gtk.CheckButton(label="独立窗口和 Windows 输入法")
    agree = Gtk.CheckButton(label="替换被改动过的助手（会先备份）")
    submit = Gtk.Button()
    back = Gtk.Button(label="退回上一版助手")
    status = Gtk.Label(xalign=0)
    for text in (label, status):
        text.set_line_wrap(True)
    chosen = helpers.in_use(home) or {row[0] for row in HELPERS}
    paste.set_active("ctrl_v.py" in chosen)
    window.set_active("claude_window.py" in chosen)
    for item in (title, label, status, paste, window, agree, submit, back):
        box.pack_start(item, False, False, 0)
    win.add(box)

    def refresh():
        text, action, edited = situation(home)
        status.set_text(text)
        submit.set_label(action or "测试并接入")
        submit.set_sensitive(bool(action))
        agree.set_visible(bool(edited))
        back.set_visible(bool(helpers.backups(home)))

    def finish(message):
        for widget in (paste, window, agree, submit, back):
            widget.set_sensitive(True)
        refresh()
        label.set_text(message)
        win.set_deletable(True)
        return False

    def run(action, *args):
        def work():
            try:
                message = action(*args)
            except Exception as error:
                message = str(error) if isinstance(error, ValueError) and str(error) else "没有完成，请检查连接后重试。"
            GLib.idle_add(finish, message)
        win.set_deletable(False)
        for widget in (paste, window, agree, submit, back):
            widget.set_sensitive(False)
        label.set_text("正在处理，请稍候…")
        threading.Thread(target=work, daemon=True).start()

    def connect(selected, replace_edited):
        changed = install(home, selected, replace_edited)
        if "bridge.py" in changed:
            return "完成。请完全退出 Claude 再打开一次，文件工具就会生效，不用退出登录。"
        return "完成。" + ("新的助手已经在运行。" if changed else "连接正常。")

    def undo():
        kept = helpers.undo(home)
        return "已退回上一版。" + ("这些文件之后又有改动，已保留：" + "、".join(kept) if kept else "完全退出 Claude 再打开一次后生效。")

    def apply(_):
        selected = set()
        if paste.get_active():
            selected.update(["paste_guest.py", "ctrl_v.py"])
        if window.get_active():
            selected.update(["claude_window.py", "native_ime.py"])
        run(connect, selected, agree.get_active())

    submit.connect("clicked", apply)
    back.connect("clicked", lambda _: run(undo))
    win.show_all()
    refresh()
    Gtk.main()


if __name__ == "__main__":
    if sys.argv[1:] == ["--first"]:
        if os.getuid() == 0:
            raise SystemExit(2)
        try:
            first(Path.home())
        except ValueError:  # connected with another PC, or changed by hand: everything stays as it was
            raise SystemExit(3)
    else:
        main()
