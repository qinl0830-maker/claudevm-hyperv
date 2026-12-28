#!/bin/bash
# run.sh <empty folder>   In an Ubuntu 24.04 workstation, as an ordinary user. About one minute, three private displays.
# Needs what a workstation already has: Xorg with xrdp's xorg.conf, python3-gi, python3-xlib, fcitx5's GTK module, Firefox.
set -u; cd "$(dirname "$0")"; O=$(realpath -m "$1"); mkdir -p "$O"; IME=$(find ../../src -name native_ime.py); KEY=$(find ../../src -name ctrl_v.py)
bash private_display.sh "$O/gtk" 91 python3 check_input.py "$IME" >"$O/gtk.txt" 2>"$O/gtk.err" &
bash private_display.sh "$O/firefox" 92 python3 check_input.py "$IME" --firefox >"$O/firefox.txt" 2>"$O/firefox.err" &
bash private_display.sh "$O/paste" 95 python3 check_paste.py "$KEY" "$O/paste/data" >"$O/paste.txt" 2>"$O/paste.err" &
wait; for n in gtk firefox paste; do echo "### $n"; tail -n 1 "$O/$n.txt"; grep '^FAIL' "$O/$n.txt"; done
! grep -q '^FAIL\|^Traceback' "$O"/*.txt "$O"/*.err
