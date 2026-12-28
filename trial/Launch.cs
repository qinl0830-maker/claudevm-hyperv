using System;
using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Text;
using System.Security.Principal;
using System.Security.Cryptography;
using System.Windows.Forms;

static class Trial {
    static string basePath = Path.GetFullPath(AppDomain.CurrentDomain.BaseDirectory);
    static void CheckLocal(string path) {
        for(string part=Path.GetFullPath(path);part!=null;part=Path.GetDirectoryName(part)) {
            if((File.GetAttributes(part)&FileAttributes.ReparsePoint)!=0)throw new IOException();
        }
    }
    [STAThread] static int Main(string[] args) {
        try {
            if(new WindowsPrincipal(WindowsIdentity.GetCurrent()).IsInRole(WindowsBuiltInRole.Administrator)||
               new DriveInfo(Path.GetPathRoot(basePath)).DriveType!=DriveType.Fixed)throw new InvalidOperationException();
            CheckLocal(basePath);
            using(var data=Assembly.GetExecutingAssembly().GetManifestResourceStream("manifest"))
            using(var reader=new StreamReader(data,Encoding.UTF8))
            using(var sha=SHA256.Create()) {
                string line;
                while((line=reader.ReadLine())!=null) {
                    string path=Path.Combine(basePath,line.Substring(65));CheckLocal(path);
                    using(var input=File.OpenRead(path)){
                        if(!BitConverter.ToString(sha.ComputeHash(input)).Replace("-","").Equals(line.Substring(0,64)))throw new IOException();
                    }
                }
            }
            if(args.Length==1 && args[0]=="--verify")return 0;
#if FILE_DESK
            bool browse=args.Length==1 && args[0]=="--project";
            if(args.Length!=0 && !browse)return 3;
#else
            if(args.Length!=0)return 3;
#endif
            var scratch=Path.Combine(basePath,@"runtime\tmp");
            Directory.CreateDirectory(scratch);CheckLocal(scratch);
#if FILE_DESK
            if(browse){ClaudeVM.ProjectView.Open(basePath);return 0;}
            const string module=@"审阅程序\copy_desk.py";
#else
            const string module=@"审阅程序\review_local.py";
#endif
            var p=new ProcessStartInfo(Path.Combine(basePath,@"runtime\pythonw.exe"),
                                        "-I -B -X utf8 \""+Path.Combine(basePath,module)+"\"");
            p.WorkingDirectory=basePath;p.UseShellExecute=false;p.CreateNoWindow=true;
            foreach(string v in new[]{"TEMP","TMP","APPDATA","LOCALAPPDATA"})p.EnvironmentVariables[v]=scratch;
            using(var child=Process.Start(p)){child.WaitForExit();return child.ExitCode;}
        } catch {
            if(args.Length==0||(args.Length==1&&args[0]=="--project"))MessageBox.Show("请使用普通用户打开完整的本地体验目录，保留原有文件结构。","ClaudeVM · 离线样本",MessageBoxButtons.OK,MessageBoxIcon.Warning);
            return 2;
        }
    }
}
