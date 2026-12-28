#!/bin/bash
# Private X server with its own home, settings and bus. The daily desktop on :10 is not used.
S=$(realpath -m "$1"); N=$2; shift 2
export HOME=$S/home XDG_RUNTIME_DIR=$S/run XDG_CONFIG_HOME=$S/home/.config XDG_DATA_HOME=$S/home/.local/share XDG_CACHE_HOME=$S/home/.cache
mkdir -p $XDG_CONFIG_HOME $XDG_DATA_HOME $XDG_CACHE_HOME $XDG_RUNTIME_DIR; chmod 700 $XDG_RUNTIME_DIR
unset SESSION_MANAGER DBUS_SESSION_BUS_ADDRESS XAUTHORITY GTK_IM_MODULE XMODIFIERS QT_IM_MODULE AT_SPI_BUS_ADDRESS
/usr/lib/xorg/Xorg :$N -config xrdp/xorg.conf -noreset -nolisten tcp -logfile $S/x.log >$S/x.out 2>&1 & X=$!
for i in $(seq 60); do [ -S /tmp/.X11-unix/X$N ] && break; sleep .1; done
export DISPLAY=:$N LIBGL_ALWAYS_SOFTWARE=1 XDG_SESSION_TYPE=x11 XDG_CURRENT_DESKTOP=X
timeout 100 dbus-run-session -- "$@"; R=$?
kill $X; wait $X 2>/dev/null; exit $R
