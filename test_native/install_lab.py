"""Updates of a complete installation: an earlier version to this one, failures on the way, and back again.

Usage: python -B test_native/install_lab.py <checkout of the earlier version> <folder with the update program> <new folder> [fresh]
With 'fresh' it is a new installation of this version instead: complete, cut off and gone on with, and in a folder with other files.
The earlier installation is made by its own real installer code from its own real source, inside the new folder only.
No virtual machine is created or contacted. Missing Python packages and system images are replaced by empty stand-ins.
"""
import hashlib, json, os, re, secrets, shutil, subprocess, sys, time, uuid, zipfile, zlib, base64
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import wire, yaml


def version(source):
    file = next((source / "src").rglob("version.txt"), None)
    return file.read_text("utf-8-sig").strip() if file else "1.1"  # 1.1 did not carry its number


OLD, NEW = version(Path(sys.argv[1])), version(HERE.parent)
os.environ["LAB_SITE"] = str(Path(yaml.__file__).parents[1])
HIDDEN = subprocess.CREATE_NO_WINDOW
CALL = r'''$ErrorActionPreference='Stop';[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)
$a=[Reflection.Assembly]::LoadFrom($env:LAB_EXE);$t=$a.GetType('ClaudeVM.Setup.Launcher');$f=[Reflection.BindingFlags]'Static,NonPublic,Public'
$say=[Action[int,string]]{param($n,$s) if($env:LAB_SAY){[Console]::Out.WriteLine("$n`t$s");[Console]::Out.Flush()}}
try{switch($env:LAB_DO){
 'install'{$null=$t.GetMethod('Install',$f).Invoke($null,@($env:LAB_ROOT,$say))}
 'repair'{$null=$t.GetMethod('Repair',$f).Invoke($null,@($env:LAB_ROOT))}
 'backup'{$t.GetMethod('ProfileAction',$f).Invoke($null,@($env:LAB_FILE,$false))}
 'suggest'{$t.GetMethod('Suggest',$f).Invoke($null,@(,[string[]]@($env:LAB_FILE)))}
 'edition'{$t.GetMethod('HomeEdition',$f).Invoke($null,@($env:LAB_FILE))}
 'entry'{$t.GetMethod('DesktopEntry',$f).Invoke($null,@($env:LAB_ROOT,$env:LAB_FILE,[string[]]@()))}
 'state'{$v=[Reflection.Assembly]::LoadFrom($env:LAB_FILE).GetType('ClaudeVM.FirstUse');'Installed','Connected'|%{$_+'='+$v.GetMethod($_,$f).Invoke($null,@())}}
 'restore'{$t.GetMethod('ProfileAction',$f).Invoke($null,@($env:LAB_FILE,$true))}
};'DONE'}catch{$e=$_.Exception;while($e.InnerException){$e=$e.InnerException};'FAILED '+$e.Message}
'''


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest().upper()


def powershell(script, **env):
    done = subprocess.run(["powershell", "-NoProfile", "-STA", "-ExecutionPolicy", "Bypass", "-Command", script],
                          env=dict(os.environ, **env), capture_output=True, creationflags=HIDDEN, timeout=280)
    return (done.stdout + done.stderr).decode("utf-8", "replace").strip()


def launcher(exe, action, root, file=""):
    out = powershell(CALL, LAB_EXE=str(exe), LAB_DO=action, LAB_ROOT=str(root), LAB_FILE=str(file))
    if "DONE" not in out:
        raise AssertionError(action + ": " + out[-600:])
    return out.replace("DONE", "").strip()


