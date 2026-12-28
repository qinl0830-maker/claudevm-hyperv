"""The first setup on a line that drops: what is repeated, how often, and that nothing leaves the workstation in between.

The functions come out of the shipped PowerShell files. Machines, switches, the gateway and the clock are stand-ins, so an hour
of installing takes a second here. No virtual machine, switch or firewall rule is read or changed."""
import unittest

import test_startup
from test_startup import HOST, OPEN

LEASE = "guest refused: forwarding lease closed; rearm required"
WORLD = r'''$Root='fixture';$GW='g';$WS='w';$Inside='inside';$Outside='uplink'
. ([scriptblock]::Create((Take "$($args[0])\WorkstationBootstrap.ps1" 'Start-WorkstationDeployment','Test-RearmReason','Open-SetupNetwork','Confirm-SetupNetwork','Get-StockText','Get-AppsProgress','Wait-WorkstationApps','Restore-RunningDesktopNetwork','Disconnect-DesktopUplink','Test-DesktopLease','Confirm-DesktopNetwork')-join"`n"))
. ([scriptblock]::Create((Take "$($args[0])\Common.ps1" 'LaunchChecked','ProbeGate','Set-SetupProgress','Test-SetupStop')-join"`n"))
$now=[datetime]'2026-01-01';$log=[Collections.Generic.List[string]]::new();$said=''
function Get-Date{$script:now}
function Start-Sleep($Seconds){$script:now=$script:now.AddSeconds($Seconds);if($Seconds -ne 5){$log.Add("wait $Seconds uplink=$($wan.SwitchName)")}}
function Write-Stage($text){$script:said+="$text`n"}
function ActiveName{'line'}
function AssertTopology([switch]$DetachedWorkstation){if([bool]$DetachedWorkstation -eq [bool]$lan.SwitchName){throw 'topology'}}
$vms=@{GW=[pscustomobject]@{Id='GW';State='Running'};WS=[pscustomobject]@{Id='WS';State='Running'}}
function ScopedVM($role){$vms[$role]}
$wan=[pscustomobject]@{Name='WAN';SwitchName='uplink'};$lan=[pscustomobject]@{Name='LAN';SwitchName='inside'}
function Get-VMNetworkAdapter{[CmdletBinding()]param($VM,$Name) if("$($VM.Id)/$Name" -eq 'GW/WAN'){$wan}elseif("$($VM.Id)/$Name" -eq 'WS/LAN'){$lan}else{throw 'adapter'}}
function Disconnect-VMNetworkAdapter{[CmdletBinding()]param($VMNetworkAdapter) $VMNetworkAdapter.SwitchName='';$log.Add("cut $($VMNetworkAdapter.Name)")}
function Connect-VMNetworkAdapter{[CmdletBinding()]param($VMNetworkAdapter,$SwitchName) $VMNetworkAdapter.SwitchName=$SwitchName;$log.Add("join $($VMNetworkAdapter.Name)")}
$p=[pscustomobject]@{mode='subscription';expectedIPv4='198.51.100.7';firstHopIPv4='172.29.251.1';firstHopPort=18445;socksIPv4='203.0.113.9'}
$rules=@([pscustomobject]@{Direction='Outbound';Action='Allow';Weight=100;RemoteIPAddress='172.29.251.1/32';RemotePort='18445';Protocol='UDP'},
 [pscustomobject]@{Direction='Outbound';Action='Deny';Weight=10;RemoteIPAddress='0.0.0.0/0'},[pscustomobject]@{Direction='Outbound';Action='Deny';Weight=11;RemoteIPAddress='::/0'})
function Get-VMNetworkAdapterExtendedAcl{[CmdletBinding()]param($VMNetworkAdapter) $rules}
function Start-VM{[CmdletBinding()]param($VM) $VM.State='Running';$log.Add("start $($VM.Id)")}
$lease=$true;$quietGate=0;$probeBad='';$gates=[Collections.Queue]::new();$public=[Collections.Queue]::new();$steps=[Collections.Queue]::new();$rest='ws-ready ready'
function OpenGate($Name,[switch]$DetachedWorkstation){
 $log.Add("gate uplink=$($wan.SwitchName) ws=$($vms.WS.State) lan=$($lan.SwitchName)")
 $bad=if($gates.Count){$gates.Dequeue()};if($bad){throw $bad}
 $wan.SwitchName='uplink';$script:lease=$true
}
function CallGuest($Role,$Op,$ArgList){
 switch("$Role/$Op"){
  'GW/fault-status' {if($quietGate -gt 0){$script:quietGate--;throw 'Guest operation failed: GW/fault-status (COM1 open, no agent reply)'}
   return [pscustomobject]@{ok=$true;guard=$(if($lease){'active'}else{'failed'});proxy='active';carrier=$true;tun=$true;lease=[bool]$lease}}
  'GW/probe' {if(!$lease){throw 'Guest operation failed: GW/probe (guest refused: forwarding lease closed; rearm required)'};if($probeBad){throw "Guest operation failed: GW/probe ($probeBad)"}
   return [pscustomobject]@{ok=$true;ready=$true;firewall=$true;forwardingLease=$true;dns=$true;ipv6Blocked=$true;ipv4='198.51.100.7'}}
  'WS/public' {return [pscustomobject]@{ok=$true;ipv4=$(if($public.Count){$public.Dequeue()}else{'198.51.100.7'})}}
  'WS/resume-apps' {$log.Add('resume');return}
  'WS/inspect' {
   $x=if($steps.Count){$steps.Dequeue()}else{$rest}
   if($x.StartsWith('!')){throw "Guest operation failed: WS/inspect ($($x.Substring(1)))"}
   if($x.StartsWith('drop ')){$script:lease=$false;$x=$x.Substring(5)}
   $w=$x.Split(' ');$row=[ordered]@{stage=$w[0];state=$w[1];ready=($w[1] -eq 'ready');unit='cvm-apps'}
   if($w.Count -gt 2){$row.progress=$w[2]|ConvertFrom-Json};if($w.Count -gt 3){$row.stock=$w[3]|ConvertFrom-Json};return [pscustomobject]$row
  }
 }
 throw "unexpected $Role/$Op"
}
function Try-It([scriptblock]$what){try{. $what|Out-Null;$log.Add("done uplink=$($wan.SwitchName) lan=$($lan.SwitchName)")}catch{$log.Add("failed uplink=$($wan.SwitchName) lan=$($lan.SwitchName): $($_.Exception.Message)")}}
'''
AGAIN = ["cut WAN", "cut LAN", "gate uplink= ws=Running lan=", "join LAN"]  # a running workstation is taken off the inner switch first
GOOD = "done uplink=uplink lan=inside"


