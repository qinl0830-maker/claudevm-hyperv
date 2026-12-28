"""The logs of the setup, read the way a user reads them: Windows PowerShell 5.1 with its own Get-Content and no options."""
import unittest

import test_startup
from test_startup import HOST

MARK = b"\xef\xbb\xbf"
TAKE = '''$Root=$args[3]
. ([scriptblock]::Create((Take "$($args[0])\\Common.ps1" 'Write-Stage','Repair-StageLog')-join"`n"))
function Write-Host($text){}
'''


class Logs(test_startup.Script):
    def setUp(self):
        super().setUp()
        self.file = self.root/"logs/deployment-progress.log"

    def write(self, *lines, more=""):
        return self.shell(TAKE + "".join("Write-Stage '%s'\n" % line for line in lines) + more)

    def test_a_new_log_can_be_read(self):
        rows = self.write("正在核对系统文件。", "网关已经建好，继续下一步。", more='Get-Content "$Root\\logs\\deployment-progress.log"\n')
        self.assertEqual(2, len(rows))
        self.assertTrue(rows[0].endswith("] 正在核对系统文件。") and rows[1].endswith("] 网关已经建好，继续下一步。"), rows)
        data = self.file.read_bytes()
        self.assertEqual((True, 1), (data.startswith(MARK), data.count(MARK)))

    def test_an_old_log_is_repaired_once_and_keeps_its_lines(self):
        old = "[2026-12-25 09:00:00] 正在安装工作机桌面和 Claude\r\n".encode()*3000
        self.file.write_bytes(old)
        show = 'Get-Content "$Root\\logs\\deployment-progress.log"|Select-Object -First 1\nGet-Content "$Root\\logs\\deployment-progress.log"|Select-Object -Last 1\n'
        first, last = self.write("继续", more=show)
        self.assertTrue(first.endswith("正在安装工作机桌面和 Claude") and last.endswith("] 继续"), (first, last))
        data = self.file.read_bytes()
        self.assertTrue(data.startswith(MARK + old))
        self.write("再继续")
        again = self.file.read_bytes()
        self.assertTrue(again.startswith(data) and again.count(MARK) == 1)
        self.assertEqual(["deployment-progress.log"], [f.name for f in (self.root/"logs").iterdir()], "nothing may be left behind")

    def test_a_log_that_cannot_be_repaired_does_not_stop_the_setup(self):
        """Somebody else is reading it. The lines still arrive."""
        self.file.write_bytes("旧的一行\r\n".encode())
        self.write("新的一行", more='')
        self.file.write_bytes("旧的一行\r\n".encode())
        rows = self.shell(TAKE + "function Repair-StageLog($p){throw 'fixture'}\nWrite-Stage '新的一行'\n'done'\n")
        self.assertEqual(["done"], rows)
        self.assertIn("新的一行", self.file.read_text("utf-8"))

    def test_every_chinese_text_file_of_the_setup_has_the_mark(self):
        """A call without an encoding would write the file without the mark again."""
        for name in ("Common.ps1", "SetupLauncher.ps1", "WorkstationBootstrap.ps1", "LauncherDeployment.ps1"):
            for line in (HOST/name).read_text("utf-8-sig").splitlines():
                if ("AppendAllText" in line or "WriteAllText" in line) and "\\logs\\" in line or "AppendAllText($log" in line:
                    self.assertIn("[Text.Encoding]::UTF8)", line, name)
        text = (HOST/"SetupLauncher.ps1").read_text("utf-8-sig")
        self.assertEqual(1, text.count("setup-status.txt\",\""))
        rows = self.shell('$file="$($args[3])\\logs\\setup-status.txt"\n[IO.File]::WriteAllText($file,"工作机没有回答",[Text.Encoding]::UTF8);Get-Content $file\n')
        self.assertEqual(["工作机没有回答"], rows)


for _name in [n for n in dir(test_startup.Script) if n.startswith("test_")]:
    setattr(Logs, _name, None)  # they run in test_startup.py


if __name__ == "__main__":
    unittest.main()
