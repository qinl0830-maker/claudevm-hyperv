"""The password of the workstation: made at random, kept encrypted, handed over, refused, or left without an answer.

The shipped Login.cs (inside the compiled ClaudeVM.exe), pipe.py and PowerShell functions run for real, and Windows encrypts for
real. The workstation is a stand-in behind a pipe with a name of its own. All passwords here are made up or random. No virtual
machine, no real pipe and no saved login of an installation is touched."""
import json
import os
from pathlib import Path
import re
import shutil
import unittest
from unittest import mock

import test_startup
from test_startup import HOST, ROOT, Gateway

MACHINE = "5d0c7c1e-0000-4000-8000-00000000c1a0"
RANDOM = r"\A[a-km-np-z2-9]{6}(-[a-km-np-z2-9]{6}){3}\Z"
OWN = "My-Own#2026x"


class Station(Gateway):
    """Remembers the passwords it was given."""

    def __init__(self, *args, **how):
        self.given = []
        super().__init__(*args, **how)

    def line(self, number, raw):
        try:
            row = json.loads(raw)
        except ValueError:
            row = {}
        if row.get("op") == "password":
            self.given.append(row["password"])
        super().line(number, raw)


class Password(test_startup.Script):
    START = '''$Root=$args[3];$Python=$args[2]
. ([scriptblock]::Create((Take "$($args[0])\\Common.ps1" 'CallGuest')-join"`n"))
. ([scriptblock]::Create((Take "$($args[0])\\WorkstationBootstrap.ps1" 'Set-WorkstationLogin')-join"`n"))
. ([scriptblock]::Create((Take "$($args[1])\\app\\Operations.ps1" 'SafeReason')-join"`n"))
function Write-Stage([string]$Message){}
function ScopedVM($role){[pscustomobject]@{Id=[guid]'%s';State='Running'}}
$inner=[Reflection.BindingFlags]'Static,Instance,NonPublic'
$type=[Reflection.Assembly]::LoadFrom("$Root\\app\\ClaudeVM.exe").GetType('ClaudeVM.Login',$true)
$account=$type.GetConstructor($inner,$null,[type[]]@([string],[guid]),$null).Invoke([object[]]@("$Root\\state",[guid]'%s'))
function Ask-Login($name,$value){$type.GetMethod($name,$inner).Invoke($account,$(if($PSBoundParameters.ContainsKey('value')){,[object[]]@($value.psobject.BaseObject)}else{$null}))}
function Plain($secret){[Net.NetworkCredential]::new('',$secret).Password}
$hand=[Action[string,securestring]]{param($user,$secret) $script:saved="$user "+(Plain $secret)}
function Saved {$script:saved='nothing';[void](Ask-Login Read $hand);$script:saved}
function Waiting {$w=Ask-Login Waiting;if($w){Plain $w}else{'nothing'}}
''' % (MACHINE, MACHINE)

    def setUp(self):
        super().setUp()
        stage, _ = self.stage()
        home = next(stage.glob("*HyperV"))
        for name in ("WS.id", "WS.ready"):
            (self.root/"state"/name).write_text(MACHINE, "ascii")
        (self.root/"app").mkdir()
        shutil.copyfile(home/"app/ClaudeVM.exe", self.root/"app/ClaudeVM.exe")
        shutil.copyfile(home/"app/Files.dll", self.root/"app/Files.dll")

    def run_it(self, body, **places):
        with mock.patch.dict(os.environ, places):
            return self.shell(self.START + body)

    def station(self, answer=dict(updated=True), **how):
        gate = Station(self.prefix + "WS", **{"role": "workstation", "answers": {"password": answer}, **how})
        self.addCleanup(gate.close)
        return gate

    def files(self):
        return sorted(p.name.rpartition(".")[2] for p in (self.root/"state").glob("desktop-login-*"))

    def test_random_password_is_set_and_kept_encrypted(self):
        gate = self.station()
        self.assertEqual(["set"], self.run_it("Set-WorkstationLogin;'set'"), "nothing may be shown")
        word, = gate.given
        self.assertRegex(word, RANDOM)
        self.assertEqual(["dpapi"], self.files())
        kept = next((self.root/"state").glob("*.dpapi")).read_bytes()
        for file in self.root.rglob("*"):
            if file.is_file() and file.suffix != ".exe":
                for code in ("utf-8", "utf-16-le"):
                    self.assertNotIn(word.encode(code), file.read_bytes(), file.name)
        self.assertGreater(len(kept), 100)
        # The windows of the program read it later with other folders for their own data than the setup has.
        other = self.root/"elsewhere"
        other.mkdir()
        self.assertEqual(["claude " + word, "nothing"], self.run_it("Saved;Waiting", APPDATA=str(other), LOCALAPPDATA=str(other)))
        # Setting it again makes a new one.
        self.assertEqual(["set"], self.run_it("Set-WorkstationLogin;'set'"))
        self.assertEqual(2, len(set(gate.given)))
        self.assertEqual(["claude " + gate.given[1]], self.run_it("Saved"))

    def test_refused_password_changes_nothing(self):
        gate = self.station("ValueError")
        rows = self.run_it("$old=ConvertTo-SecureString 'earlier-one-1' -AsPlainText -Force;[void]$type.GetMethod('Save',$inner).Invoke($account,[object[]]@('claude',$old.psobject.BaseObject))\n"
                           "try{Set-WorkstationLogin}catch{\"$_\";SafeReason \"$_\"};Saved;Waiting")
        self.assertEqual(["login-refused", "LoginRefused", "claude earlier-one-1", "nothing"], rows)
        self.assertEqual(1, len(gate.given))

    def test_no_answer_keeps_both_and_the_next_try_settles_it(self):
        """The workstation may have taken the password or not. The saved one stays, the new one is kept for the next try."""
        self.pace(whole=2)
        gate = self.station("silent")
        rows = self.run_it("try{Set-WorkstationLogin}catch{\"$_\";SafeReason \"$_\"};Saved;Waiting")
        word, = gate.given
        self.assertEqual(["login-unsure", "LoginUnsure", "nothing", word], rows)
        gate.answers["password"] = dict(updated=True)
        self.assertEqual(["claude " + word, "nothing"], self.run_it("Set-WorkstationLogin;Saved;Waiting"))
        self.assertEqual([word, word], gate.given)

    def test_answer_without_a_clear_yes_is_not_a_yes(self):
        for answer in (dict(), dict(updated="yes"), dict(updated=False)):
            with self.subTest(answer=answer):
                gate = self.station(answer)
                self.assertEqual(["login-unsure", "nothing"], self.run_it("Ask-Login Drop;try{Set-WorkstationLogin}catch{\"$_\"};Saved"))
                gate.close()

    def test_silent_workstation_gets_nothing(self):
        text = self.program.read_text("utf-8")
        self.assertEqual(1, text.count('"ping":10'))
        self.program.write_text(text.replace('"ping":10', '"ping":2'), "utf-8", newline="")
        gate = self.station(deaf=999)
        rows = self.run_it("try{Set-WorkstationLogin}catch{\"$_\";SafeReason \"$_\"};Waiting\nAsk-Login Stage $null;$one=Waiting;try{Set-WorkstationLogin}catch{};($one -ceq (Waiting)) -and $one -cne 'nothing'")
        self.assertTrue(rows[0].startswith("Guest operation failed: WS/ping "), rows)
        self.assertEqual(["WSSerial", "nothing", "True"], rows[1:])  # one from an earlier, unclear try is kept
        self.assertEqual([], gate.given)

    def test_own_password(self):
        gate = self.station()
        rows = self.run_it("Ask-Login Stage (ConvertTo-SecureString '%s' -AsPlainText -Force);Set-WorkstationLogin;Saved" % OWN)
        self.assertEqual(([OWN], ["claude " + OWN]), (gate.given, rows))
        words = ("short-1", "with:colon-1", "with blank 1", "带中文的密码一二三", OWN)
        rows = self.run_it("".join("$f=$type.GetMethod('Fault',$inner).Invoke($null,[object[]]@((ConvertTo-SecureString '%s' -AsPlainText -Force).psobject.BaseObject));if($f){$f}else{'fine'}\n" % word for word in words))
        self.assertIn("8 个字符", rows[0])
        self.assertTrue(all("不能有空格、冒号和中文" in row for row in rows[1:4]), rows)
        self.assertEqual("fine", rows[4])
        self.assertEqual(["refused"], self.run_it("try{Ask-Login Stage (ConvertTo-SecureString 'with:colon-1' -AsPlainText -Force)}catch{'refused'}"))

    def test_login_saved_by_an_earlier_version_still_works(self):
        rows = self.run_it('''Add-Type -AssemblyName System.Security
$sid=[Security.Principal.WindowsIdentity]::GetCurrent().User.Value
$plain=[byte[]](,6+[Text.Encoding]::ASCII.GetBytes('claude')+[Text.Encoding]::Unicode.GetBytes('typed in 2026'))
$cipher=[Security.Cryptography.ProtectedData]::Protect($plain,[Text.Encoding]::UTF8.GetBytes('ClaudeVM/desktop-login/v1/%s'),'CurrentUser')
[IO.File]::WriteAllBytes("$Root\\state\\desktop-login-%s-$sid.dpapi",$cipher);Saved
''' % (MACHINE, MACHINE))
        self.assertEqual(["claude typed in 2026"], rows)

    def test_another_machine_gets_nothing(self):
        gate = self.station()
        rows = self.run_it("function ScopedVM($role){[pscustomobject]@{Id=[guid]'11111111-2222-3333-4444-555555555555'}}\ntry{Set-WorkstationLogin}catch{\"$_\"}")
        self.assertEqual((["login-file"], []), (rows, gate.seen))

    def test_setup_asks_nothing_and_goes_on_where_it_stopped(self):
        rows = self.shell('''$ast=[Management.Automation.Language.Parser]::ParseInput([IO.File]::ReadAllText("$($args[1])\\Deploy-ClaudeVM.ps1"),[ref]$null,[ref]$null)
$branch=@($ast.FindAll({param($x)$x -is [Management.Automation.Language.IfStatementAst] -and $x.Extent.Text.Contains('Set-WorkstationLogin') -and $x.Extent.Text.Contains('Complete-LauncherDesktop')},$true)|Sort-Object {$_.Extent.Text.Length})[0]
"asks=$($branch.Extent.Text.Contains('Read-Host')) from=$($branch.Clauses[0].Item1.Extent.Text)"
$run=[scriptblock]::Create($branch.Extent.Text+';"not reached"')
$FromLauncher=$true;$records=@{};$broken=$true
function ScopedVM($role){[pscustomobject]@{Id='machine'}}
function Test-SetupRecord($name,$value){$records[$name] -ceq $value}
function Write-SetupRecord($name,$value){$records[$name]=$value;"record $name"}
function Write-Stage($text){"stage $($text.Contains('不用记'))"}
function Set-SetupProgress($step,$text,$more,$part){"window $step $($more.Contains('不用记'))"}
function Set-WorkstationLogin{if($broken){throw 'login-unsure'};'password set'}
function Connect-SetupClaude{'connected'}
function Complete-LauncherDesktop($p){'desktop'}
try{. $run}catch{"failed $("$_".Contains('login-unsure')) $("$_".Contains('再次双击启动器')) $($records.Count)"}
$broken=$false;. $run;'again';. $run
''')
        self.assertEqual(["asks=False from=$FromLauncher", "stage True", "window 5 True", "failed True True 0", "stage True", "window 5 True", "password set", "record setup.password", "connected", "desktop", "again", "connected", "desktop"], rows)
        # Windows ties the encryption to one account, so the account that agrees must be the one that started the setup.
        self.assertIn("if($sid -cne $CallerSid){throw", (HOST/"SetupLauncher.ps1").read_text("utf-8-sig"))

    def test_request_of_the_window(self):
        rows = self.shell('''. ([scriptblock]::Create((Take "$($args[1])\\app\\Operations.ps1" 'InvokeDesk','SendStage','SafeReason')-join"`n"))
$state='Running'
function LockProject{[IO.MemoryStream]::new()}
function ScopedVM($role){[pscustomobject]@{State=$state}}
function Set-WorkstationLogin{$script:sets++}
$sets=0
InvokeDesk ([pscustomobject]@{op='login'})|Out-Null;"sets=$sets"
try{InvokeDesk ([pscustomobject]@{op='login';password='x'})}catch{"$_"}
$state='Off';try{InvokeDesk ([pscustomobject]@{op='login'})}catch{SafeReason "$_"}
"sets=$sets"
foreach($code in 'login-file','login-refused','login-unsure'){SafeReason $code}
''')
        self.assertEqual(['{"stage":"LoginSet"}', "sets=1", "path-refused", "WSOff", "sets=1", "LoginFile", "LoginRefused", "LoginUnsure"], rows)
        window = next((ROOT/"src").rglob("quick/Desktop.cs")).read_text("utf-8")
        for code in ("LoginSet", "LoginFile", "LoginRefused", "LoginUnsure"):
            self.assertEqual(1, window.count('{"%s","' % code), code)
        allowed = {p.parent.name + "/" + p.name for p in (ROOT/"src").rglob("Bridge.*") if re.search(r"[|(]login[|)]", p.read_text("utf-8-sig"))}
        self.assertEqual({"quick/Bridge.cs"}, allowed, "only the management window may change the password")


for _name in [n for n in dir(test_startup.Script) if n.startswith("test_")]:
    setattr(Password, _name, None)  # they run in test_startup.py


if __name__ == "__main__":
    unittest.main()
