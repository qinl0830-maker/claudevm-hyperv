"""Exercise a disposable --compile-only folder. Never use an installed instance."""
import os
from pathlib import Path
import sys
from uuid import uuid4

root = Path(sys.argv[1]).resolve()
hv = root / "Claude-HyperV"
bridge = root / "Claude-HostFiles"
if (hv / "state/WS.id").exists() or not (root.parent / "temp").is_dir() or root.name != "stage":
    raise SystemExit("Only a fresh build.py --compile-only stage is accepted")
sys.path[:0] = [str(bridge), str(hv / "host")]
import files
import simple_route as route
import workbench

if files.PROJECTS != root / "Projects":
    raise SystemExit("Project path mismatch")
name = "测试-" + uuid4().hex[:8]
path = name + "/示例.txt"


def op(tool, **args):
    return files.perform(root, tool, args)


op("create_directory", path=name)
op("write_file", path=path, text="初稿", expected="new")
first = op("read_file", path=path)
assert first["text"] == "初稿"
assert any(match["path"] == path for match in op("search_files", query="示例.txt")["matches"])
result = op("edit_file", path=path, old="初稿", new="终稿", expected=first["sha256"])
assert op("read_file", path=path)["text"] == "终稿"
op("restore_file", backup=result["backup"])
assert op("read_file", path=path) == first
for case in [{"path": "../configure.py"}, {"path": path, "workspace": "other"}]:
    try:
        op("read_file", **case)
    except ValueError:
        continue
    raise AssertionError("unexpected workspace access")
assert workbench.task(action="status")["changed"] == []
from dev import review
assert Path(review.__file__).resolve() == bridge / "dev/review.py"
assert workbench.sha(review.DIALOG).upper() == review.EXPECTED
print("Workbench review dialog and installed digest verified")
import review_local, review_batches, component_status, copy_desk
assert workbench.sha(bridge/"CopyDesk.exe").upper()==copy_desk.DIALOG_SHA256
import owner_desk
assert workbench.sha(bridge/"AccessDesk.exe").upper()==owner_desk.WINDOW_SHA256
entry_lines=(bridge/"original/entry-check.txt").read_text("utf-8-sig").splitlines()
entries={p:sha for sha,p in (line.split("\t") for line in entry_lines)}
assert len(entries)==len(entry_lines)
for key in ("CopyDesk.exe","copy_desk.py","AccessDesk.exe","owner_desk.py","multi_edit.py","review_batches.py","BatchWindow.exe","places.py","changes.py","copies.py","files.py","review/ReviewWindow.exe"):
    assert entries[str((bridge/key).relative_to(root))]==workbench.sha(bridge/key).upper()
assert workbench.sha(bridge/"view/paste_host.py").upper() in (bridge/"view/Desktop.cs").read_text("utf-8-sig")
print("Verified file desk, review and attachment entry bindings")
assert workbench.sha(bridge/"BatchWindow.exe").upper()==review_local.EXPECTED
assert workbench.sha(bridge/"review/ReviewWindow.exe").upper()==review_local.WINDOW
assert not review_local.demo_available()
assert component_status.snapshot()["guest_version"] is None
def propose(file, old, new):
    info=op("read_file",path=file)
    return dict(path=file,old=old,new=new,expected=info["sha256"])
edits=[propose(path,"初稿","核对稿")]
reviewed=op("review_changes",action="preview",project=name,edits=edits)
assert op("read_file",path=path)==first
assert reviewed["state"]=="ready" and reviewed["files"][0]["before"]=="初稿"
bid=reviewed["batch_id"]
try:
    op("write_file",path=path,text="不能写回",expected=first["sha256"])
except ValueError as e:
    assert "审阅" in str(e)
else:
    raise AssertionError("direct write bypassed active preview")
applied=review_batches.local(bid,reviewed["revision"],"apply",[0])
assert op("read_file",path=path)["text"]=="核对稿"
assert review_batches.local(bid,applied["revision"],"undo")["state"]=="restored"
assert op("read_file",path=path)==first
print("Verified installed review UI, real preview, write exclusion, selective save and undo")
import runpy
bundle=runpy.run_path(str(root/"首次接入/connect.py"))["unpack"]()
assert set(bundle)=={"windows_files.py","paste_guest.py","ctrl_v.py","claude_window.py","native_ime.py","toolbox.py","workroom.py","helpers.py"}
assert (bridge/"pair.bin").read_bytes().hex().encode() in bundle["windows_files.py"]
assert b"review_changes" in bundle["windows_files.py"] and b"request_id" in bundle["windows_files.py"]
assert b"@fetch" in bundle["windows_files.py"] and b"PAIR_KEY" not in bundle["windows_files.py"]
profile = route.create(dict(mode="vpn", address="1.1.1.1", port=1080,
                            expected="8.8.8.8", username="test", password="test", vpnGuid=str(uuid4())))
