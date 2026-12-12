"""Apply the packaged neutral wallpaper once to the Cinnamon account."""
import os
import subprocess
from pathlib import Path

SCHEMA = "org.cinnamon.desktop.background"
URI = "file:///usr/share/backgrounds/cvm-background.svg"


def settings(*args):
    return subprocess.check_output(["gsettings", *args], text=True).strip()


def install(home, invoke=settings):
    folder = home / ".local/share/cvm-desktop"
    marker = folder / "background-v2.ready"
    if marker.is_file():
        return
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    for key, value in (("picture-options", "zoom"), ("picture-uri", URI)):
        if invoke("writable", SCHEMA, key) != "true":
            raise RuntimeError("Background setting locked")
        invoke("set", SCHEMA, key, repr(value))
        if invoke("get", SCHEMA, key) != repr(value):
            raise RuntimeError("Background readback failed")
    marker.touch()


if __name__ == "__main__":
    import pwd
    account = pwd.getpwuid(os.getuid())
    if account.pw_name != "claude" or account.pw_dir != "/home/claude" or Path.home() != Path(account.pw_dir):
        raise SystemExit("Unexpected desktop account")
    os.umask(0o077)
    install(Path.home())
