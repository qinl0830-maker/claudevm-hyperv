"""Build the optional one-click start page around a local file desk and optional VM installer."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from build_trial import src, hv, sha

def make(folder):
    folder=Path(folder).resolve(strict=True)
    exe=folder/"ClaudeVM.exe"
    if exe.exists():
        raise FileExistsError(exe)
    entries=[folder/p for p in ("文件工作台/文件工作台.exe","文件工作台/开始审阅.exe","安装程序/ClaudeVM-Setup.exe")]
    digests=[]
    for i,p in enumerate(entries):
        if p.resolve()!=p or (not p.is_file() and i!=2):
            raise ValueError("Expected compiled file desk and optional installer on local storage")
        digests.append(sha(p) if p.is_file() else "-")
    fx=Path(os.environ["SystemRoot"])/"Microsoft.NET/Framework64/v4.0.30319"
    with tempfile.TemporaryDirectory(dir=folder) as temp:
        manifest=Path(temp)/"targets"
        manifest.write_bytes(("\n".join(digests)+"\n").encode("ascii"))
        libs=("System.Security","System.ServiceProcess","System.Management","System.IO.Compression",
              "System.Windows.Forms","System.Drawing","Microsoft.CSharp","System.Web.Extensions","System.Xaml")
        env=dict(os.environ,TEMP=temp,TMP=temp,LOCALAPPDATA=temp,APPDATA=temp)
        subprocess.run([fx/"csc.exe","/nologo","/optimize+","/platform:x64","/warnaserror+","/codepage:65001",
                        "/target:winexe","/main:ClaudeVM.Home",
                        *["/reference:"+name+".dll" for name in libs],
                        *["/reference:"+str(fx/"WPF"/(name+".dll")) for name in ("WindowsBase","PresentationCore","PresentationFramework")],
                        "/win32manifest:"+str(hv/"app/desktop.manifest"),"/win32icon:"+str(hv/"app/ClaudeVM.ico"),
                        "/resource:"+str(src/"trial/Home.xaml")+",Home.xaml",
                        "/resource:"+str(manifest)+",targets","/out:"+str(exe),src/"src/Wizard.cs",src/"src/Update.cs",src/"trial/Home.cs"],
                       cwd=temp,env=env,check=True,creationflags=subprocess.CREATE_NO_WINDOW)
        subprocess.run([exe,"--verify"],timeout=90,cwd=folder,env=env,check=True,creationflags=subprocess.CREATE_NO_WINDOW)
    return exe

if __name__=="__main__":
    print(make(sys.argv[1]))
