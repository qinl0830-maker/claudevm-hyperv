"""Noble needrestart policy with fake process links, no host service changes."""
from pathlib import Path
import os, shutil, subprocess, unittest

ROOT=Path(__file__).resolve().parent
BASE=ROOT/"src/Claude-HyperV"
WS=BASE/"workstation"
class AvoidSessionDrop(unittest.TestCase):
    def test_fresh_workstation_installs_private_rule(self):
        name="session-guard.sh"
        self.assertTrue((WS/name).is_file())
        self.assertIn('"' + name + '"',(BASE/"host/ws_media.py").read_text("utf8"))
        self.assertIn('sh /mnt/cvmws/'+name,(WS/"bootstrap.sh").read_text("utf8"))
        self.assertIn('Claude-HyperV/workstation/'+name,(ROOT/"sources.txt").read_text("utf8").splitlines())
    def test_noble_policy_only_defers_the_session_pair(self):
        perl=shutil.which("perl") or Path(os.environ.get("ProgramFiles","."))/"Git/usr/bin/perl.exe"
        if not Path(perl).is_file():self.skipTest("Perl is provided by Ubuntu or Git for Windows")
        path=WS/"session-guard.sh"
        self.assertTrue(path.is_file())
        body=path.read_text("utf8").split("<<'PERL'\n",1)[1].split('\nPERL',1)[0]
        self.assertNotIn("system(",body)
        self.assertNotIn("restart} =",body)
        program=r"""
use strict;
use warnings;
our %nrconf;
BEGIN {
 *CORE::GLOBAL::glob = sub {return qw(/proc/1/exe /proc/2/exe)};
 *CORE::GLOBAL::readlink = sub {return $_[0] eq '/proc/1/exe' ? undef : $ARGV[0]};
}
""" +body+r"""
for my $unit (qw(xrdp.service xrdp-sesman.service ssh.service cvm-work.service cvm-link-guard.service xrdpXservice xrdp-sesman.service.old)){
  for my $re (keys %{$nrconf{override_rc}}) {
    print "$unit\n" if $unit =~ $re and $nrconf{override_rc}{$re} == 0;
  }
}
"""
        for name in ["/usr/sbin/xrdp-chansrv","/usr/sbin/xrdp-chansrv (deleted)","/usr/bin/other","/home/claude/xrdp-chansrv","/usr/sbin/xrdp-chansrv-test",""]:
            with self.subTest(name=name):
                p=subprocess.run([str(perl),"-",name],input=program,text=True,capture_output=True,timeout=12)
                self.assertEqual(p.returncode,0,p.stderr)
                self.assertEqual(p.stdout.splitlines(),["xrdp.service","xrdp-sesman.service"] if name in ("/usr/sbin/xrdp-chansrv","/usr/sbin/xrdp-chansrv (deleted)") else [])
