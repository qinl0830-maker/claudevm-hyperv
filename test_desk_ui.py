"""Build-time smoke checks for the native offline desk, not a deployed VM."""
import os, sys, subprocess, tempfile, json, unittest, xml.etree.ElementTree as ET
from pathlib import Path
from demo_samples import samples, NAMES

ROOT=Path(__file__).resolve().parent
HF=ROOT/"src/Claude-HostFiles"
FX=Path(os.environ['SYSTEMROOT'])/'Microsoft.NET/Framework64/v4.0.30319'

def compile_desk(exe):
    subprocess.run([str(FX/'csc.exe'),'/nologo','/warnaserror+','/codepage:65001','/platform:x64','/target:winexe',
        *['/reference:'+str(FX/'WPF'/(x+'.dll')) for x in ('WindowsBase','PresentationCore','PresentationFramework')],
        '/reference:System.Xaml.dll','/reference:System.Web.Extensions.dll','/main:ClaudeVM.CopyDesk',
        '/resource:'+str(HF/'CopyDesk.xaml')+',CopyDesk.xaml','/out:'+str(exe),
        str(HF/'BatchWindow.cs'),str(HF/'CopyDesk.cs')],cwd=exe.parent,check=True,capture_output=True,creationflags=subprocess.CREATE_NO_WINDOW)

@unittest.skipUnless(FX.is_dir(),"Windows .NET Framework")
class Window(unittest.TestCase):
    def test_render_uses_own_samples_without_creating_or_saving(self):
        with tempfile.TemporaryDirectory(dir=ROOT) as td:
            stage=Path(td)
            files=stage/'资料'
            files.mkdir()
            samples(files)
            app=stage/'CopyDesk.exe'
            self.assertTrue((HF/"CopyDesk.xaml").exists(),"missing UI")
            compile_desk(app)
            initial={"state":"ready","samples":[str(files/name) for name in NAMES]}
            for mode in ("--render","--compact"):
                result=subprocess.run([str(app),mode],input=(json.dumps(initial)+"\n").encode(),capture_output=True,
                    timeout=18,check=True,cwd=stage,creationflags=subprocess.CREATE_NO_WINDOW)
                self.assertEqual(b"\x89PNG",result.stdout[:4])
            self.assertEqual({files,app},set(stage.iterdir()))
