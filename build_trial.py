"""Produce a local-only, portable review trial with no VMs, account, secrets or network."""
from pathlib import Path
import os
import sys
import hashlib
import subprocess
import shutil
from demo_samples import samples

src=Path(__file__).resolve().parent
hf=src/"src/Claude-HostFiles"
hv=src/"src/Claude-HyperV"


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream,"sha256").hexdigest().upper()


def copy_tree(source,target):
    if not source.is_dir():
        raise FileNotFoundError(source)
    for path in source.rglob("*"):
        if path.resolve()!=path:
            raise ValueError("redirected input")
        if path.is_file() and "__pycache__" not in path.parts and path.suffix not in (".pyc",".pyo"):
            out=target/path.relative_to(source)
            out.parent.mkdir(parents=True,exist_ok=True)
            shutil.copyfile(path,out)


def build(inputs,output):
    if output.exists() or output.is_relative_to(src) or output.is_relative_to(inputs):
        raise ValueError("Choose a fresh output directory outside source and dependencies.")
    folder=output/"离线审阅"
    runtime=folder/"runtime"
    app=folder/"审阅程序"
    samples_path=app/"samples"
    temp=output/"tmp"
    for d in (runtime,app,samples_path,temp,folder/"样本项目"):
        d.mkdir(parents=True)
    for var in ("TEMP","TMP","LOCALAPPDATA","APPDATA"):
        os.environ[var]=str(temp)
    samples(samples_path)
    copy_tree(inputs/"tools/setup-python",runtime)
    for name in ("PIL","lxml","pillow.libs","lxml.libs"):
        item=inputs/"tools/py"/name
        if item.exists():
            copy_tree(item,runtime/name)
    for info in (inputs/"tools/py").glob("*.dist-info"):
        if info.name.split("-")[0].lower() in ("lxml","pillow"):
            copy_tree(info,runtime/info.name)
    (runtime/"python313._pth").write_bytes(b"python313.zip\n.\n")
    for name in ("files.py","formats.py","places.py","changes.py","copies.py","grants.py","review_batches.py","review_local.py","multi_edit.py","copy_desk.py"):
        shutil.copyfile(hf/name,app/name)
    shutil.copyfile(src/"trial/project_sample.py",app/"project_sample.py")
    shutil.copyfile(hf/"project_profile.py",app/"project_profile.py")
    shutil.copyfile(hv/"host/handoff.py",app/"handoff.py")
    files=app/"files.py"
    code=files.read_text("utf-8")
    old='PROJECTS = Path(r"@ROOT@\\Projects")'
    assert old in code
    files.write_bytes(code.replace(old,'PROJECTS = BASE.parent/"样本项目"').encode())
    fx=Path(os.environ["SystemRoot"])/"Microsoft.NET/Framework64/v4.0.30319"
    def csc(path,*opts):
        subprocess.run([fx/"csc.exe","/nologo","/optimize+","/platform:x64","/warnaserror+","/codepage:65001","/target:winexe",
            "/win32manifest:"+str(hv/"app/desktop.manifest"),"/win32icon:"+str(hv/"app/ClaudeVM.ico"),
            "/out:"+str(path),*opts],check=True,cwd=output,creationflags=subprocess.CREATE_NO_WINDOW)
    dialog=app/"BatchWindow.exe"
    csc(dialog,*["/reference:"+str(fx/"WPF"/(lib+".dll")) for lib in ("WindowsBase","PresentationCore","PresentationFramework")],
        "/reference:System.Xaml.dll","/reference:System.Web.Extensions.dll",
        "/resource:"+str(hf/"BatchWindow.xaml")+",BatchWindow.xaml",hf/"BatchWindow.cs")
    ui=app/"review_local.py"
    ui.write_bytes(ui.read_text("utf-8").replace("@BATCH_SHA256@",sha(dialog)).encode())
    desk=app/"CopyDesk.exe"
    csc(desk,*["/reference:"+str(fx/"WPF"/(lib+".dll")) for lib in ("WindowsBase","PresentationCore","PresentationFramework")],
        "/reference:System.Xaml.dll","/reference:System.Web.Extensions.dll","/main:ClaudeVM.CopyDesk",
        "/resource:"+str(hf/"CopyDesk.xaml")+",CopyDesk.xaml",hf/"BatchWindow.cs",hf/"CopyDesk.cs")
    worker=app/"copy_desk.py"
    worker.write_bytes(worker.read_text("utf-8").replace("@DESK_SHA256@",sha(desk)).encode())
    (folder/"使用说明.txt").write_text(
        "「文件工作台」可拖入本地 DOCX、XLSX、PPTX、TXT、MD 文件。输入查找和替换文字，预览后选中要导出的文件。"
        "副本保存在旁边的「导出文件」目录，源文件不会被改写。首次可点「用三份样本试试」。\n"
        "「项目概况」从开始页进入。拖入一个文件夹即可按类型查看本层数量和体积，不复制或上传，不改变项目授权。\n"
        "「开始审阅」使用额外一组内置样本演练写回、冲突检查和撤销。不要把个人文件放进「样本项目」。\n"
        "本机处理，无需虚拟机或登录。使用普通 Windows 用户打开。保留整套文件，程序未签名，仅供本地测试，请勿分发使用过的目录。",encoding="utf-8-sig")
    ledger=output/"trial.tsv"
    ledger.write_bytes("".join(sha(p)+"\t"+str(p.relative_to(folder))+"\n" for p in sorted(folder.rglob("*")) if p.is_file()).encode())
    exe=folder/"开始审阅.exe"
    csc(exe,"/reference:System.Windows.Forms.dll","/resource:"+str(ledger)+",manifest",src/"trial/Launch.cs")
    subprocess.run([exe,"--verify"],cwd=folder,check=True,creationflags=subprocess.CREATE_NO_WINDOW)
    print(sha(exe),exe)
    standalone=folder/"文件工作台.exe"
    csc(standalone,"/define:FILE_DESK","/reference:System.Windows.Forms.dll",
        *["/reference:"+str(fx/"WPF"/(lib+".dll")) for lib in ("WindowsBase","PresentationCore","PresentationFramework")],
        "/reference:System.Xaml.dll","/reference:System.Web.Extensions.dll",
        "/resource:"+str(src/"trial/Project.xaml")+",Project.xaml","/resource:"+str(ledger)+",manifest",
        src/"trial/Launch.cs",src/"trial/Project.cs")
    subprocess.run([standalone,"--verify"],cwd=folder,check=True,creationflags=subprocess.CREATE_NO_WINDOW)
    print(sha(standalone),standalone)


if __name__=="__main__":
    build(*(Path(v).resolve() for v in sys.argv[1:]))
