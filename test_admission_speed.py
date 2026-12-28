"""Desktop admission still needs every original observation. No VM or public endpoint here."""
from pathlib import Path
from unittest.mock import Mock, patch
from types import SimpleNamespace
import importlib.util
import os,sys,subprocess,tempfile,threading,time,unittest
BASE=Path(__file__).resolve().parent/"src/Claude-HyperV"
def load(name,path):
    spec=importlib.util.spec_from_file_location(name,BASE/path)
    mod=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod
class FreshObservations(unittest.TestCase):
    def setUp(self):
        mods=patch.dict(sys.modules,{"tty":Mock(),"control":Mock()})
        mods.start();self.addCleanup(mods.stop)
        self.gate=load("gate_admission","gateway/control.py")
        self.work=load("work_admission","workstation/work.py")
    def test_both_independent_sites_run_together(self):
        together=threading.Barrier(2,timeout=1)
        def see(*args):
            self.assertEqual(args[1:-1],("-q","--noproxy","*","-4fsS","--max-time","10"))
            calls.append(args[-1]);together.wait()
            return "8.8.8.8"
        calls=[];self.gate.cmd=see
        for _ in range(2):self.gate.check_both_exits("8.8.8.8")
        self.assertCountEqual(calls,["https://api.ipify.org","https://checkip.amazonaws.com"]*2)
    def test_never_accept_one_good_observation(self):
        for wrong in range(2):
            for fault in ("wrong","absent","refused","late"):
                calls=[]
                def see(*args):
                    calls.append(args[-1])
                    if int(args[-1].endswith(".com"))!=wrong:return "8.8.8.8"
                    if fault=="refused":raise subprocess.CalledProcessError(28,args)
                    if fault=="late":raise subprocess.TimeoutExpired(args,10)
                    return "" if fault=="absent" else "1.1.1.1"
                self.gate.cmd=see
                with self.subTest(site=wrong,fault=fault),self.assertRaisesRegex(ValueError,"differs|observation"):
                    self.gate.check_both_exits("8.8.8.8")
                self.assertEqual(len(calls),2)
    def test_mismatch_wins_over_timeout(self):
        def see(*args):
            if args[-1].endswith(".org"):raise subprocess.CalledProcessError(28,args)
            return "1.1.1.1"
        self.gate.cmd=see
        with self.assertRaisesRegex(ValueError,"differs"):self.gate.check_both_exits("8.8.8.8")
    def test_dns_and_firewall_before_https_and_epoch_after_it(self):
        fresh=Mock()
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.gate.RUN=Path(temp.name)
        (self.gate.RUN/"ready").touch()
        self.gate.require_worker=Mock()
        def cmd(*args):
            if args[0]=="nft":return "policy drop"
            if args[0]=="ip":return "dev cvmtun" if args[1]=="-4" else ""
            if args[0]=="sysctl":return "1"
            self.fail(args)
        self.gate.cmd=cmd
        self.gate.check_both_exits=Mock()
        for blocked in (True,False):
            fresh.side_effect=ValueError("DNS") if blocked else None
            guard=SimpleNamespace(attachment=Mock(side_effect=["1","2"]),member=Mock())
            with patch.dict(sys.modules,{"link_guard":guard,"dns_gate":SimpleNamespace(fresh=fresh)}),patch.object(self.gate.subprocess,"run",return_value=SimpleNamespace(returncode=7)):
                with self.assertRaisesRegex(ValueError,"DNS" if blocked else "changed"):
                    self.gate.verify_path("8.8.8.8")
                self.assertEqual(self.gate.check_both_exits.call_count,int(not blocked))
    def test_workstation_keeps_both_checks_and_their_results(self):
        for ok in (True,False):
            meet=threading.Barrier(2,timeout=1)
            def curl(*args,**kwargs):
                self.assertEqual(args[-1],"https://api.ipify.org")
                meet.wait();return "8.8.8.8"
            def tcp(target,timeout):
                self.assertEqual((target,timeout),(("1.1.1.1",443),3))
                meet.wait()
                if not ok:raise OSError()
                from contextlib import nullcontext
                return nullcontext()
            self.work.cmd=curl
            with patch.object(self.work.socket,"create_connection",tcp):
                self.assertEqual(self.work.handle({"op":"public"}),{"tcp":ok,"ipv4":"8.8.8.8"})
    def test_wall_clock(self):
        def see(*args):time.sleep(.20);return "8.8.8.8"
        self.gate.cmd=see
        start=time.monotonic()
        for i in range(3):
            for url in ("https://api.ipify.org","https://checkip.amazonaws.com"):see(url)
        serial=time.monotonic()-start
        start=time.monotonic()
        for i in range(3):self.gate.check_both_exits("8.8.8.8")
        elapsed=time.monotonic()-start
        print("Synthetic exit probes: 3x2x200ms serial=%.3f concurrent=%.3f"%(serial,elapsed))
        self.assertLess(elapsed,serial*.85)

