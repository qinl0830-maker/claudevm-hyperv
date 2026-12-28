"""Taking ClaudeVM off the PC: only what this installation has registered itself goes, and nothing goes before everything was looked at.

The shipped Remove-ClaudeVM.ps1 runs for real on files in a throw-away folder. Machines, switches, NATs, firewall rules and the relay
are stand-ins. Before anything runs, the test makes sure that these lines call nothing but the stand-ins, so no machine, no network
and no rule of this PC is read or changed. The window has its own fixture, see test_native/UninstallFixture.cs."""
import os
from pathlib import Path
import re
import subprocess
import tempfile
import unittest

import test_startup

HOST = test_startup.HOST
WORLD = r'''$Install="$($args[3])\装 ClaudeVM";$Root="$Install\Claude-HyperV";$KeepProjects=$true;$Group='ClaudeVM Guided Network'
$GW='CVM-Claude-Gateway';$WS='CVM-Claude-Workstation';$Inside='CVM-Claude-Private';$Outside='CVM-Claude-Uplink';$Nat='CVM-Claude-NAT'
$log=[Collections.Generic.List[string]]::new();$hangs=@();$disks=@{};$lines=@{};$fails='';$naps=0
$a=[guid]'11111111-1111-1111-1111-111111111111';$b=[guid]'22222222-2222-2222-2222-222222222222'
function Machine($name,$id,$notes,$path,$state='Running'){[pscustomobject]@{Name=$name;Id=[guid]$id;Notes=$notes;Path=$path;State=$state}}
$vms=[Collections.ArrayList]@((Machine $GW $a 'Claude-HyperV:GW' "$Root\vm\GW"),(Machine $WS $b 'Claude-HyperV:WS' "$Root\vm\WS\$WS"),(Machine '别人的虚拟机' '33333333-3333-3333-3333-333333333333' '' 'C:\VMs\Other'))
$switches=[Collections.ArrayList]@([pscustomobject]@{Name=$Inside;Id='i-1'},[pscustomobject]@{Name=$Outside;Id='o-1'},[pscustomobject]@{Name='Default Switch';Id='d-1'})
$nats=[Collections.ArrayList]@([pscustomobject]@{Name=$Nat;InternalIPInterfaceAddressPrefix='172.29.251.0/30'},[pscustomobject]@{Name='nat';InternalIPInterfaceAddressPrefix='172.17.0.0/16'})
$rules=[Collections.ArrayList]@([pscustomobject]@{Name='ours';Program="$Root\tools\route-vpn\CVM-Route-vpn.exe"},[pscustomobject]@{Name='other installation';Program='D:\Zweite\Claude-HyperV\tools\route-vpn\CVM-Route-vpn.exe'})
function Get-VM{[CmdletBinding()]param($Id) $vms|Where-Object {!$Id -or $_.Id -eq $Id}}
function Get-VMHardDiskDrive{[CmdletBinding()]param($VM) foreach($p in $disks[$VM.Name]){[pscustomobject]@{Path=$p}}}
function Get-VMNetworkAdapter{[CmdletBinding()]param($VM) foreach($s in $lines[$VM.Name]){[pscustomobject]@{SwitchName=$s}}}
function Stop-VM{[CmdletBinding(SupportsShouldProcess)]param($VM,[switch]$Force,[switch]$TurnOff,[switch]$AsJob)
 $log.Add($(if($TurnOff){'turn off '}else{'shut down '})+$VM.Name);if($TurnOff -or $VM.Name -notin $hangs){$VM.State='Off'};if($AsJob){'job'}}
function Wait-Job{[CmdletBinding()]param($Job,$Timeout) $log.Add("wait $Timeout")}
function Remove-Job{[CmdletBinding()]param($Job,[switch]$Force)}
function Remove-VM{[CmdletBinding(SupportsShouldProcess)]param($VM,[switch]$Force) if($VM.State -ne 'Off'){throw 'still on'};if($fails -eq 'vm'){throw 'Hyper-V says no'};$log.Add("remove $($VM.Name)");$vms.Remove($VM)}
function Get-VMSwitch{[CmdletBinding()]param() $script:switches}
function Remove-VMSwitch{[CmdletBinding(SupportsShouldProcess)]param([Parameter(ValueFromPipeline)]$Object,[switch]$Force)process{$log.Add("drop switch $($Object.Id)");$script:switches.Remove($Object)}}
function Get-NetNat{[CmdletBinding()]param() $nats}
function Remove-NetNat{[CmdletBinding(SupportsShouldProcess)]param([Parameter(ValueFromPipeline)]$Object)process{$log.Add("drop nat $($Object.Name)");$nats.Remove($Object)}}
function Get-NetFirewallRule{[CmdletBinding()]param($Group,$PolicyStore) if($Group -cne 'ClaudeVM Guided Network'){throw 'all rules'};$rules}
function Get-NetFirewallApplicationFilter{[CmdletBinding()]param([Parameter(ValueFromPipeline)]$Object)process{$Object}}
function Remove-NetFirewallRule{[CmdletBinding(SupportsShouldProcess)]param([Parameter(ValueFromPipeline)]$Object)process{$log.Add("drop rule $($Object.Name)");$rules.Remove($Object)}}
function Stop-GuidedRelay($mode){$log.Add("stop relay $mode")}
function Start-Sleep{[CmdletBinding()]param($Seconds,$Milliseconds) $script:naps++}
$own='Set-Removal','Test-Below','Get-OwnMachine','Get-OwnParts','Stop-OwnMachine','Remove-OwnFolder','Remove-OwnFile','Remove-SourceCopy','Remove-OwnFiles','Remove-ClaudeVM'
$text=(Take "$($args[0])\Common.ps1" 'ScopedVM','LockProject')+(Take "$($args[0])\Remove-ClaudeVM.ps1" $own)
if($text.Count -ne 12){throw "other functions $($text.Count)"}
$text=($text-join"`n").Replace('. "$PSScriptRoot\GuidedRelay.ps1"','')
$known=$own+@('ScopedVM','LockProject','Get-VM','Get-VMHardDiskDrive','Get-VMNetworkAdapter','Stop-VM','Wait-Job','Remove-Job','Remove-VM','Get-VMSwitch','Remove-VMSwitch','Get-NetNat','Remove-NetNat',
 'Get-NetFirewallRule','Get-NetFirewallApplicationFilter','Remove-NetFirewallRule','Stop-GuidedRelay','Start-Sleep','Where-Object','ForEach-Object','Select-Object','Get-Content','Test-Path','ConvertFrom-Json','Get-FileHash')
foreach($c in [Management.Automation.Language.Parser]::ParseInput($text,[ref]$null,[ref]$null).FindAll({param($n)$n -is [Management.Automation.Language.CommandAst]},$true)){
 $n=$c.GetCommandName();if($n -and $n -notin $known -or !$n -and $c.CommandElements[0].Extent.Text -cne '"$env:SystemRoot\System32\cmd.exe"'){throw "real command $($c.Extent.Text)"}}
. ([scriptblock]::Create($text))
function Go{$script:naps=0;try{Remove-ClaudeVM;$log.Add('done')}catch{$log.Add("end $($_.Exception.Message)")}}
'''
STOPPED = ["shut down CVM-Claude-Workstation", "wait 60", "shut down CVM-Claude-Gateway", "wait 25", "remove CVM-Claude-Workstation", "remove CVM-Claude-Gateway"]
REST = ["stop relay vpn", "stop relay subscription", "drop nat CVM-Claude-NAT", "drop switch i-1", "drop switch o-1", "drop rule ours", "done"]


