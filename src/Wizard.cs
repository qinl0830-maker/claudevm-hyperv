using System.Drawing;
using System.Windows.Forms;
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Security.Cryptography;
using System.ServiceProcess;
using System.Text;
using System.Threading;

namespace ClaudeVM.Setup {
 internal static class Launcher {
  static readonly Assembly Self=typeof(Launcher).Assembly;

  static Dictionary<string,string> Manifest(){
   var result=new Dictionary<string,string>(StringComparer.OrdinalIgnoreCase);
   using(var reader=new StreamReader(Self.GetManifestResourceStream("setup-files"),Encoding.UTF8)){
    string line;while((line=reader.ReadLine())!=null){
     if(line.Length<=65||line[64]!='\t')throw new InvalidDataException("文件清单损坏。");
     result.Add(line.Substring(65),line.Substring(0,64));
    }
   }
   return result;
  }
  static void Local(string path){
   for(string part=Path.GetFullPath(path);part!=null;part=Path.GetDirectoryName(part)){
    try{if((File.GetAttributes(part)&FileAttributes.ReparsePoint)!=0)throw new IOException("安装路径含有重定向目录。");}
    catch(FileNotFoundException){}catch(DirectoryNotFoundException){}
   }
  }
  static string Hex(byte[] bytes){return BitConverter.ToString(bytes).Replace("-","");}
  static void ReadPayload(string target,Action<int,string> report){
   var expected=Manifest();
   using(var stream=File.OpenRead(Self.Location))
   using(var archive=new ZipArchive(stream,ZipArchiveMode.Read)){
    long total=0;if(target!=null){
     foreach(var entry in archive.Entries)total=checked(total+entry.Length);
     if(new DriveInfo(Path.GetPathRoot(target)).AvailableFreeSpace<total)throw new IOException("所选磁盘空间不足以展开安装介质。");
    }
    var buffer=new byte[1024*1024];long processed=0,nextProgress=0;
    foreach(var entry in archive.Entries){
     string name=entry.FullName,hash;
     if(!expected.TryGetValue(name,out hash)||name.Contains("\\")||name.Contains(":")||name.StartsWith("/")||Array.Exists(name.Split('/'),p=>p==""||p=="."||p==".."))
      throw new InvalidDataException("发现未登记的安装文件。");
     expected.Remove(name);
     string path=null;
     if(target!=null){
      path=Path.GetFullPath(Path.Combine(target,name.Replace('/','\\')));
      if(!path.StartsWith(target+"\\",StringComparison.OrdinalIgnoreCase))throw new InvalidDataException("安装路径无效。");
      Local(path);Directory.CreateDirectory(Path.GetDirectoryName(path));
     }
     using(var data=entry.Open())
     using(var output=path==null?Stream.Null:new FileStream(path,FileMode.CreateNew,FileAccess.Write,FileShare.None))
     using(var sha=SHA256.Create()){
      int read;long count=0;
      while((read=data.Read(buffer,0,buffer.Length))>0){
       output.Write(buffer,0,read);sha.TransformBlock(buffer,0,read,buffer,0);count+=read;processed+=read;
       if(processed>=nextProgress){if(target!=null)report((int)(processed*87/total),"正在解压并校验安装文件…  "+(processed*100/total)+"%");nextProgress=processed+33554432L;}
      }
      sha.TransformFinalBlock(buffer,0,0);
      if(count!=entry.Length||Hex(sha.Hash)!=hash)throw new InvalidDataException("文件校验失败："+name);
     }
    }
    if(expected.Count!=0)throw new InvalidDataException("部署包文件不完整。");
   }
  }
  static string CheckFolder(string value) {
   string p=value.Trim().TrimEnd('\\');
   if(!System.Text.RegularExpressions.Regex.IsMatch(p,@"^[A-Za-z]:\\[\p{L}\p{Nd}_ .()\\-]+$")||p.Length>84||p.Length<4||p.Substring(3).Contains(@"\\"))
    throw new IOException("请选择本地磁盘上的新文件夹。路径最长 84 个字符，可使用中文、英文、数字、空格、点、括号、短横线和下划线。");
   foreach(var item in p.Substring(3).Split('\\')){
    if(item.Length==0||item.Trim()!=item||item.EndsWith(".")||System.Text.RegularExpressions.Regex.IsMatch(item,@"(?i)^(con|aux|prn|nul|com[1-9]|lpt[1-9])(\.|$)|^(windows|appdata|programdata|claude-cage|claude-novproxy)$"))throw new IOException("路径包含保留名称，请更换安装目录。");
   }
   p=Path.GetFullPath(p);
   if(new DriveInfo(p.Substring(0,3)).DriveType!=DriveType.Fixed)throw new IOException("请选择本机固定磁盘上的空目录。");
   Local(p);
   if(File.Exists(p)||Directory.Exists(p)&&Directory.GetFileSystemEntries(p).Length!=0)throw new IOException("目标目录已有文件。请选择新的空目录，原文件将保留。");
   return p;
  }
  static void Shortcut(string root,string name,string path,string args){
   dynamic shell=Activator.CreateInstance(Type.GetTypeFromProgID("WScript.Shell"));
   dynamic link=shell.CreateShortcut(Path.Combine(root,name+".lnk"));
   link.TargetPath=path;link.WorkingDirectory=Directory.Exists(path)?path:Path.GetDirectoryName(path);
   link.Arguments=args;link.IconLocation=Path.Combine(root,@"Claude-HyperV\app\ClaudeVM.ico")+",0";link.Save();
  }
  static void Install(string input,Action<int,string> report){
   var root=CheckFolder(input);
   if(new System.Security.Principal.WindowsPrincipal(System.Security.Principal.WindowsIdentity.GetCurrent()).IsInRole(System.Security.Principal.WindowsBuiltInRole.Administrator))
    throw new IOException("请以普通用户身份运行安装程序。配置虚拟机时再确认管理员权限。");
   using(var service=new ServiceController("vmms")){
    try{if(service.Status!=ServiceControllerStatus.Running)throw new IOException("请先启动 Hyper-V 虚拟机管理服务。");}
    catch(InvalidOperationException){throw new IOException("请先启用 Hyper-V 平台和管理工具，并按 Windows 提示重启。");}
   }
   string sys=Environment.GetFolderPath(Environment.SpecialFolder.Windows);
   foreach(string lib in new[]{"RdpClientAxHost","RdpClientInterop"}){
    string dll="Microsoft.Virtualization.Client."+lib;
    if(!File.Exists(Path.Combine(sys,@"Microsoft.NET\assembly\GAC_64",dll,"v4.0_10.0.0.0__31bf3856ad364e35",dll+".dll")))throw new IOException("缺少 Hyper-V 桌面管理组件，请先安装 Hyper-V 管理工具。");
   }
   string hv=Path.Combine(root,"Claude-HyperV"),temp=Path.Combine(hv,"tmp");
   string engine=Path.Combine(hv,@"tools\setup-python\python.exe");
   string shell=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.System),@"WindowsPowerShell\v1.0\powershell.exe");
   Directory.CreateDirectory(root);Local(root);
   if(Directory.GetFileSystemEntries(root).Length!=0)throw new IOException("目标目录发生变化，安装已停止。");
   ReadPayload(root,report);
   report(89,"正在生成本机程序和项目目录…");
   Directory.CreateDirectory(temp);
   var start=new ProcessStartInfo(engine,"-I -B -X utf8 \""+Path.Combine(root,"configure.py")+"\""){WorkingDirectory=root,UseShellExecute=false,CreateNoWindow=true,RedirectStandardOutput=true,RedirectStandardError=true};
   foreach(var k in new[]{"TMP","TEMP","APPDATA","LOCALAPPDATA"})start.EnvironmentVariables[k]=temp;
   using(var process=Process.Start(start)){
    var errors=process.StandardError.ReadToEndAsync();var output=process.StandardOutput.ReadToEndAsync();
    process.WaitForExit();
    if(process.ExitCode!=0||!output.Result.Contains("LOCAL_SETUP_OK")){
     File.WriteAllText(Path.Combine(root,"安装错误.txt"),errors.Result+output.Result);
     throw new IOException("程序初始化失败。请检查所选目录中的安装错误.txt。");
    }
   }
   report(98,"正在创建配置、管理和启动入口…");
   string app=Path.Combine(hv,@"app\ClaudeVM.exe"),view=Path.Combine(root,@"Claude-HostFiles\view\ClaudeView.exe");
   Shortcut(root,"配置工作机",shell,"-NoProfile -STA -ExecutionPolicy Bypass -File \""+Path.Combine(hv,@"host\SetupLauncher.ps1")+"\"");
   Shortcut(root,"管理工作台",app,"");Shortcut(root,"接入工作台",app,"--quick");
   Shortcut(root,"启动 Claude",view,"");Shortcut(root,"还原工作机桌面",view,"--desktop");
   Shortcut(hv,"ClaudeVM",app,"");
   report(100,"程序已安装。首次使用请配置线路并部署工作机。");
  }
  class Wizard:Form {
   TextBox path=new TextBox();
   Label message=new Label(),title=new Label(),details=new Label();
   Button browse=new Button(),next=new Button(),cancel=new Button();
   ProgressBar progress=new ProgressBar();
   bool busy,done;
   string root;
   void Add(Control c,string caption,int x,int y,int w,int h){
    c.Text=caption;c.SetBounds(x,y,w,h);Controls.Add(c);
   }
   public Wizard(){
    Text="ClaudeVM 安装程序";Icon=Icon.ExtractAssociatedIcon(Self.Location);
    Font=new Font("Microsoft YaHei UI",10);BackColor=Color.FromArgb(250,249,246);ForeColor=Color.FromArgb(40,39,36);
    AutoScaleDimensions=new SizeF(96,96);AutoScaleMode=AutoScaleMode.Dpi;
    ClientSize=new Size(635,438);StartPosition=FormStartPosition.CenterScreen;
    FormBorderStyle=FormBorderStyle.FixedDialog;MaximizeBox=false;
    var brand=new Label{Font=new Font("Georgia",20,FontStyle.Bold),ForeColor=Color.FromArgb(171,74,44)};
    Add(brand,"ClaudeVM",30,21,400,43);
    title.Font=new Font(Font,FontStyle.Bold);Add(title,"选择安装目录",32,86,550,26);
    Add(path,"",34,119,468,31);
    Add(browse,"浏览…",513,116,87,33);
    Add(details,"程序、虚拟机数据、线路配置和项目将保存在同一目录下。\n安装介质展开约需 7 GiB，虚拟机运行和项目另需可用空间。\n请使用启用了 Hyper-V 平台和管理工具的 64 位 Windows。",32,172,580,88);
    Add(progress,"",35,266,564,9);progress.Visible=false;
    Add(message,"使用前必须准备静态公网出口 IPv4 和 SOCKS5 代理。动态或轮换出口不适用。\n新电脑需要重新配置线路、配对和登录。",32,293,570,68);
    Add(cancel,"取消",320,373,120,40);Add(next,"安装",453,373,147,40);
    next.BackColor=Color.FromArgb(170,74,44);next.FlatStyle=FlatStyle.Flat;next.ForeColor=Color.White;
    AcceptButton=next;CancelButton=cancel;
    FormClosing+=delegate(object o,FormClosingEventArgs a){a.Cancel=busy;};
    browse.Click+=delegate{using(var picker=new FolderBrowserDialog{Description="选择安装文件夹。已有内容的目录下将自动使用 ClaudeVM 子目录。",ShowNewFolderButton=true}){
     if(picker.ShowDialog(this)==DialogResult.OK){try{string s=picker.SelectedPath;path.Text=Directory.GetFileSystemEntries(s).Length==0?s:Path.Combine(s,"ClaudeVM");}catch{message.Text="所选文件夹不可用。";}}}};
    cancel.Click+=delegate{if(done)Process.Start("explorer.exe","\""+root+"\"");else Close();};
    next.Click+=async delegate{
     if(done){try{Process.Start(new ProcessStartInfo(Path.Combine(root,"配置工作机.lnk")){UseShellExecute=true});Close();}catch{message.Text="请从安装目录打开「配置工作机」。";}return;}
     try{
      root=CheckFolder(path.Text);path.Text=root;
      busy=true;next.Enabled=cancel.Enabled=browse.Enabled=path.Enabled=false;
      message.ForeColor=ForeColor;message.Text="正在检查安装条件…";progress.Visible=true;progress.Value=0;
      await System.Threading.Tasks.Task.Run(()=>Install(root,(n,s)=>BeginInvoke((Action)(()=>{progress.Value=n;message.Text=s;}))));
      done=true;title.Text="安装完成";next.Text="配置工作机";cancel.Text="打开目录";
      details.Text="首次使用    配置工作机，填写线路并按提示完成部署。\n日常使用    打开「启动 Claude」直接进入工作机应用。\n管理配置    打开「管理工作台」查看状态、调整线路或安全关机。";
     }catch(Exception ex){message.ForeColor=Color.Firebrick;message.Text=ex.Message;path.Enabled=browse.Enabled=true;progress.Visible=false;}
     finally{busy=false;next.Enabled=cancel.Enabled=true;}
    };
   }
  }
  [STAThread]static int Main(string[] args){
   if(args.Length==1&&args[0]=="--verify"){try{ReadPayload(null,delegate{});return 0;}catch{return 1;}}
   if(args.Length!=0)return 2;
   Application.EnableVisualStyles();Application.SetCompatibleTextRenderingDefault(false);
   Application.Run(new Wizard());return 0;
  }
 }
}
