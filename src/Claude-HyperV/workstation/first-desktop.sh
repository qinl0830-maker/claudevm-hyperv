#!/bin/bash
# The last step of the first installation: what the two later discs do, taken from the disc that is in the drive already.
# So the workstation needs no restart for it. When this fails, the PC puts in those two discs as before.
set -Eeuo pipefail
media=/run/cvm-session-media
mkdir -p "$media"
mount -o ro,nodev,nosuid,noexec /dev/disk/by-label/CIDATA "$media"
trap 'umount "$media"' EXIT
modprobe fuse
bash "$media/repair-session.sh"
sh -e "$media/first-theme.sh"
sh -e "$media/first-folders.sh"
# Wallpaper and icons. Losing them costs the looks, never the installation.
python3 -I -B /opt/cvm/first_look.py || echo 'first look: not complete'
test -f /var/lib/cvm-session-v4
test -f /var/lib/cvm-clipboard-v2
