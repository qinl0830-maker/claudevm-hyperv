"""Initialise a fresh, verified installation. Never import an old account or profile."""
import os,sys,subprocess,hashlib,shutil,secrets,runpy
from pathlib import Path
root=Path(__file__).resolve().parent
H=root/'Claude-HyperV'; A=H/'app'; F=root/'Claude-HostFiles'; Q=F/'quick'; V=F/'view'; C=F/'clipboard'
P=root/'Projects'; py=H/'tools/setup-python/python.exe'
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest().upper()
def text(p):return p.read_text('utf-8-sig')
def save(p,s):p.write_bytes(s.encode('utf-8-sig' if p.suffix=='.ps1' else 'utf-8'))
def run(args):
    subprocess.run(args,cwd=root,check=True,creationflags=subprocess.CREATE_NO_WINDOW)
def setup():
    if py.resolve()!=Path(sys.executable).resolve() or (H/'state/WS.id').exists() or (F/'pair.bin').exists():raise ValueError('Not a fresh installation')
    for d in (H/'tmp',H/'logs',H/'profiles',H/'vm',A/'runtime',P/'工作台源码',F/'dev/baseline',F/'dev/jobs',F/'dev/releases',F/'original',F/'sample',root/'首次接入'):
        d.mkdir(exist_ok=True,parents=True)
    runtime=str(H/'tmp')
    for v in ('TMP','TEMP','LOCALAPPDATA','APPDATA'):os.environ[v]=runtime
    (H/'state/python.txt').write_bytes(str(py).encode('utf-8-sig'))
    for folder in [F,H/'host',A]:
        for f in folder.rglob('*'):
            if not f.is_file() or f.suffix not in {'.in','.cs','.ps1','.xaml','.py'}:continue
            t=text(f)
            if '@ROOT@' in t or '@ESCAPED@' in t or '@PROJECTS@' in t or '@PYTHON@' in t:
                save(f,t.replace('@ROOT@',str(root)).replace('@ESCAPED@',str(root).replace('\\','\\\\')).replace('@PROJECTS@',P.as_posix()).replace('@PYTHON@',str(py)))
    bridge=Q/'Bridge.cs'
    save(bridge,text(bridge).replace('@RELAY@',sha(F/'relay.py')))
    sys.path.insert(0,str(F))
    import workbench as w
    import lxml.etree,PIL.Image,pypdf,files,simple_route,psutil,dissect.hypervisor.disk.qcow2
    for n in w.NAMES:
        src=(Q/n if (Q/n).exists() else A/n)
        for folder in [F/'dev/baseline',P/'工作台源码']:shutil.copyfile(src,folder/n)
    run([w.FX/'csc.exe','/nologo','/codepage:65001','/platform:x64','/target:library','/out:'+str(A/'Files.dll'),A/'Files.cs'])
    review=F/'dev/review.py'
    w.compile_exe(review.parent,'Review.exe',['/reference:System.Drawing.dll','Review.cs'])
    digest=sha(review.with_name('Review.exe'))
    assert text(review).count('@REVIEW_SHA256@')==1
    save(review,text(review).replace('@REVIEW_SHA256@',digest))
    job=F/'dev/jobs'/w.build()['build_id']
    for p in [A/'ClaudeVM.exe',Q/'ClaudeVM.exe',F/'original/ClaudeVM.exe',F/'dev/baseline/ClaudeVM.exe']:shutil.copyfile(job/'ClaudeVM.exe',p)
    launch=text(Q/'Launcher.in').replace('OLD_HASH',sha(A/'ClaudeVM.exe')).replace('NEW_HASH',sha(A/'ClaudeVM.exe'))
    save(Q/'Launcher.cs',launch)
    w.compile_exe(Q,'Launcher.exe',['Launcher.cs'])
    for p in (root/'Claude 一键启动.exe',F/'dev/baseline/Launcher.exe'):shutil.copyfile(Q/'Launcher.exe',p)
    w.compile_exe(C,'ClipboardRecovery.exe',['ClipboardRecovery.cs'])
    worker=A/'Worker.ps1'
    save(worker,text(worker).replace('@CLIP@',sha(C/'ClipboardRecovery.exe')).replace('@PASTE@',sha(C/'paste_host.py')))
    runpy.run_path(str(V/'build.py'))
    # Pairing material is created on this machine, after all integrity checks.
    with (F/'pair.bin').open('xb') as key:key.write(secrets.token_bytes(32))
    first=root/'首次接入'
    import json,zlib,base64
    tools=F/'project-shell/tools'
    tools.mkdir(parents=True)
    for name in ('permissions','离线工具库'):
        (tools.parent/name).mkdir()
    for dll in ("vcruntime140.dll","vcruntime140_1.dll"):
        origin=py.with_name(dll)
        if not origin.is_file():raise ValueError("Missing embeddable runtime "+dll)
        shutil.copyfile(origin,tools/dll)
        if sha(tools/dll)!=sha(origin):raise ValueError("Runtime integrity")
    parts={"windows_files.py":text(F/'dev/client.in').replace("PAIR_KEY",(F/'pair.bin').read_bytes().hex())}
    for src in (C/'paste_guest.py',C/'ctrl_v.py',V/'claude_window.py'):
        parts[src.name]=text(src)
    for name,body in parts.items():compile(body,name,'exec')
    bundle=base64.b64encode(zlib.compress(json.dumps(parts,ensure_ascii=False).encode(),9)).decode()
    guest=first/'connect.py'
    save(guest,text(F/'first_run.py').replace('LOCAL_BUNDLE',bundle))
    compile(text(guest),str(guest),'exec')
    save(first/'请勿外传.txt','connect.py 仅供当前工作机首次配对使用，内含本机配对材料。请勿公开或转交。')
    for p in [A/'Worker.ps1',A/'ViewWorker.ps1',H/'host/Common.ps1',Q/'Bridge.cs',V/'Desktop.cs']:
        assert '@ROOT@' not in text(p) and '@PYTHON@' not in text(p)
    assert sha(V/'ClaudeView.exe') in text(A/'ViewWorker.ps1')
    assert sha(F/'relay.py') in text(Q/'Bridge.cs')
    assert w.task(action='status')['changed']==[]
    entries=(A/'ClaudeVM.exe',V/'ClaudeView.exe',A/'Worker.ps1',A/'ViewWorker.ps1',
             H/'host/SetupLauncher.ps1',py.with_name('pythonw.exe'),F/'grants.py',
             F/'choose_project.ps1',F/'host.py',guest)
    save(F/'original/entry-check.txt',''.join(sha(x)+'\t'+str(x.relative_to(root))+'\n' for x in entries))
    print('LOCAL_SETUP_OK')
if __name__=='__main__':setup()
