"""The form really starts the script that tries a line. In the window check a stand-in answers, in test_route_check.py the script runs alone.

The address below is refused by the script before it looks at anything else, so no network is asked."""
import unittest

import test_startup


class Form(test_startup.Script):
    def test_the_form_gets_the_answer_of_the_script(self):
        exe = next(self.stage()[0].glob("*HyperV/app/ClaudeVM.exe"))
        self.assertTrue((exe.parent.parent/"host/RouteCheck.ps1").is_file(), "compile a stage first")
        rows = self.shell('''$form=[Reflection.Assembly]::LoadFrom('%s').GetType('ClaudeVM.NetworkForm',$true)
$try=$form.GetField('Tester',[Reflection.BindingFlags]'Static,NonPublic').GetValue($null)
$line=[Collections.Generic.Dictionary[string,object]]::new();$line['address']='a b'
$said=$try.Invoke($line)
"$($said.Count) $($said['why'])"
''' % exe)
        self.assertEqual(["1 failed"], rows)


for _name in [n for n in dir(test_startup.Script) if n.startswith("test_")]:
    setattr(Form, _name, None)  # they run in test_startup.py


if __name__ == "__main__":
    unittest.main()
