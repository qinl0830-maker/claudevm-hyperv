"""What the first setup no longer does twice: reading the system images, and restarting the workstation for its desktop.

The functions come out of the shipped files. Machines, discs and the workstation's answers are stand-ins."""
import hashlib
import json
import unittest

import test_startup
from test_startup import HOST

TAKE = r'''$Root=$args[3];$log=[Collections.Generic.List[string]]::new()
. ([scriptblock]::Create((Take "$($args[0])\WorkstationBootstrap.ps1" 'Assert-SetupMedia','Test-BuiltMachine','Get-WorkstationProcessors','Get-MachineMemory','New-NobleDisk','Switch-DesktopMedia')-join"`n"))
. ([scriptblock]::Create((Take "$($args[0])\LauncherDeployment.ps1" 'Test-FirstDesktop','Complete-LauncherDesktop')-join"`n"))
foreach($d in 'state','media','host','vm\GW','vm\WS'){[void][IO.Directory]::CreateDirectory("$Root\$d")}
foreach($old in [IO.Directory]::GetFiles("$Root\state")){[IO.File]::Delete($old)}
function Put($name,$text){[IO.File]::WriteAllText("$Root\$name",$text)}
function Write-Stage($text){$log.Add("say $text")}
function Set-SetupProgress($Step,$Text,$Detail,$Part){}
function Test-SetupStop{}
$id=@{GW='11111111-1111-4111-8111-111111111111';WS='22222222-2222-4222-8222-222222222222'}
$vms=@{};foreach($r in 'GW','WS'){$vms[$r]=[pscustomobject]@{Role=$r;Id=[guid]$id[$r];State='Running';Generation=2;EnhancedSessionTransportType='HvSocket'}}
function ScopedVM($role){$vms[$role]}
$drives=@{GW=@([pscustomobject]@{Path="$Root\vm\GW\system.vhdx";ControllerType='SCSI';ControllerNumber=0;ControllerLocation=0});WS=@([pscustomobject]@{Path="$Root\vm\WS\ubuntu-noble.vhdx";ControllerType='SCSI';ControllerNumber=0;ControllerLocation=0})}
function Get-VMHardDiskDrive{[CmdletBinding()]param($VM) $drives[$VM.Role]}
$disc=[pscustomobject]@{Path="$Root\media\ws-noble-seed.iso"}
function Get-VMDvdDrive{[CmdletBinding()]param($VM) $disc}
function Name($path){[IO.Path]::GetFileName($path)}
'''
MEDIA = r'''$read=[Collections.Generic.List[string]]::new()
$null=Microsoft.PowerShell.Utility\Get-FileHash -LiteralPath $PSCommandPath # loads the module now, or it would replace the next line later
function Get-FileHash{[CmdletBinding()]param($LiteralPath) $read.Add((Name $LiteralPath));Microsoft.PowerShell.Utility\Get-FileHash -LiteralPath $LiteralPath}
function Built($role){Put "state\$role.id" $id[$role];Put "state\$role.ready" $id[$role];Put $drives[$role][0].Path.Substring($Root.Length+1) 'disk'}
function Convert-VHD{[CmdletBinding()]param($Path,$DestinationPath,$VHDType) $log.Add("convert $(Name $Path)");Put 'vm\WS\ubuntu-noble.building.vhdx' 'new'}
function Resize-VHD{[CmdletBinding()]param($Path,$SizeBytes)}
function Get-VHD{[CmdletBinding()]param($Path) [pscustomobject]@{VhdType='Dynamic';Size=48GB;ParentPath=''}}
'''
DESKTOP = r'''$answers=@{ok=$true;ready=$true;desktop=$true};$swap='';$verify=0
Put 'host\Exchange.ps1' '$exchangeFile="$Root\state\none";function HostVolume{};function Connect-DesktopTransfer([scriptblock]$Stage){$log.Add("exchange")}'
Put 'host\DesktopConnect.ps1' 'function Get-DesktopOwner{ScopedVM WS}'
function Assert-DesktopThemeMedia([switch]$Legacy,[switch]$Transfer){if($verify){throw 'Desktop update media verification failed'};$log.Add("check $(if($Transfer){'transfer'})")}
function Set-VMDvdDrive{[CmdletBinding()]param($VMDvdDrive,$Path) $log.Add("disc $(Name $Path) with WS $($vms.WS.State)");if($swap){throw $swap};$disc.Path=$Path}
function CallGuest($Role,$Op){$log.Add("ask $Op");if($answers -is [string]){throw $answers};[pscustomobject]$answers}
function Set-ProjectVMPower($Role,$From){$log.Add("off $Role");$vms[$Role].State='Off'}
function Install-SessionMedia{if($vms.WS.State -ne 'Off'){throw 'on'};$log.Add('disc by restart ws-session-v4.iso');$disc.Path="$Root\media\ws-session-v4.iso"}
function Install-DesktopThemeMedia{if($vms.WS.State -ne 'Off'){throw 'on'};$log.Add('disc by restart ws-transfer-v1.iso');$disc.Path="$Root\media\ws-transfer-v1.iso"}
function Open-SetupNetwork($p){$log.Add('admit');$vms.WS.State='Running'}
function Wait-SetupDesktop($r){$log.Add("desktop $r")}
function Confirm-SetupNetwork($p){$log.Add('exit')}
function Write-SetupRecord($n,$v){$log.Add("record $n $v")}
function Go{try{Complete-LauncherDesktop 'p'}catch{$log.Add("end $($_.Exception.Message)")}}
'''
END = ["desktop 5", "exit", "exchange", "exit", "record setup.complete 11111111-1111-4111-8111-111111111111/22222222-2222-4222-8222-222222222222"]
SLOW = ["off WS", "disc by restart ws-session-v4.iso", "admit", "desktop 4", "off WS", "disc by restart ws-transfer-v1.iso", "admit"]