class Removal(test_startup.Script):
    def setUp(self):
        super().setUp()
        self.top, self.far = self.root/"装 ClaudeVM", self.root/"别处的项目"
        self.far.mkdir()
        (self.far/"合同.docx").write_text("mine", "utf-8")
        for name, body in {"Claude-HyperV/state/GW.id": "11111111-1111-1111-1111-111111111111\r\n", "Claude-HyperV/state/WS.id": "22222222-2222-2222-2222-222222222222",
                           "Claude-HyperV/state/network.json": '{"inside":"i-1","outside":"o-1","nat":true}', "Claude-HyperV/vm/WS/disk.vhdx": "x" * 5000, "Claude-HyperV/profiles/default.json": "{}",
                           "Claude-HostFiles/host.py": "x", "Claude-HostFiles/dev/baseline/Desktop.cs": "shipped", "Claude-HostFiles/dev/baseline/Files.cs": "shipped too", "首次接入/connect.py": "x",
                           "更新备份/20261201-120000/files/a.py": "x", "ClaudeVM.lnk": "x", "卸载 ClaudeVM.lnk": "x", "启动 Claude.lnk": "x", "configure.py": "x", "ClaudeVM-install.dat": "x",
                           "Projects/报告/一.txt": "mine", "Projects/工作台源码/Desktop.cs": "shipped", "Projects/工作台源码/Files.cs": "changed by me"}.items():
            file = self.top/name
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text(body, "utf-8")

    def world(self, body):
        return self.shell(WORLD + body + "\n$log\n")

    def names(self):
        return sorted(p.relative_to(self.top).as_posix() for p in self.top.rglob("*") if p.is_file())

    def untouched(self, before, rows, end):
        self.assertEqual([end], rows)
        self.assertEqual(before, [n for n in self.names() if not n.endswith((".lock", "removal.txt"))])

    def test_everything_of_its_own_goes_and_the_projects_stay(self):
        (self.top/"我的照片.jpg").write_text("mine", "utf-8")
        subprocess.run(["cmd", "/c", "mklink", "/J", str(self.top/"Claude-HyperV/shared"), str(self.far)], check=True, capture_output=True)
        os.chmod(self.top/"Claude-HostFiles/host.py", 0o444)
        deep = "\\\\?\\" + str(self.top/"Claude-HostFiles/project-shell") + ("\\" + "tief" * 20) * 5
        os.makedirs(deep)
        Path(deep, "x.txt").write_text("x")
        rows = self.world("Go;foreach($x in $vms){$log.Add(\"left $($x.Name)\")};foreach($x in $switches){$log.Add(\"left $($x.Name)\")};foreach($x in $nats){$log.Add(\"left $($x.Name)\")};foreach($x in $rules){$log.Add(\"left $($x.Name)\")}")
        self.assertEqual(STOPPED + REST + ["left 别人的虚拟机", "left Default Switch", "left nat", "left other installation"], rows)
        self.assertEqual(["Projects/工作台源码/Files.cs", "Projects/报告/一.txt", "我的照片.jpg"], self.names())
        self.assertEqual({"Projects", "我的照片.jpg"}, {p.name for p in self.top.iterdir()})
        self.assertEqual("mine", (self.far/"合同.docx").read_text("utf-8"))  # a link goes, what it leads to never does

    def test_without_the_projects_the_folder_goes_as_well(self):
        rows = self.world("$KeepProjects=$false;Go")
        self.assertEqual("done", rows[-1])
        self.assertFalse(self.top.exists())
        self.assertTrue((self.far/"合同.docx").exists())

    def test_an_empty_project_folder_is_not_left_behind(self):
        for name in ("Projects/报告/一.txt", "Projects/工作台源码/Files.cs"):
            (self.top/name).unlink()
        (self.top/"Projects/报告").rmdir()
        self.assertEqual("done", self.world("Go")[-1])
        self.assertFalse(self.top.exists())

    def test_never_set_up(self):
        for name in ("GW.id", "WS.id", "network.json"):
            (self.top/"Claude-HyperV/state"/name).unlink()
        # The network and the machines with these names belong to another installation then.
        rows = self.world("$vms[0].Path='D:\\Zweite\\vm\\GW';$vms[1].Path='D:\\Zweite\\vm\\WS';$rules.RemoveAt(0);Go")
        self.assertEqual(["stop relay vpn", "stop relay subscription", "done"], rows)
        self.assertEqual({"Projects"}, {p.name for p in self.top.iterdir()})

    def test_it_can_be_repeated_after_it_was_cut_off(self):
        before = self.names()
        rows = self.world("$fails='vm';Go;$fails='';Go")
        self.assertEqual("end Hyper-V says no", rows[4])
        self.assertEqual(STOPPED[4:] + REST, rows[5:])  # both are off already
        self.assertNotEqual(before, self.names())
        self.setUp2()
        rows = self.world("$vms.RemoveAt(1);$vms.RemoveAt(0);$switches.RemoveAt(0);$nats.RemoveAt(0);Go")
        self.assertEqual(["stop relay vpn", "stop relay subscription", "drop switch o-1", "drop rule ours", "done"], rows)

    def setUp2(self):
        import shutil
        for folder in (self.top, self.far):
            shutil.rmtree(folder, ignore_errors=True)
        Removal.setUp(self)

    def test_a_machine_whose_number_was_not_written_down(self):
        (self.top/"Claude-HyperV/state/GW.id").unlink()
        (self.top/"Claude-HyperV/state/WS.id").unlink()
        rows = self.world("$vms[1].Path='D:\\Zweite\\vm\\WS';Go")
        self.assertEqual(["shut down CVM-Claude-Gateway", "wait 25", "remove CVM-Claude-Gateway"], rows[:3])
        self.assertNotIn("Workstation", "".join(rows))  # the one of another installation

    def test_nothing_goes_when_something_is_not_as_registered(self):
        before = self.names()
        for change, end in (("$vms[0].Name='mein Server'", "end VM identity or storage mismatch"), ("$vms[1].Notes=''", "end VM identity or storage mismatch"), ("$vms[1].Path='C:\\VMs\\x'", "end VM identity or storage mismatch"),
                            ("$disks['别人的虚拟机']=@('C:\\x.vhdx',\"$Install\\daten.vhdx\")", "end 还有别的虚拟机把文件放在 ClaudeVM 的文件夹里：别人的虚拟机。请先在 Hyper-V 管理器里移走它。"),
                            ("$vms[2].Path=\"$Install\\meine\"", "end 还有别的虚拟机把文件放在 ClaudeVM 的文件夹里：别人的虚拟机。请先在 Hyper-V 管理器里移走它。"),
                            ("$lines['别人的虚拟机']=@('Default Switch',$Outside)", "end 还有别的虚拟机连着 ClaudeVM 的专用网络：别人的虚拟机。请先断开它。")):
            with self.subTest(change):
                self.untouched(before, self.world(change + ";Go"), end)

    def test_a_network_that_only_has_the_same_name(self):
        rows = self.world("$switches[0].Id='other';$nats[0].InternalIPInterfaceAddressPrefix='10.0.0.0/24';Go")
        self.assertEqual(["stop relay vpn", "stop relay subscription", "drop switch o-1", "drop rule ours", "done"], rows[6:])
        for record, drops in (('{"inside":"i-1","outside":"o-1","nat":false}', False), ('{"inside":"i-1","outside":"o-1"}', True)):
            self.setUp2()
            (self.top/"Claude-HyperV/state/network.json").write_text(record)
            self.assertEqual(drops, "drop nat CVM-Claude-NAT" in self.world("Go"), record)

    def test_a_machine_that_does_not_answer_is_turned_off(self):
        rows = self.world("$hangs=@($WS);$vms[0].State='Off';Go")
        self.assertEqual(["shut down CVM-Claude-Workstation", "wait 60", "turn off CVM-Claude-Workstation", "remove CVM-Claude-Workstation", "remove CVM-Claude-Gateway"], rows[:5])
        self.setUp2()
        self.assertEqual("turn off CVM-Claude-Workstation", self.world("$vms[1].State='Saved';Go")[0])

    def test_it_waits_for_the_watch_and_not_for_ever(self):
        before = self.names()
        rows = self.world("$held=LockProject;try{Go}finally{$held.Dispose()};$log.Add(\"naps $naps\")")
        self.assertEqual("naps 40", rows[-1])
        self.assertIn("operation.lock", rows[0])
        self.assertEqual(before, [n for n in self.names() if not n.endswith((".lock", "removal.txt"))])
        rows = self.world("$held=[IO.File]::Open(\"$Root\\state\\deployment.lock\",'OpenOrCreate','ReadWrite','None');try{Go}finally{$held.Dispose()};$log.Add(\"naps $naps\")")
        self.assertEqual("naps 0", rows[-1])  # a setup that is going on takes long
        self.assertIn("deployment.lock", rows[0])

    def test_a_file_in_use_does_not_keep_the_rest(self):
        with open(self.top/"Claude-HostFiles/host.py") as held:
            rows = self.world("Go")
            self.assertEqual("done", rows[-1])
            self.assertEqual(["Claude-HostFiles/host.py", "Projects/工作台源码/Files.cs", "Projects/报告/一.txt"], self.names())
        self.assertFalse(held.name in self.names())

    def check_locked_copy(self, locked, name, label):
        copy = self.top/"Projects/工作台源码"/name
        baseline = self.top/"Claude-HostFiles/dev/baseline"/name
        for path in (copy, baseline):
            path.write_bytes(b"untouched")
        held = copy if locked == "copy" else baseline
        quoted = str(held).replace("'", "''")
        rows = self.world(f"$f=[IO.File]::Open('{quoted}','Open','Read','None');try{{Go}}finally{{$f.Dispose()}}")
        self.assertEqual(f"end 无法核对「{label}」。请关闭占用文件的程序，检查读取权限后再试。", rows[-1])
        for path in (copy, baseline):
            self.assertEqual(b"untouched", path.read_bytes())
        self.assertEqual("done", self.world("Go")[-1])
        self.assertEqual(["Projects/工作台源码/Files.cs", "Projects/报告/一.txt"], self.names())
        self.assertEqual("changed by me", (copy.parent/"Files.cs").read_text("utf-8"))

    def test_locked_shipped_source_stops_with_a_short_reason_and_can_resume(self):
        self.check_locked_copy("copy", "WatchHistory.cs", "WatchHistory.cs")

    def test_locked_baseline_never_discards_the_copy_or_overflows_the_notice(self):
        self.check_locked_copy("baseline", "测试文件" * 9 + ".cs", "工作台源码")

    def test_the_window_learns_how_far_it_is(self):
        rows = self.world("$real=${function:Stop-OwnMachine};function Stop-OwnMachine($x,$y){$log.Add([IO.File]::ReadAllText(\"$Root\\state\\removal.txt\"));$x.State='Off'};Go")
        self.assertEqual(["10\t正在关闭两台虚拟机。"] * 2, rows[:2])


