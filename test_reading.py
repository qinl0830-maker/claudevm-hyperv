"""A command that only shows one text file is answered at once. Anything else stays an ordinary command.

Real client, relay, pipes and file service in a throw-away folder. The socket between the machines is a stand-in."""
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import subprocess
import sys
import time
import unittest

from test_many_sessions import Case, NAMES, pause

SHOW = "Get-Content -LiteralPath '%s' -Raw -Encoding UTF8"


@unittest.skipUnless(os.name == "nt", "runs on Windows")
class Reading(Case):
    def setUp(self):
        super().setUp()
        self.s, self.p = self.session(), NAMES[0]
        self.jobs = self.lab.base/"project-shell/jobs"

    def show(self, command, s=None, **more):
        return (s or self.s).call("project_command", **{**dict(action="run", project=self.p, execution="host", shell="powershell", command=command, timeout_sec=60), **more})

    def begun(self):
        return len(list(self.jobs.iterdir())) if self.jobs.is_dir() else 0

    def rules(self, code):
        """Asks the shipped module itself, in a process of its own."""
        start = "import sys,json;sys.path.insert(0,sys.argv[1]);import project_shell as p;"
        done = subprocess.run([sys.executable, "-I", "-B", "-X", "utf8", "-c", start + code, str(self.lab.base)], capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
        self.assertEqual(0, done.returncode, done.stderr.decode("utf-8", "replace"))
        import json
        return json.loads(done.stdout)

    def test_three_sessions_read_while_a_command_writes(self):
        """The case from the daily use: about 49 KB of source, three sessions, a command of five seconds in the same project."""
        source = "".join(f"第 {i} 行：普通的源码 = {i}  # note\r\n" for i in range(1250)).encode("utf-8")
        self.at(self.p+"/源码 一.py").write_bytes(source)
        sessions = [self.session() for _ in range(3)]
        job = self.run_(self.s, self.p, f"echo 1> 开始.txt& {pause(5)}")
        self.soon(self.at(self.p+"/开始.txt").exists)
        def read(s):
            rows = []
            for _ in range(8):
                began = time.monotonic()
                value, error = self.show(SHOW % "源码 一.py", s)
                rows.append(time.monotonic()-began)
                self.assertIsNone(error)
                self.assertEqual((source+b"\r\n", None, "completed", 0), (value["stdout"].encode("utf-8"), value["stdout_next_offset"], value["state"], value["exit_code"]))
            return rows
        began = time.monotonic()
        with ThreadPoolExecutor(3) as pool:
            took = sorted(t for rows in pool.map(read, sessions) for t in rows)
        whole = time.monotonic()-began
        self.assertEqual("running", self.status(self.s, job)["state"])
        self.assertEqual("completed", self.until(self.s, job)["state"])
        print(f"NOTE {len(source)//1024} KB, 3 sessions x 8 reads beside a writing command: median {took[12]*1000:.0f} ms, slowest {took[-1]*1000:.0f} ms, all {whole:.1f} s")
        self.assertLess(took[-1], 2)
        self.assertEqual(1, self.begun())  # only the writing command

    def test_ways_to_write_it(self):
        (self.at(self.p)/"子 目录").mkdir()
        self.at(self.p+"/子 目录/a.md").write_bytes("\ufeff甲\n乙".encode("utf-8"))
        self.at(self.p+"/.editorconfig").write_text("root", "utf-8")
        for command, more in ((SHOW % "子 目录/a.md", {}), ('gc "子 目录\\a.md" -encoding utf8 -raw', {}), ("  cat a.md -Raw -Encoding utf8\n", dict(cwd="子 目录")),
                              ("type .\\a.md -Raw -Encoding UTF8", dict(cwd="子 目录", execution="offline")), ("Get-Content -Path a.md -Raw -Encoding UTF8", dict(cwd="子 目录", execution="sandbox"))):
            value, error = self.show(command, **more)
            self.assertIsNone(error, command)
            self.assertEqual(("completed", "甲\n乙\r\n", "none"), (value["state"], value["stdout"], value["networking"]), command)
        self.assertEqual("root\r\n", self.show("gc .editorconfig -Raw -Encoding UTF8")[0]["stdout"])
        self.assertEqual(0, self.begun())

    def test_everything_else_is_an_ordinary_command(self):
        """Not one of these may be taken for reading."""
        good = SHOW % "a.txt"
        other = [good+"; Remove-Item a.txt", good+" | Set-Content b.txt", good+" > b.txt", good+" >> b.txt", good+" & del a.txt", good+"\nRemove-Item a.txt", good+" && del a.txt",
                 good+" # x", good+" -OutVariable x", good+" -Raw", good+" -Wait", "Get-Content (Remove-Item a.txt) -Raw -Encoding UTF8", "Get-Content $(del a.txt) -Raw -Encoding UTF8", "Get-Content $env:X -Raw -Encoding UTF8",
                 'Get-Content "$(del a.txt)" -Raw -Encoding UTF8', "Get-Content a.txt,b.txt -Raw -Encoding UTF8", "Get-Content *.txt -Raw -Encoding UTF8", "Get-Content a[1].txt -Raw -Encoding UTF8", "Get-Content `a.txt -Raw -Encoding UTF8",
                 "Get-Content ..\\a.txt -Raw -Encoding UTF8", "Get-Content b\\..\\..\\a.txt -Raw -Encoding UTF8", "Get-Content C:\\a.txt -Raw -Encoding UTF8", "Get-Content \\a.txt -Raw -Encoding UTF8", "Get-Content \\\\a\\b\\c.txt -Raw -Encoding UTF8",
                 "Get-Content a.txt:b -Raw -Encoding UTF8", "Get-Content Env:PATH -Raw -Encoding UTF8", "Get-Content a.txt. -Raw -Encoding UTF8", "Get-Content 'a.txt ' -Raw -Encoding UTF8", "Get-Content -Raw -Encoding UTF8", "Get-Content a.txt", "Get-Content a.txt -Raw",
                 "Get-Content a.txt -Encoding UTF8 -Encoding UTF8", "Get-Content a.txt -Raw -Encoding Unicode", "Get-Contents a.txt -Raw -Encoding UTF8", "Set-Content a.txt -Raw -Encoding UTF8", "& gc a.txt -Raw -Encoding UTF8", "'Get-Content a.txt -Raw -Encoding UTF8'"]
        import json
        self.assertEqual("a.txt", self.rules(f"print(json.dumps(p._only_shows({good!r},'powershell')))"))
        self.assertEqual([None]*len(other), self.rules("print(json.dumps([p._only_shows(c,'powershell') for c in json.loads(%r)]))" % json.dumps(other)))
        self.assertEqual([None]*2, self.rules(f"print(json.dumps([p._only_shows({good!r},'cmd'),p._only_shows(None,'powershell')]))"))
        # Through the whole way: it runs, it changes something, and it takes its turn in the project.
        self.at(self.p+"/a.txt").write_text("甲", "utf-8")
        first = self.run_(self.s, self.p, pause(2))
        value, error = self.show(good+"; Set-Content b.txt x")
        self.assertIsNone(error)
        self.soon(lambda: self.status(self.s, value["job_id"])["state"] != "awaiting_approval")
        self.assertEqual("queued", self.status(self.s, value["job_id"])["state"])
        row = self.until(self.s, value["job_id"])
        self.assertEqual(("completed", 1), (row["state"], row["changed_files"]), row)
        self.assertEqual("completed", self.until(self.s, first)["state"])

    def test_same_covers_and_limits_as_read_file(self):
        self.at(self.p+"/设置.ini").write_text("端口=80\npassword = \"Tr0ub4dor&3xK9\"\n", "utf-8")
        shown, _ = self.s.call("read_file", path=self.p+"/设置.ini")
        value, error = self.show(SHOW % "设置.ini")
        self.assertIsNone(error)
        self.assertNotIn("Tr0ub4dor", value["stdout"])
        self.assertEqual(shown["text"]+"\r\n", value["stdout"])
        self.assertEqual(shown["hidden"], value["hidden"])
        # A key file, a hard link, a link to another folder, a picture and another encoding: this never answers them itself.
        outside = self.lab.root/"外面"
        outside.mkdir()
        (outside/"私.txt").write_text("外面的内容", "utf-8")
        self.at(self.p+"/id_rsa").write_text("x", "utf-8")
        os.link(outside/"私.txt", self.at(self.p+"/硬.txt"))
        subprocess.run(["cmd", "/c", "mklink", "/J", str(self.at(self.p+"/通道")), str(outside)], capture_output=True, check=True, creationflags=subprocess.CREATE_NO_WINDOW)
        self.at(self.p+"/图.png").write_bytes(b"\x89PNG\r\n")
        self.at(self.p+"/旧.txt").write_bytes("中文".encode("gb18030"))
        self.at(self.p+"/好.txt").write_text("好", "utf-8")
        code = f"r=p.f.places.root({self.p!r}) or p.f.PROJECTS/{self.p!r};print(json.dumps([p._text_at_once(r,None,n) for n in ('id_rsa','硬.txt','通道/私.txt','图.png','旧.txt','没有.txt','好.txt')]))"
        self.assertEqual([None]*6+[["好\r\n", {}]], self.rules(code))
        # Somebody writes the file between the two looks at it.
        changing = f"r=p.f.places.root({self.p!r}) or p.f.PROJECTS/{self.p!r};parts=iter([b'ab',b'abc']);p.f.fmt.raw=lambda path:next(parts);print(json.dumps(p._text_at_once(r,None,'好.txt')))"
        self.assertIsNone(self.rules(changing))

    def test_pages_and_repeated_requests(self):
        text = "".join(f"第 {i} 行的内容\n" for i in range(30000))
        self.at(self.p+"/长.txt").write_bytes(text.encode("utf-8"))
        mine = dict(request_id="cd"*16)
        value, error = self.show(SHOW % "长.txt", **mine)
        self.assertIsNone(error)
        parts, asked = [value["stdout"]], 1
        while value["stdout_next_offset"]:
            value, error = self.s.call("project_command", action="status", job_id=value["job_id"], stdout_offset=value["stdout_next_offset"])
            self.assertIsNone(error)
            parts.append(value["stdout"])
            asked += 1
        self.assertEqual(text+"\r\n", "".join(parts))
        self.assertEqual(3, asked)
        self.assertTrue(self.show(SHOW % "长.txt", **mine)[0]["recovered"])
        self.assertIsNotNone(self.show(SHOW % "短.txt", **mine)[1])
        self.assertIsNotNone(self.s.call("project_command", action="status", job_id="cd"*16, project=NAMES[1])[1])


if __name__ == "__main__":
    unittest.main()
