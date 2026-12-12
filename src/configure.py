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
    guest=first/'windows_files.py'
    save(guest,text(F/'dev/client.in').replace('PAIR_KEY',(F/'pair.bin').read_bytes().hex()))
    save(first/'01_connect.py',text(F/'connect_claude.py').replace('@CLIENT@',sha(guest).lower()).replace('请在 Windows 启动项目读写服务。','请继续启用粘贴和独立窗口。'))
    for src,name in [(C/'paste_guest.py','02_paste.py'),(C/'ctrl_v.py','03_ctrl_v.py'),(V/'claude_window.py','04_window.py')]:shutil.copyfile(src,first/name)
    for p in first.glob('*.py'):compile(text(p),str(p),'exec')
    for p in [A/'Worker.ps1',A/'ViewWorker.ps1',H/'host/Common.ps1',Q/'Bridge.cs',V/'Desktop.cs']:
        assert '@ROOT@' not in text(p) and '@PYTHON@' not in text(p)
    assert sha(V/'ClaudeView.exe') in text(A/'ViewWorker.ps1')
    assert sha(F/'relay.py') in text(Q/'Bridge.cs')
    assert w.task(action='status')['changed']==[]
    print('LOCAL_SETUP_OK')
if __name__=='__main__':setup()
