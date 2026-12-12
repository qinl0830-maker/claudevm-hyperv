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
stage ws-media
mkdir -p /mnt/cvmws /opt/cvm
mountpoint -q /mnt/cvmws || mount -o ro /dev/disk/by-label/CIDATA /mnt/cvmws
cd /mnt/cvmws
install -m 0644 control.py work.py cvm-work.service cvm-apps.service /opt/cvm/
install -m 0755 install-apps.sh /opt/cvm/
install -m 0644 cvm-work.service cvm-apps.service /etc/systemd/system/
systemctl mask --now serial-getty@ttyS0.service
stage ws-agent
systemctl daemon-reload
systemctl enable --now cvm-work.service
install -m 0644 claude-desktop.deb key.asc verified.json mozilla.asc /opt/cvm/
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
