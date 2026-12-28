"""Fixed Windows workbench actions. No project commands or build scripts."""
import sys,os,json,threading,time,uuid,shutil,difflib,subprocess,re,ctypes
from pathlib import Path
import files as f
BASE=f.BASE
DEV=BASE/'dev'
APP=f.VM/'app'
LIVE=APP/'ClaudeVM.exe'
ENTRY=APP/'Claude 一键启动.exe'
WIN=Path(os.environ['SystemRoot'])
FX=WIN/'Microsoft.NET/Framework64/v4.0.30319'
NAMES='Desktop.cs Bridge.cs SessionWindow.cs WatchHistory.cs Files.cs UserGuide.cs Desktop.xaml'.split()
gate=threading.Lock()
active={}
def sha(p):return f.digest(f.policy.local(p).read_bytes())
def sources():
    return {n:f.read(f.check(f.PROJECTS,'工作台源码/'+n)) for n in NAMES}
def fingerprint(src):return f.digest(b''.join(bytes.fromhex(f.digest(src[n])) for n in NAMES))
def difference(src):
    lines=[]
    for n,data in src.items():
        old=(DEV/'baseline'/n).read_bytes()
        if data!=old:
            lines.extend(difflib.unified_diff(old.decode('utf8').splitlines(True),data.decode('utf8').splitlines(True),'原版/'+n,'候选/'+n))
    return ''.join(lines)
def execute(job,args):
    env=dict(os.environ,**{k:str(job) for k in ('TEMP','TMP','APPDATA','LOCALAPPDATA')},PSModuleAnalysisCachePath=str(job/'module.cache'))
    p=subprocess.run(args,cwd=job,env=env,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=25,creationflags=subprocess.CREATE_NO_WINDOW)
    out=p.stdout.decode('utf-8','replace')[:4000]
    if p.returncode:raise ValueError(out or 'process failed')
    return out
def compile_exe(job,out,extra):
    execute(job,[FX/'csc.exe','/nologo','/utf8output','/optimize+','/platform:x64','/codepage:65001','/warnaserror+','/target:winexe',
        '/win32manifest:'+str(APP/'desktop.manifest'),'/win32icon:'+str(APP/'ClaudeVM.ico'),'/reference:System.Windows.Forms.dll','/out:'+out,*extra])
def build():
    src=sources()
    job=DEV/'jobs'/uuid.uuid4().hex
    job.mkdir()
    for n,b in src.items():(job/n).write_bytes(b)
    refs=[FX/'WPF'/(name+'.dll') for name in ['WindowsBase','PresentationCore','PresentationFramework']]
    for name in ['RdpClientAxHost','RdpClientInterop']:
        lib='Microsoft.Virtualization.Client.'+name
        refs.append(WIN/'Microsoft.NET/assembly/GAC_64'/lib/'v4.0_10.0.0.0__31bf3856ad364e35'/(lib+'.dll'))
    opts=['/reference:'+str(p) for p in refs+['System.Security.dll','System.Drawing.dll','System.Xaml.dll','System.Web.Extensions.dll']]
    compile_exe(job,'ClaudeVM.exe',opts+['/resource:Desktop.xaml,Desktop.xaml',*NAMES[:-1],APP/'NetworkForm.cs',APP/'Theme.cs',APP/'Login.cs'])
    info=dict(build_id=job.name,source_sha256=fingerprint(src),artifact=sha(job/'ClaudeVM.exe'),state='built',tested=False)
    save(job,info)
    return info
def save(job,info):
    tmp=job/'new.json'
    tmp.write_text(json.dumps(info),'utf8')
    tmp.replace(job/'state.json')
def verify(job,info):
    src=sources()
    if fingerprint(src)!=info['source_sha256'] or sha(job/'ClaudeVM.exe')!=info['artifact']:raise ValueError('源码或程序已更改，请重新编译')
    return src
def test(job):
    shutil.copyfile(BASE/'quick/EntryTests.ps1',job/'EntryTests.ps1')
    ps=WIN/'System32/WindowsPowerShell/v1.0/powershell.exe'
    return ''.join(execute(job,[ps,'-NoProfile','-NonInteractive','-ExecutionPolicy','Bypass','-STA','-File',script]) for script in [job/'EntryTests.ps1',DEV/'Preview.ps1'])
