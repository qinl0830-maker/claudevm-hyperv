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
  static string CheckFolder(string value,bool existing=false) {
   string p=value.Trim().TrimEnd('\\');
   if(!System.Text.RegularExpressions.Regex.IsMatch(p,@"^[A-Za-z]:\\[\p{L}\p{Nd}_ .()\\-]+$")||p.Length>84||p.Length<4||p.Substring(3).Contains(@"\\"))
    throw new IOException("请选择本地磁盘上的新文件夹。路径最长 84 个字符，可使用中文、英文、数字、空格、点、括号、短横线和下划线。");
   foreach(var item in p.Substring(3).Split('\\')){
    if(item.Length==0||item.Trim()!=item||item.EndsWith(".")||System.Text.RegularExpressions.Regex.IsMatch(item,@"(?i)^(con|aux|prn|nul|com[1-9]|lpt[1-9])(\.|$)|^(windows|appdata|programdata|claude-cage|claude-novproxy)$"))throw new IOException("路径包含保留名称，请更换安装目录。");
   }
   p=Path.GetFullPath(p);
   if(new DriveInfo(p.Substring(0,3)).DriveType!=DriveType.Fixed)throw new IOException("请选择本机固定磁盘上的空目录。");
   Local(p);
   if(File.Exists(p)||!existing&&Directory.Exists(p)&&Directory.GetFileSystemEntries(p).Length!=0)throw new IOException("目标目录已有文件。请选择新的空目录，原文件将保留。");
   return p;
  }
  static void Shortcut(string root,string name,string path,string args){
   string shortcut=Path.Combine(root,name+".lnk");
   Local(shortcut);Local(path);
   if(!File.Exists(path))throw new IOException("缺少 "+name+" 的目标文件。请在独立空目录重新构建。");
   if(File.Exists(shortcut))return;
   dynamic shell=Activator.CreateInstance(Type.GetTypeFromProgID("WScript.Shell"));
   dynamic link=shell.CreateShortcut(Path.Combine(root,name+".lnk"));
   link.TargetPath=path;link.WorkingDirectory=Directory.Exists(path)?path:Path.GetDirectoryName(path);
   link.Arguments=args;link.IconLocation=Path.Combine(root,@"Claude-HyperV\app\ClaudeVM.ico")+",0";link.Save();
  }
  static void Install(string input,Action<int,string> report){
   var root=CheckFolder(input);
   if(new System.Security.Principal.WindowsPrincipal(System.Security.Principal.WindowsIdentity.GetCurrent()).IsInRole(System.Security.Principal.WindowsBuiltInRole.Administrator))
    throw new IOException("请以普通用户身份运行安装程序。配置虚拟机时再确认管理员权限。");
   Prerequisites();
   string hv=Path.Combine(root,"Claude-HyperV"),temp=Path.Combine(hv,"tmp");
   string engine=Path.Combine(hv,@"tools\setup-python\python.exe");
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
   Links(root);
   CacheLinks(root);
   report(99,"正在记录未部署安装的校验清单…");
   RegisterFresh(root);
   report(100,"程序已安装。首次使用请配置线路并部署工作机。");
  }
  static void Links(string root){
   string hv=Path.Combine(root,"Claude-HyperV");
   string shell=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.System),@"WindowsPowerShell\v1.0\powershell.exe");
   string app=Path.Combine(hv,@"app\ClaudeVM.exe"),view=Path.Combine(root,@"Claude-HostFiles\view\ClaudeView.exe");
   Shortcut(root,"配置工作机",shell,"-NoProfile -STA -ExecutionPolicy Bypass -File \""+Path.Combine(hv,@"host\SetupLauncher.ps1")+"\"");
   Shortcut(root,"管理工作台",app,"");Shortcut(root,"接入工作台",app,"--quick");
   Shortcut(root,"启动 Claude",view,"");Shortcut(root,"还原工作机桌面",view,"--desktop");
   Shortcut(hv,"ClaudeVM",app,"");
   Shortcut(root,"项目工具授权",Path.Combine(hv,@"tools\setup-python\pythonw.exe"),"-I -B -X utf8 \""+Path.Combine(root,@"Claude-HostFiles\grants.py")+"\"");
  }
  static string Prerequisites(){
   string sys=Environment.GetFolderPath(Environment.SpecialFolder.Windows);
   if(!Environment.Is64BitOperatingSystem||!String.Equals(Environment.GetEnvironmentVariable("PROCESSOR_ARCHITECTURE"),"AMD64",StringComparison.OrdinalIgnoreCase))
    throw new IOException("仅支持 x64 Windows。");
   if(!File.Exists(Path.Combine(sys,@"Microsoft.NET\Framework64\v4.0.30319\csc.exe")))
    throw new IOException("缺少 .NET Framework 4.x 编译器。请先修复 Windows 组件。");
   foreach(var lib in new[]{"RdpClientAxHost","RdpClientInterop"}){
    string dll="Microsoft.Virtualization.Client."+lib;
    if(!File.Exists(Path.Combine(sys,@"Microsoft.NET\assembly\GAC_64",dll,"v4.0_10.0.0.0__31bf3856ad364e35",dll+".dll")))
     throw new IOException("请启用 Hyper-V 平台和管理工具，然后重启 Windows。");
   }
   string module=Path.Combine(sys,@"System32\WindowsPowerShell\v1.0\Modules\Hyper-V");
   if(!Directory.Exists(module)||(!File.Exists(Path.Combine(module,"Hyper-V.psd1"))&&
      !Array.Exists(Directory.GetDirectories(module),folder=>File.Exists(Path.Combine(folder,"Hyper-V.psd1")))))
    throw new IOException("请在 Windows 组件中启用 Hyper-V 的 Windows PowerShell 模块。");
   using(var service=new ServiceController("vmms")){
    try{if(service.Status!=ServiceControllerStatus.Running)throw new IOException("请先启动 Hyper-V 虚拟机管理服务。");}
    catch(InvalidOperationException){throw new IOException("请先启用 Hyper-V 平台和管理工具，然后重启 Windows。");}
   }
   bool sandbox=File.Exists(Path.Combine(sys,@"System32\wsb.exe"))||File.Exists(Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),@"Microsoft\WindowsApps\wsb.exe"));
   if(sandbox)return "已检测到 Hyper-V 和沙箱命令入口。";
   if(File.Exists(Path.Combine(sys,@"System32\WindowsSandbox.exe")))
    return "已找到经典 Windows 沙盒。项目任务将打开独立窗口，启动时可能需要确认。";
   return "Hyper-V 已就绪。请检查 Windows 沙盒功能和 wsb.exe。文件功能仍可使用。";
  }
  static void Repair(string input){
   string root=CheckFolder(input,true);
   if(new System.Security.Principal.WindowsPrincipal(System.Security.Principal.WindowsIdentity.GetCurrent()).IsInRole(System.Security.Principal.WindowsBuiltInRole.Administrator))
    throw new IOException("请以普通用户打开。");
   string ledger=Path.Combine(root,"Claude-HostFiles",@"original\entry-check.txt");
   Local(ledger);
   if(!File.Exists(ledger))throw new IOException("请选择本版安装根目录。旧版请勿覆盖安装。");
   var lines=File.ReadAllLines(ledger);
   if(lines.Length!=10)throw new IOException("本机校验清单异常。");
   foreach(string line in lines){
    string[] item=line.Split('\t');
    if(item.Length!=2||item[1].Contains("..")||item[1].Contains(":")||Path.IsPathRooted(item[1]))throw new IOException("校验路径异常。");
    string file=Path.Combine(root,item[1]);Local(file);
    using(var sha=SHA256.Create())
    using(var stream=File.OpenRead(file)){
     if(Hex(sha.ComputeHash(stream))!=item[0])throw new IOException("文件变化，已停止修复。请检查 "+item[1]);
    }
   }
   RestoreLinks(root);
  }
  static readonly string[] Entries={"配置工作机.lnk","管理工作台.lnk","接入工作台.lnk","启动 Claude.lnk","还原工作机桌面.lnk","项目工具授权.lnk",@"Claude-HyperV\ClaudeVM.lnk"};
  const string CacheDir=@"Claude-HostFiles\original\links";
  static void CacheLinks(string root){
   string cache=Path.Combine(root,CacheDir);Local(cache);Directory.CreateDirectory(cache);
   foreach(string name in Entries){
    var data=ReadBounded(Path.Combine(root,name),1048576);
    var path=Path.Combine(cache,Path.GetFileName(name)+".dat");Local(path);
    using(var stream=File.Open(path,FileMode.CreateNew,FileAccess.Write,FileShare.None))stream.Write(data,0,data.Length);
   }
  }
  static void RestoreLinks(string root){
   byte[] encoded=ReadBounded(Path.Combine(root,InventoryName),4194304);
   var records=new HashSet<string>(Encoding.UTF8.GetString(ProtectedData.Unprotect(encoded,Context(root),DataProtectionScope.CurrentUser)).Split('\n'),StringComparer.Ordinal);
   if(!records.Contains("D\t"+CacheDir)){Links(root);return;}
   foreach(string name in Entries){
    string path=Path.Combine(root,name);Local(path);
    if(File.Exists(path))continue;
    string cache=Path.Combine(CacheDir,Path.GetFileName(name)+".dat");
    var data=ReadBounded(Path.Combine(root,cache),1048576);
    string hash;
    using(var sha=SHA256.Create())hash=Hex(sha.ComputeHash(data));
    if(!records.Contains(hash+"\t"+name)||!records.Contains(hash+"\t"+cache))
     throw new IOException("快捷方式备份与安装清单不符，已停止修复。");
    using(var stream=File.Open(path,FileMode.CreateNew,FileAccess.Write,FileShare.None))stream.Write(data,0,data.Length);
   }
  }
  // This manifest applies only to a pristine installation, before provisioning.
  const string InventoryName="ClaudeVM-install.dat";
  static string Inventory(string root){
   var lines=new List<string>();
   string inventory=Path.Combine(root,InventoryName);
   var pending=new Stack<string>();pending.Push(root);
   while(pending.Count!=0){
    string folder=pending.Pop();Local(folder);
    foreach(var p in Directory.GetFileSystemEntries(folder)){
     Local(p);
     if(p==inventory)continue;
     if(Directory.Exists(p)){pending.Push(p);lines.Add("D\t"+p.Substring(root.Length+1));continue;}
     using(var hash=SHA256.Create())
     using(var input=File.OpenRead(p)){
      lines.Add(Hex(hash.ComputeHash(input))+"\t"+p.Substring(root.Length+1));
     }
    }
   }
   lines.Sort(StringComparer.Ordinal);return String.Join("\n",lines.ToArray());
  }
  static byte[] Context(string root){return Encoding.UTF8.GetBytes("ClaudeVM-0.95|"+root);}
  static void RegisterFresh(string root){
   var plain=Encoding.UTF8.GetBytes(Inventory(root));
   var data=ProtectedData.Protect(plain,Context(root),DataProtectionScope.CurrentUser);
   using(var stream=File.Open(Path.Combine(root,InventoryName),FileMode.CreateNew,FileAccess.Write,FileShare.None))stream.Write(data,0,data.Length);
  }
  static string VerifyFresh(string input){
   string root=CheckFolder(input,true);
   if(new System.Security.Principal.WindowsPrincipal(System.Security.Principal.WindowsIdentity.GetCurrent()).IsInRole(System.Security.Principal.WindowsBuiltInRole.Administrator))
    throw new IOException("请使用安装时的普通用户身份。");
   string inv=Path.Combine(root,InventoryName);Local(inv);
   if(!File.Exists(inv)||new FileInfo(inv).Length>2097152)throw new IOException("找不到本版安装清单，已保留目录。");
   foreach(string sub in new[]{@"Claude-HyperV\vm",@"Claude-HyperV\profiles","Projects"}){
    string dir=Path.Combine(root,sub);Local(dir);
    foreach(string item in Directory.GetFileSystemEntries(dir)){
     if(sub=="Projects"&&Path.GetFileName(item)=="工作台源码")continue;
     throw new IOException("目录中已有虚拟机、配置或项目。为保留数据，本版只支持卸载尚未配置的全新安装。");
    }
   }
   string state=Path.Combine(root,@"Claude-HyperV\state");Local(state);
   if(File.Exists(Path.Combine(state,"GW.id"))||File.Exists(Path.Combine(state,"WS.id")))throw new IOException("已部署的虚拟机须单独维护。");
   string expected=Encoding.UTF8.GetString(ProtectedData.Unprotect(File.ReadAllBytes(inv),Context(root),DataProtectionScope.CurrentUser));
   if(expected!=Inventory(root))throw new IOException("安装后目录已经变化，已停止卸载并保留文件。");
   return expected;
  }
  static void RemoveFresh(string input){
   string root=CheckFolder(input,true);
   string verified=VerifyFresh(root);
   var dirs=new List<string>();
   foreach(string record in verified.Split('\n')){
    string[] item=record.Split('\t');
    string path=Path.GetFullPath(Path.Combine(root,item[1]));
    if(!path.StartsWith(root+"\\",StringComparison.OrdinalIgnoreCase))throw new IOException("路径异常。");
    Local(path);
    if(item[0]=="D"){dirs.Add(path);continue;}
    using(var handle=new FileStream(path,FileMode.Open,FileAccess.Read,FileShare.Delete))
    using(var sha=SHA256.Create()){
     if(Hex(sha.ComputeHash(handle))!=item[0])throw new IOException("文件发生变化，已停止。");
     File.Delete(path);
    }
   }
   dirs.Sort((a,b)=>b.Length.CompareTo(a.Length));
   foreach(string dir in dirs){Local(dir);Directory.Delete(dir,false);}
   File.Delete(Path.Combine(root,InventoryName));
   Directory.Delete(root,false);
  }
  static byte[] ReadBounded(string file,int limit){
   Local(file);
   using(var input=File.OpenRead(file)){
    if(input.Length<1||input.Length>limit)throw new IOException("文件长度异常。");
    using(var reader=new BinaryReader(input))return reader.ReadBytes((int)input.Length);
   }
  }
  static byte[] BackupContext(string root){
   string ledger=Path.Combine(root,InventoryName);
   var inventory=ProtectedData.Unprotect(ReadBounded(ledger,4194304),Context(root),DataProtectionScope.CurrentUser);
   if(inventory.Length<64)throw new InvalidDataException();
   string id;
   using(var hash=SHA256.Create())id=Hex(hash.ComputeHash(inventory));
   foreach(var role in new[]{"GW","WS"}){
    var path=Path.Combine(root,@"Claude-HyperV\state",role+".id");
    var guid=Guid.Parse(Encoding.UTF8.GetString(ReadBounded(path,256)).TrimStart('\uFEFF').Trim());
    if(guid==Guid.Empty)throw new InvalidDataException();
    id+="|"+guid.ToString("D");
   }
   return Encoding.UTF8.GetBytes("ClaudeVM|profile-v1|"+id);
  }
  static string ProfileAction(string file,bool restore){
   if(!System.Text.RegularExpressions.Regex.IsMatch(file,@"^[A-Za-z]:\\")||file.IndexOf(':',2)>=0||new DriveInfo(file.Substring(0,3)).DriveType!=DriveType.Fixed)
    throw new IOException("请选择本机固定磁盘上的文件。");
   file=Path.GetFullPath(file);Local(file);
   string dir=Path.GetDirectoryName(file);
   string root=CheckFolder(Path.GetDirectoryName(Path.GetDirectoryName(dir)),true);
   string profiles=Path.Combine(root,@"Claude-HyperV\profiles");
   string backups=Path.Combine(root,@"Claude-HyperV\route-backups");
   if(!String.Equals(dir,restore?backups:profiles,StringComparison.OrdinalIgnoreCase)||
      !System.Text.RegularExpressions.Regex.IsMatch(Path.GetFileName(file),restore?@"^route-[a-f0-9]{32}\.cvmbackup$":@"^[A-Za-z0-9_-]{1,42}\.json$"))
    throw new IOException("请选择安装目录中 profiles 的线路文件或 route-backups 的备份文件。");
   Local(profiles);Local(backups);
   if(!Directory.Exists(profiles))throw new IOException("找不到线路目录。");
   var context=BackupContext(root);
   var data=ReadBounded(file,restore?1048576:524288);
   if(restore)data=ProtectedData.Unprotect(data,context,DataProtectionScope.CurrentUser);
   var json=new UTF8Encoding(false,true).GetString(data).TrimStart('\uFEFF').Trim();
   try{
    var obj=new System.Web.Script.Serialization.JavaScriptSerializer{MaxJsonLength=524288,RecursionLimit=6}.Deserialize<Dictionary<string,object>>(json);
    var mode=(string)obj["mode"];string secret=(string)obj["protected"];
    if((string)obj["transport"]!="guided-route-v1"||(mode!="vpn"&&mode!="subscription")||
       secret.Length>48000||Convert.FromBase64String(secret).Length<32||
       (string)obj["expectedIPv4"]==""||!(obj["socksPort"] is int)||!(obj["socksIPv4"] is string))throw new InvalidDataException();
   }catch{throw new InvalidDataException("请选择向导生成的完整线路文件。");}
   if(!restore){
    data=ProtectedData.Protect(data,context,DataProtectionScope.CurrentUser);
    Directory.CreateDirectory(backups);
   }
   string target=Path.Combine(restore?profiles:backups,restore?"backup-"+Guid.NewGuid().ToString("N").Substring(0,10)+".json":"route-"+Guid.NewGuid().ToString("N")+".cvmbackup");
   Local(target);
   string temp=target+"."+Guid.NewGuid().ToString("N")+".tmp";
   using(var output=File.Open(temp,FileMode.CreateNew,FileAccess.Write,FileShare.None)){output.Write(data,0,data.Length);output.Flush(true);}
   File.Move(temp,target);
   return target;
  }
  class Wizard:Form {
   Button features=new Button(),maintenance=new Button();
   Label capacity=new Label();
   void RefreshChecks(){
    if(done||busy)return;
    try{message.Text="必须准备静态公网出口 IPv4 和 SOCKS5 代理。轮换出口不适用。\n"+Prerequisites();message.ForeColor=ForeColor;next.Enabled=true;}
    catch(Exception ex){message.ForeColor=Color.Firebrick;message.Text="必须准备静态公网出口 IPv4 和 SOCKS5 代理。\n"+ex.Message;next.Enabled=false;}
   }
   void ChooseFeature(){
    if(busy||done)return;
    var menu=new ContextMenuStrip();
    menu.Items.Add("重新检查组件",null,delegate{RefreshChecks();});
    menu.Items.Add("启用 Hyper-V 及管理工具",null,delegate{EnableFeature(false);});
    menu.Items.Add("启用 Windows 沙盒（项目命令可选）",null,delegate{EnableFeature(true);});
    menu.Closed+=delegate{BeginInvoke((Action)(()=>menu.Dispose()));};
    menu.Show(features,0,features.Height);
   }
   async void EnableFeature(bool sandbox){
    string name=sandbox?"Windows 沙盒":"Hyper-V 及管理工具";
    if(busy||done||MessageBox.Show(this,"将请求管理员权限，使用 Windows 本地组件启用 "+name+" 及其依赖。可能影响其他虚拟化软件。不会自动重启。是否继续？","更改 Windows 功能",MessageBoxButtons.YesNo,MessageBoxIcon.Warning,MessageBoxDefaultButton.Button2)!=DialogResult.Yes)return;
    busy=true;Enabled=false;message.Text="正在启用 "+name+"…";message.ForeColor=ForeColor;
    try{
     string sys=Environment.GetFolderPath(Environment.SpecialFolder.System);
     var start=new ProcessStartInfo(Path.Combine(sys,"dism.exe"),"/Online /Enable-Feature /FeatureName:"+(sandbox?"Containers-DisposableClientVM":"Microsoft-Hyper-V-All")+" /All /LimitAccess /NoRestart"){
      WorkingDirectory=sys,UseShellExecute=true,Verb="runas",WindowStyle=ProcessWindowStyle.Hidden};
     using(var proc=Process.Start(start)){
      await System.Threading.Tasks.Task.Run(()=>proc.WaitForExit());
      if(proc.ExitCode==3010){next.Enabled=false;message.Text="已启用组件。请保存工作并手动重启 Windows，再打开安装程序。";}
      else if(proc.ExitCode==0){busy=false;RefreshChecks();}
      else throw new IOException("组件启用失败，代码 "+proc.ExitCode+"。请检查 Windows 版本和本地安装源。");
     }
    }catch(Exception ex){message.ForeColor=Color.Firebrick;message.Text=ex.Message;}
    finally{Enabled=true;busy=false;}
   }
   void ProfilePicker(bool restore){
    if(busy||done)return;
    if(new System.Security.Principal.WindowsPrincipal(System.Security.Principal.WindowsIdentity.GetCurrent()).IsInRole(System.Security.Principal.WindowsBuiltInRole.Administrator)){message.Text="请以普通用户身份维护线路。";return;}
    using(var dialog=new OpenFileDialog{Title=restore?"从 Claude-HyperV 下的 route-backups 还原为备用线路":"在 Claude-HyperV 下的 profiles 中选择一条线路",Filter=restore?"加密线路备份|*.cvmbackup":"线路配置|*.json",RestoreDirectory=true}){
     if(dialog.ShowDialog(this)!=DialogResult.OK)return;
     if(MessageBox.Show(this,restore?"仅在原安装中新增备用线路。不会覆盖、启用或连接线路。继续吗？":"备份包括加密的代理凭据，仅供原 Windows 用户在原安装内恢复。请勿外传。继续吗？","本机线路维护",MessageBoxButtons.YesNo,MessageBoxIcon.Question,MessageBoxDefaultButton.Button2)!=DialogResult.Yes)return;
     try{string target=ProfileAction(dialog.FileName,restore);message.ForeColor=ForeColor;message.Text=(restore?"已新增备用线路，未切换。请在工作台刷新并校验。\n":"已保存本机加密备份。\n")+target;}
     catch(CryptographicException){message.Text="校验失败。请使用原 Windows 用户和原安装目录。";}
     catch(Exception ex){message.Text="线路维护未完成。"+ex.Message;}
    }
   }
   async void Upgrade(){
    if(busy||done)return;
    using(var folder=new FolderBrowserDialog{Description="选择未部署且未经改动的旧版安装目录。新版本将安装到同级空目录，旧版保留。",ShowNewFolderButton=false}){
     if(folder.ShowDialog(this)!=DialogResult.OK)return;
     busy=true;Enabled=false;
     try{
      var old=CheckFolder(folder.SelectedPath,true);
      var dest=CheckFolder(old+"-RC2");
      message.Text="正在核对旧版，已部署或改动过的目录将保留并停止升级。";
      await System.Threading.Tasks.Task.Run(()=>VerifyFresh(old));
      path.Text=dest;message.ForeColor=ForeColor;message.Text="已核对未部署版。点击安装，在新目录生成 RC2。旧版保持不变，请勿同时部署两个版本。";
     }catch(Exception ex){message.ForeColor=Color.Firebrick;message.Text="并列升级未完成。"+ex.Message;}
     finally{busy=false;Enabled=true;}
    }
   }
   void ChooseMaintenance(){
    if(busy||done)return;
    var menu=new ContextMenuStrip();
    menu.Items.Add("并列升级未部署版…",null,delegate{Upgrade();});
    menu.Items.Add("备份单条线路…",null,delegate{ProfilePicker(false);});
    menu.Items.Add("还原为备用线路…",null,delegate{ProfilePicker(true);});
    menu.Closed+=delegate{BeginInvoke((Action)(()=>menu.Dispose()));};
    menu.Show(maintenance,0,maintenance.Height);
   }
   TextBox path=new TextBox();
   Label message=new Label(),title=new Label(),details=new Label();
   Button repair=new Button(),remove=new Button();
   Button browse=new Button(),next=new Button(),cancel=new Button();
   ProgressBar progress=new ProgressBar();
   bool busy,done;
   string root;
   void Add(Control c,string caption,int x,int y,int w,int h){
    c.Text=caption;c.SetBounds(x,y,w,h);Controls.Add(c);
   }
   public Wizard(){
    Text="ClaudeVM 0.95 RC2 · 本地候选版";Icon=Icon.ExtractAssociatedIcon(Self.Location);
    Font=new Font("Microsoft YaHei UI",10);BackColor=Color.FromArgb(250,249,246);ForeColor=Color.FromArgb(40,39,36);
    AutoScaleDimensions=new SizeF(96,96);AutoScaleMode=AutoScaleMode.Dpi;
    ClientSize=new Size(635,438);StartPosition=FormStartPosition.CenterScreen;
    FormBorderStyle=FormBorderStyle.FixedDialog;MaximizeBox=false;
    var brand=new Label{Font=new Font("Georgia",20,FontStyle.Bold),ForeColor=Color.FromArgb(171,74,44)};
    Add(brand,"ClaudeVM",30,21,258,43);
    Add(features,"Windows 组件 ▾",304,22,154,36);features.Click+=delegate{ChooseFeature();};
    Add(maintenance,"升级与备份 ▾",467,22,133,36);maintenance.Click+=delegate{ChooseMaintenance();};
    Add(capacity,"",258,86,342,26);capacity.TextAlign=ContentAlignment.TopRight;
    path.TextChanged+=delegate{
     capacity.Text="";
     try{var candidate=CheckFolder(path.Text);var disk=new DriveInfo(candidate.Substring(0,3));
      capacity.Text=disk.Name+" 可用 "+(disk.AvailableFreeSpace/1073741824.0).ToString("F1")+" GiB";
     }catch(Exception){if(path.Text.Length>0)capacity.Text="请选择本机空目录";}
    };
    title.Font=new Font(Font,FontStyle.Bold);Add(title,"选择安装目录",32,86,220,26);
    Add(path,"",34,119,468,31);
    Add(browse,"浏览…",513,116,87,33);
    Add(details,"程序、虚拟机数据、线路配置和项目将保存在同一目录下。\n安装介质展开约需 7 GiB，虚拟机运行和项目另需可用空间。\n请使用启用了 Hyper-V 平台和管理工具的 64 位 Windows。",32,172,580,88);
    Add(progress,"",35,266,564,9);progress.Visible=false;
    Add(message,"使用前必须准备静态公网出口 IPv4 和 SOCKS5 代理。动态或轮换出口不适用。\n项目命令另需 Windows Sandbox。首次配对后按项目授权工具下载。",32,293,570,68);
    Add(repair,"修复快捷方式",33,373,127,40);
    Add(remove,"卸载未配置版",168,373,135,40);
    remove.Click+=async delegate{
     using(var picker=new FolderBrowserDialog{Description="仅限本版全新安装且未配置的目录。部署过的环境不支持此操作。",ShowNewFolderButton=false}){
      if(picker.ShowDialog(this)!=DialogResult.OK)return;
      string folder=picker.SelectedPath;
      if(MessageBox.Show(this,"确定永久移除以下未配置的全新安装？\n\n"+folder+"\n\n会校验全部文件。已有项目、线路或改动时将拒绝卸载。","卸载前确认",MessageBoxButtons.YesNo,MessageBoxIcon.Warning,MessageBoxDefaultButton.Button2)!=DialogResult.Yes)return;
      try{
       busy=true;remove.Enabled=repair.Enabled=next.Enabled=cancel.Enabled=browse.Enabled=path.Enabled=false;
       message.Text="正在核对原始安装内容，请稍候…";
       await System.Threading.Tasks.Task.Run(()=>RemoveFresh(folder));
       message.ForeColor=ForeColor;message.Text="已移除未配置的安装。";
      }catch(Exception ex){message.ForeColor=Color.Firebrick;message.Text="卸载未完成。"+ex.Message;}
      finally{busy=false;remove.Enabled=repair.Enabled=cancel.Enabled=browse.Enabled=path.Enabled=true;
       try{Prerequisites();next.Enabled=true;}catch{next.Enabled=false;}}
     }
    };
    repair.Click+=delegate{
     using(var picker=new FolderBrowserDialog{Description="选择已经安装的 ClaudeVM 根目录。只补建缺失的快捷方式，保留现有数据。",ShowNewFolderButton=false}){
      if(picker.ShowDialog(this)!=DialogResult.OK)return;
      try{Repair(picker.SelectedPath);message.ForeColor=ForeColor;message.Text="入口检查完成。已补建缺少的快捷方式，现有快捷方式和数据均保留。";}
      catch(Exception ex){message.ForeColor=Color.Firebrick;message.Text=ex.Message;}
     }
    };
    Shown+=delegate{RefreshChecks();};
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
      busy=true;remove.Enabled=repair.Enabled=next.Enabled=cancel.Enabled=browse.Enabled=path.Enabled=false;
      message.ForeColor=ForeColor;message.Text="正在检查安装条件…";progress.Visible=true;progress.Value=0;
      await System.Threading.Tasks.Task.Run(()=>Install(root,(n,s)=>BeginInvoke((Action)(()=>{progress.Value=n;message.Text=s;}))));
      done=true;features.Enabled=maintenance.Enabled=false;title.Text="安装完成";next.Text="配置工作机";cancel.Text="打开目录";
      details.Text="首次使用    配置工作机，填写线路并按提示完成部署。\n首次接入    在「接入工作台」中点击「发送首次接入向导」。\n日常使用    打开「启动 Claude」，通过「管理工作台」安全关机。";
     }catch(Exception ex){message.ForeColor=Color.Firebrick;message.Text=ex.Message;path.Enabled=browse.Enabled=true;progress.Visible=false;}
     finally{busy=false;remove.Enabled=repair.Enabled=!done;next.Enabled=cancel.Enabled=true;}
    };
   }
  }
  [STAThread]static int Main(string[] args){
   if(args.Length==1&&args[0]=="--verify"){try{ReadPayload(null,delegate{});return 0;}catch{return 1;}}
   if(args.Length==1&&args[0]=="--preflight"){try{Prerequisites();return 0;}catch{return 3;}}
   if(args.Length!=0)return 2;
   Application.EnableVisualStyles();Application.SetCompatibleTextRenderingDefault(false);
   Application.Run(new Wizard());return 0;
  }
 }
}