assert route.guest_nodes(profile)[1]["server"] == "1.1.1.1"
assert route.relay_config(profile, "Test")["rules"][-1] == "MATCH,REJECT"
print("Windows file, backup, path, DPAPI and offline relay checks passed")
# Exercise directory isolation and command selection without booting a sandbox.
import project_shell as ps
import xml.etree.ElementTree as ET
from unittest.mock import patch
from tempfile import TemporaryDirectory

with TemporaryDirectory(dir=root.parent / "temp") as tmp:
    temp = Path(tmp)
    # On Windows another reader can temporarily block an atomic state replacement.
    state = temp / "state"
    state.mkdir()
    ps._save_state(state, {"step": 1})
    replace = Path.replace
    attempts = []
    def replace_once_busy(src, target):
        attempts.append(src)
        if len(attempts) == 1:
            raise PermissionError("busy")
        return replace(src, target)

    with patch.object(Path, "replace", replace_once_busy):
        ps._save_state(state, {"step": 2})
    assert len(attempts) == 2 and ps._load_state(state) == {"step": 2}
    assert not (state / "state.tmp").exists()
    folder = files.PROJECTS / name
    import grants
    (folder / ".env").write_text("private")
    receipt = (bridge/"original/entry-check.txt").read_text("utf8")
    for item in ("project_profile.py","project_shell.py","paste_host.py","ctrl_v.py"):
        assert item in receipt
    token = grants.record(folder)
    grants.select_current(folder,token,None,True)
    try:
        info = op("project_command",action="inspect",extension="txt")
        assert info["selection"]=="current" and info["project"]==name
        assert info["files"]["count"]==1 and info["files"]["bytes"]==(folder/"示例.txt").stat().st_size
        assert not info["download_allowed"] and not info["host_requests"]
        print("Verified read-only project selection and count in staged runtime")
    finally:
        grants.select_current(folder,token,token.stem,False)
    (folder / "unused.bin").write_bytes(b"sample")
    summary = ps._snapshot(folder, temp / "snapshot")
    assert summary["files"] == 1 and summary["skipped"] == 2
    assert list((temp / "snapshot").iterdir()) == [temp / "snapshot" / "示例.txt"]
    config = ET.fromstring(ps._sandbox_config("project", "in", "out", "tools", "work", True, 2048))
    assert all(config.findtext(k) == "Disable" for k in ("Networking", "ClipboardRedirection", "AudioInput", "VideoInput"))
    mappings = {n.findtext("HostFolder"):n.findtext("ReadOnly") for n in config.findall("MappedFolders/MappedFolder")}
    assert mappings == {"project":"true", "tools":"true", "work":"false", "out":"false", "in":"true"}
    with patch.object(ps, "_backend", return_value=None), patch.object(ps.subprocess, "run", side_effect=AssertionError):
        def task(command):
            return op("project_command", action="run", project=name, command=command)
        assert not task("@tools")["sandbox_available"]
        assert not task("@save count\nGet-ChildItem | Measure-Object")["executed"]
        assert task("@show count")["script"].startswith("Get-ChildItem")
        assert task("@help")["projects"][name]["tasks"] == ["count"]
        for bad in ("@task count", "@save count\nGet-Date", "@save ../bad\nwhoami",
                    "@task count\nGet-Date", "@save bad\n@remote", "@remote restart"):
            try:
                task(bad)
            except ValueError:
                continue
            raise AssertionError(bad)
    # Replace the OS launcher only. Exercise actual input preparation, job tracking and cleanup.
    import time
    from types import SimpleNamespace
    calls = []
    def simulate(args, timeout):
        calls.append(args[0])
        if args[0] == "start":
            return SimpleNamespace(returncode=0,stdout=b'{"Id":"test"}')
        if args[0] == "exec":
            job = ps.JOBS_DIR / ps._active["job_id"]
            assert (job / "in/payload.ps1").read_text("utf-8-sig").strip().endswith("Get-ChildItem | Measure-Object")
            assert not (job / "project/.env").exists()
            (job / "out/exitcode.txt").write_text("0")
            (job / "out/done.flag").write_text("done")
        return SimpleNamespace(returncode=0,stdout=b"{}")
    with patch.object(ps,"_find_wsb",return_value=True), patch.object(ps,"_run_wsb",side_effect=simulate):
        start = task("@task count")
        for _ in range(300):
            if not ps._active:
                break
            time.sleep(0.05)
        done = op("project_command",action="status",job_id=start["job_id"])
        assert done["state"]=="completed" and calls==["start","exec","stop"], done
        assert not (ps.JOBS_DIR / start["job_id"] / "project").exists()
    print("Offline task discovery, restrictions, simulated execution and cleanup passed")
