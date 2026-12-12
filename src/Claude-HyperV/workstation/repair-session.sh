#!/bin/bash
set -Eeuo pipefail
trap 'printf "CVMBOOT stage=FAILED-ws-session-line-%s-rc-%s\n" "$LINENO" "$?" >/dev/ttyS0' ERR
media=/run/cvm-session-media
test -f /var/lib/cvm-apps-ready
test -f /var/lib/cvm-ws-registered
test -f /opt/cvm/work.py
cd "$media"
echo 'c0ff5f611c4bd93121f8aaced42d911d76bf7e11c04192dd93450518e74c595e  exfat-fuse.deb' | sha256sum -c --status
if ! command -v mount.exfat-fuse >/dev/null; then dpkg -i ./exfat-fuse.deb; fi
command -v mount.exfat-fuse >/dev/null
# The exchange helper owns this volume's mount and release while the WS is offline.
printf '%s\n' 'SUBSYSTEM=="block", ENV{ID_FS_USAGE}=="filesystem", ENV{ID_FS_TYPE}=="exfat", ENV{ID_FS_LABEL}=="CVMFILES", ENV{UDISKS_IGNORE}="1"' >/etc/udev/rules.d/99-cvm-exchange.rules
udevadm control --reload-rules
modprobe hv_sock
modprobe vsock_diag
test -c /dev/fuse
test -x /usr/bin/cinnamon-session-cinnamon2d
test -x /usr/bin/cinnamon2d
test -r /usr/lib/x86_64-linux-gnu/dri/swrast_dri.so
test -x /usr/bin/xprop
test -x /usr/bin/claude-desktop
test -r /usr/share/applications/com.anthropic.Claude.desktop
for app in cinnamon2d org.cinnamon.ScreenSaver nemo-autostart cinnamon-killer-daemon; do
    test -r "/usr/share/applications/$app.desktop"
done
test -x /usr/lib/xorg/Xorg
test -f /etc/X11/xrdp/xorg.conf
python3 - <<'PY'
import re
from pathlib import Path
p = Path("/etc/xrdp/xrdp.ini")
text = p.read_text()
m = re.search(r"(?ms)^\[Globals\]\s*\n(.*?)(?=^\[|\Z)", text)
assert m
body = m[1]
for key, value in {"port":"vsock://-1:3389", "use_vsock":"false", "security_layer":"rdp", "crypt_level":"none"}.items():
    body, count = re.subn(r"(?m)^"+key+r"=.*$", key+"="+value, body)
    assert count == 1, key
p.write_text(text[:m.start(1)] + body + text[m.end(1):])
PY
python3 -B ./desktop-home.py
install -m 0755 cvm-xrdp-desktop /opt/cvm/cvm-xrdp-desktop
runuser -u claude -- env HOME=/home/claude sh -ec '
umask 077
mkdir -p "$HOME/.config/cinnamon-session/saved-session" "$HOME/.local/share" "$HOME/.cache"
for dir in "$HOME/.config/cinnamon-session/saved-session" "$HOME/.local/share" "$HOME/.cache"; do
    test -w "$dir" && test -x "$dir" || exit 1
done
session=/home/claude/.xsession
test -f "$session" && test ! -L "$session"
case "$(cat "$session")" in
    "exec cinnamon-session"|"exec cinnamon-session-cinnamon"|"exec /opt/cvm/cvm-xrdp-desktop")
        tmp=$(mktemp "$HOME/.xsession.cvm.XXXXXX")
        printf "%s\n" "exec /opt/cvm/cvm-xrdp-desktop" > "$tmp"
        chmod 0700 "$tmp"
        mv -fT "$tmp" "$session" ;;
    *) echo "Custom Xsession entry found; desktop update stopped" >&2; exit 1 ;;
esac'
install -m 0644 session_io.py /opt/cvm/session_io.py
install -d /etc/systemd/system/cvm-work.service.d
printf '[Service]\nExecStart=\nExecStart=/usr/bin/python3 -B /opt/cvm/session_io.py\n' > /etc/systemd/system/cvm-work.service.d/session.conf
systemctl daemon-reload
systemctl restart xrdp-sesman xrdp
systemctl is-active --quiet xrdp
systemctl is-active --quiet xrdp-sesman
python3 -B /opt/cvm/session_io.py --wait-listener
systemctl restart cvm-work
touch /var/lib/cvm-session-v4
