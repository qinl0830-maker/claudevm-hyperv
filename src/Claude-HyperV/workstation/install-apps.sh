#!/bin/bash
set -Eeuo pipefail
exec >>/var/log/cvm-ws-install.log 2>&1
export DEBIAN_FRONTEND=noninteractive NEEDRESTART_MODE=a
stage() {
    phase=$1
    printf '%s\n' "$phase" >/var/lib/cvm-ws-stage.new
    mv /var/lib/cvm-ws-stage.new /var/lib/cvm-ws-stage
    printf 'CVMBOOT stage=%s\n' "$phase" >/dev/ttyS0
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
getent ahostsv4 archive.ubuntu.com >/dev/null
apt=(apt-get -o Acquire::Retries=3 -o DPkg::Lock::Timeout=180 -o Acquire::http::Timeout=45 -o Acquire::https::Timeout=45)
stage ws-apt
install -m 0644 /opt/cvm/mozilla.asc /usr/share/keyrings/cvm-mozilla.asc
echo 'deb [signed-by=/usr/share/keyrings/cvm-mozilla.asc] https://packages.mozilla.org/apt mozilla main' >/etc/apt/sources.list.d/cvm-mozilla.list
printf 'Package: firefox*\nPin: origin packages.mozilla.org\nPin-Priority: 1001\n' >/etc/apt/preferences.d/cvm-firefox
"${apt[@]}" -o APT::Update::Error-Mode=any update
candidate=$(apt-cache policy firefox | awk '/Candidate:/ {print $2}')
[[ -n $candidate && $candidate != '(none)' && $candidate != *snap* ]]
stage ws-desktop
echo 'lightdm shared/default-x-display-manager select lightdm' | debconf-set-selections
"${apt[@]}" -y --no-install-recommends install cinnamon cinnamon-session nemo gvfs-backends udisks2 lightdm slick-greeter xserver-xorg xserver-xorg-video-fbdev xserver-xorg-input-libinput libgl1-mesa-dri dbus-x11 x11-xserver-utils fonts-noto-cjk curl ca-certificates openssl
stage ws-input
systemctl mask xrdp.service
"${apt[@]}" -y --no-install-recommends install fcitx5 fcitx5-chinese-addons fcitx5-config-qt fcitx5-frontend-gtk3 fcitx5-frontend-qt5 im-config language-pack-zh-hans xrdp xorgxrdp "firefox=$candidate"
stage ws-claude
install -m 644 /opt/cvm/key.asc /usr/share/keyrings/claude-desktop-archive-keyring.asc
echo 'deb [signed-by=/usr/share/keyrings/claude-desktop-archive-keyring.asc] https://downloads.claude.ai/claude-desktop/apt/stable stable main' >/etc/apt/sources.list.d/claude-desktop.list
python3 -c 'import hashlib,json,pathlib; p=pathlib.Path("/opt/cvm"); assert hashlib.sha256((p/"claude-desktop.deb").read_bytes()).hexdigest()==json.loads((p/"verified.json").read_text())["sha256"]'
"${apt[@]}" -y --no-install-recommends install /opt/cvm/claude-desktop.deb
test "$(dpkg-query -W -f='${Version}' claude-desktop)" = "$(dpkg-deb -f /opt/cvm/claude-desktop.deb Version)"
stage ws-session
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
touch /var/lib/cvm-apps-ready
stage ws-ready