class Setup(test_startup.Script):
    def world(self, body, more="$log"):
        return self.shell(WORLD + body + "\n" + more + "\n")

    def test_a_closed_lease_is_admitted_again(self):
        """Seen on a real PC: the gateway ran, its lease had ended, and every further start of the setup ended at once."""
        self.assertEqual(AGAIN + [GOOD], self.world("$lease=$false;Try-It {Start-WorkstationDeployment $p -Setup}"))
        off = ["cut WAN", "gate uplink= ws=Off lan=inside", "start WS", GOOD]
        for who in ("Setup", "DesktopRecheck"):
            self.assertEqual(off, self.world("$lease=$false;$vms.WS.State='Off';Try-It {Start-WorkstationDeployment $p -%s}" % who), who)
        # Whoever is neither the first setup nor the window gets the refusal as before.
        rows = self.world("$lease=$false;$vms.WS.State='Off';Try-It {Start-WorkstationDeployment $p}")
        self.assertEqual(1, len(rows))
        self.assertIn(LEASE, rows[0])

    def test_a_good_gateway_is_only_checked(self):
        self.assertEqual([GOOD], self.world("Try-It {Start-WorkstationDeployment $p -Setup}"))
        self.assertEqual(["start WS", GOOD], self.world("$vms.WS.State='Off';Try-It {Start-WorkstationDeployment $p -Setup}"))

    def test_a_wrong_exit_or_rule_is_never_tried_again(self):
        for state in ("Running", "Off"):
            for bad in ("guest refused: observed IPv4 differs from selected profile",):
                rows = self.world("$vms.WS.State='%s';$probeBad='%s';Try-It {Open-SetupNetwork $p}" % (state, bad))
                self.assertEqual("cut WAN", rows[0])
                self.assertEqual(2, len(rows), rows)
                self.assertTrue(rows[1].startswith("failed uplink= lan=inside: ") and bad in rows[1], rows)
            for change in ("$rules=$rules[0..1]", "$rules[0].RemotePort='443'", "$rules+=$rules[0]"):
                rows = self.world("$vms.WS.State='%s';%s;Try-It {Open-SetupNetwork $p}" % (state, change))
                self.assertEqual("cut WAN", rows[0], change)
                self.assertTrue(len(rows) == 2 and rows[1].startswith("failed uplink= lan=inside: Running GW uplink ACL differs"), rows)
        rows = self.world("$wan.SwitchName='';$vms.WS.State='Off';$gates.Enqueue('Guest operation failed: GW/probe (guest refused: observed IPv4 differs from selected profile)');Try-It {Open-SetupNetwork $p}")
        self.assertEqual(1, sum(row.startswith("gate ") for row in rows))
        self.assertIn("differs from selected profile", rows[-1])

    def test_the_line_gets_four_chances_and_stays_cut_in_between(self):
        late = "Gate denied. Guest operation failed: GW/probe (guest refused: DNS Unbound timeout)"
        for bad, words in ((late, "没有通过校验"), ("wizard-vpn-unavailable", "没有检测到 VPN")):
            for state, lan in (("Running", ""), ("Off", "inside")):
                body = "$wan.SwitchName='';$vms.WS.State='%s';foreach($i in 1..%d){$gates.Enqueue('%s')};Try-It {Open-SetupNetwork $p}"
                rows = self.world(body % (state, 2, bad), "$log;$said")
                gate = "gate uplink= ws=%s lan=%s" % (state, lan)
                self.assertEqual([gate, "wait 15 uplink=", gate, "wait 30 uplink=", gate], [r for r in rows if r.startswith(("gate", "wait"))])
                self.assertIn(GOOD, rows)
                self.assertEqual(2, sum(words in row for row in rows))
                rows = self.world(body % (state, 9, bad))
                self.assertEqual(4, rows.count(gate))
                self.assertEqual("failed uplink= lan=inside: " + bad, rows[-1])
                self.assertNotIn("start WS", rows)

    def test_which_reasons_may_be_repeated(self):
        yes = ("Guest operation failed: GW/probe (%s)" % LEASE, "Gate denied. Guest operation failed: GW/probe (guest refused: DNS Unbound SERVFAIL)",
               "Guest operation failed: GW/probe (guest refused: HTTPS exit observation failed at api.ipify.org (curl 28))", "HTTPS exit observation unavailable from WS",
               "Guest operation failed: GW/probe (guest refused: forwarding guard could not verify the uplink)", "Guest operation failed: GW/arm (COM1 startup handshake timeout)")
        no = ("Workstation IPv4 differs from selected profile", "Guest operation failed: GW/probe (guest refused: observed IPv4 differs from selected profile)", "Gate: exit differs from selected profile",
              "Gate: egress, IPv6, firewall or DNS mismatch", "Running GW uplink ACL differs from the selected profile; WS admission refused", "Workstation isolation mismatch", "VM identity or storage mismatch",
              "wizard-relay-firewall", "wizard-vpn-unavailable", "Guest operation failed: GW/probe (guest refused: IPv6 unexpectedly reachable)", "Guest operation failed: GW/probe (guest refused: default route outside tunnel)")
        rows = self.world("".join("[string](Test-RearmReason '%s')\n" % text for text in yes + no))
        self.assertEqual(["True"]*len(yes) + ["False"]*len(no), rows)
        # The words above are the ones the gateway really uses.
        control = (HOST.parent/"gateway/control.py").read_text("utf-8")
        for words in ("forwarding lease closed; rearm required", "forwarding guard could not verify the uplink", "HTTPS exit observation failed at ", "observed IPv4 differs from selected profile", "IPv6 unexpectedly reachable"):
            self.assertIn(words, control)

    def test_an_hour_of_installing_with_trouble(self):
        """Seen on a real PC: one lost lease or one silent serial line ended the whole installation."""
        steps = ["ws-apt activating"]*3 + ["!COM1 open, no agent reply"]*4 + ["drop ws-desktop activating"] + ["ws-desktop activating"]*8 + \
                ["drop FAILED-ws-input-line-68-rc-100 failed", "ws-input activating", "ws-ready ready"]
        rows = self.world("foreach($x in %s){$steps.Enqueue($x)};Try-It {Wait-WorkstationApps $p -Resign}" % ",".join("'%s'" % s for s in steps), "$log;$said")
        done = rows.index(GOOD)
        self.assertEqual(["cut WAN"] + AGAIN[1:] + ["cut WAN"] + AGAIN[1:] + ["resume", GOOD], rows[:done + 1])
        said = "\n".join(rows[done + 1:])
        self.assertEqual(1, said.count("暂时没有回答"), said)
        self.assertEqual(2, said.count("安装途中线路断开"), said)
        self.assertIn("安装停在 FAILED-ws-input-line-68-rc-100，正在从这一步继续（第 1 次", said)

    def test_the_installation_ends_after_a_limited_number_of_tries(self):
        rows = self.world("$rest='FAILED-ws-apt-line-61-rc-100 failed';Try-It {Wait-WorkstationApps $p -Resign}")
        self.assertEqual((["resume"]*3, True), (rows[:3], "cvm-apps failed at FAILED-ws-apt-line-61-rc-100" in rows[3]), rows)
        rows = self.world("$began=$now;$rest='!COM1 open, no agent reply';Try-It {Wait-WorkstationApps $p -Resign};$log.Add(\"minutes=$([int]($now-$began).TotalMinutes)\")")
        self.assertTrue("COM1 open" in rows[0] and rows[1] == "minutes=5", rows)
        rows = self.world("$rest='drop ws-desktop activating';Try-It {Wait-WorkstationApps $p -Resign}")
        self.assertEqual(5, sum(row.startswith("gate ") for row in rows))
        self.assertIn("Gate denied. forwarding lease closed; rearm required", rows[-1])
        rows = self.world("$began=$now;$rest='ws-desktop activating';Try-It {Wait-WorkstationApps $p -Resign};$log.Add(\"minutes=$([int]($now-$began).TotalMinutes)\")")
        self.assertTrue("WS installer timeout at ws-desktop" in rows[0] and rows[1] == "minutes=90", rows)

    def test_a_gateway_that_is_only_busy_is_left_alone(self):
        rows = self.world("$quietGate=2;$rest='ws-desktop activating';foreach($i in 1..30){$steps.Enqueue('ws-desktop activating')};$steps.Enqueue('ws-ready ready');Try-It {Wait-WorkstationApps $p -Resign}")
        self.assertEqual([GOOD], rows)
        rows = self.world("$quietGate=3;foreach($i in 1..30){$steps.Enqueue('ws-desktop activating')};Try-It {Wait-WorkstationApps $p -Resign}")
        self.assertEqual(1, sum(row.startswith("gate ") for row in rows))

    def test_the_packages_say_how_far_they_are(self):
        load = '{"kind":"download","percent":%d,"item":%d,"total":180}'
        rows = [("ws-apt", ""), ("ws-apt", '{"kind":"download","percent":40}'), ("ws-desktop", ""), ("ws-desktop", load % (0, 1)), ("ws-desktop", load % (42, 75)), ("ws-desktop", load % (100, 180)),
                ("ws-desktop", '{"kind":"install","percent":3}'), ("ws-desktop", '{"kind":"install","percent":100}'), ("ws-input", ""), ("ws-input", load % (50, 90)), ("ws-input", '{"kind":"install","percent":50}'),
                ("ws-claude", ""), ("ws-claude", load % (10, 2)), ("ws-claude", '{"kind":"install","percent":90}'), ("ws-session", '{"kind":"install","percent":90}'), ("ws-ready", "")]
        ask = "function Ask($s,$j){$q=Get-AppsProgress ([pscustomobject]@{stage=$s;progress=$(if($j){$j|ConvertFrom-Json})});\"$($q.text)|$([Math]::Round($q.part,3).ToString([Globalization.CultureInfo]::InvariantCulture))|$($q.detail)\"}\n"
        said = [row.split("|") for row in self.world(ask + "$out=@(" + ";".join("Ask '%s' '%s'" % row for row in rows) + ")", "$out")]
        self.assertEqual(["正在读取软件清单。", "正在读取软件清单 40%", "正在准备桌面组件。", "正在下载桌面组件 0%（第 1 个，共 180 个）", "正在下载桌面组件 42%（第 75 个，共 180 个）", "正在下载桌面组件 100%（第 180 个，共 180 个）",
                          "正在安装桌面组件 3%", "正在安装桌面组件 100%", "正在准备中文输入法和浏览器。", "正在下载中文输入法和浏览器 50%（第 90 个，共 180 个）", "正在安装并配置中文输入法和浏览器 50%",
                          "正在准备 Claude 需要的组件。", "正在下载 Claude 需要的组件 10%（第 2 个，共 180 个）", "正在安装 Claude 和它的组件 90%", "正在配置桌面登录和文件夹。", "软件已经全部装好。"], [row[0] for row in said])
        parts = [float(row[1]) for row in said]
        self.assertEqual((sorted(parts), 0, 1), (parts, parts[0], parts[-1]))  # the bar never goes back
        self.assertIn("固定出口", said[4][2])
        self.assertNotIn("下载，", said[6][2])
        # Numbers that make no sense are not shown. The installation goes on without them.
        for bad in ('{"kind":"download","percent":101}', '{"kind":"download","percent":-1}', '{"kind":"download","percent":"42"}', '{"kind":"download","percent":4.5}', '{"kind":"<b>","percent":4}', '{"percent":4}', '[1,2]', '"x"'):
            self.assertEqual(["正在准备桌面组件。"], [row.split("|")[0] for row in self.world(ask + "$out=Ask 'ws-desktop' '%s'" % bad, "$out")], bad)
        for bad in ('"item":0,"total":5', '"item":6,"total":5', '"item":"1","total":5', '"item":1'):
            self.assertEqual(["正在下载桌面组件 4%"], [row.split("|")[0] for row in self.world(ask + "$out=Ask 'ws-desktop' '{\"kind\":\"download\",\"percent\":4,%s}'" % bad, "$out")], bad)

    def test_the_packages_of_the_disc(self):
        """How many of them could be used: once in the log, and below the progress. Without them, or with odd numbers, nothing changes."""
        ask = "function Ask($k,$j){$q=Get-AppsProgress ([pscustomobject]@{stage='ws-desktop';progress=$(if($j){$j|ConvertFrom-Json});stock=$(if($k){$k|ConvertFrom-Json})});$q.detail}\n"
        load = '{"kind":"download","percent":4}'
        plain = "全部经过你的固定出口下载，快慢取决于线路。"
        some = "自带的 430 个软件包有 428 个可直接使用，其余经过你的固定出口下载。"
        for stock, text in (('{"ready":430,"of":430}', "安装包自带的 430 个软件包都已核对，直接使用。"), ('{"ready":428,"of":430}', some), ('{"ready":0,"of":430}', some.replace("428", "0")),
                            ("", plain), ('{"ready":431,"of":430}', plain), ('{"ready":0,"of":0}', plain), ('{"ready":-1,"of":4}', plain), ('{"ready":"4","of":4}', plain), ('{"of":4}', plain), ('"<b>"', plain)):
            self.assertEqual([text] * 2, self.world(ask + "$out=@((Ask '%s' '%s'),(Ask '%s' ''))" % (stock, load, stock), "$out"), stock)
        steps = ["ws-apt activating", *["ws-desktop activating " + load + ' {"ready":428,"of":430}'] * 9, "ws-ready ready"]
        rows = self.world("foreach($x in %s){$steps.Enqueue($x)};Try-It {Wait-WorkstationApps $p -Resign}" % ",".join("'%s'" % s for s in steps), "$log;$said")
        self.assertEqual((GOOD, 1), (rows[0], rows.count(some)), rows)

    def test_the_log_shows_it_too(self):
        steps = ["ws-desktop activating {\"kind\":\"download\",\"percent\":%d,\"item\":%d,\"total\":180}" % (n, n + 1) for n in range(1, 15)]
        rows = self.world("$env:CVM_SETUP_WINDOW='1';$Root=$args[3];[void][IO.Directory]::CreateDirectory(\"$Root\\state\");foreach($x in %s){$steps.Enqueue($x)};Try-It {Wait-WorkstationApps $p -Resign}" % ",".join("'%s'" % s for s in steps), "$log;$said")
        self.assertEqual(GOOD, rows[0])
        self.assertEqual(["正在下载桌面组件 1%（第 2 个，共 180 个），已用 0 分钟（ws-desktop）", "正在下载桌面组件 7%（第 8 个，共 180 个），已用 0 分钟（ws-desktop）", "正在下载桌面组件 13%（第 14 个，共 180 个），已用 1 分钟（ws-desktop）", "软件已经全部装好，已用 1 分钟（ws-ready）"], [r for r in rows[1:] if r])

    def test_the_window_can_ask_to_stop(self):
        """It ends between two steps. While the line is tried again the uplink is cut, and nothing starts it after that."""
        start = "$env:CVM_SETUP_WINDOW='1';$Root=$args[3];[void][IO.Directory]::CreateDirectory(\"$Root\\state\");$stop=\"$Root\\state\\setup.stop\";[IO.File]::Delete($stop);"
        wish = "function Start-Sleep($Seconds){[IO.File]::WriteAllText($stop,'1')};"
        rows = self.world(start + wish + "$lease=$false;$gates.Enqueue('Guest operation failed: GW/probe (guest refused: HTTPS exit observation unavailable)');Try-It {Open-SetupNetwork $p}")
        self.assertEqual("failed uplink= lan=inside: setup-stopped", rows[-1])
        self.assertEqual(1, len([r for r in rows if r.startswith("gate")]))
        rows = self.world(start + wish + "$steps.Enqueue('ws-desktop installing');$steps.Enqueue('ws-input installing');Try-It {Wait-WorkstationApps $p -Resign}", "$log;$steps.Count;[IO.File]::ReadAllText(\"$Root\\state\\setup.progress\")")
        self.assertEqual(["failed uplink=uplink lan=inside: setup-stopped", "1"], rows[:2])  # Deploy-ClaudeVM.ps1 cuts it
        self.assertIn('"step":4', rows[2])
        deploy = (HOST.parent/"Deploy-ClaudeVM.ps1").read_text("utf-8-sig")
        self.assertRegex(deploy, r"-ceq 'setup-stopped'[^\n]+\)\{Disconnect-DesktopUplink\}\n throw\n")

    def test_without_the_launcher_nobody_touches_the_network(self):
        """The other way to deploy gives the project lock back before the packages are installed."""
        rows = self.world("$lease=$false;$steps.Enqueue('ws-desktop activating');$steps.Enqueue('FAILED-ws-input-line-68-rc-100 failed');Try-It {Wait-WorkstationApps $p}")
        self.assertEqual(["resume", GOOD], rows)

    def test_the_last_check_of_the_exit(self):
        rows = self.world("$public.Enqueue('');Try-It {Confirm-SetupNetwork $p}")
        self.assertEqual(AGAIN + [GOOD], rows)
        rows = self.world("foreach($i in 1..9){$public.Enqueue('')};Try-It {Confirm-SetupNetwork $p}")
        self.assertEqual((2, "failed uplink= lan=inside: HTTPS exit observation unavailable from WS"), (sum(row.startswith("gate ") for row in rows), rows[-1]))
        rows = self.world("$public.Enqueue('203.0.113.99');Try-It {Confirm-SetupNetwork $p}")
        self.assertEqual(["cut WAN", "failed uplink= lan=inside: Workstation IPv4 differs from selected profile"], rows)

    def test_the_setup_opens_a_silent_line_again(self):
        """The same as when a window opens. Without the mark of the process it is asked on one line only."""
        self.pace(.6, .1, 6)
        body = '$Root=$args[3];$Python=$args[2]\n. ([scriptblock]::Create((Take "$($args[0])\\Common.ps1" \'CallGuest\')-join"`n"))\n$said=[Collections.Generic.List[string]]::new();function Write-Stage($text){$said.Add($text)}\n%s$ready=(CallGuest WS inspect).ready;$said;$ready'
        work = self.workstation(deaf=1, answers={"inspect": dict(ready=True)})
        rows = self.shell(body % ("$env:%s=[string]$PID;" % OPEN))
        self.assertEqual(["WS is silent. Opening the line again.", "WS answers again.", "True"], [str(row) for row in rows])
        self.assertEqual(1, len(work.ops("inspect")))

    def test_who_uses_it(self):
        deploy = (HOST.parent/"Deploy-ClaudeVM.ps1").read_text("utf-8-sig")
        self.assertIn("if($FromLauncher){$env:%s=[string]$PID}" % OPEN, deploy)
        self.assertGreater(deploy.index("Remove-Item Env:" + OPEN), deploy.rindex("}finally{"))
        self.assertIn("if($FromLauncher){Open-SetupNetwork $p}else{Start-WorkstationDeployment $p}", deploy)
        self.assertIn("Wait-WorkstationApps $p -Resign:$FromLauncher", deploy)
        launcher = (HOST/"LauncherDeployment.ps1").read_text("utf-8-sig")
        self.assertNotIn("Start-WorkstationDeployment", launcher)
        self.assertEqual((2, 2), (launcher.count("Open-SetupNetwork $Profile"), launcher.count("Confirm-SetupNetwork $Profile")))
        for file in HOST.parent.rglob("*.ps1"):  # nobody but the first setup may repeat an admission by itself
            if file.name not in ("Deploy-ClaudeVM.ps1", "LauncherDeployment.ps1", "WorkstationBootstrap.ps1"):
                self.assertNotRegex(file.read_text("utf-8-sig"), r"Open-SetupNetwork|Confirm-SetupNetwork|Wait-WorkstationApps|Start-WorkstationDeployment[^\n]*\s-Setup\b", file.name)


for _name in [n for n in dir(test_startup.Script) if n.startswith("test_")]:
    setattr(Setup, _name, None)  # they run in test_startup.py


if __name__ == "__main__":
    unittest.main()