class Rules(unittest.TestCase):
    """What the parts say to each other."""
    def text(self, name):
        return next(p for p in (test_startup.ROOT/"src").rglob(name) if p.is_file()).read_text("utf-8-sig")

    def test_the_script_and_the_window_fit_together(self):
        script, window = self.text("Remove-ClaudeVM.ps1"), self.text("Uninstall.cs")
        raw = next((test_startup.ROOT/"src").rglob("Remove-ClaudeVM.ps1")).read_bytes()
        self.assertTrue(raw.startswith(b"\xef\xbb\xbf"))  # Windows PowerShell reads the words wrongly without it
        self.assertIn("[switch]$KeepProjects", script)
        self.assertIn('" -KeepProjects"', window)
        for part in ("removal.txt", "Claude-HyperV", "Claude-HostFiles", "首次接入", "更新备份", "工作台源码"):
            self.assertTrue(part in script and part in window, part)
        self.assertEqual(1, script.count("Remove-ClaudeVM}"))  # it runs only when it is started as a program
        self.assertLess(script.index("try{Admin;"), script.index("Remove-ClaudeVM}"))

    def test_only_two_entries_and_every_former_one_is_known(self):
        wizard, script = self.text("Wizard.cs"), self.text("Remove-ClaudeVM.ps1")
        links = wizard[wizard.index("static void Links("):]
        links = links[:links.index("\n  }")]
        self.assertEqual(["ClaudeVM", "卸载 ClaudeVM"], re.findall(r'Shortcut\(root,"([^"]+)"', links))
        former = re.findall(r'"([^"]+)"', wizard[wizard.index("string[] Former={"):].split("}")[0])
        self.assertEqual(11, len(former))
        for name in former + ["ClaudeVM.lnk", "卸载 ClaudeVM.lnk"]:
            self.assertIn("'" + name + "'", script)

    def test_the_ledger_and_the_build_have_the_new_programs(self):
        build = self.text("configure.py")
        for name in ("Uninstall.exe", "Remove-ClaudeVM.ps1", "leave.py"):
            self.assertIn(name, build[build.index("entries=("):])
        self.assertIn("'Look.cs','Uninstall.cs'", build)

    def test_the_edition_is_said_first(self):
        self.assertIn('"当前版本需要 Windows 10/11 专业版或企业版（家庭版暂不支持）"', self.text("Wizard.cs"))


