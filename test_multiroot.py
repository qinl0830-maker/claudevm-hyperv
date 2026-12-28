"""Windows commands spanning two independently authorized roots. No existing project or profile."""
import os
import time
from unittest.mock import patch
from test_autonomy import Work
from test_collab import f, grants, places, ps
import changes
import commands
import jobs


class MultiRoot(Work):
    def setUp(self):
        super().setUp()
        self.enterContext(patch.dict(os.environ,CVM_STRICT="0"))
        self.enterContext(patch.dict(f._mode, clear=True))
        self.enterContext(patch.dict(places._cards,clear=True))
        self.other=self.folder("交付")
        self.dest=self.other/"结果.txt"
        self.dest.write_bytes(b"old")
        self.title=places.add(self.other)
        self.source=self.p/"source.txt"
        self.source.write_bytes(b"new")
        self.copy=f"Copy-Item -LiteralPath '.\\source.txt' -Destination '{self.dest}' -Force"
        grants.set_autonomous(self.p,True)
        grants.set_autonomous(self.other,True)

    def send(self,text,**settings):
        result=self.do(text,execution="local",**settings)
        self.assertEqual("completed",result["state"],result)
        return result

    def test_absolute_working_folder_wins(self):
        for project in (None,"项目",str(self.other)):
            reply=self.send("Get-Content -LiteralPath '.\\结果.txt'",project=project,cwd=str(self.other))
            self.assertEqual("old",reply["stdout"].strip())
            self.assertEqual(reply["project"],self.title)
        self.assertFalse(self.asked)

    def test_inspect_resolves_absolute_folder(self):
        item=ps.dispatch("inspect",cwd=str(self.other))
        self.assertEqual(item["project"],self.title)
        self.assertIn("local Windows",item["default_execution"])
        self.assertFalse(self.asked)

    def test_read_reaches_another_project_without_changing_it(self):
        self.assertEqual("old",self.send(f"Get-Content -LiteralPath '{self.dest}'")["stdout"].strip())
        self.assertFalse(self.asked)

    def test_literal_payload_is_not_another_destination(self):
        payload=self.folder("资料")/"待发.txt"
        for command in (f"Set-Content '{self.dest}' '{payload}' -Encoding utf8",
                        f"Add-Content -Encoding utf8 -LiteralPath '{self.dest}' '{payload}'",
                        f"Set-Content -Value '{payload}' -Encoding utf8 -Path '{self.dest}'"):
            self.assertEqual([(self.dest,False)], commands.abroad(command,"powershell",self.p,[],(f.BASE,f.VM)))
            self.assertEqual(1,self.send(command)["changed_files"])
            self.assertIn(str(payload),self.dest.read_text(encoding="utf-8-sig"))
            self.assertFalse(self.review(self.title,"undo","*")["changes"])
            self.assertEqual(b"old",self.dest.read_bytes())
        self.assertFalse(payload.exists())
        self.assertFalse(self.asked)

    def test_destination_first_retains_receiver_file_for_undo(self):
        target=self.other/self.source.name
        target.write_bytes(b"old")
        os.utime(self.source,ns=(target.stat().st_atime_ns,target.stat().st_mtime_ns))
        line=f"Copy-Item -Destination '{self.other}' -LiteralPath '{self.source}' -Force"
        self.assertEqual([(target,False)],commands.abroad(line,"powershell",self.p,[],(f.BASE,f.VM)))
        self.assertEqual(1,self.send(line)["changed_files"])
        self.assertEqual(b"new",target.read_bytes())
        self.assertFalse(self.review(self.title,"undo","*")["changes"])
        self.assertEqual(b"old",target.read_bytes())

    def test_ambiguous_write_retains_all_receivers(self):
        for line in (f"Set-Content -Path '{self.source}','{self.dest}' -Value 'v'",
                     f"Write-Output 'v' | Set-Content '{self.source}','{self.dest}'",
                     f"Set-Content -Path '{self.source}' -Unknown '{self.dest}'"):
            found=commands.abroad(line,"powershell",self.p,[],(f.BASE,f.VM))
            self.assertIn((self.source,False), found)
            self.assertIn((self.dest,False), found)
        line=f"Set-Content '{self.source}' 'data'; Copy-Item '{self.source}' '{self.dest}'"
        self.assertEqual([(self.source,False),(self.dest,False)],commands.abroad(line,"powershell",self.p,[],(f.BASE,f.VM)))

    def test_pattern_does_not_hide_a_protected_input_path(self):
        for line in (f"Select-String -Pattern 'abc' '{f.BASE}'",
                     f"Set-Content -Value 'abc' -LiteralPath '{f.BASE}'"):
            with self.assertRaises(f.access.Refusal):
                commands.check(line,"powershell",self.p,(f.BASE,f.VM))
        commands.check(f"Select-String -Pattern '{f.BASE}' -LiteralPath '{self.source}'","powershell",self.p,(f.BASE,f.VM))

    def test_copied_timestamp_does_not_hide_changed_bytes(self):
        os.utime(self.source,ns=(self.dest.stat().st_atime_ns,self.dest.stat().st_mtime_ns))
        reply=self.send(self.copy)
        self.assertEqual(reply["changed_files"],1)
        self.assertEqual(reply["changes_by_project"][self.title],1)
        self.assertNotIn("destinations",reply)
        self.assertEqual(b"new",self.dest.read_bytes())
        self.assertEqual(set(self.kinds(self.title)),{"结果.txt"})
        self.assertFalse(self.review(self.title,"undo","*")["changes"])
        self.assertEqual(b"old",self.dest.read_bytes())
        self.assertFalse(self.asked)

    def test_both_projects_undo_after_one_command(self):
        other=self.other/"子目录"
        row=self.send(f"Set-Content one.txt 123; New-Item -Type Directory -Path '{other}' | Out-Null; "
                      f"Copy-Item source.txt '{other/'two.txt'}'; Set-Content -LiteralPath '{self.dest}' -Value 'four'")
        self.assertEqual(3,row["changed_files"],row)
        self.assertEqual({"one.txt"},set(self.kinds("项目")))
        self.assertEqual({"结果.txt","子目录/two.txt"},set(self.kinds(self.title)))
        self.assertFalse(self.review(self.title,"undo","*")["changes"])
        self.assertFalse((other/"two.txt").exists())
        self.assertTrue((self.p/"one.txt").exists())
        self.assertFalse(self.review("项目","undo","*")["changes"])
        self.assertFalse((self.p/"one.txt").exists())
        self.assertEqual(b"old",self.dest.read_bytes())

    def test_sibling_with_same_grant_uses_one_backup(self):
        code=self.p/"code";code.mkdir()
        dest=self.p/"deliver";dest.mkdir()
        t=dest/"report.txt"
        t.write_bytes(b"old")
        r=self.send(f"Copy-Item -LiteralPath '{self.source}' -Destination '{t}' -Force",cwd="code")
        self.assertEqual(1,r["changed_files"],r)
        self.assertEqual({"deliver/report.txt"},set(self.kinds("项目")))
        self.review("项目","undo","*")
        self.assertEqual(b"old",t.read_bytes())

    def test_approval_for_new_root_is_remembered(self):
        third=self.folder("首次写入")
        path=third/"new.txt"
        def approve(title,detail,text,offer):
            if offer:offer[1]()
            return True
        self.answer=approve
        for i in (1,2):
            self.send(f"Set-Content -LiteralPath '{path}' -Value '{i}' -Encoding ascii")
        self.assertEqual(1,len(self.asked),self.asked)
        self.assertIn(str(third),self.asked[0][1])
        self.assertEqual("2",path.read_text().strip())
        self.review(places.rel(path).parts[0],"undo","*")
        self.assertFalse(path.exists())

    def test_declined_root_never_runs_and_does_not_repeat_question(self):
        third=self.folder("已拒绝")
        path=third/"new.txt"
        self.answer=lambda *a:False
        for _ in range(2):
            with self.assertRaises(f.access.Refusal):
                self.run_(f"Set-Content -LiteralPath '{path}' -Value 12",execution="local")
        self.assertFalse(path.exists())
        self.assertEqual(1,len(self.asked))

    def test_disallowed_destination_blocks_the_entire_command(self):
        grants.set_review(self.other,True,grants.record(self.other),False)
        with self.assertRaises(ValueError):
            self.run_("Set-Content before.txt stop; "+self.copy,execution="local")
        self.assertFalse((self.p/"before.txt").exists())
        self.assertEqual(self.dest.read_bytes(),b"old")

    def test_unavailable_backup_prevents_cross_write(self):
        real=changes.remember
        def capture(title,*args,**kw):
            if title==self.title:return None
            return real(title,*args,**kw)
        with patch.object(changes,"remember",capture):
            r=self.do(self.copy,execution="local")
        self.assertEqual(r["state"],"error",r)
        self.assertEqual(self.dest.read_bytes(),b"old")

    def test_revoked_before_launch(self):
        plan,_=ps._destinations(self.copy,"powershell",self.p,self.p)
        self.assertTrue(plan)
        places.remove(self.title)
        with self.assertRaises(ValueError):
            ps._target_roots(dict(destinations=plan),False)

    def test_recovery_reads_both_originals_after_service_restart(self):
        plan,_=ps._destinations(self.copy,"powershell",self.p,self.p)
        info=dict(project="项目",project_ref=grants.record(self.p).stem,job_id="c"*32,
                  area="",execution="local",destinations=plan,undo="ready")
        first=ps._originals(info,self.p,False)
        extra=ps._extra_originals(info,first)
        self.assertEqual(1,len(extra))
        saved=(first,extra)
        try:
            self.dest.write_bytes(b"write")
            (self.p/"made.txt").write_bytes(b"primary")
            with patch.dict(changes._shared,{},clear=True):
                ps._count_changes(info,self.p)
            self.assertEqual(2,info["changed_files"])
            self.assertEqual({"结果.txt"},set(self.kinds(self.title)))
            self.assertEqual({"made.txt"},set(self.kinds("项目")))
        finally:
            ps._forget_before(saved)

    def test_strict_never_redirects_project(self):
        grants.set_strict(True)
        with self.assertRaises(ValueError):
            self.run_("Get-Content secret.txt",cwd=str(self.other),execution="local")
        self.assertFalse(self.asked)

    def test_cross_folder_waits_only_for_conflicting_outputs(self):
        a=dict(project_ref="a",area="src",covers=[("b","out")])
        b=dict(project_ref="b",area="out/charts")
        c=dict(project_ref="b",area="drafts")
        self.assertTrue(jobs._clash(a,b))
        self.assertTrue(jobs._clash(b,a))
        self.assertFalse(jobs._clash(a,c))
        self.assertFalse(jobs._clash(a,dict(b,reads_only=True)))
        self.assertIsNone(jobs.Line._pick([b],[a],{}))
        self.assertIs(c,jobs.Line._pick([b,c],[a],{}))

    def test_ffmpeg_destination_and_text(self):
        out=self.other/"画面.png"
        clip=self.outside/"输入.mov"
        self.assertEqual([(out,False)],commands.abroad(f"ffmpeg -i '{clip}' -frames:v 1 '{out}'",
                         "powershell",self.p,[self.p],(f.BASE,f.VM)))
        self.assertEqual(([],[]),ps._destinations(f"Write-Output '{self.dest}'","powershell",self.p,self.p))

    def test_python_preview_uses_loopback_without_a_second_question(self):
        import sys, http.client, re
        from contextlib import closing
        (self.other/"index.html").write_bytes(b"demo-16")
        job=self.run_(f"& '{sys.executable}' -B -u -m http.server 0",cwd=str(self.other),execution="local")
        def status():
            row=self.call("project_command", action="status", job_id=job["job_id"])
            return row.get("stdout","")
        try:
            self.later(lambda: re.search(r"127\.0\.0\.1 port (\d+)",status()))
            port=int(re.search(r"127\.0\.0\.1 port (\d+)",status())[1])
            with closing(http.client.HTTPConnection("127.0.0.1",port,timeout=5)) as conn:
                conn.request("GET","/index.html")
                self.assertEqual(b"demo-16",conn.getresponse().read())
            self.assertFalse(self.asked)
        finally:
            self.call("project_command",action="cancel",job_id=job["job_id"])

    def test_preview_stays_on_this_computer(self):
        for prefix in ("python -m http.server 8181","py -3 -m http.server"):
            self.assertEqual(prefix+" --bind 127.0.0.1",commands.local_preview(prefix,"powershell"))
            for option in (" --bind 127.0.0.1"," -b localhost"," --bind=::1"):
                self.assertEqual(prefix+option,commands.local_preview(prefix+option,"cmd"))
            for option in (" --bind 0.0.0.0"," -b ::"," --bind=example.org","; Write-Output 'x'"):
                with self.assertRaises(f.access.Refusal):
                    commands.local_preview(prefix+option,"powershell")
        other="Write-Output 'python -m http.server'"
        self.assertEqual(other,commands.local_preview(other,"powershell"))

    def test_output_flag_is_tracked_but_input_is_not(self):
        for text in (f"node main.js --input '{self.source}' --output '{self.dest}'",
                     f"python -I app.py -o '{self.dest}'",f"csc /out:{self.dest} code.cs"):
            self.assertEqual([(self.dest,False)],commands.abroad(text,"powershell",self.p,[self.p],(f.BASE,f.VM)))

    def test_equal_size_copy_into_existing_folder(self):
        previous=self.other/self.source.name
        previous.write_bytes(b"old")
        ns=self.source.stat().st_mtime_ns
        os.utime(previous,ns=(ns,ns))
        result=self.send(f"Copy-Item -Path '.\\source.txt' -Destination '{self.other}' -Force")
        self.assertEqual(1,result["changes_by_project"][self.title])
        self.assertEqual(b"new",previous.read_bytes())
        self.review(self.title,"undo","*")
        self.assertEqual(b"old",previous.read_bytes())

    def test_python_output_can_be_undone_in_the_receiver(self):
        import sys
        (self.p/"output.py").write_text("import pathlib,sys\npathlib.Path(sys.argv[-1]).write_bytes(b'after')\n","utf8")
        result=self.send(f"& '{sys.executable}' -I -B output.py --output '{self.dest}'")
        self.assertEqual(b"after",self.dest.read_bytes())
        self.assertEqual(1,result["changes_by_project"][self.title])
        self.review(self.title,"undo","*")
        self.assertEqual(b"old",self.dest.read_bytes())

    def test_state_does_not_silently_retarget_stale_project(self):
        with self.assertRaises(ValueError):
            self.run_("Get-Content x.txt",project="失效",cwd=str(self.other),execution="local")
        self.assertFalse(self.asked)
