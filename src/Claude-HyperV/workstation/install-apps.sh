#!/bin/bash
set -Eeuo pipefail
exec >>/var/log/cvm-ws-install.log 2>&1
export DEBIAN_FRONTEND=noninteractive NEEDRESTART_MODE=a
stage() {
    phase=$1
    rm -f /run/cvm-ws-apt-status
    printf '%s\n' "$phase" >/var/lib/cvm-ws-stage.new
    mv /var/lib/cvm-ws-stage.new /var/lib/cvm-ws-stage
    printf 'CVMBOOT stage=%s\n' "$phase" >/dev/ttyS0
}
# again <tries> <command>...  The pauses grow from 10 to 60 seconds. The last status is the result.
again() {
    local left=$1 pause=10 rc
    shift
    while :; do
        "$@" && return 0
        rc=$?
        left=$((left - 1))
        [ "$left" -gt 0 ] || return "$rc"
        printf 'again in %s s, %s left: %s\n' "$pause" "$left" "$1"
        sleep "$pause"
        pause=$((pause * 2 > 60 ? 60 : pause * 2))
    done
}
# apt writes how far it is into this file, and work.py tells the PC. Losing it costs the display, never the installation.
apt_get() {
    "${apt[@]}" -o APT::Status-Fd=3 "$@" 3>>/run/cvm-ws-apt-status
}
# Finish what a cut installation has left behind. Without that every further installation ends at once.
repair() {
    dpkg --force-confdef --force-confold --configure -a && apt_get -y -f install
}
put() {
    local rc
    apt_get -y --no-install-recommends install "$@" && return 0
    rc=$?
    repair
    return "$rc"
}
# Fetch first, then install. A fetch that breaks off goes on where it stopped.
add() {
    again 8 apt_get -y --no-install-recommends --download-only install "$@"
    again 3 put "$@"
}
phase=ws-storage
trap 'rc=$?; stage "FAILED-$phase-line-$LINENO-rc-$rc"' ERR
stage ws-storage
# cloud-final must have grown the filesystem beyond the 3.5 GiB source disk.
test "$(df -B1 --output=size / | tail -1)" -gt 3758096384
stage ws-network
getent passwd claude >/dev/null
test "$(ip -4 route show default | awk '{print $3,$5}')" = '172.29.252.1 cvmws0'
test "$(resolvectl dns cvmws0 | cut -d: -f2- | xargs)" = '172.29.252.1'
test "$(cat /proc/sys/net/ipv6/conf/all/disable_ipv6)" = 1
again 6 getent ahostsv4 archive.ubuntu.com >/dev/null
apt=(apt-get -o Acquire::Retries=3 -o DPkg::Lock::Timeout=180 -o Acquire::http::Timeout=45 -o Acquire::https::Timeout=45
     -o Dpkg::Options::=--force-confdef -o Dpkg::Options::=--force-confold)