def publish(source,expected,live,entry):
    stage=DEV/'releases'/uuid.uuid4().hex
    stage.mkdir()
    shutil.copyfile(source,stage/'ClaudeVM.exe')
    shutil.copyfile(LIVE,stage/'before.exe')
    shutil.copyfile(ENTRY,stage/'previous-launcher.exe')
    if sha(stage/'ClaudeVM.exe')!=expected or sha(stage/'before.exe')!=live or sha(stage/'previous-launcher.exe')!=entry:raise ValueError('版本冲突')
    orig=BASE/'original/ClaudeVM.exe'
    code=(BASE/'quick/Launcher.in').read_text('utf8').replace(str(BASE/'quick'),str(stage))
    code=code.replace(r'File.Copy(stage+@"\..\original\ClaudeVM.exe",test,true);',r'File.Copy(stage+@"\before.exe",test,true);')
    code=code.replace(r'Install(target,stage+@"\..\original\ClaudeVM.exe",current,old);','Install(target,@"'+str(orig)+'",Digest(target)==old?old:current,"'+sha(orig).upper()+'");')
    code=code.replace('OLD_HASH',live.upper()).replace('NEW_HASH',expected.upper())
    (stage/'Launcher.cs').write_text(code,'utf8')
    compile_exe(stage,'Launcher.exe',['Launcher.cs'])
    execute(stage,[stage/'Launcher.exe','--verify'])
    if sha(stage/'verification.tmp')!=expected or sha(LIVE)!=live or sha(ENTRY)!=entry:raise ValueError('发布校验失败')
    shutil.copyfile(stage/'Launcher.exe',stage/'next.exe')
    os.replace(stage/'next.exe',ENTRY)
    return str(stage)
def recognized(p,name):
    current=sha(p)
    if current==sha(DEV/'baseline'/name) or any(sha(x)==current for x in (DEV/'releases').glob('*/'+name)):return current
    raise ValueError('本机版本未知，已停止发布')
def worker(job,info,action):
    try:
        from dev.review import confirm
        rollback=action=='rollback'
        deploy=action in ('deploy','rollback')
        diff='' if rollback else difference(verify(job,info))
        if deploy:
            live=recognized(LIVE,'ClaudeVM.exe')
            entry=recognized(ENTRY,'Launcher.exe')
        if deploy or diff:
            title={'rollback':'恢复稳定版工作台','deploy':'发布工作台版本'}.get(action,'测试工作台代码')
            note='将更新 Claude-HyperV\\app 里的「Claude 一键启动.exe」，双击它就切换工作台。工作台包含需要管理员权限的组件。' if deploy else '候选代码将在 Windows 当前用户权限下运行，具备该用户的文件和网络访问权限。'
            if not confirm(title,note+' 仅批准已审查的代码。版本 '+job.name,diff or '使用已核对的稳定版源码或程序。'):
                info.update(state='cancelled')
                return
        if not rollback:verify(job,info)
        if deploy:
            source=DEV/'baseline/ClaudeVM.exe' if rollback else job/'ClaudeVM.exe'
            publish(source,info['artifact'],live,entry)
            info.update(state='queued_for_next_launch')
        else:
            log=test(job)
            verify(job,info)
            info.update(state='passed',tested=True,log=log,preview=sha(job/'preview.png'))
    except Exception as e:info.update(state='failed',error=str(e)[:4000] if type(e)==ValueError else type(e).__name__)
    finally:
        try:save(job,info)
        finally:active.clear();gate.release()
def task(action,build_id=None):
    if ctypes.windll.shell32.IsUserAnAdmin():raise ValueError('普通用户权限限定')
    if build_id is not None and not re.fullmatch('[0-9a-f]{32}',build_id):raise ValueError('build_id')
    if action=='status' and build_id is None:
        src=sources()
        return dict(project=str(f.PROJECTS/'工作台源码'),source_sha256=fingerprint(src),changed=[n for n in NAMES if src[n]!=(DEV/'baseline'/n).read_bytes()],active=dict(active))
    if action=='status':
        if active.get('build_id')==build_id:return dict(active)
        job=f.policy.local(DEV/'jobs'/build_id)
        info=json.loads((job/'state.json').read_bytes())
        if info['state']=='passed' and sha(job/'preview.png')==info['preview']:info.update(f.fmt.read((job/'preview.png').read_bytes(),'.png'))
        return info
    if not gate.acquire(False):raise ValueError('工作台任务正在运行')
    launched=False
    try:
        if action=='build' and build_id is None:return build()
        if action=='rollback' and build_id is None:
            job=DEV/'jobs'/uuid.uuid4().hex
            job.mkdir()
            info=dict(build_id=job.name,artifact=sha(DEV/'baseline/ClaudeVM.exe'),tested=False,rollback=True)
        elif action in ('test','run','deploy') and build_id:
            job=f.policy.local(DEV/'jobs'/build_id)
            info=json.loads((job/'state.json').read_bytes())
            if info.get('rollback'):raise ValueError('invalid build')
            verify(job,info)
            if action=='deploy' and not info['tested']:raise ValueError('请先测试')
            if action!='deploy':info['tested']=False
        else:raise ValueError('action or build_id')
        info.pop('error',None)
        active.update(build_id=job.name,state='pending',action=action)
        result=dict(active)
        threading.Thread(target=worker,args=(job,info,action),daemon=True).start()
        launched=True
        return result
    finally:
        if not launched:active.clear();gate.release()