@unittest.skipUnless(os.name=="nt" and os.environ.get("CVM_REVIEW"),"generated Windows view worker")
class OldWindowSizes(unittest.TestCase):
    def test_choose_before_dispatch_and_keep_network_refusals(self):
        route=next(p/"Claude-HyperV/app/ViewWorker.ps1" for p in Path(os.environ["CVM_REVIEW"]).parents if (p/"Claude-HyperV/app/ViewWorker.ps1").is_file())
        with tempfile.TemporaryDirectory() as name:
            root=Path(name)
            check=root/"law.ps1"
            check.write_text(r"""
$ErrorActionPreference='Stop';$Root=$PSScriptRoot
$ast=[Management.Automation.Language.Parser]::ParseInput([IO.File]::ReadAllText($args[0]),[ref]$null,[ref]$null)
$branch=@($ast.FindAll({param($node)$node -is [Management.Automation.Language.IfStatementAst] -and $node.Extent.Text.Contains('CVM_VIEW_OPEN_PID')},$true)|Sort-Object {$_.Extent.Text.Length})[0]
$run=[scriptblock]::Create($branch.Extent.Text)
function InvokeDesk($r) {
 $global:calls++
 $global:asked=$r.resolution
 if($r.name -ne 'Demo'){throw 'profile'}
 if($deny){throw 'DNS'}
 if($r.resolution -cnotin $options){throw 'refused'}
 @{mode=$(if($bad){'1366x768'}else{$r.resolution});mount='received'}
}
foreach($kind in 'legacy','current'){
 $options=@('1600x900','1920x1080','1366x768','fullscreen')
 if($kind -ceq 'current'){$options+='auto'}
 $set=($options -join "','")
 [IO.File]::WriteAllText("$Root\Start-ClaudeVM.ps1","param([ValidateSet('$set')][string]"+'$DesktopResolution)')
 foreach($case in 'auto','1920x1080','1366x768','fullscreen','bad','deny','spoof'){
  $bad=$case -eq 'spoof';$deny=$case -eq 'deny'
  $mode=if($bad -or $deny){'auto'}else{$case}
  $request=[pscustomobject]@{op='open';name='Demo';resolution=$mode}
  $calls=0;$asked='';$seen=''
  try{. $run;$seen=$result.mode+'-'+$result.mount}catch{$seen=$_.Exception.Message}
  if(Test-Path Env:CVM_VIEW_OPEN_PID){throw 'scope'}
  "$kind $case $calls $asked $seen"
 }
}
""","utf-8-sig")
            pw=Path(os.environ["SystemRoot"])/"System32/WindowsPowerShell/v1.0/powershell.exe"
            result=subprocess.run([pw,"-NoProfile","-NonInteractive","-ExecutionPolicy","RemoteSigned","-File",check,route],text=True,capture_output=True,creationflags=subprocess.CREATE_NO_WINDOW,timeout=20)
            self.assertEqual(result.returncode,0,result.stderr)
            rows=result.stdout.splitlines()
            self.assertEqual(len(rows),14)
            for kind in ("current","legacy"):
                wire="1600x900" if kind=="legacy" else "auto"
                self.assertIn(f"{kind} auto 1 {wire} auto-received",rows)
                for size in ("1920x1080","1366x768","fullscreen"):
                    self.assertIn(f"{kind} {size} 1 {size} {size}-received",rows)
                self.assertIn(f"{kind} bad 1 bad refused",rows)
                self.assertIn(f"{kind} deny 1 {wire} DNS",rows)
                self.assertIn(f"{kind} spoof 1 {wire} Invalid desktop settings",rows)
