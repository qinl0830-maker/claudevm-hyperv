#!/bin/sh
# Only needrestart's *automatic* restart of the in-memory XRDP session manager
# and its listener would strand an active desktop. Never change update/install,
# manual restarts, firewall, forwarding or any unrelated service.
set -eu
umask 022
dir=/etc/needrestart/conf.d
install -d -o root -g root -m 0755 "$dir"
policy=$(mktemp "$dir/.cvm-display.XXXXXX")
trap 'rm -f -- "$policy"' EXIT
cat >"$policy" <<'PERL'
# ClaudeVM display policy v1. A real channel executable, not a user-supplied
# process name, proves a desktop is in use. The next boot loads patched code.
{
    for my $p (glob '/proc/[0-9]*/exe') {
        my $exe = readlink $p;
        next unless defined($exe) && $exe =~ m{\A/usr/sbin/xrdp-chansrv(?: \(deleted\))?\z};
        $nrconf{override_rc}{qr(\Axrdp(?:-sesman)?\.service\z)} = 0;
        last;
    }
}
1;
PERL
chmod 0644 "$policy"
target=$dir/90-cvm-display.conf
if [ -e "$target" ] || [ -L "$target" ]; then
    test -f "$target" && test ! -L "$target" && cmp -s "$policy" "$target" || exit 1
    exit 0
fi
ln -- "$policy" "$target"
