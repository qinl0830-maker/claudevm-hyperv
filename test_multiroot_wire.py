"""A two-session project task over the repository's local wire harness. Never uses an existing profile."""
from pathlib import Path
import os,sys,json,unittest,time,tempfile,subprocess,shutil
from unittest.mock import patch
ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT/"test_native"))
PREP="""import sys
sys.path.insert(0,sys.argv[1])
import files as f, grants, places
p=grants.create_project('源码')
q=places.add(sys.argv[2])
assert not f.strict() and not grants.may_run(p)
grants.set_autonomous(places.root(q),True)
assert grants.may_run(places.root(q))
print(q)
"""
CLICK="""
def confirm(title,detail,diff,offer=None,*args,**kwargs):
    import os
    choice = "自主工作" in title or "修改这个文件夹" in title
    with open(os.environ["TRIAL_PROMPTS"],"a",encoding="utf8") as out:
        print(("yes " if choice else "no ")+title,file=out)
    return choice
"""
class ActualCommands(unittest.TestCase):
    def test_standard(self):
        if os.name!="nt" or not os.environ.get("CVM_REVIEW") or not all(shutil.which(t) for t in ("git","node","npm.cmd","python")):
            self.skipTest("needs the Windows kit and Git, Python, Node and npm")
        FIXTURE=Path(os.environ["CVM_REVIEW"]).resolve(strict=True)
        OUT=Path(self.enterContext(tempfile.TemporaryDirectory(prefix="two-roots-",ignore_cleanup_errors=True))).resolve()
        import wire
        class Owner(wire.Lab):
            clicked=False
            def start(self):
                if not self.clicked:
                    assert self.base.parent==base
                    with (self.base/'dev/review.py').open("a",encoding="utf8") as u:u.write(CLICK)
                    self.clicked=True
                super().start()
        base=Path(self.enterContext(tempfile.TemporaryDirectory(dir=OUT,prefix="两个工程 ",ignore_cleanup_errors=True)))
        profile=base/"user-folder";profile.mkdir()
        prompts=base/'clicks.txt';prompts.touch()
        workspace=self.enterContext(tempfile.TemporaryDirectory(dir=OUT,prefix="trial ",ignore_cleanup_errors=True))
        dest=Path(workspace)/"交付 项目"
        dest.mkdir()
        self.assertNotEqual(base,dest)
        env={**dict.fromkeys(("USERPROFILE","APPDATA","LOCALAPPDATA","HOME","XDG_CACHE_HOME","TMP","TEMP","NPM_CONFIG_CACHE"),str(profile)),
             "CVM_STRICT":"0","GIT_AUTHOR_NAME":"Local Test","GIT_AUTHOR_EMAIL":"test@example.invalid","GIT_COMMITTER_NAME":"Local Test","GIT_COMMITTER_EMAIL":"test@example.invalid","PYTHONDONTWRITEBYTECODE":"1","TRIAL_PROMPTS":str(prompts),"NPM_CONFIG_OFFLINE":"true","NPM_CONFIG_UPDATE_NOTIFIER":"false","GIT_CONFIG_NOSYSTEM":"1","GIT_CONFIG_GLOBAL":os.devnull,"GIT_ALLOW_PROTOCOL":"file","GIT_OPTIONAL_LOCKS":"0"}
        self.enterContext(patch.dict(os.environ,env))
        lab=self.enterContext(Owner(base,ROOT,next((ROOT/"src").rglob("client.in"))))
        child=subprocess.run([sys.executable,'-I','-B','-X','utf8','-c',PREP,str(lab.base),str(dest)],capture_output=True,timeout=15,creationflags=subprocess.CREATE_NO_WINDOW)
        self.assertEqual(child.returncode,0,child.stderr.decode('utf-8','replace')[:200])
        receiver=child.stdout.decode("utf-8").strip()
        home=lab.projects/"源码"
        template=home/"Result.cs"
        template.write_text('using System; class Check {static void Main(){Console.WriteLine("OK_NET");}}',"utf-8")
        (home/"test_add.py").write_text('import unittest\nclass Add(unittest.TestCase):\n    def test_ok(self):self.assertEqual(4+3,7)\n','utf-8')
        (home/"test.js").write_text("const assert=require('node:assert');assert.equal(42,6*7);console.log('APP_OK');","utf-8")
        (home/"package.json").write_text('{"name":"localtest","version":"1.0.0","private":true,"scripts":{"test":"node test.js"}}',"utf8")
        (home/"说明.txt").write_bytes(b"local_V2")
        target=dest/"发布结果.txt";target.write_bytes(b"local_V1")
        ns=(home/"说明.txt").stat().st_mtime_ns
        os.utime(target,ns=(ns,ns))
        def review(project,op,*args):
            v=subprocess.run([str(FIXTURE),str(lab.base/"changes"),str(lab.base/"review-store"),project,op,*args],capture_output=True,timeout=25,creationflags=subprocess.CREATE_NO_WINDOW)
            return json.loads(v.stdout) if v.returncode==0 else {'changes':[],'failed':True}
        def record(**x):
            with (OUT/"developer.jsonl").open('a',encoding='utf8') as out:print(json.dumps(x,ensure_ascii=False),file=out)
        failures=[]
        def run(s,tag,command,marker="",*,project='源码',**kw):
            t=time.monotonic()
            calls={"action":"run","command":command,"timeout_sec":40,**kw}
            if project:calls["project"]=project
            res,err=s.call("project_command",**calls)
            if not err and res:
                while res.get('state') not in ('completed','declined','error','timed_out','failed','cancelled'):
                    self.assertLess(time.monotonic()-t,60)
                    time.sleep(.06)
                    res,err=s.call('project_command',action="status",job_id=res["job_id"])
                    if err:break
            ok=bool(not err and res and res.get('state')=='completed' and res.get('exit_code') in (0,None) and marker in res.get("stdout",""))
            row=res or {}
            reason=str(err or row.get('stderr') or row.get('error') or row.get('hint') or "") if not ok else ""
            for name,label in [(str(dest),'DELIVERY'),(str(base),'SAMPLE'),(str(ROOT),'ISOLATED')]:
                reason=reason.replace(name,label)
            record(case=tag,ms=round((time.monotonic()-t)*1000),ok=ok,prompts=len(prompts.read_text("utf8").splitlines()),note=reason[:130],undo=row.get('undo'),changes=row.get('changed_files'),others=row.get("changes_by_project"))
            if not ok:failures.append(tag)
            if tag=="cross-copy":self.assertEqual(1,(row.get("changes_by_project") or {}).get(receiver))
        a,b=lab.session(),lab.session()
        run(a,"read","Get-Content -LiteralPath '.\\说明.txt'","local_V2")
        run(a,"init","git init")
        run(a,"commit","git add Result.cs test_add.py test.js package.json 说明.txt; git commit -m trial")
        run(b,"history","git log -1 --oneline","trial")
        run(b,"python","python -B -m unittest -v")
        run(a,"node","node test.js","APP_OK")
        run(a,"npm","npm.cmd test","APP_OK")
        run(b,"compile","csc /nologo /out:demo.exe Result.cs")
        run(a,"exe","& .\\demo.exe","OK_NET")
        run(b,"cross-copy",f"Copy-Item -LiteralPath '.\\说明.txt' -Destination '{target}' -Force")
        run(a,"cross-read",f"Get-Content -LiteralPath '{target}'","local_V2")
        run(b,"cross-cwd","Get-Content -LiteralPath '.\\发布结果.txt'","local_V2",cwd=str(dest))
        run(a,"cwd-only","Get-Content -LiteralPath '.\\发布结果.txt'","local_V2",project=None,cwd=str(dest))
        run(a,"abs-project","Get-Content -LiteralPath '.\\发布结果.txt'","local_V2",project=str(dest))
        run(b,"cross-new",f"New-Item -ItemType Directory -Path '{dest/'构建 01'}' | Out-Null; Copy-Item -LiteralPath '.\\说明.txt' -Destination '{dest/'构建 01'/'说明.txt'}'")
        self.assertTrue(target.is_file())
        lab.stop();lab.start()
        c=lab.session()
        run(c,"restart","node test.js","APP_OK")
        run(c,"cross-edit",f"Set-Content -LiteralPath '{target}' -Value 'local_V3' -Encoding ASCII")
        run(c,"cross-check",f"Get-Content -LiteralPath '{target}'","local_V3")
        changed=review(receiver,"list").get("changes",[])
        ok=target.read_bytes().strip()==b"local_V3" and len(changed)==2 and (dest/'构建 01'/'说明.txt').read_bytes()==b"local_V2"
        record(case="destination-review",ok=ok,files=len(changed))
        if not ok:failures.append("destination-review")
        undone=review(receiver,"undo","*")
        ok=target.read_bytes()==b"local_V1" and not (dest/'构建 01'/'说明.txt').exists() and not undone.get("failed")
        record(case="destination-undo",ok=ok)
        if not ok:failures.append("destination-undo")
        clicks=prompts.read_text("utf8").splitlines()
        record(case="prompts",count=len(clicks),choices=clicks)
        self.assertEqual(len(clicks),1)
        self.assertFalse(failures,failures)