def python_stand_in(folder):
    """A python.exe that belongs to the installation but hands its work to the Python that runs this test."""
    (folder / "boot.py").write_text(BOOT, "utf-8")
    (folder / "stub.cs").write_text(STUB, "utf-8")
    csc = Path(os.environ["SystemRoot"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    subprocess.run([csc, "/nologo", "/platform:x64", "/target:exe", "/out:python.exe", "stub.cs"], cwd=folder, check=True,
                   capture_output=True, creationflags=HIDDEN)
    (folder / "stub.cs").unlink()
    shutil.copyfile(folder / "python.exe", folder / "pythonw.exe")
    for name in ("vcruntime140.dll", "vcruntime140_1.dll"):
        (folder / name).write_bytes(b"stand-in")


STUB = r'''using System;using System.Diagnostics;using System.IO;using System.Text;using System.Threading.Tasks;
static class P{static int Main(string[] a){
 string me=typeof(P).Assembly.Location,boot=Path.Combine(Path.GetDirectoryName(me),"boot.py");
 var line=new StringBuilder("/d /s /c \"python -B -X utf8 \""+boot+"\" \""+me+"\"");
 foreach(var x in a)line.Append(" \""+x+"\"");line.Append("\"");
 using(var p=Process.Start(new ProcessStartInfo(Environment.GetEnvironmentVariable("ComSpec"),line.ToString()){UseShellExecute=false,RedirectStandardOutput=true,RedirectStandardError=true})){
  var e=Task.Run(()=>p.StandardError.BaseStream.CopyTo(Console.OpenStandardError()));p.StandardOutput.BaseStream.CopyTo(Console.OpenStandardOutput());
  e.Wait();p.WaitForExit();return p.ExitCode;}}}'''
BOOT = '''import os, runpy, sys
from pathlib import Path
me, args = sys.argv[1], sys.argv[2:]
while args[0].startswith("-") and args[0] != "-c":
    args = args[2 if args[0] == "-X" else 1:]
base = Path(me).parent
sys.path.insert(0, str((base / "../../host").resolve()))
sys.path += [str((base / p).resolve()) for p in ("../py", "../../app", "../bootstrap-reader")]
sys.path.append(os.environ["LAB_SITE"])  # a real installation brings its own packages
sys.executable = me
if args[0] == "-c":
    exec(args[1], {"__name__": "__main__"})
else:
    sys.argv = args
    runpy.run_path(args[0], run_name="__main__")
'''


def old_installer(checkout, work, bulk=0):
    """The earlier installer with its own programs and a light stand-in for its Python."""
    stage = work / "stage"
    names = (checkout / "sources.txt").read_text("utf-8").splitlines()
    for name in names:
        if "/" not in name and name.endswith(".cs"):
            continue  # the installer itself
        else:
            (stage / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(checkout / "src" / name, stage / name)
    hv = next(p for p in stage.iterdir() if p.name.endswith("HyperV"))
    engine = hv / "tools/setup-python"
    engine.mkdir(parents=True)
    python_stand_in(engine)
    extra = hv / "tools/py"
    extra.mkdir()
    wire.stand_ins(extra)
    for name in ("lxml/etree", "PIL/Image", "pypdf", "psutil", "dissect/hypervisor/disk/qcow2"):
        file = extra / (name + ".py")
        if not file.exists():
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text("")
    (hv / "tools/bootstrap-reader").mkdir()
    (hv / "state").mkdir(exist_ok=True)
    (hv / "state/media.json").write_text("{}")
    for n in range(bulk):  # where a complete package has the system images
        (hv / f"state/image-{n}.bin").write_bytes(os.urandom(60 << 20))
    records = {p.relative_to(stage).as_posix(): p for p in stage.rglob("*") if p.is_file()}
    (work / "contents.tsv").write_bytes("".join(sha(p) + "\t" + n + "\n" for n, p in sorted(records.items())).encode())
    code = ("import sys;from pathlib import Path;sys.path.insert(0,sys.argv[1]);import build;"
            "print(build.compile_installer(Path(sys.argv[2]),'Setup' if hasattr(build,'INSTALLER') else True))")
    subprocess.run([sys.executable, "-B", "-c", code, str(checkout), str(work)], check=True, capture_output=True, creationflags=HIDDEN)
    exe = work / "ClaudeVM-Setup.exe"
    with zipfile.ZipFile(exe, "a", zipfile.ZIP_DEFLATED, compresslevel=1) as archive:
        for name, file in sorted(records.items()):
            archive.write(file, name)
    return exe


def in_use(root):
    """What a workstation in daily use has: machines, a line, projects, permissions, a login, an edited source copy."""
    hv = next(p for p in root.iterdir() if p.name.endswith("HyperV"))
    hf = next(p for p in root.iterdir() if p.name.endswith("HostFiles"))
    for role in ("GW", "WS"):
        (hv / "state" / (role + ".id")).write_text(str(uuid.uuid4()))
    line = dict(transport="guided-route-v1", mode="vpn", protected=base64.b64encode(secrets.token_bytes(200)).decode(),
                expectedIPv4="203.0.113.7", socksIPv4="203.0.113.7", socksPort=1080)
    (hv / "profiles/default.json").write_text(json.dumps(line))
    (hv / "vm/ws.vhdx").write_bytes(secrets.token_bytes(3_000_000))
    (hv / "state/desktop-login-test.dpapi").write_bytes(secrets.token_bytes(300))
    project = root / "Projects/报告"
    project.mkdir()
    (project / "正文.md").write_text("项目内容\n" * 200, "utf-8")
    (hf / "project-shell/permissions" / ("a" * 64 + ".grant")).write_bytes(b"v1")
    (hf / "places.json").write_text('{"places": {"我的文档": {"path": "D:/示例", "id": "1:2:3"}}}', "utf-8")
    (hf / "backups").mkdir(exist_ok=True)
    (hf / "backups/x.bin").write_bytes(secrets.token_bytes(5000))
    (root / "我的笔记.txt").write_text("用户自己放的文件", "utf-8")
    (root / "我的工具.exe").write_bytes(b"MZ user")
    edited = sorted((root / "Projects/工作台源码").glob("*.*"))[0]
    edited.write_bytes(edited.read_bytes() + b"\n// my change\n")
    return hv, hf, edited



# Runs with the Python and the file service of the installation itself, whatever its version is.
OWNER = r'''
import json, sys, time
from pathlib import Path
do, hf, away = sys.argv[1], Path(sys.argv[2]), Path(sys.argv[3])
sys.path.insert(0, str(hf))
import files as f, grants, project_shell as ps
try: import places
except ImportError: places = None
try: import records
except ImportError: records = None
commands = []
def accept_command(info, folder, command):
    if do == "together":
        commands.append(info["project"])
    return True
ps._confirm_host = accept_command
asked = []
if hasattr(grants, "strict"):  # since 1.5 the question is about the project. The shipped code keeps the answer
    import dev.review
    dev.review.confirm = lambda title, detail, diff, offer=None: asked.append(detail) or "自主工作" in title
at = {n: f.PROJECTS/n for n in ("报告", "乙", "丙")}
ref = lambda n: grants.record(at[n]).stem


def run(name, command, **more):
    return ps.dispatch("run", project=name, command=command, shell="cmd", execution="host", timeout_sec=60, **more)["job_id"]


def ended(job, limit=60):
    stop = time.monotonic()+limit
    while time.monotonic() < stop:
        row = ps.dispatch("status", job_id=job)
        if row["state"] in ("completed", "failed", "error", "declined", "cancelled", "timed_out"): return row
        time.sleep(.05)
    raise SystemExit("job "+str(row))


def look():
    known = ps._load_registry()
    out = dict(rights={n: [grants.allowed(r["path"]), grants.host_requests(r["path"]), grants.review_only(r["path"])] for n, r in sorted(known.items())},
               current=grants.current_name(known, grants.read_current()), tools=ps._tool_index()[0])
    row = ps.dispatch("status", job_id=(away/"job.txt").read_text())
    out["job"] = [row["state"], row["stdout"].strip()]
    if records and hasattr(records, "trusted"):
        out["opened"] = [records.allowed(at["报告"]/"账号.md"), records.allowed(at["报告"]/"正文.md"), bool(records.trusted(ref("乙"))), bool(records.trusted(ref("报告")))]
    if hasattr(grants, "may_run"):
        out["ready"] = sorted(n for n, r in known.items() if grants.may_run(r["path"]))
    return out


if do == "make":
    for n in ("乙", "丙"): at[n].mkdir()
    (at["报告"]/"账号.md").write_text("说明", "utf8")
    grants.set_host_requests(at["乙"], True)
    with grants.record(at["乙"]).open("xb") as out: out.write(b"v1")
    grants.select_current(at["乙"], grants.record(at["乙"]), grants.read_current(), True)
    grants.set_review(at["丙"], True, grants.record(at["丙"]), False)
    if places:
        (away/"季度 资料").mkdir(parents=True)
        grants.set_host_requests(places.root(places.add(str(away/"季度 资料"))), True)
    ps.TOOLS_DIR.mkdir(parents=True, exist_ok=True)
    (ps.TOOLS_DIR/"自备工具.exe").write_bytes(b"MZ")
    if records and hasattr(records, "trust"):
        records._save([dict(ref=ref("报告"), project="报告", path="账号.md", until=time.time()+86400)])
        records.trust(ref("乙"), "乙")
    away.mkdir(exist_ok=True)
    job = run("乙", "echo old job")
    ended(job)
    (away/"job.txt").write_text(job)
if do == "together":
    grants.set_host_requests(at["报告"], True)
    known = ps._load_registry()
    names = [n for n, r in known.items() if grants.host_requests(r["path"])]
    ready = sorted(n for n in names if grants.may_run(known[n]["path"]))
    jobs = {n: run(n, "echo %RANDOM%> begun.txt & ping -n 4 127.0.0.1 >nul & echo "+str(i), session="%08x" % i) for i, n in enumerate(names)}
    most, stop = 0, time.monotonic()+60
    while time.monotonic() < stop:
        states = [ps.dispatch("status", job_id=j)["state"] for j in jobs.values()]
        most = max(most, states.count("running"))
        if all(s in ("completed", "failed", "error") for s in states): break
        time.sleep(.05)
    try: run("丙", "echo no"); closed = False
    except ValueError: closed = True
    said = [ps.dispatch("status", job_id=j)["stdout"].strip() for j in jobs.values()]
    strict = f.strict()
    # Check exactly whose approval was requested, including the external project.
    requested = [detail.splitlines()[0].removeprefix("项目  ") for detail in asked]
    print(json.dumps(dict(
        projects=len(names), most=most, right=said == [str(i) for i in range(len(names))],
        closed=closed, strict=strict, asked=[len(asked), len(set(asked))],
        ready=ready, requested=sorted(requested),
        expected=sorted(set(names) - set(ready)) if not strict else [],
        per_command=[len(commands), len(set(commands))],
        targets_ok=sorted(commands) == (sorted(names) if strict else []))))
else:
    print(json.dumps(look()))
'''


def owner(lab, root, do):
    hv, hf = (next(p for p in root.iterdir() if p.name.endswith(n)) for n in ("HyperV", "HostFiles"))
    script, away = lab.base / "build/owner.py", lab.base / ("外部-" + root.parent.name)
    script.write_text(OWNER, "utf-8")
    away.mkdir(exist_ok=True)
    done = subprocess.run([hv / "tools/setup-python/python.exe", "-I", "-B", "-X", "utf8", script, do, hf, away], capture_output=True, timeout=150, creationflags=HIDDEN)
    try:
        return json.loads(done.stdout.decode("utf-8").splitlines()[-1])
    except (ValueError, IndexError):
        raise AssertionError(do + ": " + (done.stdout + done.stderr).decode("utf-8", "replace")[-1500:])


def tree(root, skip=()):
    return {p.relative_to(root).as_posix(): sha(p) for p in root.rglob("*") if p.is_file()
            and not any(p.is_relative_to(root / s) for s in skip)}


def folders(root):
    return {p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_dir()}


def difference(a, b):
    return sorted(k for k in a.keys() | b.keys() if a.get(k) != b.get(k))


def command(exe, flag, root):
    began = time.monotonic()
    done = subprocess.run([exe, flag, root], capture_output=True, timeout=300, creationflags=HIDDEN)
    return done.returncode, done.stdout.decode("utf-8", "replace").strip("\r\n").splitlines(), round(time.monotonic() - began, 1)


class Lab:
    def __init__(self, base, exe):
        self.base, self.exe, self.results = base, exe, []

    def ok(self, name, value, detail=""):
        self.results.append(bool(value))
        print(("ok    " if value else "FAIL  ") + name + ("  | " + str(detail)[:900] if detail else ""), flush=True)


def shortcut(link, target):
    powershell("$s=(New-Object -ComObject WScript.Shell).CreateShortcut($env:LINK);$s.TargetPath=$env:TO;$s.WorkingDirectory=Split-Path $env:TO;$s.Save()", LINK=str(link), TO=str(target))


def normal(lab, root):
    setup = lab.base / "build/ClaudeVM-Setup.exe"
    hv, hf, edited = in_use(root)
    was = owner(lab, root, "make")
    saved = launcher(setup, "backup", root, hv / "profiles/default.json").splitlines()[-1]
    # The owner's own entry, made with the earlier version and named as the owner likes.
    desk, daily = lab.base / "桌面", hf / "view/ClaudeView.exe"
    desk.mkdir()
    shortcut(desk / "01 启动 Claude.lnk", daily)
    entry = tree(desk)
    before, dirs = tree(root), folders(root)
    lab.ok("the owner's own entry opens the earlier version", len(entry) == 1 and daily.is_file())
    code, out, _ = command(lab.exe, "--look", root)
    lab.ok("finds the installed version", out == [OLD + "\t-\t-\t"], out)
    code, out, seconds = command(lab.exe, "--update", root)
    lab.ok("updates in place", code == 0, out[-2:] if code else "%.1f s" % seconds)
    after = tree(root)
    code, out, _ = command(lab.exe, "--look", root)
    lab.ok("reports the new version and the way back", out == [f"{NEW}\t{OLD}\t-\t"], out)
    said = launcher(lab.exe, "entry", root, desk)
    lab.ok("the owner's entry stays as it is and the only one", said.endswith("01 启动 Claude.lnk") and tree(desk) == entry and daily.is_file(), said)
    said = launcher(lab.exe, "state", root, daily).split()
    lab.ok("the new program sees an installation in use, not a first one", said == ["Installed=True", "Connected=True"], said)
    now = owner(lab, root, "look")
    lab.ok("permissions, opened files, added folders, tools and earlier jobs count as before", all(now[k] == was[k] for k in was) and was["rights"]["乙"] == [True, True, False]
           and was["rights"]["丙"] == [False, False, True] and was["job"] == ["completed", "old job"], {k: (was[k], now[k]) for k in was if was[k] != now[k]} or sorted(was))
    own = [hv.name + s for s in ("/state/", "/vm/", "/profiles/", "/tools/", "/route-backups/")] + ["Projects/报告/", hf.name + "/pair.bin",
           hf.name + "/project-shell/permissions/", hf.name + "/places.json", hf.name + "/access/", hf.name + "/project-shell/tools/", hf.name + "/project-shell/jobs/", hf.name + "/changes/", hf.name + "/backups/", "我的", "ClaudeVM-install.dat"]
    touched = [n for n in difference(before, after) if any(n.startswith(p) for p in own)]
    lab.ok("machines, lines, projects, permissions, login and pairing are untouched", not touched, touched)
    keep = root / f"Projects/工作台源码/更新前 {OLD}" / edited.name
    lab.ok("an edited copy of the source is kept", keep.is_file() and b"// my change" in keep.read_bytes()
           and len(list(keep.parent.iterdir())) == 1)
    lab.ok("one entry and the uninstaller, the earlier ones are gone", sorted(p.name for p in root.glob("*.lnk")) == LINKS and not (root / "Claude 一键启动.exe").exists(), sorted(p.name for p in root.glob("*.lnk")))
    ledger = [line.split("\t") for line in (hf / "original/entry-check.txt").read_text("utf-8-sig").splitlines()]
    lab.ok("program ledger matches", all(sha(root / name) == digest for digest, name in ledger), "%d files" % len(ledger))
    key = (hf / "pair.bin").read_bytes().hex()
    bundle = re.search(r'BUNDLE = "([^"]+)"', (root / "首次接入/connect.py").read_text("utf-8"))[1]
    parts = json.loads(zlib.decompress(base64.b64decode(bundle)))
    shared = zlib.decompress((hf / "view/guest-helpers.bin").read_bytes()).decode()
    lab.ok("workstation package carries this pair, the shared one does not", key in parts["windows_files.py"] and key not in shared
           and json.loads(shared)["release"] == NEW and set(json.loads(shared)["files"]) == set(parts), sorted(parts))
    for name in LINKS:
        (root / name).unlink()
    launcher(lab.exe, "repair", root)
    lab.ok("repair works after the update", all((root / name).is_file() for name in LINKS))
    restored = Path(launcher(lab.exe, "restore", root, saved).splitlines()[-1])
    lab.ok("a line backup from before the update still opens", restored.is_file() and "guided-route-v1" in restored.read_text("utf-8-sig"))
    restored.unlink()
    code, out, seconds = command(lab.exe, "--rollback", root)
    lab.ok("goes back", code == 0 and not out, out or "%.1f s" % seconds)
    back = tree(root)
    # Build results under dev/jobs are records of each run. They are never replaced.
    rest = [n for n in difference(before, back) if "更新前 " + OLD not in n and "/dev/jobs/" not in n]
    lab.ok("every file is exactly as before", not rest, rest)
    lab.ok("the owner's entry opens the earlier version again", tree(desk) == entry and sha(daily) == before[daily.relative_to(root).as_posix()])
    lab.ok("and so do the permissions, folders, tools and jobs", owner(lab, root, "look") == was)
    extra = [n for n in folders(root) - dirs if "更新前 " + OLD not in n and "/dev/jobs/" not in n]
    lab.ok("no folder left behind", not extra, extra)
    launcher(setup, "repair", root)
    lab.ok(f"the {OLD} installer still accepts the installation", True)
    # Forward again, then a later edit by the owner has to survive going back.
    code, out, seconds = command(lab.exe, "--update", root)
    lab.ok("updates again after going back", code == 0, out[-1:] if code else "%.1f s" % seconds)
    mine = hf / "changes.py"
    mine.write_bytes(mine.read_bytes() + b"# later\n")
    code, out, _ = command(lab.exe, "--rollback", root)
    lab.ok("a later edit survives going back", code == 0 and any("changes.py" in line for line in out) and b"# later" in mine.read_bytes(), out)
    state = tree(root, ("更新备份",))
    code, out, _ = command(lab.exe, "--update", root)
    again, said, _ = command(lab.exe, "--rollback", root)
    rest = [n for n in difference(state, tree(root, ("更新备份",))) if "更新前 " + OLD not in n and "/dev/jobs/" not in n]
    lab.ok("an edit from before the update comes back with the earlier version", code == again == 0 and not said and not rest,
           (out[-1:], said, rest) if code or said or rest else "")
    code, out, _ = command(lab.exe, "--update", root)
    at_once = owner(lab, root, "together")
    # Fresh test projects have no strict marker. The runner can force strict mode.
    strict = os.environ.get("CVM_STRICT") == "1"
    each = [at_once["projects"]] * 2
    # The 1.5 fixture has already approved 乙 once when it created the old job.
    # Older versions' grants do not count as permission for standard host commands.
    previous = ["乙"] if "ready" in was and not strict else []
    prompts = [at_once["projects"] - len(previous)] * 2
    lab.ok("commands of several projects run at the same time after the update, a project for review only still refuses them",
           code == 0 and at_once["most"] == at_once["projects"] >= 2 and at_once["right"] and at_once["closed"]
           and at_once["strict"] is strict and at_once["targets_ok"]
           and was.get("ready", []) == previous and at_once["ready"] == previous
           and at_once["requested"] == at_once["expected"]
           and at_once["asked"] == ([0, 0] if strict else prompts)
           and at_once["per_command"] == (each if strict else [0, 0]), at_once)


def cut(lab, root):
    """The updater disappears in the middle, as with a power cut."""
    _, hf, _ = in_use(root)
    for name in ("我的账单.txt~RF12ab.TMP", "我的工具.exe~RF12ab.TMP"):  # the owner's own files with such names stay
        (root / name).write_bytes(b"mine")
    before = tree(root)
    for stage, again in ((5, "--rollback"), (20, "--rollback"), (40, "--rollback"), (50, "--update")):
        process = subprocess.Popen([lab.exe, "--update", root], stdout=subprocess.PIPE, creationflags=HIDDEN)
        for line in process.stdout:
            if int(line.split(b"\t")[0]) >= stage:
                break
        if stage == 50:
            code, out, _ = command(lab.exe, "--rollback", root)
            lab.ok("a second updater cannot undo an active update",
                   code == 3 and "正在更新或退回" in out[-1] and process.poll() is None, out)
        if stage >= 40:
            time.sleep(.15 if stage == 40 else 2.5)
        process.kill()
        process.wait()
        for _ in range(120):  # its child finishes or fails by itself
            code, out, _ = command(lab.exe, "--look", root)
            if out and out[0].endswith("\t"):
                break
            time.sleep(.5)
        changed = len(difference(before, tree(root, ("更新备份",))))
        lab.ok("cut at %d%%: noticed on the next start" % stage, out and re.search(r"\t\d{8}-\d{6}\t$", out[0]), "%s, %d files differ" % (out, changed))
        if stage == 40:
            (hf / "CopyDesk.cs~RF6cf05de.TMP").write_bytes(b"half")
        code, out, _ = command(lab.exe, again, root)
        if again == "--rollback":
            rest = [n for n in difference(before, tree(root)) if "/dev/jobs/" not in n]
            if stage == 40:
                lab.ok("cut at 40%: what Windows leaves while swapping a file is gone", not list(hf.glob("*~RF*")))
            lab.ok("cut at %d%%: originals and scratch files match the baseline" % stage,
                   code == 0 and not rest, (out, len(rest), rest[:3]) if code or rest else "")
        else:
            _, look, _ = command(lab.exe, "--look", root)
            lab.ok("cut at 50%: the next update recovers and completes", code == 0 and look == [f"{NEW}\t{OLD}\t-\t"], (out[-1:], look))
            process = subprocess.Popen([lab.exe, "--rollback", root], stdout=subprocess.DEVNULL, creationflags=HIDDEN)
            mark, stop = root / "更新备份/退回中.txt", time.monotonic() + 60
            while not mark.exists() and process.poll() is None and time.monotonic() < stop:
                time.sleep(.002)
            time.sleep(.05)
            process.kill()
            process.wait()
            _, look, _ = command(lab.exe, "--look", root)
            lab.ok("cut while going back: noticed on the next start", look and look[0].endswith(f"\t{OLD}\tback\t"), look)
            # The moment between the two halves of a swap: the file is gone and Windows left its own copy.
            box = next(p for p in (root / "更新备份").iterdir() if (p / "changes.tsv").is_file())
            rows = [line.split("\t") for line in (box / "changes.tsv").read_text("utf-8").splitlines()[1:]]
            swapped = root / next(n for old, new, n in rows if "-" not in (old, new) and n.startswith(hf.name + "\\") and n.endswith(".py")).replace("\\", "/")
            swapped.with_name(swapped.name + "~RF6cf05df.TMP").write_bytes(swapped.read_bytes())
            swapped.unlink()
            code, out, _ = command(lab.exe, "--update", root)
            lab.ok("cut while going back: updating again waits until that is finished", code == 3 and "退回还没有完成" in out[-1], out)
            code, out, _ = command(lab.exe, "--rollback", root)
            rest = [n for n in difference(before, tree(root)) if "/dev/jobs/" not in n and "/tmp/" not in n and "更新前 " + OLD not in n]
            lab.ok("and going back still reaches the first version", code == 0 and not out and not rest, (out, rest) if out or rest else "")


def busy(lab, root):
    hv, hf, _ = in_use(root)
    before = tree(root)
    python = hv / "tools/setup-python/python.exe"
    other = subprocess.Popen([python, "-I", "-c", "import time;time.sleep(9)"], creationflags=HIDDEN)
    time.sleep(.5)
    code, out, _ = command(lab.exe, "--update", root)
    lab.ok("refuses while the file service runs and says so", code == 3 and "文件服务" in out[-1], out)
    other.kill()
    other.wait()
    lab.ok("nothing changed", not difference(before, tree(root)))
    # Another program holds one file open, so replacing fails half way.
    held = sorted((hv / "host").glob("*.ps1"))[-1]
    with held.open("rb"):
        code, out, _ = command(lab.exe, "--update", root)
    lab.ok("a file held open: stops and puts everything back", code == 3 and "已恢复" in out[-1], out[-1:])
    lab.ok("nothing changed", not difference(before, tree(root)), difference(before, tree(root)))
    # The generated part fails: the place of a program the compiler has to write is a folder.
    trap = hf / "BatchWindow.exe"
    data = trap.read_bytes()
    trap.unlink()
    trap.mkdir()
    code, out, _ = command(lab.exe, "--update", root)
    trap.rmdir()
    trap.write_bytes(data)
    rest = [n for n in difference(before, tree(root)) if "/dev/jobs/" not in n and "/logs/" not in n]
    lab.ok("building fails: stops and puts everything back", code == 3 and "已恢复" in out[-1] and not rest, (out[-1:], rest))
    number = next((hv / "app").glob("version.txt"), hv / "app/version.txt")
    was = number.read_bytes() if number.exists() else None
    number.write_text("9.9", "utf-8")
    code, out, _ = command(lab.exe, "--update", root)
    lab.ok("a newer installation is not replaced by an older update file", code == 3 and "9.9" in out[-1] and number.read_text("utf-8") == "9.9", out[-1:])
    number.write_bytes(was) if was is not None else number.unlink()
    rest = [n for n in difference(before, tree(root)) if "/dev/jobs/" not in n and "/logs/" not in n]
    lab.ok("nothing changed", not rest, rest)
    code, out, _ = command(lab.exe, "--look", root.parent)
    lab.ok("another folder is refused in plain words", code == 3 and "没有找到 ClaudeVM" in out[-1], out)
    moved = root.with_name("ClaudeVM 2")
    root.rename(moved)
    code, out, _ = command(lab.exe, "--look", moved)
    lab.ok("a moved folder is refused in plain words", code == 3 and "被移动过" in out[-1], out)
    moved.rename(root)
    # A damaged update program must not touch the installation.
    broken = lab.base / "build/broken.exe"
    data = bytearray(lab.exe.read_bytes())
    with zipfile.ZipFile(lab.exe) as archive:
        info = max(archive.infolist(), key=lambda i: i.compress_size)
        data[info.header_offset + 30 + len(info.filename.encode()) + info.compress_size // 2] ^= 0x55
    broken.write_bytes(data)
    code, out, _ = command(broken, "--update", root)
    rest = [n for n in difference(before, tree(root)) if "/dev/jobs/" not in n and "/logs/" not in n]
    lab.ok("a damaged update file changes nothing", code == 3 and not rest, (out[-1:], rest))


def working(root):
    """Programs of this installation that still run, for example the setup step of an installer that was killed."""
    import psutil
    found = []
    for p in psutil.process_iter(["exe"]):
        if (p.info["exe"] or "").casefold().startswith(str(root).casefold() + os.sep):
            found.append(p)
    return found


def refused(action):
    try:
        action()
    except AssertionError as error:
        return str(error)
    return ""


LINKS = sorted(("ClaudeVM.lnk", "卸载 ClaudeVM.lnk"))


def fresh(lab, work):
    t = time.monotonic()
    setup = old_installer(HERE.parent, work, 4)
    print(NEW + " installer built in %.1f s" % (time.monotonic() - t), flush=True)
    names = lambda root: {n for n in tree(root) if "/dev/jobs/" not in n and "/tmp/" not in n}
    links = lambda root: sorted(p.name for p in root.glob("*.lnk"))
    root, half, other, disk = (lab.base / n / "ClaudeVM" for n in ("全新", "断开", "别人的", "盘"))
    for place in (root, half, other, disk):
        place.parent.mkdir()
    t = time.monotonic()
    launcher(setup, "install", root)
    lab.ok("a new installation completes", not (root / "安装未完成.txt").exists(), "%.1f s" % (time.monotonic() - t))
    code, out, _ = command(setup, "--look", root)
    lab.ok("it reports its version", out == [NEW + "\t-\t-\t"], out)
    have = links(root)
    lab.ok("one entry and the uninstaller", have == LINKS, have)
    desk = lab.base / "桌面"
    desk.mkdir()
    said = [launcher(setup, "entry", root, desk) for _ in range(2)]
    lab.ok("one icon on an empty desktop, also when asked twice", [p.name for p in desk.iterdir()] == ["ClaudeVM.lnk"] and said[0] == said[1], said)
    said = launcher(setup, "state", root, next(root.glob("*/view/ClaudeView.exe"))).split()
    lab.ok("the program leads to the preparation first", said == ["Installed=False", "Connected=False"], said)
    for name in have:
        (root / name).unlink()
    launcher(setup, "repair", root)
    lab.ok("repair brings back every entry", links(root) == have, links(root))
    # The installer disappears at different moments, as with a power cut or a closed window.
    counts, torn = [], 0
    for stage, wait in ((0, 0), (20, 0), (60, 0), (89, .5), (89, 2), (99, 0)):
        process = subprocess.Popen(["powershell", "-NoProfile", "-STA", "-ExecutionPolicy", "Bypass", "-Command", CALL], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                   env=dict(os.environ, LAB_EXE=str(setup), LAB_DO="install", LAB_ROOT=str(half), LAB_FILE="", LAB_SAY="1"), creationflags=HIDDEN)
        stop = time.monotonic() + 60
        before = len(names(half)) if half.exists() else 0
        said = ""
        for line in process.stdout:
            said = line.decode("utf-8", "replace").strip()
            if "继续" not in said and int(re.match(r"\d*", said)[0] or 0) >= stage:
                break
        time.sleep(wait)
        process.kill()
        process.wait()
        process.stdout.close()
        cut_off = "FAILED" not in said and (half / "安装未完成.txt").is_file()
        if wait == .5:
            answer = refused(lambda: launcher(setup, "install", half))
            lab.ok("while a step of the cut installation still runs, it asks to wait a moment", "还没有退出" in answer, answer[-90:])
        while working(half) and time.monotonic() < stop:
            time.sleep(.2)
        torn += any(p.stat().st_size != 60 << 20 for p in half.glob("*/state/image-*.bin"))
        counts.append((cut_off, said[:22], before, len(names(half))))
    lab.ok("cut off at six steps, each time marked as unfinished", all(c[0] for c in counts), counts)
    lab.ok("at least once in the middle of a large file", torn, torn)
    mine = half / "我的合同.docx"
    mine.write_bytes(b"mine")
    said = refused(lambda: launcher(setup, "install", half))
    lab.ok("a file of the owner in this folder stops it and stays", "我的合同.docx" in said and mine.read_bytes() == b"mine", said[-90:])
    mine.unlink()
    plain = next(n for n in sorted(names(half)) if n.endswith(".py") and (work / "stage" / n).is_file() and sha(work / "stage" / n) == sha(root / n))
    (half / plain).write_bytes((half / plain).read_bytes()[:200])
    t = time.monotonic()
    launcher(setup, "install", half)
    lab.ok("the same installer goes on and completes", not (half / "安装未完成.txt").exists(), "%.1f s" % (time.monotonic() - t))
    lab.ok("a file that had arrived only in part is whole again", sha(half / plain) == sha(root / plain), plain)
    rest = sorted(names(root) ^ names(half))
    lab.ok("the result has the same files as an installation without interruption", not rest, rest)
    ledger = [line.split("\t") for line in next(half.glob("*/original/entry-check.txt")).read_text("utf-8-sig").splitlines()]
    lab.ok("program ledger matches", all(sha(half / name) == digest for digest, name in ledger), "%d files" % len(ledger))
    other.mkdir()
    (other / "照片.jpg").write_bytes(b"photo")
    said = refused(lambda: launcher(setup, "install", other))
    lab.ok("a folder with other files is refused, nothing is added", "已有文件" in said and len(list(other.iterdir())) == 1, said[-60:])
    suggest = lambda: launcher(setup, "suggest", "", disk.parent)
    first = suggest()
    disk.mkdir()
    (disk / "x.txt").write_text("in use")
    second = suggest()
    (disk / "安装未完成.txt").write_text("")
    third = suggest()
    lab.ok("suggests an unused folder, and first of all one that was cut off", [first, second, third] == [str(disk), str(disk) + " 2", str(disk)], (first, second, third))
    answers = [launcher(setup, "edition", "", name) for name in ("Core", "CoreSingleLanguage", "CoreCountrySpecific", "Professional", "Education", "Enterprise")]
    lab.ok("Windows Home is recognised", answers == ["True"]*3 + ["False"]*3, answers)


def main(checkout, exe, base, only=None):
    if only:
        base.mkdir()
        (base / "build").mkdir()
        lab = Lab(base, None)
        fresh(lab, base / "build")
        print("%d checks, %d failed" % (len(lab.results), lab.results.count(False)))
        return lab.results.count(False)
    exe = next(exe.glob("*Update.exe"))
    base.mkdir()
    work = base / "build"
    work.mkdir()
    lab = Lab(base, exe)
    t = time.monotonic()
    setup = old_installer(checkout, work)
    print(OLD + " installer built in %.1f s" % (time.monotonic() - t), flush=True)
    cases = {"正常": normal, "中断": cut, "占用": busy}
    roots = {name: base / name / "ClaudeVM" for name in cases}
    for root in roots.values():
        root.parent.mkdir()
    t = time.monotonic()
    with ThreadPoolExecutor(3) as pool:
        list(pool.map(lambda root: launcher(setup, "install", root), roots.values()))
        print(f"three real {OLD} installations" + " in %.1f s" % (time.monotonic() - t), flush=True)
        jobs = [pool.submit(case, lab, roots[name]) for name, case in cases.items()]
        for job in jobs:
            try:
                job.result()
            except Exception as error:
                import traceback
                traceback.print_exc()
                lab.ok("case finished", False, repr(error))
    print("%d checks, %d failed" % (len(lab.results), lab.results.count(False)))
    return lab.results.count(False)


if __name__ == "__main__":
    sys.exit(main(*(Path(a).resolve() for a in sys.argv[1:4]), *sys.argv[4:5]) != 0)
