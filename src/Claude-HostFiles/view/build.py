from pathlib import Path
import hashlib,subprocess,os
V=Path(__file__).resolve().parent
Q=V.parent/'quick';A=V.parent.parent/'Claude-HyperV/app';H=A.parent/'host';C=V.parent/'clipboard'
def read(p):return p.read_text(encoding='utf-8-sig')
def write(p,t):p.write_text(t,encoding='utf-8-sig' if p.suffix=='.ps1' else 'utf-8')
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest().upper()
def sub(t,a,b):
    assert a in t,a
    return t.replace(a,b)
exe=str(V/'ClaudeView.exe')
windir=Path(os.environ['windir'])
def build(name,files,refs):
    subprocess.run([windir/'Microsoft.NET/Framework64/v4.0.30319/csc.exe','/platform:x64','/nologo','/codepage:65001','/optimize+','/target:winexe','/win32icon:'+str(A/'ClaudeVM.ico'),'/win32manifest:'+str(A/'desktop.manifest'),'/out:'+str(V/name),*['/reference:'+r for r in refs],*files],cwd=V,check=True)
title='Claude VM · 工作机桌面'
write(V/'ClipboardRecovery.cs',sub(sub(read(C/'ClipboardRecovery.cs'),str(A/'ClaudeVM.exe'),exe),title,'Claude'))
write(V/'paste_host.py',sub(sub(read(C/'paste_host.py'),"ROOT/'app/ClaudeVM.exe'","HERE/'ClaudeView.exe'"),title,'Claude'))
build('ClipboardRecovery.exe',['ClipboardRecovery.cs'],['System.Windows.Forms.dll'])
t=read(Q/'Bridge.cs')
t=sub(t,'Process helper;','Process helper; internal bool Exited {get{return helper==null||helper.HasExited;}}')
t=sub(t,'status|open|select|create|prepare|send|receive|sync|stop','status|open|focus')
t=sub(t,r'Home+"\\Worker.ps1',r'Home+"\\ViewWorker.ps1')
write(V/'Bridge.cs',t)
t=read(Q/'Desktop.cs')
f=t[t.index('Process projectHost;'):t.index('void StopFiles()')]
f=f[:f.index('if(!takeover)')]+'return true;\n   }\n   '+f[f.index('if(state!="listening")'):]
f=f.replace('StartFiles(bool takeover=true)','StartFiles()')
f=f.replace('await StartFiles(false);','await StartFiles();')
# The viewer can only reconnect while its original, authorized broker is alive.
f=f.replace('return connected&&!busy&&Quick&&win.IsLoaded;', 'return recovering&&!IsDisposed&&!Disposing&&IsHandleCreated&&!link.Exited;')
t=sub(read(V/'Desktop.in'),'FILE_METHODS',f)
digest=sha(V/'window_host.py')
write(V/'Desktop.cs',t.replace('HOST_DIGEST',digest))
write(V/'SessionWindow.cs',read(V/'SessionWindow.in'))
refs=['System.Security.dll','System.Windows.Forms.dll','System.Drawing.dll','System.Web.Extensions.dll']
for n in ('RdpClientAxHost','RdpClientInterop'):
    a='Microsoft.Virtualization.Client.'+n
    refs.append(str(windir/'Microsoft.NET/assembly/GAC_64'/a/'v4.0_10.0.0.0__31bf3856ad364e35'/(a+'.dll')))
build('ClaudeView.exe',['Desktop.cs','Bridge.cs','SessionWindow.cs',A/'Files.cs',A/'Login.cs'],refs)
t=read(A/'Worker.ps1')
i=t.index(' if($request.op -eq \'sync\'')
j=t.index('  $hash=',i)
owner=t[t.index('  $brokerId=',i):j]
owner=sub(sub(owner,r'"$Root\app\ClaudeVM.exe"',"'"+exe+"'"),"$broker.Name -ine 'ClaudeVM.exe'","$broker.Name -ine 'ClaudeView.exe'")
t=t[:i]+owner+'''  if($broker.ExecutablePath -ine $owner.Path -or (Get-FileHash -LiteralPath $owner.Path).Hash -cne '%s'){throw 'Invalid executable'}
  if($request.op -cnotin @('open','status','focus')){throw 'Invalid request'}
  if($request.op -ceq 'focus'){
%s
   $result=Invoke-ViewFocus $request
  }else{$result=InvokeDesk $request}
  if($request.op -eq 'open'){
'''%(sha(V/'ClaudeView.exe'),read(V/'Focus.ps1').replace('HOST_DIGEST',digest))+t[j:]
t=sub(t,'Watch-DesktopNetwork.ps1','Watch-ViewNetwork.ps1')
for file in ('ClipboardRecovery.exe','paste_host.py'):
    t=sub(sub(t,str(C/file),str(V/file)),sha(C/file),sha(V/file))
write(A/'ViewWorker.ps1',t)
write(H/'Watch-ViewNetwork.ps1',sub(read(H/'Watch-DesktopNetwork.ps1'),r'"$Root\app\ClaudeVM.exe"',"'"+exe+"'"))
write(V/'EntryTests.ps1',sub(read(Q/'EntryTests.ps1'),r'$PSScriptRoot\ClaudeVM.exe',r'$PSScriptRoot\ClaudeView.exe'))
print('built',sha(V/'ClaudeView.exe'))
