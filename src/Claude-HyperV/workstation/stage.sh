#!/bin/bash
set -eu
test -f /target/etc/linuxmint/info
mkdir -p /target/opt/cvm
cp /run/cvmseed/{control.py,work.py,install-apps.sh,cvm-work.service,cvm-apps.service} /target/opt/cvm/
cp /run/cvmseed/{claude-desktop.deb,key.asc,verified.json} /target/opt/cvm/
chmod 755 /target/opt/cvm/install-apps.sh
cd /target
install -m 644 opt/cvm/*.service etc/systemd/system/
ln -sf /etc/systemd/system/cvm-work.service etc/systemd/system/multi-user.target.wants/
ln -sf /etc/systemd/system/cvm-apps.service etc/systemd/system/multi-user.target.wants/
ln -sf /dev/null etc/systemd/system/serial-getty@ttyS0.service
printf 'net.ipv6.conf.all.disable_ipv6=1\nnet.ipv6.conf.default.disable_ipv6=1\n' >etc/sysctl.d/99-cvm.conf
install -d -m 700 etc/NetworkManager/system-connections
cat >etc/NetworkManager/system-connections/cvm.nmconnection <<'EOF'
[connection]
id=CVM private
type=ethernet
autoconnect=true
autoconnect-priority=999
[ethernet]
mac-address=02:CA:1D:00:00:03
[ipv4]
method=manual
address1=172.29.252.2/30,172.29.252.1
dns=172.29.252.1;
ignore-auto-dns=true
never-default=false
[ipv6]
method=disabled
EOF
chmod 600 etc/NetworkManager/system-connections/cvm.nmconnection
mkdir -p etc/firefox/policies etc/opt/chrome/policies/managed etc/chromium/policies/managed
echo '{"policies":{"DNSOverHTTPS":{"Enabled":false,"Locked":true}}}' >etc/firefox/policies/policies.json
echo '{"DnsOverHttpsMode":"off"}' >etc/opt/chrome/policies/managed/dns.json
cp etc/opt/chrome/policies/managed/dns.json etc/chromium/policies/managed/dns.json
