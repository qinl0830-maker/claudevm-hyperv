"""Install the Cinnamon background once, in the desktop user's private session."""
import os
import subprocess
from pathlib import Path

WALLPAPER = """<svg xmlns="http://www.w3.org/2000/svg" width="1920" height="1080">
<defs><linearGradient id="warm" x2="0" y2="1"><stop stop-color="#F5F4EF"/>
<stop offset="1" stop-color="#E8E3D9"/></linearGradient></defs>
<rect width="100%" height="100%" fill="url(#warm)"/></svg>
"""
SCHEMA = "org.cinnamon.desktop.background"


def settings(*args):
    return subprocess.check_output(["gsettings", *args], text=True).strip()


def install(home, invoke=settings):
    folder = home / ".local/share/cvm-desktop"
    marker = folder / "background-v1.ready"
    if marker.is_file():
        return
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    image = folder / "warm.svg"
    values = {"primary-color": "#F5F4EF", "secondary-color": "#E8E3D9",
              "color-shading-type": "vertical", "picture-options": "stretched",
              "picture-uri": image.as_uri()}
    for key in values:
        if invoke("writable", SCHEMA, key) != "true":
            raise RuntimeError("Cinnamon background preference is locked")
    image.write_text(WALLPAPER, encoding="utf-8")
    for key, value in values.items():
        invoke("set", SCHEMA, key, repr(value))
        if invoke("get", SCHEMA, key) != repr(value):
            raise RuntimeError("Cinnamon background preference not confirmed")
    marker.touch()


if __name__ == "__main__":
    import pwd
    account = pwd.getpwuid(os.getuid())
    if account.pw_name != "claude" or account.pw_dir != "/home/claude" or Path.home() != Path(account.pw_dir):
        raise SystemExit("Unexpected desktop account")
    os.umask(0o077)
    install(Path.home())
