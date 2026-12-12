#!/bin/bash
set -Eeuo pipefail
# Called from cloud-final with CIDATA already mounted. Register a retryable local
# service before apt is invoked; cloud-init's scripts-user runs once per instance.
install -d -m 0755 /opt/cvm
install -m 0755 /mnt/cvmmedia/gateway/prepare.sh /opt/cvm/prepare.sh
install -m 0644 /mnt/cvmmedia/gateway/cvm-bootstrap.service /etc/systemd/system/
systemctl daemon-reload
systemctl enable cvm-bootstrap.service
systemctl start --no-block cvm-bootstrap.service