class Fast(test_startup.Script):
    def media(self, body, more="$read"):
        rows = {name: hashlib.sha256(name.encode()).hexdigest().upper() for name in ("gateway-base.vhd", "gateway-seed-v7.iso", "ws-noble-base.vhd", "ws-noble-seed.iso")}
        files = ";".join("Put 'media\\%s' '%s'" % (name, name) for name in rows)
        return self.shell(TAKE + MEDIA + files + ";Put 'state\\media.json' '%s'\n" % json.dumps(rows) + body + "\n" + more + "\n")

    def desktop(self, body):
        return [row for row in self.shell(TAKE + DESKTOP + body + "\n$log\n") if not row.startswith("say ")]

    def deploy(self):
        """The lines of Deploy-ClaudeVM.ps1 that decide what is read."""
        text = (HOST.parent/"Deploy-ClaudeVM.ps1").read_text("utf-8-sig")
        head, mark, tail = text.partition(" $used=@(")
        self.assertTrue(mark)
        self.assertLess(text.index("if(Compare-Object $required $currentNames)"), len(head))
        body, mark, tail = (mark + tail).partition(" foreach($name in $used){Assert-SetupMedia $name}\n")
        self.assertTrue(mark)
        self.assertLess(text.index("foreach($name in $used)"), text.index("New-VMSwitch"))
        return "$manifest=[IO.File]::ReadAllText(\"$Root\\state\\media.json\")|ConvertFrom-Json\n" + body + mark

    def test_the_images_are_read_only_while_a_disk_is_to_be_made(self):
        both, small = ["gateway-base.vhd", "gateway-seed-v7.iso", "ws-noble-base.vhd", "ws-noble-seed.iso"], ["gateway-seed-v7.iso", "ws-noble-seed.iso"]
        for before, read in (("", both), ("Built GW;", both[1:]), ("Built WS;", both[:2] + both[3:]), ("Built GW;Built WS;", small),
                             ("Built GW;Built WS;[IO.File]::Delete(\"$Root\\state\\WS.ready\");", both[1:]),  # its disk was cut off half way
                             ("Built GW;Built WS;Put 'state\\WS.ready' $id.GW;", both[1:]),  # the mark of another machine
                             ("Built GW;Built WS;Put 'state\\WS.noble-migration' $id.WS;", both[1:]),  # a new disk comes next
                             ("Built GW;Built WS;[IO.File]::Delete($drives.GW[0].Path);", both[:2] + both[3:]),  # the disk is gone
                             ("Built GW;Built WS;$drives.GW[0].Path=\"$Root\\vm\\GW\\other.vhdx\";Put 'vm\\GW\\other.vhdx' 'x';", both[:2] + both[3:])):
            with self.subTest(before=before):
                self.assertEqual(read, self.media(before + self.deploy()))

    def test_a_changed_file_still_ends_it(self):
        for name, before in (("gateway-base.vhd", ""), ("ws-noble-base.vhd", "Built GW;"), ("gateway-seed-v7.iso", "Built GW;Built WS;"), ("ws-noble-seed.iso", "Built GW;Built WS;")):
            rows = self.media(before + "Put 'media\\%s' 'changed';try{%s}catch{$log.Add($_.Exception.Message)}" % (name, self.deploy()), "$log[-1]")
            self.assertEqual(["Media integrity failed: " + name], rows)

    def test_no_disk_from_an_image_that_was_not_checked(self):
        rows = self.media("New-NobleDisk \"$Root\\vm\\WS\\a.vhdx\";Assert-SetupMedia 'ws-noble-base.vhd'", "$read;$log|Where-Object {$_ -like 'convert*'}")
        self.assertEqual(["ws-noble-base.vhd", "convert ws-noble-base.vhd"], rows)  # read once, before it is used
        rows = self.media("Put 'media\\ws-noble-base.vhd' 'changed';try{New-NobleDisk \"$Root\\vm\\WS\\b.vhdx\"}catch{$log.Add($_.Exception.Message)}", "$log")
        self.assertEqual(["Media integrity failed: ws-noble-base.vhd"], rows)
        for bad in ("'{}'", "'{\"ws-noble-base.vhd\":[\"a\"]}'"):
            rows = self.media("Put 'state\\media.json' %s;try{Assert-SetupMedia 'ws-noble-base.vhd'}catch{$log.Add($_.Exception.Message)}" % bad, "$log")
            self.assertEqual(["Media integrity failed: ws-noble-base.vhd"], rows)
        deploy = (HOST.parent/"Deploy-ClaudeVM.ps1").read_text("utf-8-sig")
        self.assertIn("if($role -eq 'GW'){Assert-SetupMedia 'gateway-base.vhd';Convert-VHD -Path", deploy)
        self.assertEqual(1, deploy.count("Convert-VHD"))

    def test_processors(self):
        rows = self.media("", "foreach($n in 2,4,6,7,8,12,16,64){Get-WorkstationProcessors $n}")
        self.assertEqual("2 2 2 2 4 4 4 4".split(), rows)
        self.assertIn("-ProcessorCount $(if($role -eq 'GW'){2}else{Get-WorkstationProcessors})", (HOST.parent/"Deploy-ClaudeVM.ps1").read_text("utf-8-sig"))

    def test_memory_that_grows_with_the_work(self):
        """Both machines begin small. On a PC with 16 GB, or one of unknown size, the workstation never takes more than 3 GB."""
        rows = self.media("", "foreach($n in 0,8GB,15.7GB,16GB,17GB,32GB){(Get-MachineMemory WS $n).Maximum/1GB};foreach($r in 'GW','WS'){$m=Get-MachineMemory $r 32GB;($m.Minimum,$m.Startup,$m.Maximum,$m.Priority|ForEach-Object{if($_ -gt 100){$_/1MB}else{$_}})-join ' '};(Get-MachineMemory WS).Startup/1MB")
        self.assertEqual(["3", "3", "3", "3", "4", "4", "256 512 1024 80", "1536 2048 4096 50", "2048"], rows)
        self.assertTrue(all(int(n) % 128 == 0 for row in rows[6:8] for n in row.split()[:3]))  # Linux adds memory in steps of 128 MB
        text = (HOST.parent/"Deploy-ClaudeVM.ps1").read_text("utf-8-sig")
        made = text.index("$v=New-VM ")
        self.assertIn("-MemoryStartupBytes $memory.Startup -VHDPath $disk", text[made:])
        dynamic = text.index("Set-VMMemory -VM $v -DynamicMemoryEnabled $true -MinimumBytes $memory.Minimum -StartupBytes $memory.Startup -MaximumBytes $memory.Maximum -Priority $memory.Priority")
        self.assertTrue(made < dynamic < text.index("WriteAllText(\"$Root\\state\\$role.id\"", made))  # a machine that exists already is never changed
        self.assertEqual(1, sum(p.read_text("utf-8-sig").count("Set-VMMemory") for p in HOST.parent.rglob("*.ps1")))

    def test_no_restart_when_the_workstation_is_complete(self):
        self.assertEqual(["ask inspect", "check transfer", "disc ws-transfer-v1.iso with WS Running"] + END, self.desktop("Go"))

    def test_the_old_way_for_every_other_answer(self):
        """An older disc of the first installation, a step that failed in the workstation, or no answer."""
        for answer in ("@{ok=$true;ready=$true}", "@{ok=$true;ready=$true;desktop=$false}", "@{ok=$true;ready=$true;desktop='true'}", "@{ok=$true;ready=$false;desktop=$true}", "'COM1 open, no agent reply'"):
            self.assertEqual(["ask inspect"] + SLOW + END, self.desktop("$answers=%s;Go" % answer), answer)

    def test_the_old_way_when_the_disc_cannot_be_changed(self):
        self.assertEqual(["ask inspect", "check transfer", "disc ws-transfer-v1.iso with WS Running"] + SLOW + END, self.desktop("$swap='busy';Go"))
        self.assertEqual(["ask inspect"] + SLOW + END, self.desktop("$verify=1;Go"))
        for wrong in ("$vms.WS.Generation=1", "$vms.WS.EnhancedSessionTransportType='VMBus'", "$drives.WS[0].Path='C:\\other.vhdx'", "$drives.WS=@($drives.WS[0],[pscustomobject]@{Path='C:\\more.vhdx'})"):
            self.assertEqual(["ask inspect"] + SLOW + END, self.desktop(wrong + ";Go"), wrong)

    def test_a_setup_from_before_goes_on_where_it_was(self):
        for disc, steps in (("ws-session-v4.iso", SLOW[3:]), ("ws-transfer-v1.iso", [])):
            self.assertEqual(steps + END, self.desktop("$disc.Path=\"$Root\\media\\%s\";Go" % disc))
        self.assertEqual("end 未知的工作机部署阶段。", self.desktop("$disc.Path='C:\\x.iso';Go")[-1])


for _name in [n for n in dir(test_startup.Script) if n.startswith("test_")]:
    setattr(Fast, _name, None)  # they run in test_startup.py


if __name__ == "__main__":
    unittest.main()
