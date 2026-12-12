#!/bin/bash
set -Eeuo pipefail
stage=init
logstage() {
  stage="$1"
  printf 'CVMBOOT %s\n' "$stage" | tee -a /var/log/cvm-bootstrap.log
  if [[ -c /dev/ttyS0 ]]; then printf '\r\nCVMBOOT %s\r\n' "$stage" >/dev/ttyS0 || true; fi
}
trap 'rc=$?; logstage "FAILED-${stage}-line-${LINENO}-rc-${rc}"; exit "$rc"' ERR
install -d -m 0755 /opt/cvm
logstage seed-mount
# This directory may already be the read-only ISO root. Never chmod it.
if ! mountpoint -q /mnt/cvmmedia; then
  mkdir -p /mnt/cvmmedia
  mount -o ro /dev/disk/by-label/CIDATA /mnt/cvmmedia
fi
cd /mnt/cvmmedia
test -f gateway/prepare.sh
install_base() {
  # A completed v2 guest already has the verified binary, offline packages and network lockdown.
  echo 'deb [signed-by=/usr/share/keyrings/debian-archive-keyring.gpg] file:/mnt/cvmmedia/repo trixie main' >/run/cvm-local.list
  opts=(-o Dir::Etc::sourcelist=/run/cvm-local.list -o Dir::Etc::sourceparts=- -o Acquire::By-Hash=false -o Acquire::PDiffs=false -o Acquire::Retries=0 -o Acquire::Languages=none -o Acquire::IndexTargets::deb::DEP-11::DefaultEnabled=false -o Acquire::IndexTargets::deb::Translations::DefaultEnabled=false)
  logstage offline-apt-index
  apt-get "${opts[@]}" update
  logstage offline-apt-packages
  DEBIAN_FRONTEND=noninteractive apt-get "${opts[@]}" -y --no-install-recommends install nftables unbound tcpdump curl ca-certificates
  logstage network-lockdown
  systemctl disable --now unbound nftables || true
  for svc in systemd-networkd.service systemd-networkd.socket networking.service NetworkManager.service serial-getty@ttyS0.service systemd-networkd-wait-online.service; do systemctl mask "$svc"; done
  systemctl stop systemd-networkd.socket systemd-networkd.service
  for svc in networking.service NetworkManager.service serial-getty@ttyS0.service; do
    if systemctl is-active --quiet "$svc"; then systemctl stop "$svc"; fi
  done
  gzip -dc /mnt/cvmmedia/mihomo.gz >/opt/cvm/mihomo
  chmod 755 /opt/cvm/mihomo
  printf 'net.ipv6.conf.all.disable_ipv6=1\nnet.ipv6.conf.default.disable_ipv6=1\nnet.ipv4.ip_forward=0\n' >/etc/sysctl.d/99-cvm.conf
  printf 'network: {config: disabled}\n' >/etc/cloud/cloud.cfg.d/99-cvm-network.cfg
}
if [[ ! -f /var/lib/cvm-bootstrap-v2.ready ]]; then
  install_base
fi
logstage install-agent
test -x /opt/cvm/mihomo
test -x /usr/bin/host
if [[ "$(systemctl is-enabled systemd-resolved.service || true)" != masked ]]; then
  systemctl disable --now systemd-resolved.service
  systemctl mask systemd-resolved.service
fi
test "$(grep -c '^hosts:' /etc/nsswitch.conf)" = 1
sed -i -E 's/^hosts:.*/hosts:          files myhostname dns/' /etc/nsswitch.conf
install -m 0644 gateway/resolv.conf /etc/.cvm-resolv.conf.new
mv -Tf /etc/.cvm-resolv.conf.new /etc/resolv.conf
runuser -u nobody -- /usr/bin/test -r /etc/resolv.conf
install -m 0644 gateway/dns_gate.py /opt/cvm/
install -m 0644 gateway/link_guard.py /opt/cvm/
install -m 0644 gateway/cvm-link-guard.service /etc/systemd/system/
install -m 0644 gateway/unbound.conf /etc/unbound/cvm-gateway.conf.new
/usr/sbin/unbound-checkconf /etc/unbound/cvm-gateway.conf.new
mv -f /etc/unbound/cvm-gateway.conf.new /etc/unbound/cvm-gateway.conf
install -m 0644 gateway/{cvm-agent.service,cvm-proxy.service,cvm-dns.service} /etc/systemd/system/
install -m 0644 gateway/{filter.nft,mihomo.json} /opt/cvm/
install -m 0644 gateway/control.py /opt/cvm/control.py.new
mv -f /opt/cvm/control.py.new /opt/cvm/control.py
systemctl daemon-reload
logstage start-serial-agent
systemctl enable cvm-agent.service
systemctl restart cvm-agent.service
systemctl is-active --quiet cvm-agent.service
touch /var/lib/cvm-bootstrap-v2.ready
touch /var/lib/cvm-workers-v5.ready
touch /var/lib/cvm-workers-v6.ready
touch /var/lib/cvm-workers-v7.ready
printf 'CVMBOOT agent-started\n' >>/var/log/cvm-bootstrap.log
