"""The launcher of the first setup after a failed check, a silent question of Windows and a changed line.

The functions come out of the shipped files. Windows, forms, rights and machines are stand-ins. Nothing asks for rights here."""
import json
import unittest

import test_startup
from test_startup import HOST

LAUNCHER = (HOST/"SetupLauncher.ps1").read_text("utf-8-sig") if HOST else ""
WORLD = r'''$Root=$args[3];$log=[Collections.Generic.List[string]]::new()
. ([scriptblock]::Create((Take "$($args[0])\LauncherDeployment.ps1" 'Write-SetupRecord','Get-RouteProblem','Get-SetupProblem','Clear-SetupProblem','Use-SetupCandidate','Set-SetupStep')-join"`n"))
. ([scriptblock]::Create((Take "$($args[0])\SetupLauncher.ps1" 'Invoke-FirstSetup','Request-SetupRoute','Get-KnownRoute')-join"`n"))
[void][IO.Directory]::CreateDirectory("$Root\app");[IO.File]::WriteAllText("$Root\app\Operations.ps1",'function ValidName($n){$n -cmatch "^[A-Za-z0-9_-]{1,42}$"};function InvokeDesk($r){$log.Add("save $($r.name)");$bad=if($refuse.Count){$refuse.Dequeue()};if($bad){throw $bad}}')
. ([scriptblock]::Create((Take "$($args[0])\Common.ps1" 'Set-SetupProgress','Test-SetupStop')-join"`n"))
function Write-Host($text,$ForegroundColor){$log.Add("say $text")}
function Write-Stage($text){$log.Add("stage $text")}
function ActiveName{[IO.File]::ReadAllText("$Root\state\active.txt").Trim()}
function ProfileInfo($n){[pscustomobject]@{mode='vpn';socksIPv4='203.0.113.9';socksPort=1080;expectedIPv4='198.51.100.7';vpnGuid='x'}}
function State($name,$text){[IO.File]::WriteAllText("$Root\state\$name",$text)}
function Files{(@([IO.Directory]::GetFiles("$Root\state"))|ForEach-Object{[IO.Path]::GetFileName($_)}|Where-Object{$_ -notlike '*.previous'}|Sort-Object {$_ -cnotlike '*.id'},{$_}) -join ','}
foreach($old in [IO.Directory]::GetFiles("$Root\state")){[IO.File]::Delete($old)}
$answers=[Collections.Queue]::new();$ends=[Collections.Queue]::new();$refuse=[Collections.Queue]::new();$forms=[Collections.Queue]::new()
# One elevated run: what it leaves behind and its exit code. 'none' is a question nobody answers.
function Start-ElevatedSetup($Sid){
 $log.Add("run $Sid step=$([IO.File]::ReadAllText("$Root\state\setup.step"))")
 $end=$ends.Dequeue();if($end -eq 'none'){return $null}
 if([IO.File]::Exists("$Root\state\setup.candidate")){State 'active.txt' ([IO.File]::ReadAllText("$Root\state\setup.candidate"));[IO.File]::Delete("$Root\state\setup.candidate")}
 Clear-SetupProblem
 $kind=Get-RouteProblem $end;if($kind){State 'setup.route-problem' "$kind $(ActiveName)"}
 if($end){[void][IO.Directory]::CreateDirectory("$Root\logs");[IO.File]::WriteAllText("$Root\logs\setup-status.txt",$end)}
 $child=[pscustomobject]@{ExitCode=[int][bool]$end};$child|Add-Member ScriptMethod WaitForExit {$log.Add("wait step=$([IO.File]::ReadAllText("$Root\state\setup.step"))")};$child
}
function Request-SetupChoice($p){$log.Add("choice $p step=$([IO.File]::ReadAllText("$Root\state\setup.step"))");$answers.Dequeue()}
# Stands for the methods of the windows: forms holds what the user sends, or nothing for a closed window.
function Get-SetupPart($class,$method){
 $part=[pscustomobject]@{name=$method}
 $part|Add-Member ScriptMethod Invoke {param($none,$values) $log.Add("$($this.name) $($values -join ' | ')");if($this.name -eq 'SetupRequest'){return $forms.Dequeue()}}
 $part
}
function Line($n){@{op='create';name=$n;profile=@{mode='vpn'}}|ConvertTo-Json -Compress}
function Go{try{$log.Add("end $(Invoke-FirstSetup 'S-1' $true)")}catch{$log.Add("end $($_.Exception.Message.Split('。')[0])")}}
'''
KNOWN = '{"mode":"vpn","address":"203.0.113.9","port":"1080","expected":"198.51.100.7"}'
SLOW = "Gate denied. Guest operation failed: GW/probe (guest refused: DNS Unbound timeout)"


