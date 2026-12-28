"""Use the installed-code lock with a disposable state directory. Do not start or stop any VM."""
import os
from pathlib import Path
import tempfile
import unittest
import test_startup

BASE = r"""
$Root=$args[3]
. ([scriptblock]::Create((Take "$($args[0])\Common.ps1" 'LockProject')-join [Environment]::NewLine))
. ([scriptblock]::Create((Take "$($args[1])\app\Operations.ps1" 'InvokeDesk','SafeReason')-join [Environment]::NewLine))
$called=0; $notes=0; $owner=$null; $release=$false
function PowerDown {
 $script:called++
 # An exclusive lock is required at dispatch.
 try{$other=LockProject;$other.Dispose();throw 'no lock'}catch [IO.IOException]{}
 'stopped'
}
function SendStage($stage) {
 if($stage -cne 'StopWait'){throw 'wrong stage'}
 $script:notes++
 if($release){$owner.Dispose()}
}
function RunStop {
 try{InvokeDesk ([pscustomobject]@{op='stop'})}catch{SafeReason $_.Exception.Message}
}
function Reopen { $probe=LockProject; $probe.Dispose(); 'free' }
"""


@unittest.skipUnless(os.name == 'nt', 'Windows lock semantics')
class SafeStop(unittest.TestCase):
    shell = test_startup.Script.shell

    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (self.root/'state').mkdir()

    def test_uncontended(self):
        self.assertEqual(['stopped','1/0','free'], self.shell(BASE + """
RunStop; "$called/$notes"; Reopen
"""))

    def test_short_status_check(self):
        self.assertEqual(['stopped','1/1','free'], self.shell(BASE + """
$owner=LockProject; $release=$true
try{RunStop;"$called/$notes"}finally{$owner.Dispose()}
Reopen
"""))

    def test_busy_transfer_cannot_be_interrupted(self):
        self.assertEqual(['Busy','0/1','held','free'], self.shell(BASE + """
$owner=LockProject
$clock=[Diagnostics.Stopwatch]::StartNew()
try{
 RunStop; "$called/$notes"
 if($clock.Elapsed.TotalSeconds -lt 19 -or $clock.Elapsed.TotalSeconds -gt 30){throw 'bad bound'}
 try{$tmp=LockProject; $tmp.Dispose();throw 'another lock opened'}catch [IO.IOException]{'held'}
}finally{$owner.Dispose()}
Reopen
"""))

    def test_not_a_share_violation(self):
        self.assertEqual(['Access','Failed','0/0'], self.shell(BASE + """
function LockProject {throw [UnauthorizedAccessException]::new('synthetic')}
RunStop
function LockProject {throw [IO.IOException]::new('synthetic')}
RunStop
"$called/$notes"
"""))

    def test_other_actions_and_errors_never_replayed(self):
        self.assertEqual(['Busy','0/0','Failed','1/0','free'],self.shell(BASE + """
$owner=LockProject
try{
 try{InvokeDesk ([pscustomobject]@{op='send'})}catch{SafeReason $_.Exception.Message}
 "$called/$notes"
}finally{$owner.Dispose()}
function PowerDown {$script:called++;throw [IO.IOException]::new('synthetic')}
RunStop; "$called/$notes"; Reopen
"""))
