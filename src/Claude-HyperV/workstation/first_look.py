"""What the desktop of the workstation shows: its wallpaper, Claude on the desktop and in the panel, no old transfer links.

Runs at the end of the first installation, and its second half with every login, because the transfer disc puts its two links back
whenever the machine starts. Only the links are looked for each time. Everything else is set once, and what the owner changes stays.
first_look.py           as root: the picture, the panel, the start of the desktop and the entry for the logins, then the rest as the desktop user
first_look.py --mine    as the desktop user: the icons and settings of this home folder"""
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import zlib

PICTURE = Path("/usr/share/backgrounds/cvm-background.png")
PANEL = Path("/usr/share/cinnamon/applets/grouped-window-list@cinnamon.org")
LOGIN = Path("/etc/xdg/autostart/cvm-first-look.desktop")
PROGRAMS = Path("/usr/share/applications")
CLAUDE = ("com.anthropic.Claude.desktop", "claude-desktop.desktop")
LINKS = {"电脑发来的文件.desktop": "/usr/local/share/applications/cvm-to-vm.desktop",
         "发回电脑的文件.desktop": "/usr/local/share/applications/cvm-from-vm.desktop"}
SCHEMA = "org.cinnamon.desktop.background"
# Nobody knows the password of the workstation, because Windows made it and types it. So the desktop never locks and never goes dark
# by itself. Windows has its own lock screen in front of all this. claude_window.py does the same on workstations from before 1.5.
AWAKE = (("org.cinnamon.desktop.screensaver", "lock-enabled", "false"), ("org.cinnamon.desktop.screensaver", "idle-activation-enabled", "false"),
         ("org.cinnamon.desktop.session", "idle-delay", "0"), ("org.cinnamon.settings-daemon.plugins.power", "sleep-display-ac", "0"),
         ("org.cinnamon.settings-daemon.plugins.power", "sleep-display-battery", "0"), ("org.cinnamon.settings-daemon.plugins.power", "lock-on-suspend", "false"))
SESSION = Path("/opt/cvm/cvm-xrdp-desktop")
LIGHT = "/usr/bin/xset s off -dpms >/dev/null 2>&1 || :\n"
# The two colours of background.svg, from top to bottom. A picture of points needs no further program to be shown.
TOP, BOTTOM, WIDE, HIGH = (0xF5, 0xF4, 0xEF), (0xE8, 0xE3, 0xD9), 1920, 1080


def png():
    part = lambda kind, data: struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    rows = b"".join(b"\0" + bytes(round(a + (b - a) * y / (HIGH - 1)) for a, b in zip(TOP, BOTTOM)) * WIDE for y in range(HIGH))
    return b"\x89PNG\r\n\x1a\n" + part(b"IHDR", struct.pack(">IIBBBBB", WIDE, HIGH, 8, 2, 0, 0, 0)) + part(b"IDAT", zlib.compress(rows, 9)) + part(b"IEND", b"")


def put(path, data, mode=0o644):
    """Only when it differs, and never half of it."""
    if path.is_file() and path.read_bytes() == data:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    new = path.with_name("." + path.name + ".new")
    new.write_bytes(data)
    new.chmod(mode)
    new.replace(path)


def program():
    return next((name for name in CLAUDE if (PROGRAMS/name).is_file()), None)


def panel():
    """Cinnamon reads this file next to its own one. It changes what a new panel begins with, not what somebody has set."""
    known = json.loads((PANEL/"settings-schema.json").read_text("utf-8"))["pinned-apps"]["default"]
    if program():
        put(PANEL/"settings-override.json", json.dumps({"pinned-apps": {"override-props": True, "default": [program()] + [name for name in known if name != program()]}}).encode())


def session():
    """The start of the desktop also turns off the screen saver of the X server, which would show black after ten minutes. The disc that
    brings this file has to stay the same on every PC, so the line is put in here."""
    text = SESSION.read_text("utf-8")
    if LIGHT not in text:
        head, mark, rest = text.partition("\nset -eu\n")
        if not mark:
            raise ValueError("another start of the desktop")
        put(SESSION, (head + mark + LIGHT + rest).encode(), 0o755)


def login():
    put(LOGIN, ("[Desktop Entry]\nType=Application\nName=ClaudeVM desktop\nExec=/usr/bin/python3 -I -B %s --mine\nOnlyShowIn=X-Cinnamon;\nNoDisplay=true\n" % Path(__file__).resolve()).encode())


def desktop(home):
    """The folder of the icons. None if it is not a folder of its own inside of the home folder."""
    said = subprocess.run(["xdg-user-dir", "DESKTOP"], env={**os.environ, "HOME": str(home)}, stdout=subprocess.PIPE).stdout.decode("utf-8", "replace").strip()
    return Path(said) if said.startswith(str(home) + "/") and said.rstrip("/") != str(home) and ".." not in Path(said).parts else None


def settings(*words):
    return subprocess.run(["gsettings", *words], check=True, stdout=subprocess.PIPE).stdout.decode().strip()


def mine(home, ask=settings):
    place = desktop(home)
    if place:
        for name, target in LINKS.items():
            link = place/name
            if link.is_symlink() and os.readlink(link) == target:
                link.unlink()
    done = home/".local/share/cvm-desktop/first-look.ready"
    if done.is_file():
        return
    if place and program():
        place.mkdir(parents=True, exist_ok=True)
        icon = place/program()
        if not icon.exists() and not icon.is_symlink():
            # A copy that belongs to the desktop user. A link to a file of root is shown with a lock.
            shutil.copyfile(PROGRAMS/program(), icon)
            icon.chmod(0o755)
    ask("set", SCHEMA, "picture-uri", "'%s'" % PICTURE.as_uri())
    ask("set", SCHEMA, "picture-options", "'zoom'")
    done.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    done.touch()


def awake(home, ask=settings):
    """Once. Whoever wants a lock screen later, with a password of their own, keeps it."""
    done = home/".local/share/cvm-desktop/awake.ready"
    if done.is_file():
        return
    for words in AWAKE:
        ask("set", *words)
    done.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    done.touch()


def main():
    if sys.argv[1:] == ["--mine"]:
        try:
            mine(Path.home())
        finally:
            awake(Path.home())
        return
    for step in (lambda: put(PICTURE, png()), panel, session, login):
        try:
            step()
        except (OSError, ValueError, KeyError) as error:
            print("first look:", type(error).__name__, error)
    subprocess.run(["runuser", "-u", "claude", "--", "env", "HOME=/home/claude", "dbus-run-session", "--", "/usr/bin/python3", "-I", "-B", str(Path(__file__).resolve()), "--mine"], check=True, cwd="/")


if __name__ == "__main__":
    main()