@unittest.skipUnless(os.name == "nt", "Windows window")
class Window(unittest.TestCase):
    """The shipped window with a made-up installation. Set CVM_SHOTS to a folder to keep pictures."""
    def test_window(self):
        app = next(p for p in (test_startup.ROOT/"src").rglob("Uninstall.cs")).parent
        csc = Path(os.environ["SystemRoot"])/"Microsoft.NET/Framework64/v4.0.30319/csc.exe"
        quiet = dict(capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp)/"UninstallFixture.exe"
            made = subprocess.run([str(csc), "/nologo", "/warnaserror+", "/codepage:65001", "/platform:x64", "/target:exe", "/main:ClaudeVM.UninstallFixture", "/reference:System.Windows.Forms.dll",
                                   "/reference:System.Drawing.dll", f"/win32manifest:{app/'desktop.manifest'}", f"/out:{exe}", str(app/"Look.cs"), str(app/"Uninstall.cs"),
                                   str(test_startup.ROOT/"test_native/UninstallFixture.cs")], **quiet)
            self.assertEqual(0, made.returncode, made.stdout.decode("utf-8", "replace"))
            shots = [os.environ["CVM_SHOTS"]] if os.environ.get("CVM_SHOTS") else []
            done = subprocess.run([str(exe), str(Path(tmp)/"场地"), *shots], timeout=80, **quiet)
            self.assertEqual(0, done.returncode, (done.stdout + done.stderr).decode("utf-8", "replace"))


for _name in [n for n in dir(test_startup.Script) if n.startswith("test_")]:
    setattr(Removal, _name, None)  # they run in test_startup.py


if __name__ == "__main__":
    unittest.main()