stage ws-apt
again 6 repair
install -m 0644 /opt/cvm/mozilla.asc /usr/share/keyrings/cvm-mozilla.asc
echo 'deb [signed-by=/usr/share/keyrings/cvm-mozilla.asc] https://packages.mozilla.org/apt mozilla main' >/etc/apt/sources.list.d/cvm-mozilla.list
printf 'Package: firefox*\nPin: origin packages.mozilla.org\nPin-Priority: 1001\n' >/etc/apt/preferences.d/cvm-firefox
# This one update loads only what the packages below come from: no descriptions, no extra tables, two of four parts. Everything
# keeps its own settings, so the daily update for security loads all of it. Another layout of the file stays as it is.
few=/run/cvm-ws-sources
rm -rf "$few"
cp -r /etc/apt/sources.list.d "$few"
[ ! -f "$few/ubuntu.sources" ] || sed -i 's/^Components: main universe restricted multiverse$/Components: main universe/; s/^Suites: noble noble-updates noble-backports$/Suites: noble noble-updates/' "$few/ubuntu.sources"
again 8 apt_get -o APT::Update::Error-Mode=any -o "Dir::Etc::sourceparts=$few" -o Acquire::Languages=none -o Acquire::IndexTargets::deb::CNF::DefaultEnabled=false -o Acquire::IndexTargets::deb::DEP-11::DefaultEnabled=false update
# What came on the disc and is exactly what the signed lists name now goes to apt. The rest is loaded below.
python3 -I -B /opt/cvm/first_packages.py || rm -rf /var/cache/cvm-packages
candidate=$(apt-cache policy firefox | awk '/Candidate:/ {print $2}')
[[ -n $candidate && $candidate != '(none)' && $candidate != *snap* ]]
stage ws-desktop
echo 'lightdm shared/default-x-display-manager select lightdm' | debconf-set-selections
# librsvg2-common draws SVG files. Cinnamon only recommends it, and without it the wallpaper is black and the menu button invisible.
add cinnamon cinnamon-session nemo gvfs-backends udisks2 lightdm slick-greeter xserver-xorg xserver-xorg-video-fbdev xserver-xorg-input-libinput libgl1-mesa-dri librsvg2-common dbus-x11 dbus-user-session x11-xserver-utils fonts-noto-cjk curl ca-certificates openssl
stage ws-input
systemctl mask xrdp.service
add fcitx5 fcitx5-chinese-addons fcitx5-config-qt fcitx5-frontend-gtk3 fcitx5-frontend-qt5 im-config language-pack-zh-hans xrdp xorgxrdp gnome-keyring libpam-gnome-keyring "firefox=$candidate"
add xdg-desktop-portal xdg-desktop-portal-gtk python3-gi python3-xlib
stage ws-claude
install -m 644 /opt/cvm/key.asc /usr/share/keyrings/claude-desktop-archive-keyring.asc
echo 'deb [signed-by=/usr/share/keyrings/claude-desktop-archive-keyring.asc] https://downloads.claude.ai/claude-desktop/apt/stable stable main' >/etc/apt/sources.list.d/claude-desktop.list
python3 -c 'import hashlib,json,pathlib; p=pathlib.Path("/opt/cvm"); assert hashlib.sha256((p/"claude-desktop.deb").read_bytes()).hexdigest()==json.loads((p/"verified.json").read_text())["sha256"]'
add /opt/cvm/claude-desktop.deb
test "$(dpkg-query -W -f='${Version}' claude-desktop)" = "$(dpkg-deb -f /opt/cvm/claude-desktop.deb Version)"
stage ws-session
/usr/bin/python3 -I -B /opt/cvm/portal_install.py
runuser -u claude -- env HOME=/home/claude im-config -n fcitx5
install -d -o claude -g claude /home/claude/.config/fcitx5
if [ ! -e /home/claude/.config/fcitx5/profile ]; then
cat >/home/claude/.config/fcitx5/profile <<'EOF'
[Groups/0]
Name=Default
Default Layout=us
DefaultIM=pinyin
[Groups/0/Items/0]
Name=keyboard-us
Layout=
[Groups/0/Items/1]
Name=pinyin
Layout=
[GroupOrder]
0=Default
EOF
chown claude:claude /home/claude/.config/fcitx5/profile
fi
echo 'exec cinnamon-session' >/home/claude/.xsession
chown claude:claude /home/claude/.xsession
chmod 700 /home/claude/.xsession
install -d /etc/lightdm/lightdm.conf.d
printf '[Seat:*]\ngreeter-session=slick-greeter\nuser-session=cinnamon\n' >/etc/lightdm/lightdm.conf.d/90-cvm.conf
test -s /usr/share/xsessions/cinnamon.desktop
for program in cinnamon-session nemo fcitx5 firefox; do command -v "$program"; done
sed -i '/^\[Globals\]/,/^\[/s|^port=.*|port=vsock://-1:3389|' /etc/xrdp/xrdp.ini
grep -qx 'port=vsock://-1:3389' /etc/xrdp/xrdp.ini
adduser xrdp ssl-cert
# The login of the desktop opens the keyring of this user as well, as the login screen of Ubuntu does. Claude keeps its sign-in there.
# The keyring program itself is started by the session of the user, whose bus is also the bus of the desktop. So there is only one.
login=/etc/pam.d/xrdp-sesman
grep -q pam_gnome_keyring "$login" || sed -i -e '/^@include common-auth$/a -auth optional pam_gnome_keyring.so' -e '/^@include common-session$/a -session optional pam_gnome_keyring.so auto_start' "$login"
[ "$(grep -c pam_gnome_keyring "$login")" = 2 ] || echo 'the keyring does not open with the login'
systemctl --global enable gnome-keyring-daemon.socket || :
systemctl unmask xrdp.service
if modprobe hv_sock; then
    echo hv_sock >/etc/modules-load.d/cvm.conf
    systemctl enable xrdp
    systemctl restart xrdp || systemctl stop xrdp
else
    systemctl disable --now xrdp
fi
systemctl set-default graphical.target
systemctl enable lightdm
systemctl start --no-block lightdm
for i in $(seq 1 40); do systemctl is-active --quiet lightdm && break; sleep 1; done
systemctl is-active --quiet lightdm
# While this mark is there, work.py says that the workstation is not finished yet.
touch /run/cvm-first-desktop
touch /var/lib/cvm-apps-ready
if bash /opt/cvm/first-desktop.sh; then
    touch /var/lib/cvm-first-desktop
else
    printf 'first desktop: rc %s, left to the later discs\n' "$?"
fi
! mountpoint -q /mnt/cvmws || umount /mnt/cvmws || :
rm -f /run/cvm-first-desktop
stage ws-ready
