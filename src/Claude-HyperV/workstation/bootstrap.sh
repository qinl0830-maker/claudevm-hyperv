#!/bin/bash
set -Eeuo pipefail
phase=ws-media
stage() {
    phase=$1
    printf '%s\n' "$phase" >>/run/cvm-ws-boot-stages
    printf '%s\n' "$phase" >/var/lib/cvm-ws-stage
    printf 'CVMBOOT stage=%s\n' "$phase" >/dev/ttyS0
}
trap 'rc=$?; stage "FAILED-$phase-line-$LINENO-rc-$rc"' ERR
# Hyper-V adds memory within a second or two of the need. A swap file carries the workstation over that time, and zswap
# keeps most of what goes there compressed in memory. Without them everything works as before, so a failure stops nothing.
spare_memory() {
    local swap=/var/lib/cvm-swap
    if [ ! -e "$swap" ]; then
        { rm -f "$swap.new" && (umask 077; fallocate -l 2G "$swap.new") && mkswap "$swap.new" && mv "$swap.new" "$swap"; } || { rm -f "$swap.new"; return 1; }
    fi
    grep -q "^$swap " /etc/fstab || printf '%s none swap sw,nofail 0 0\n' "$swap" >>/etc/fstab
    install -d /etc/tmpfiles.d
    printf 'w /sys/module/zswap/parameters/%s - - - - %s\n' zpool zsmalloc enabled 1 >/etc/tmpfiles.d/cvm-zswap.conf
    systemd-tmpfiles --create /etc/tmpfiles.d/cvm-zswap.conf
    swapon "$swap"
}
stage ws-media
mkdir -p /mnt/cvmws /opt/cvm
mountpoint -q /mnt/cvmws || mount -o ro /dev/disk/by-label/CIDATA /mnt/cvmws
cd /mnt/cvmws
sh /mnt/cvmws/session-guard.sh
install -m 0644 control.py work.py desktop_update.py first_packages.py first_look.py picker_portal.py portal_install.py cvm-work.service cvm-apps.service /opt/cvm/
install -m 0755 install-apps.sh first-desktop.sh /opt/cvm/
install -m 0644 cvm-work.service cvm-apps.service /etc/systemd/system/
systemctl mask --now serial-getty@ttyS0.service
stage ws-agent
systemctl daemon-reload
systemctl enable --now cvm-work.service
spare_memory >/dev/null 2>&1 || :
install -m 0644 claude-desktop.deb key.asc verified.json mozilla.asc /opt/cvm/
# The desktop packages of the disc. install-apps.sh compares each one with the signed lists. One that cannot be read here is loaded later.
rm -rf /var/cache/cvm-packages
[ ! -d packages ] || cp -r packages /var/cache/cvm-packages || :
install -d /etc/sysctl.d /etc/systemd/resolved.conf.d /etc/NetworkManager/conf.d /etc/firefox/policies
printf 'net.ipv6.conf.all.disable_ipv6=1\nnet.ipv6.conf.default.disable_ipv6=1\n' >/etc/sysctl.d/99-cvm-ws.conf
sysctl -q -p /etc/sysctl.d/99-cvm-ws.conf
printf '[Resolve]\nFallbackDNS=\nLLMNR=no\nMulticastDNS=no\n' >/etc/systemd/resolved.conf.d/cvm.conf
printf '[keyfile]\nunmanaged-devices=interface-name:cvmws0\n' >/etc/NetworkManager/conf.d/90-cvm.conf
printf '%s\n' '{"policies":{"DNSOverHTTPS":{"Enabled":false,"Locked":true}}}' >/etc/firefox/policies/policies.json
systemctl restart systemd-resolved
systemctl enable cvm-apps.service
systemctl start --no-block cvm-apps.service
touch /var/lib/cvm-ws-registered
