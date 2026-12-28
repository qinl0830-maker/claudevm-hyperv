"""Run the real desktop startup in a temporary root without loading Hyper-V."""
import json,os,shutil,subprocess,tempfile,unittest
from pathlib import Path
BASE = Path(__file__).resolve().parent/'src/Claude-HyperV'
HARNESS = r"""
$ErrorActionPreference='Stop';$Root=$PSScriptRoot
$Inside='inside';$Outside='outside'
Import-Module Microsoft.PowerShell.Management
Import-Module Microsoft.PowerShell.Utility
$PSModuleAutoLoadingPreference='None'
function Admin {}
function ScopedVM($role){$machines[$role]}
function ActiveName {
 if(($fault -eq 'switch-profile' -and $m.approved) -or ($fault -eq 'late-change' -and $m.public -eq 2)){return 'Changed'}
 'Sample'
}
function ProfileInfo($Name){@{mode='subscription';expectedIPv4='192.0.2.8';firstHopIPv4='172.29.251.1';firstHopPort=1234}}
function Get-VMSwitch($Name){if($Name -eq $Inside){$priv}else{$ext}}
function Get-VMNetworkAdapter($VM,$Name){
 if($VM.Name -eq 'WS'){if($fault -eq 'extra-nic' -and !$Name){$glan};return $lan}
 if($Name -eq 'WAN'){return $wan}
 $glan;$wan
}
function Disconnect-VMNetworkAdapter($VMNetworkAdapter){
 $events.Add('cut-'+$VMNetworkAdapter.Name)
 if($fault -eq 'cut-failed' -and $VMNetworkAdapter.Name -eq 'LAN'){return}
 if($fault -eq 'wan-stuck' -and $VMNetworkAdapter.Name -eq 'WAN' -and $m.probes){return}
 $VMNetworkAdapter.SwitchName=''
}
function Connect-VMNetworkAdapter($VMNetworkAdapter,$SwitchName){
 $events.Add('attach-'+$VMNetworkAdapter.Name)
 if($VMNetworkAdapter.Name -eq 'LAN'){
  if($SwitchName -cne $Inside -or ($wan.SwitchName -and (!$m.approved -or !$m.leased))){$m.unsafe=$true}
  if($fault -eq 'join-fail' -and $wan.SwitchName){throw 'connect failed'}
 }elseif($SwitchName -cne $Outside -or $m.acls -ne 3){$m.unsafe=$true}
 $VMNetworkAdapter.SwitchName=$SwitchName
}
function Start-VM($VM){
 $events.Add('start-'+$VM.Name)
 if($VM.Name -eq 'WS'){
  if(!$m.approved -and ($lan.SwitchName -or $wan.SwitchName)){$m.unsafe=$true}
  if($fault -eq 'boot-fail'){throw 'power failed'}
 }
 $VM.State='Running'
}
function Get-VMNetworkAdapterExtendedAcl{}
function Remove-VMNetworkAdapterExtendedAcl{}
function Add-VMNetworkAdapterExtendedAcl{$m.acls++}
function Start-Sleep($Seconds,$Milliseconds){if($Seconds -eq 2){throw 'probe refused'}}
function CallGuest($Role,$Op,$ArgList){
 $events.Add("$Role-$Op")
 switch("$Role-$Op"){
  'GW-ping' {@{ok=$true;role='gateway';workerRevision=7}}
  'WS-ping' {
   if($fault -eq 'silent'){throw 'COM1 pipe access denied'}
   if($ArgList -contains 'ready'){$events.Add('quick-WS')}
   @{ok=$true;role='workstation';wsRevision=1}
  }
  'GW-seal' {if($fault -eq 'seal'){throw 'seal failed'}}
  'GW-arm' {if($fault -eq 'arm'){throw 'arm failed'}}
  'GW-probe' {
   $m.probes++
   $r=@{ok=$true;ready=$true;forwardingLease=$true;firewall=$true;ipv6Blocked=$true;dns=$true;ipv4='192.0.2.8'}
   if($fault -in @('dns','ipv6Blocked','firewall','forwardingLease','ready')){$r[$fault]=$false}
   elseif($fault -eq 'text-true'){$r.dns='true'}
   elseif($fault -in @('wrong-ip','wan-stuck')){$r.ipv4='192.0.2.9'}
   else{$m.approved=$true}
   $r
  }
  'GW-fault-status' {
   $m.leased=$fault -ne 'no-lease'
   @{ok=$true;lease=$m.leased;guard='active';proxy='active';carrier=$true;tun=$true}
  }
  'WS-inspect' {
   $m.reads++
   $r='default via 172.29.252.1 dev cvmws0 proto static'
   if($fault -eq 'bad-route'){$r='default via 192.0.2.1 dev eth0'}
   if($fault -eq 'two-routes'){$r+=[Environment]::NewLine+'default via 192.0.2.1 dev eth0'}
   if($fault -eq 'link-delay' -and $m.reads -eq 1){$r=''}
   if($fault -eq 'link-delay' -and $m.reads -eq 2){$r+=' linkdown'}
   @{ok=$true;ready=$true;route=$r}
  }
  'WS-public' {
   $m.public++;$ip='192.0.2.8'
   if($fault -eq ('public-'+$m.public)){$ip='192.0.2.10'}
   @{ok=$true;ipv4=$ip}
  }
  'WS-session-status' {@{vsock3389=$true;tcp3389=($fault -eq 'tcp');xrdp=$true;sesman=$true}}
  default {throw "unexpected call $Role $Op"}
 }
}
function Machine($name){@{Name=$name;Id=[guid]::NewGuid();State='Off';AutomaticStartAction='Nothing';CheckpointType='Disabled';EnhancedSessionTransportType='HvSocket';Uptime=[TimeSpan]::FromSeconds(23)}}
foreach($fault in @('cold','link-delay','foreign','running-gw','resume','manual-cut','media','seal','arm','cut-failed','boot-fail','join-fail','switch-profile','dns','ipv6Blocked','firewall','forwardingLease','ready','text-true','no-lease','wrong-ip','wan-stuck','silent','bad-route','two-routes','public-1','public-2','tcp','extra-nic','late-change')){
 $machines=@{WS=(Machine 'WS');GW=(Machine 'GW')}
 $priv=@{SwitchType='Private';Id=[guid]::NewGuid()};$ext=@{SwitchType='Internal'}
 $lan=@{Name='LAN';MacAddress='02CA1D000003';SwitchName=$Inside}
 $glan=@{Name='LAN';MacAddress='02CA1D000002';SwitchName=$Inside}
 $wan=@{Name='WAN';MacAddress='02CA1D000001';SwitchName=''}
 $events=New-Object 'Collections.Generic.List[string]'
 $m=@{unsafe=$false;approved=$false;leased=$false;acls=0;public=0;reads=0;probes=0}
 $env:CVM_VIEW_OPEN_PID=if($fault -eq 'foreign'){'0'}else{[string]$PID}
 if($fault -eq 'running-gw'){$machines.GW.State='Running'}
 $pending="$Root\state\boot-$($machines.WS.Id)-$($machines.GW.Id)-$($priv.Id).pending"
 if($fault -in @('resume','manual-cut')){
  $lan.SwitchName='';$wan.SwitchName=$Outside
  if($fault -eq 'resume'){[IO.File]::WriteAllText($pending,'')}
 }
 $ok=$false;$why=''
 try{
  $out=@(& "$Root\Start-ClaudeVM.ps1" -DesktopTicket -NoWindow -ExpectedProfile Sample -DesktopResolution auto -StageSink {param($text)})
  $ok=$out.Count -gt 0 -and $out[-1].machine -eq $machines.WS.Id.ToString()
 }catch{$why=$_.Exception.Message}
 [pscustomobject]@{case=$fault;ok=$ok;why=$why;events=$events;data=$m;lan=$lan.SwitchName;wan=$wan.SwitchName;pending=[IO.File]::Exists($pending)}|ConvertTo-Json -Depth 4 -Compress
}
"""
@unittest.skipUnless(os.name == "nt", "Windows PowerShell")
class ColdBoot(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            host=root/"host"
            host.mkdir()
            (root/"state").mkdir()
            shutil.copyfile(BASE/"Start-ClaudeVM.ps1",root/"Start-ClaudeVM.ps1")
            common=(BASE/"host/Common.ps1").read_text("utf-8-sig")
            # Exclude the actual VM registry, control pipes and project paths.
            (host/"Common.ps1").write_text(common[common.index("function Set-SetupProgress"):],"utf-8-sig")
            boot=(BASE/"host/WorkstationBootstrap.ps1").read_text("utf-8-sig")
            (host/"WorkstationBootstrap.ps1").write_text(boot+"\nfunction Install-DesktopThemeMedia {if($fault -eq 'media'){throw 'bad media'}}\n","utf-8-sig")
            (host/"DesktopConnect.ps1").write_text("function Get-DesktopOwner {ScopedVM WS}","ascii")
            (host/"GuidedRelay.ps1").write_text("function Start-GuidedRelay{};function Stop-GuidedRelay{}","ascii")
            (host/"Exchange.ps1").write_text("function Connect-DesktopTransfer {$events.Add('transfer')}","ascii")
            file=root/"lab.ps1"
            file.write_text(HARNESS,"utf-8-sig")
            shell=Path(os.environ["SystemRoot"])/"System32/WindowsPowerShell/v1.0/powershell.exe"
            result=subprocess.run([str(shell),"-NoProfile","-NonInteractive","-ExecutionPolicy","RemoteSigned","-File",str(file)],
                                  cwd=root,capture_output=True,timeout=45,creationflags=subprocess.CREATE_NO_WINDOW)
            if result.returncode:raise AssertionError(result.stderr.decode("utf8","replace")[:1200])
            cls.rows={row["case"]:row for row in map(json.loads,result.stdout.decode("utf8","replace").splitlines())}
    def test_only_eligible_cold_open_overlaps(self):
        self.assertEqual(len(self.rows),30)
        for name in ["cold","link-delay","resume","running-gw","foreign"]:
            row=self.rows[name]
            self.assertTrue(row["ok"],row)
            seq=row["events"]
            self.assertEqual(seq.count("start-WS"),1)
            self.assertEqual(seq.count("GW-probe"),1)
            self.assertEqual(seq.count("WS-public"),2)
            self.assertLess(seq.index("WS-public"),seq.index("transfer"))
            self.assertEqual(seq[-2:],["WS-public","GW-fault-status"])
            self.assertFalse(row["pending"])
            if name in ("foreign","running-gw"):
                self.assertNotIn("cut-LAN",seq)
                self.assertLess(seq.index("GW-probe"),seq.index("start-WS"))
            else:
                self.assertLess(seq.index("GW-seal"),seq.index("start-WS"))
                self.assertLess(seq.index("start-WS"),seq.index("GW-arm"))
                self.assertLess(seq.index("GW-fault-status"),seq.index("attach-LAN",seq.index("GW-probe")))
                self.assertIn("quick-WS",seq)
        self.assertEqual(self.rows["link-delay"]["data"]["reads"],3)
    def test_failures_never_issue_a_ticket(self):
        for name,r in self.rows.items():
            with self.subTest(fault=name):
                self.assertFalse(r["data"]["unsafe"],r)
                if name in ("cold","link-delay","resume","running-gw","foreign"):continue
                self.assertFalse(r["ok"],r)
                self.assertTrue(r["why"],r)
                if name not in ("manual-cut","wan-stuck"):self.assertFalse(r["wan"],r)
                if name not in ("manual-cut","wan-stuck"):self.assertEqual(r["lan"],"inside",r)
                if name in ("media","seal","cut-failed","manual-cut","extra-nic"):self.assertNotIn("start-WS",r["events"])
                expected={"tcp":1,"public-1":1,"public-2":2,"late-change":2}
                self.assertEqual(r["data"]["public"],expected.get(name,0),r)
    def test_restart_does_not_reconnect_to_an_unchecked_route(self):
        self.assertEqual(self.rows["resume"]["events"][:2],["cut-WAN","attach-LAN"])
        self.assertEqual(self.rows["manual-cut"]["events"],[])
        r=self.rows["wan-stuck"]
        self.assertTrue(r["pending"],r)
        self.assertFalse(r["lan"],r)
        self.assertNotIn("attach-LAN",r["events"])