class Steps(test_startup.Script):
    def world(self, body, more="$log"):
        return self.shell(WORLD + body + "\n" + more + "\n")

    def test_a_timeout_keeps_the_line(self):
        """Seen on a real PC: one slow check, and the whole form had to be filled in again."""
        rows = self.world("State 'active.txt' 'line';$ends.Enqueue('%s');$ends.Enqueue('');$answers.Enqueue('retry');Go" % SLOW, "$log;Files;ActiveName")
        self.assertEqual(["run S-1 step=uac", "wait step=work", "choice network step=choice", "run S-1 step=uac", "wait step=work", "end 0", "active.txt,setup.step", "line"],
                         [r for r in rows if not r.startswith("say ")])
        self.assertIn("say " + SLOW, rows)
        self.assertFalse(any("SetupRequest" in row for row in rows))

    def test_the_same_question_after_a_new_start(self):
        for kind, message in (("network", SLOW), ("vpn", "wizard-vpn-unavailable"), ("exit", "Gate denied. Guest operation failed: GW/probe (guest refused: observed IPv4 differs from selected profile)")):
            body = "State 'active.txt' 'line';$ends.Enqueue('%s');$answers.Enqueue('');Go;$log.Add('again');$answers.Enqueue('retry');$ends.Enqueue('');Go" % message
            rows = [r for r in self.world(body, "$log;Files") if not r.startswith("say ")]
            self.assertEqual(["choice %s step=choice" % kind, "end 2", "again", "choice %s step=choice" % kind, "run S-1 step=uac", "wait step=work", "end 0", "active.txt,setup.step"], rows[2:], kind)
        # Left behind by 1.4.1, which threw the form at the user in this case.
        rows = self.world("State 'active.txt' 'line';State 'setup.route-retry' 'line';$answers.Enqueue('retry');$ends.Enqueue('');Go", "$log;Files")
        self.assertIn("choice network step=choice", rows)
        self.assertEqual(["end 0", "active.txt,setup.step"], rows[-2:])
        # A mark of another line says nothing about this one.
        rows = self.world("State 'active.txt' 'line';State 'setup.route-problem' 'exit old';$ends.Enqueue('');Go")
        self.assertFalse(any(row.startswith("choice") for row in rows))

    def test_changing_the_line(self):
        rows = self.world("State 'active.txt' 'line';State 'setup.route-problem' 'exit line';$answers.Enqueue('change');$forms.Enqueue((Line 'fresh'));$ends.Enqueue('');Go", "$log;ActiveName;Files")
        rows = [r for r in rows if not r.startswith("say ")]
        self.assertEqual(["choice exit step=choice", "SetupRequest  | " + KNOWN, "save fresh", "Forget False", "run S-1 step=uac", "wait step=work", "end 0", "fresh", "active.txt,setup.step"], rows)

    def test_a_refused_form_comes_back_with_its_reason(self):
        rows = self.world("foreach($x in 'wizard-vpn-unavailable','lock-busy','wizard-fields'){$refuse.Enqueue($x)};foreach($i in 1..4){$forms.Enqueue((Line \"r$i\"))};$ends.Enqueue('');Go")
        shown = [r for r in rows if r.startswith("SetupRequest")]
        self.assertEqual("SetupRequest  | ", shown[0])
        for row, words in zip(shown[1:], ("VPN 网卡", "另一个 ClaudeVM 窗口", "认证资料")):
            self.assertTrue(row.startswith("SetupRequest 线路还没有保存") and words in row, row)
        self.assertEqual((4, 1, "end 0"), (len(shown), rows.count("Forget False"), rows[-1]))
        rows = self.world("$refuse.Enqueue('wizard-fields');$forms.Enqueue((Line 'r1'));$forms.Enqueue($null);Go", "$log;Files")
        self.assertEqual(["end 2", "setup.step"], rows[-2:])

    def test_other_faults_ask_nothing(self):
        for message in ("WS cvm-apps failed at FAILED-ws-apt-line-61-rc-100", "Media integrity failed: x", "Running GW uplink ACL differs from the selected profile; WS admission refused"):
            rows = self.world("State 'active.txt' 'line';$ends.Enqueue('%s');Go" % message, "$log;Files")
            self.assertFalse(any(row.startswith("choice") for row in rows), message)
            self.assertIn("say " + message, rows)
            self.assertTrue(rows[-2].startswith("end 部署尚未完成") and rows[-1] == "active.txt,setup.step", rows)

    def test_with_a_window(self):
        """The window asks, not the scripts: every run ends with a number, and the answer comes with the next start."""
        start = "$Window=7;State 'active.txt' 'line';function Win($a){try{$log.Add(\"end $(Invoke-FirstSetup 'S-1' $true $a)\")}catch{$log.Add('threw')}};"
        rows = self.world(start + "$ends.Enqueue('%s');Win '';$ends.Enqueue('');Win 'retry'" % SLOW, "$log;Files")
        self.assertEqual(["run S-1 step=uac", "wait step=work", "end 1", "run S-1 step=uac", "wait step=work", "end 0", "active.txt,setup.step"], [r for r in rows if not r.startswith("say ")])
        rows = self.world(start + "$ends.Enqueue('Media integrity failed: x');Win '';$ends.Enqueue('none');Win 'retry'")
        self.assertEqual(["end 1", "end 4"], [r for r in rows if r.startswith("end") or r == "threw"])
        # A line that was typed but never tried may be changed as well.
        for more in ("", "State 'setup.candidate' 'typed';"):
            rows = self.world(start + more + "$forms.Enqueue((Line 'fresh'));$ends.Enqueue('');Win 'change'", "$log;ActiveName")
            self.assertEqual(["SetupRequest  | " + KNOWN, "save fresh", "Forget False", "run S-1 step=uac", "wait step=work", "end 0", "fresh"], [r for r in rows if not r.startswith("say ")])
        rows = self.world(start + "$forms.Enqueue($null);Win 'change'", "$log;ActiveName")
        self.assertEqual(["end 2", "line"], rows[-2:])

    def test_every_failure_in_the_console_asks_again(self):
        """The answer to the first question must not count for the second one."""
        rows = self.world("State 'active.txt' 'line';$ends.Enqueue('%s');$answers.Enqueue('change');$forms.Enqueue((Line 'fresh'));$ends.Enqueue('%s');$answers.Enqueue('retry');$ends.Enqueue('');Go" % (SLOW, SLOW))
        self.assertEqual(2, len([r for r in rows if r.startswith("choice network")]))
        self.assertEqual((1, "end 0"), (len([r for r in rows if r.startswith("SetupRequest")]), rows[-1]))

    def test_progress_and_the_wish_to_stop(self):
        body = r"""$Root=$args[3];$env:CVM_SETUP_WINDOW='{0}'
. ([scriptblock]::Create((Take "$($args[0])\Common.ps1" 'Set-SetupProgress','Test-SetupStop')-join"`n"))
$file="$Root\state\setup.progress";[IO.File]::Delete($file);[IO.File]::WriteAllText("$Root\state\setup.stop",'1')
Set-SetupProgress 4 '正在下载 42%' '第 75 个' .4236;if([IO.File]::Exists($file)){{[IO.File]::ReadAllText($file)}}else{{'none'}}
try{{Test-SetupStop;'goes on'}}catch{{$_.Exception.Message}};[IO.File]::Delete("$Root\state\setup.stop");Test-SetupStop;'end'
"""
        rows = self.shell(body.format(1))
        self.assertEqual(dict(step=4, text="正在下载 42%", detail="第 75 个", part=.424), json.loads(rows[0]))
        self.assertEqual(["setup-stopped", "end"], rows[1:])
        self.assertEqual(["none", "goes on", "end"], self.shell(body.format(0)))  # every day nobody writes and nobody stops

    def test_a_question_nobody_answers_ends(self):
        rows = self.world("State 'active.txt' 'line';$ends.Enqueue('none');Go")
        self.assertEqual("end 2", rows[-1])
        self.assertIn("一直没有等到确认", rows[-2])

    def test_what_kind_of_fault_it_is(self):
        """With the words the other files really use."""
        said = {"exit": ["Gate: exit differs from selected profile", "Workstation IPv4 differs from selected profile", "guest refused: observed IPv4 differs from selected profile"],
                "vpn": ["wizard-vpn-unavailable"],
                "network": ["HTTPS exit observation unavailable from WS", "wizard-relay-start", "forwarding lease closed; rearm required", "forwarding guard could not verify the uplink", SLOW],
                "": ["Running GW uplink ACL differs from the selected profile; WS admission refused", "wizard-relay-firewall", "VM identity or storage mismatch", "WS installer timeout at ws-apt. See /var/log/cvm-ws-install.log in WS."]}
        source = "".join(f.read_text("utf-8-sig") for folder in (HOST, HOST.parent/"gateway") for f in folder.iterdir() if f.suffix in (".ps1", ".py"))
        for kind, lines in said.items():
            for line in lines:
                if line not in (SLOW, said[""][-1]):
                    self.assertIn(line.replace("guest refused: ", ""), source, "nobody says this any more")
                self.assertEqual(["=" + kind], self.world("'='+(Get-RouteProblem '%s')" % line, ""), line)

    def test_a_new_line_shuts_the_machines_down_first(self):
        machines = '''$vms=@{GW=[pscustomobject]@{State='%s'};WS=[pscustomobject]@{State='%s'}};State 'GW.id' '1';State 'WS.id' '2';State 'active.txt' 'old';State 'setup.candidate' 'fresh';State 'setup.route-problem' 'exit old'
function ScopedVM($r){$vms[$r]};function Set-ProjectVMPower($r,$from){$log.Add("off $r active=$(ActiveName)");if($stuck -eq $r){throw 'vm-state transition incomplete'};$vms[$r].State='Off'}
$stuck='%s';try{Use-SetupCandidate;$log.Add('done')}catch{$log.Add("failed $($_.Exception.Message)")}'''
        after = "$log;ActiveName;Files"
        rows = [r for r in self.world(machines % ("Running", "Running", ""), after) if not r.startswith("stage ")]
        self.assertEqual(["off WS active=old", "off GW active=old", "done", "fresh", "GW.id,WS.id,active.txt"], rows)
        self.assertEqual(["done", "fresh", "GW.id,WS.id,active.txt"], self.world(machines % ("Off", "Off", ""), after))
        for ws, stuck in (("Running", "WS"), ("Saved", ""), ("Running", "GW")):
            rows = self.world(machines % ("Running", ws, stuck), after)
            self.assertEqual(["old", "GW.id,WS.id,active.txt,setup.candidate,setup.route-problem"], rows[-2:], "an unfinished change must not count")
            self.assertTrue(rows[-3].startswith("failed ") and ("off GW active=old" in rows) == (stuck == "GW"), rows)

    def test_the_elevated_part_is_started_with_the_right_words(self):
        """The real function and the real window class, only without the request for rights."""
        stage = self.stage()[0]
        exe = next(stage.glob("*HyperV/app/ClaudeVM.exe"))
        text = LAUNCHER.split("function Start-ElevatedSetup", 1)[1].split("\n}\n", 1)[0]
        self.assertEqual(1, text.count("$start.Verb='runas'"))
        (self.root/"host/SetupLauncher.ps1").write_text('param([switch]$Elevated,[string]$CallerSid,[int]$Launcher)\n[IO.File]::WriteAllText("$PSScriptRoot\\seen.txt","$Elevated $CallerSid $Launcher");exit 7\n', "utf-8-sig")
        rows = self.shell('''$Root=$args[3]
function Get-SetupPart($class,$method){[Reflection.Assembly]::LoadFrom('%s').GetType("ClaudeVM.$class",$true).GetMethod($method,[Reflection.BindingFlags]'Static,NonPublic')}
function Start-ElevatedSetup%s
}
$child=Start-ElevatedSetup 'S-1-5-21';$child.WaitForExit();"$($child.ExitCode) $PID"
''' % (exe, text.replace("$start.Verb='runas'", "$start.WindowStyle='Hidden'")))
        code, pid = rows[-1].split()
        self.assertEqual("7", code)
        self.assertEqual("True S-1-5-21 " + pid, (self.root/"host/seen.txt").read_text("utf-8"))

    def test_the_windows_have_what_the_launcher_calls(self):
        exe = next(self.stage()[0].glob("*HyperV/app/ClaudeVM.exe"))
        rows = self.shell('$Root="%s"\n. ([scriptblock]::Create((Take "$($args[0])\\SetupLauncher.ps1" \'Get-SetupPart\')-join"`n"))\n' % exe.parent.parent + "".join(
            "\"$((Get-SetupPart %s %s).GetParameters().ParameterType.Name -join ',')\"\n" % pair for pair in (("NetworkForm", "SetupRequest"), ("NetworkForm", "SetupChoice"), ("NetworkForm", "Forget"), ("SetupConsole", "Ask"), ("SetupConsole", "Calm"), ("SetupConsole", "Front"))))
        self.assertEqual(["String,String", "String", "Boolean", "ProcessStartInfo,Int32,Int32,Int32", "", ""], rows)

    def test_the_console_stays_calm(self):
        """In a real console of its own: Windows switches marking on, the setup switches it off, a program in between does not undo it."""
        exe = next(self.stage()[0].glob("*HyperV/app/ClaudeVM.exe"))
        (self.root/"mode.py").write_text('import ctypes,sys\nk=ctypes.WinDLL("kernel32");k.CreateFileW.restype=ctypes.c_void_p\nh=ctypes.c_void_p(k.CreateFileW("CONIN$",0xC0000000,3,None,3,0,None));m=ctypes.c_uint()\n'
                                         'assert k.GetConsoleMode(h,ctypes.byref(m))\nif len(sys.argv)>1:assert k.SetConsoleMode(h,m.value|0xC0)\nprint(bool(m.value&0x40))\n', "utf-8")
        rows = self.shell('''$Root='%s';$py=$args[2];$file="$($args[3])\\mode.py"
. ([scriptblock]::Create((Take "$($args[0])\\SetupLauncher.ps1" 'Get-SetupPart')-join"`n"))
$null=& $py $file on;& $py $file;"calm $((Get-SetupPart SetupConsole Calm).Invoke($null,[object[]]@()))";& $py $file;& $py $file
''' % exe.parent.parent)
        self.assertEqual(["True", "calm True", "False", "False"], rows)

    def test_the_way_through_the_launcher(self):
        for words in ("Use-SetupCandidate\n    Clear-SetupProblem\n", "Write-SetupRecord 'setup.route-problem' \"$kind $(ActiveName)\"", "Get-SetupPart SetupConsole Calm", "$cause.NativeErrorCode -eq 1223"):
            self.assertEqual(1, LAUNCHER.count(words), words)
        for old in ("setup.route-retry", "MessageBox", "Start-Process -FilePath $shell"):
            self.assertNotIn(old, LAUNCHER)
        self.assertLess(LAUNCHER.index("SetupConsole Calm"), LAUNCHER.index("  Admin\n"))
        self.assertLess(LAUNCHER.index("-ne 'powershell'){exit 2}"), LAUNCHER.index("LockProject"))
        json.loads(KNOWN)


for _name in [n for n in dir(test_startup.Script) if n.startswith("test_")]:
    setattr(Steps, _name, None)  # they run in test_startup.py


if __name__ == "__main__":
    unittest.main()
