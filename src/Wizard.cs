using System.Drawing;
using System.Windows.Forms;
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.IO.Compression;
using System.Linq;
using System.Reflection;
using System.Management;
using System.Security.Cryptography;
using System.ServiceProcess;
using System.Text;
using System.Threading;

namespace ClaudeVM.Setup {
 internal static partial class Launcher {
  static readonly Assembly Self=typeof(Launcher).Assembly;

  static readonly bool UpdateOnly=Self.GetManifestResourceInfo("update-files")!=null;
  static readonly bool CheckOnly=!UpdateOnly&&Self.GetManifestResourceInfo("setup-files")==null;
  const long GiB=1073741824L,MiB=1048576L;
  const long Expanded=7600L*MiB; // for the check program, which has no files to add up. build.py compares it with the real size
  const string LineRequirements="必须自备静态公网出口 IPv4 和 SOCKS5，动态或轮换出口不适用。\n上游还需启用 TUN 的 VPN，或受支持的 HTTPS 订阅。";
  static readonly Lazy<long> Bytes=new Lazy<long>(delegate{
   if(CheckOnly)return Expanded;
   using(var stream=File.OpenRead(Self.Location))
   using(var archive=new ZipArchive(stream,ZipArchiveMode.Read)){
    long size=0;
    foreach(var entry in archive.Entries)size=checked(size+entry.Length);
    if(size==0)throw new IOException("安装介质为空。");
    return size;
   }
  });
  static string SizeText(long bytes){return (bytes/(double)GiB).ToString("F1")+" GiB";}
  // Written first and removed last. While it is there, the folder holds an installation that was cut off.
  const string Unfinished="安装未完成.txt";
  internal static bool Halfway(string root){string file=Path.Combine(root,Unfinished);Local(file);return File.Exists(file);}
  static List<string> Contents(string root){
   var files=new List<string>();var pending=new Stack<string>();pending.Push(root);
   while(pending.Count!=0){
    string folder=pending.Pop();Local(folder);
    foreach(string sub in Directory.GetDirectories(folder))pending.Push(sub);
    foreach(string file in Directory.GetFiles(folder)){Local(file);files.Add(file.Substring(root.Length+1));}
   }
   return files;
  }
  sealed class InstallBusy:IOException{
   internal InstallBusy():base("上一次安装的程序还没有退出。请等几秒，再点「继续安装」。"){}
  }
  static void CheckInstallIdle(string root){
   // Setup can be gone while its compiler is still creating and removing temporary files.
   foreach(var p in Process.GetProcesses())using(p){
    string image=ImageOf(p.Id);
    if(image!=null&&image.StartsWith(root+"\\",StringComparison.OrdinalIgnoreCase))throw new InstallBusy();
   }
  }
  // Files that arrived complete stay. What the setup made out of them is made again. Anything else in the folder stops it.
  internal static HashSet<string> Resume(string root,Action<int,string> report){
   CheckInstallIdle(root);
   foreach(string role in new[]{"GW.id","WS.id"})if(File.Exists(Path.Combine(root,Kept[2],role)))throw new IOException("这里已经有配置过的工作机，没有改动任何内容。");
   var expected=Manifest();
   var own=new HashSet<string>(expected.Keys.Select(n=>n.Split('/')[0]).Concat(Entries).Concat(Former).Concat(new[]{"Projects","首次接入","安装错误.txt",Unfinished,InventoryName}),StringComparer.OrdinalIgnoreCase);
   var files=Contents(root);
   foreach(string name in files){
    if(own.Contains(name.Split('\\')[0])&&(!name.StartsWith(@"Projects\",StringComparison.OrdinalIgnoreCase)||name.StartsWith(@"Projects\工作台源码\",StringComparison.OrdinalIgnoreCase)))continue;
    throw new IOException("文件夹里有不属于安装程序的内容：「"+name+"」。请先把它移走，再继续安装。");
   }
   var whole=new HashSet<string>(StringComparer.OrdinalIgnoreCase);int done=0;
   foreach(string name in files){
    string file=Path.Combine(root,name),hash;
    report(done*20/files.Count,"继续上次的安装：正在核对已经解开的文件…  "+(++done*100/files.Count)+"%");
    if(name.Equals(Unfinished,StringComparison.OrdinalIgnoreCase))continue;
    if(expected.TryGetValue(name.Replace('\\','/'),out hash)&&Sha(file)==hash)whole.Add(name.Replace('\\','/'));
    else{File.SetAttributes(file,FileAttributes.Normal);File.Delete(file);}
   }
   foreach(string folder in Directory.GetDirectories(root,"*",SearchOption.AllDirectories).OrderByDescending(p=>p.Length))
    if(own.Contains(folder.Substring(root.Length+1).Split('\\')[0])&&Directory.GetFileSystemEntries(folder).Length==0)Directory.Delete(folder);
   return whole;
  }
  // The disk with the most room, not a folder that is in use. An installation that was cut off comes first.
  internal static string Suggest(IEnumerable<string> disks=null){
   string best="";long most=0;
   foreach(string disk in disks??DriveInfo.GetDrives().Where(d=>d.DriveType==DriveType.Fixed&&d.IsReady&&d.DriveFormat=="NTFS").Select(d=>d.RootDirectory.FullName)){
    try{
     string place=Path.Combine(disk,"ClaudeVM");
     if(Halfway(place))return place;
     for(int n=2;n<20&&(File.Exists(place)||Directory.Exists(place)&&Directory.GetFileSystemEntries(place).Length!=0);n++)place=Path.Combine(disk,"ClaudeVM "+n);
     long free=new DriveInfo(Path.GetPathRoot(disk)).AvailableFreeSpace;
     if(free>=Bytes.Value&&free>most){best=CheckFolder(place);most=free;}
    }catch(IOException){}catch(UnauthorizedAccessException){}
   }
   return best;
  }
  static string CheckCapacity(string root){
   long free=new DriveInfo(Path.GetPathRoot(root)).AvailableFreeSpace;
   if(Halfway(root)){
    CheckInstallIdle(root);
    try{free+=Contents(root).Sum(name=>new FileInfo(Path.Combine(root,name)).Length);}
    catch(FileNotFoundException){throw new InstallBusy();}
    catch(DirectoryNotFoundException){throw new InstallBusy();}
   }
   if(free<Bytes.Value)throw new IOException("空间不足。"+(CheckOnly?"预计需要 ":"至少需要 ")+SizeText(Bytes.Value)+"，当前可用 "+SizeText(free)+"。");
   return Path.GetPathRoot(root)+"  可用 "+SizeText(free)+"  ·  展开"+(CheckOnly?"约 ":" ")+SizeText(Bytes.Value);
  }
  static Dictionary<string,string> Manifest(){
   var result=new Dictionary<string,string>(StringComparer.OrdinalIgnoreCase);
   using(var reader=new StreamReader(Self.GetManifestResourceStream(UpdateOnly?"update-files":"setup-files"),Encoding.UTF8)){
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
  static void ReadPayload(string target,Action<int,string> report,HashSet<string> whole=null){
   var expected=Manifest();
   using(var stream=File.OpenRead(Self.Location))
   using(var archive=new ZipArchive(stream,ZipArchiveMode.Read)){
    long total=0;if(target!=null){
     long missing=0;
     foreach(var entry in archive.Entries){total=checked(total+entry.Length);if(whole==null||!whole.Contains(entry.FullName))missing+=entry.Length;}
     if(new DriveInfo(Path.GetPathRoot(target)).AvailableFreeSpace<missing)throw new IOException("所选磁盘空间不足以展开安装介质。");
    }
    var buffer=new byte[1024*1024];long processed=0,nextProgress=0;
    foreach(var entry in archive.Entries){
     string name=entry.FullName,hash;
     if(!expected.TryGetValue(name,out hash)||name.Contains("\\")||name.Contains(":")||name.StartsWith("/")||Array.Exists(name.Split('/'),p=>p==""||p=="."||p==".."))
      throw new InvalidDataException("发现未登记的安装文件。");
     expected.Remove(name);
     if(whole!=null&&whole.Contains(name)){processed+=entry.Length;continue;}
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
       if(processed>=nextProgress){if(target!=null)report((int)(processed*87/total),"第 1 步，共 4 步：解开并核对安装文件…  "+(processed*100/total)+"%");nextProgress=processed+33554432L;}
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
   if(File.Exists(p)||!existing&&Directory.Exists(p)&&Directory.GetFileSystemEntries(p).Length!=0&&!Halfway(p))throw new IOException("目标目录已有文件。请选择新的空目录，原文件将保留。");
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
   if(CheckOnly)throw new IOException("此工具仅检查安装条件。");
   Prerequisites();CheckCapacity(root);
   string hv=Path.Combine(root,"Claude-HyperV"),temp=Path.Combine(hv,"tmp");
   string engine=Path.Combine(hv,@"tools\setup-python\python.exe");
   bool again=Halfway(root);
   Directory.CreateDirectory(root);Local(root);
   if(!again){
    if(Directory.GetFileSystemEntries(root).Length!=0)throw new IOException("目标目录发生变化，安装已停止。");
    File.WriteAllText(Path.Combine(root,Unfinished),"ClaudeVM 还没有安装完。\r\n再次运行安装程序并选择这个文件夹，会从断开的地方接着装。\r\n不想装了的话，可以直接删除这个文件夹。",Encoding.UTF8);
   }
   ReadPayload(root,report,again?Resume(root,report):null);
   report(89,"第 2 步，共 4 步：在这台电脑上生成程序…");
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
   report(98,"第 3 步，共 4 步：创建启动入口…");
   Links(root);
   CacheLinks(root);
   report(99,"第 4 步，共 4 步：记录文件清单…");
   RegisterFresh(root);
   File.Delete(Path.Combine(root,Unfinished));
   report(100,"程序已安装。首次使用请配置线路并部署工作机。");
  }
  // One way in and one way out. Everything else is in the menu of the Claude window and of its icon beside the clock.
  static void Links(string root){
   Shortcut(root,"ClaudeVM",Daily(root),"");
   Shortcut(root,"卸载 ClaudeVM",Remover(root),"");
  }
  static string Remover(string root){return Path.Combine(root,@"Claude-HyperV\app\Uninstall.exe");}
  // The list of installed programs of Windows, for the user who installs. A command only maintains a matching pre-existing registration.
  internal static string Listed=@"Software\Microsoft\Windows\CurrentVersion\Uninstall";
  internal static void List(string root,bool existingOnly=false){
   try{
    string name;using(var sha=SHA256.Create())name=Listed+"\\ClaudeVM-"+Hex(sha.ComputeHash(Encoding.UTF8.GetBytes(root.ToUpperInvariant()))).Substring(0,8);
    using(var old=Microsoft.Win32.Registry.CurrentUser.OpenSubKey(name)){
     if(old==null){if(existingOnly)return;}
     else if(!String.Equals(old.GetValue("InstallLocation") as string,root,StringComparison.OrdinalIgnoreCase))return;
    }
    // After going back to a version without an uninstaller there is nothing to start.
    if(!File.Exists(Remover(root))){Microsoft.Win32.Registry.CurrentUser.DeleteSubKeyTree(name,false);return;}
    using(var key=Microsoft.Win32.Registry.CurrentUser.CreateSubKey(name)){
     key.SetValue("DisplayName","ClaudeVM");key.SetValue("DisplayVersion",VersionOf(root));key.SetValue("Publisher","ClaudeVM");
     key.SetValue("DisplayIcon",Path.Combine(root,@"Claude-HyperV\app\ClaudeVM.ico"));key.SetValue("InstallLocation",root);
     key.SetValue("UninstallString","\""+Remover(root)+"\"");key.SetValue("NoModify",1);key.SetValue("NoRepair",1);
     if(key.GetValue("InstallDate")==null)key.SetValue("InstallDate",DateTime.Now.ToString("yyyyMMdd",System.Globalization.CultureInfo.InvariantCulture));
     if(!UpdateOnly&&key.GetValue("EstimatedSize")==null)key.SetValue("EstimatedSize",(int)Math.Min(Int32.MaxValue,Bytes.Value/1024));
    }
   }catch(IOException){}catch(UnauthorizedAccessException){}catch(System.Security.SecurityException){} // the entry in the installation folder works as well
  }
  // The one entry for every day. Only the windows of this program make it, never a command line or a repair.
  // An entry the owner already has stays the only one, whatever its name. An icon of another installation is left alone.
  static readonly string[] DailyNames={"ClaudeVM.lnk","ClaudeVM (2).lnk","ClaudeVM (3).lnk"};
  static string Daily(string root){return Path.Combine(root,@"Claude-HostFiles\view\ClaudeView.exe");}
  // A shortcut that opens Claude itself. With arguments the same program does something else.
  static bool Leads(string link,string target){
   try{
    dynamic shell=Activator.CreateInstance(Type.GetTypeFromProgID("WScript.Shell"));dynamic entry=shell.CreateShortcut(link);
    string to=(string)entry.TargetPath,with=(string)entry.Arguments;
    return to.Length!=0&&with.Trim().Length==0&&String.Equals(Path.GetFullPath(to),Path.GetFullPath(target),StringComparison.OrdinalIgnoreCase);
   }catch(Exception){return false;} // a damaged shortcut opens nothing
  }
  static string[] Shortcuts(string folder,bool deep){
   try{if(Directory.Exists(folder))return Directory.GetFiles(folder,"*.lnk",deep?SearchOption.AllDirectories:SearchOption.TopDirectoryOnly);}
   catch(IOException){}catch(UnauthorizedAccessException){}
   return new string[0];
  }
  // Only looks. The first folder is the desktop, the others are places where an entry may be pinned.
  internal static string EntryOf(string root,string folder,params string[] others){
   string target=Daily(root);
   return Shortcuts(folder,false).OrderBy(x=>x,StringComparer.OrdinalIgnoreCase).Concat(others.SelectMany(x=>Shortcuts(x,true))).FirstOrDefault(x=>Leads(x,target));
  }
  internal static string DesktopEntry(string root,string folder,params string[] others){
   string target=Daily(root);
   if(!File.Exists(target)||!Directory.Exists(folder))return null;
   string have=EntryOf(root,folder,others);if(have!=null)return have;
   foreach(string name in DailyNames){
    string link=Path.Combine(folder,name);
    if(File.Exists(link))continue;
    dynamic shell=Activator.CreateInstance(Type.GetTypeFromProgID("WScript.Shell"));
    dynamic entry=shell.CreateShortcut(link);
    entry.TargetPath=target;entry.WorkingDirectory=Path.GetDirectoryName(target);entry.Description="打开 Claude";
    entry.IconLocation=Path.Combine(root,@"Claude-HyperV\app\ClaudeVM.ico")+",0";entry.Save();
    if(Leads(link,target))return link;
    File.Delete(link);return null;
   }
   return null;
  }
  internal static void RemoveDesktopEntry(string root,string folder){
   foreach(string name in DailyNames){string link=Path.Combine(folder,name);if(File.Exists(link)&&Leads(link,Daily(root)))File.Delete(link);}
  }
  // The name of the entry to double-click from now on, or null when only the one in the installation folder is there.
  static string OnDesktop(string root,bool make,out bool added){
   added=false;
   try{
    string desk=Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory),
     pins=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData),@"Microsoft\Internet Explorer\Quick Launch\User Pinned");
    var others=new[]{Environment.GetFolderPath(Environment.SpecialFolder.CommonDesktopDirectory),pins,Environment.GetFolderPath(Environment.SpecialFolder.Programs),Environment.GetFolderPath(Environment.SpecialFolder.CommonPrograms)};
    string have=EntryOf(root,desk,others);
    if(have==null&&make){have=DesktopEntry(root,desk,others);added=have!=null;}
    return have==null?null:Path.GetFileNameWithoutExtension(have);
   }catch(Exception){return null;} // the entry in the installation folder works as well
  }
  static string OpenWith(string root){
   bool added;string name=OnDesktop(root,true,out added);
   return name==null?"以后双击安装目录里的「ClaudeVM」，就直接进入 Claude。":"以后双击「"+name+"」，就直接进入 Claude。";
  }
  // One allowlist for both the interactive wizard and the small offline launcher.
  // No device names, addresses, project paths, account names, or exception text leave this method.
  static string Probe(Func<bool> probe) {
   try{return probe()?"ok":"missing";}catch(Exception){return "unknown";}
  }
  internal static Dictionary<string,string> Inspect(string target){
   string sys=Environment.GetFolderPath(Environment.SpecialFolder.Windows);
   var r=new Dictionary<string,string>();
   r["architecture"]=Probe(()=>Environment.Is64BitOperatingSystem&&String.Equals(Environment.GetEnvironmentVariable("PROCESSOR_ARCHITECTURE"),"AMD64",StringComparison.OrdinalIgnoreCase));
   r["edition"]=r["windows"]="unknown";
   try{
    using(var key=Microsoft.Win32.Registry.LocalMachine.OpenSubKey(@"SOFTWARE\Microsoft\Windows NT\CurrentVersion")){
     string edition=Convert.ToString(key.GetValue("EditionID"));int number;
     if(edition.Length!=0)r["edition"]=HomeEdition(edition)?"missing":"ok";
     // The two machines talk to Windows through Hyper-V sockets. They came with this build.
     if(Int32.TryParse(Convert.ToString(key.GetValue("CurrentBuildNumber")),out number))r["windows"]=number>=14393?"ok":"missing";
    }
   }catch(Exception){}
   r["compiler"]=Probe(()=>File.Exists(Path.Combine(sys,@"Microsoft.NET\Framework64\v4.0.30319\csc.exe")));
   r["client"]=Probe(delegate{
    foreach(var lib in new[]{"RdpClientAxHost","RdpClientInterop"}){
     string dll="Microsoft.Virtualization.Client."+lib;
     if(!File.Exists(Path.Combine(sys,@"Microsoft.NET\assembly\GAC_64",dll,"v4.0_10.0.0.0__31bf3856ad364e35",dll+".dll")))return false;
    }
    return true;
   });
   r["module"]=Probe(delegate{
    string module=Path.Combine(sys,@"System32\WindowsPowerShell\v1.0\Modules\Hyper-V");
    return Directory.Exists(module)&&(File.Exists(Path.Combine(module,"Hyper-V.psd1"))||
       Array.Exists(Directory.GetDirectories(module),folder=>File.Exists(Path.Combine(folder,"Hyper-V.psd1"))));
   });
   r["vmms"]=Probe(delegate{using(var service=new ServiceController("vmms"))return service.Status==ServiceControllerStatus.Running;});
   r["virtualization"]=r["capacity"]="unknown";
   try{
    using(var search=new ManagementObjectSearcher("SELECT HypervisorPresent,TotalPhysicalMemory FROM Win32_ComputerSystem"))
    using(var rows=search.Get()){
     foreach(ManagementObject row in rows){
      using(row){
       if(row["HypervisorPresent"]!=null)r["virtualization"]=Object.Equals(row["HypervisorPresent"],true)?"ok":"missing";
       if(row["TotalPhysicalMemory"]!=null)r["capacity"]=Convert.ToInt64(row["TotalPhysicalMemory"])>5L*GiB&&Environment.ProcessorCount>=2?"ok":"missing";
       break;
      }
     }
    }
   }catch(Exception){}
   r["permission"]=Probe(()=>!new System.Security.Principal.WindowsPrincipal(System.Security.Principal.WindowsIdentity.GetCurrent()).IsInRole(System.Security.Principal.WindowsBuiltInRole.Administrator));
   r["sandbox"]="unknown";
   try{
    string local=Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
    bool cli=File.Exists(Path.Combine(sys,@"System32\wsb.exe"))||(!String.IsNullOrEmpty(local)&&File.Exists(Path.Combine(local,@"Microsoft\WindowsApps\wsb.exe")));
    r["sandbox"]=cli?"cli":File.Exists(Path.Combine(sys,@"System32\WindowsSandbox.exe"))?"classic":"absent";
   }catch(Exception){}
   r["directory"]="unset";
   if(target!=null){
    try {
     var root=CheckFolder(target);
     r["directory"]=new DriveInfo(Path.GetPathRoot(root)).AvailableFreeSpace>=Bytes.Value?"ok":"space";
    }catch(Exception){r["directory"]="invalid";}
   }
   r["network"]="untested";
   r["result"]="ready";
   foreach(string key in Required.Keys)if(r[key]!="ok")r["result"]="blocked";
   if(r["directory"]!="ok"&&r["directory"]!="unset")r["result"]="blocked";
   return r;
  }
  static readonly Dictionary<string,string> Required=new Dictionary<string,string>{
   {"architecture","仅支持 x64 Windows。"},
   {"windows","需要 Windows 10（1607 或更新）或 Windows 11。"},
   {"edition","这台电脑是 Windows 家庭版，不带 Hyper-V，装不了完整环境。换成专业版、教育版或企业版后可以使用。"},
   {"permission","请以普通用户打开。部署虚拟机时再确认管理员权限。"},
   {"compiler","缺少 .NET Framework 4.x 编译器。请先修复 Windows 组件。"},
   {"capacity","两台虚拟机启动需要 2.5 GiB 内存，忙时最多 5 GiB，还需要至少两个逻辑处理器。"},
   {"client","请启用 Hyper-V 平台和管理工具，然后重启 Windows。"},
   {"module","请在 Windows 组件中启用 Hyper-V 的 Windows PowerShell 模块。"},
   {"vmms","Hyper-V 还没有运行。刚启用的话，请先重启一次 Windows。\n重启过仍然这样时，请在 Windows 的「服务」里启动「Hyper-V 虚拟机管理」。"},
   {"virtualization","处理器的虚拟化没有生效。刚启用 Hyper-V 的话，请先重启一次 Windows。\n重启过仍然这样时，请在电脑的 BIOS 设置里打开虚拟化（Intel VT-x 或 AMD-V）。"}
  };
  internal static bool HomeEdition(string id){return id.StartsWith("Core",StringComparison.OrdinalIgnoreCase);}
  // Hyper-V is the one missing thing that this window can put right itself, once everything before it in the list is fine.
  internal static bool CanEnable(IDictionary<string,string> report){
   string first=Required.Keys.FirstOrDefault(key=>report[key]!="ok");
   return (first=="client"||first=="module")&&report[first]=="missing";
  }
  // Once, after the next login, for the user who is installing now. Windows takes the entry away before it starts the program.
  internal static string AgainCommand(string program){return program.Length<240&&program.IndexOf('"')<0?"\""+program+"\"":null;}
  static bool OpenAgain(){
   try{
    string command=AgainCommand(Self.Location);
    if(command==null||new DriveInfo(Path.GetPathRoot(Self.Location)).DriveType!=DriveType.Fixed)return false;
    using(var key=Microsoft.Win32.Registry.CurrentUser.CreateSubKey(@"Software\Microsoft\Windows\CurrentVersion\RunOnce"))key.SetValue("ClaudeVM Setup",command);
    return true;
   }catch(Exception){return false;} // then the text asks the owner to open it
  }
  internal static Func<string,Dictionary<string,string>> Look=Inspect;
  internal static Func<bool> Later=OpenAgain;
  static string Prerequisites(){return Judge(Inspect(null));}
  static string Judge(Dictionary<string,string> r){
   var missing=Required.Where(e=>r[e.Key]!="ok").Select(e=>e.Value).ToArray();
   if(missing.Length!=0)throw new IOException(missing[0]+(missing.Length>1?"\n另外还有 "+(missing.Length-1)+" 项没有就绪，处理好这一项后会接着检查。":""));
   string machine="x64  ·  虚拟化和 Hyper-V 已就绪";
   if(r["sandbox"]=="cli")return machine+"  ·  已找到沙盒入口";
   if(r["sandbox"]=="classic")return machine+"  ·  已找到经典沙盒入口";
   return machine+"  ·  未检测到可选沙盒，禁网命令不可用";
  }
  static HashSet<string> VerifiedInventory(string root){
   byte[] encoded=ReadBounded(Path.Combine(root,InventoryName),4194304);
   var records=new HashSet<string>(Encoding.UTF8.GetString(ProtectedData.Unprotect(encoded,Context(root),DataProtectionScope.CurrentUser)).Split('\n'),StringComparer.Ordinal);
   // Files that an update replaced count with their new digest.
   var patch=PatchLines(root).Select(l=>l.Split('\t')).ToDictionary(l=>l[1],l=>l[0],StringComparer.OrdinalIgnoreCase);
   records.RemoveWhere(r=>patch.ContainsKey(r.Substring(r.IndexOf('\t')+1)));
   foreach(var item in patch)if(item.Value!="X")records.Add(item.Value+"\t"+item.Key);
   return records;
  }
  static void Repair(string input){
   string root=CheckFolder(input,true);
   if(new System.Security.Principal.WindowsPrincipal(System.Security.Principal.WindowsIdentity.GetCurrent()).IsInRole(System.Security.Principal.WindowsBuiltInRole.Administrator))
    throw new IOException("请以普通用户打开。");
   string ledger=Path.Combine(root,"Claude-HostFiles",@"original\entry-check.txt");
   Local(ledger);
   if(!File.Exists(ledger))throw new IOException("请选择本版安装根目录。旧版请勿覆盖安装。");
   var records=VerifiedInventory(root);
   var bytes=ReadBounded(ledger,1048576);
   using(var sha=SHA256.Create()){
    if(!records.Contains(Hex(sha.ComputeHash(bytes))+"\t"+ledger.Substring(root.Length+1)))
     throw new IOException("入口清单与安装时不一致，已停止修复。");
   }
   var lines=new UTF8Encoding(false,true).GetString(bytes).TrimStart('\uFEFF').Split(new[]{'\n','\r'},StringSplitOptions.RemoveEmptyEntries);
   if(lines.Length==0)throw new IOException("校验清单为空。");
   foreach(string line in lines){
    string[] item=line.Split('\t');
    if(item.Length!=2||item[1].Contains("..")||item[1].Contains(":")||Path.IsPathRooted(item[1]))throw new IOException("校验路径异常。");
    string file=Path.Combine(root,item[1]);Local(file);
    using(var sha=SHA256.Create())
    using(var stream=File.OpenRead(file)){
     if(Hex(sha.ComputeHash(stream))!=item[0])throw new IOException("文件变化，已停止修复。请检查 "+item[1]);
    }
   }
   RestoreLinks(root,records);
  }
  static readonly string[] Entries={"ClaudeVM.lnk","卸载 ClaudeVM.lnk"};
  // What versions before 1.5 put there.
  static readonly string[] Former={"配置工作机.lnk","管理工作台.lnk","接入工作台.lnk","启动 Claude.lnk","还原工作机桌面.lnk","授权与工具.lnk","项目与改动.lnk","文件工作台.lnk","文件审阅.lnk","项目工具授权.lnk","Claude 一键启动.exe"};
  const string CacheDir=@"Claude-HostFiles\original\links";
  static void CacheLinks(string root){
   string cache=Path.Combine(root,CacheDir);Local(cache);Directory.CreateDirectory(cache);
   foreach(string name in Entries){
    var data=ReadBounded(Path.Combine(root,name),1048576);
    var path=Path.Combine(cache,Path.GetFileName(name)+".dat");Local(path);
    using(var stream=File.Open(path,FileMode.CreateNew,FileAccess.Write,FileShare.None))stream.Write(data,0,data.Length);
   }
  }
  static void RestoreLinks(string root,HashSet<string> records){
   if(!records.Contains("D\t"+CacheDir))throw new IOException("未找到安装时的快捷方式备份，请使用原版安装程序维护。");
   if(!Entries.Any(name=>records.Any(s=>s.EndsWith("\t"+name,StringComparison.Ordinal))))throw new IOException("这个安装是旧版。请先点「升级与备份」更新一次。");
   foreach(string name in Entries){
    if(!records.Any(s=>s.EndsWith("\t"+name,StringComparison.Ordinal)))continue;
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
     if(p==inventory||p==Path.Combine(root,Unfinished))continue;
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
  // Only for installations of earlier versions. From 1.5 on every installation has its own uninstaller.
  const string Older="这个安装是旧版，还没有卸载程序。请先点「升级与备份」更新到这一版，再卸载。";
  static string VerifyFresh(string input){
   string root=CheckFolder(input,true);
   if(new System.Security.Principal.WindowsPrincipal(System.Security.Principal.WindowsIdentity.GetCurrent()).IsInRole(System.Security.Principal.WindowsBuiltInRole.Administrator))
    throw new IOException("请使用安装时的普通用户身份。");
   if(File.Exists(Path.Combine(root,Patch)))throw new IOException(Older);
   string inv=Path.Combine(root,InventoryName);Local(inv);
   if(!File.Exists(inv)||new FileInfo(inv).Length>2097152)throw new IOException("找不到本版安装清单，已保留目录。");
   foreach(string sub in new[]{@"Claude-HyperV\vm",@"Claude-HyperV\profiles","Projects"}){
    string dir=Path.Combine(root,sub);Local(dir);
    foreach(string item in Directory.GetFileSystemEntries(dir)){
     if(sub=="Projects"&&Path.GetFileName(item)=="工作台源码")continue;
     throw new IOException(Older);
    }
   }
   string state=Path.Combine(root,@"Claude-HyperV\state");Local(state);
   if(File.Exists(Path.Combine(state,"GW.id"))||File.Exists(Path.Combine(state,"WS.id")))throw new IOException(Older);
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
  sealed class InstallBar:Control {
   int value;
   public int Value {get{return value;}set{this.value=Math.Max(0,Math.Min(value,100));Invalidate();}}
   public InstallBar(){DoubleBuffered=true;BackColor=Color.FromArgb(232,229,224);AccessibleName="安装进度";AccessibleRole=AccessibleRole.ProgressBar;}
   protected override void OnPaint(PaintEventArgs e){
    base.OnPaint(e);
    using(var accent=new SolidBrush(Color.FromArgb(171,74,44)))e.Graphics.FillRectangle(accent,0,0,Width*Value/100,Height);
   }
  }
  class Wizard:Form {
   Button features=new Button(),maintenance=new Button();
   Label capacity=new Label();
   bool ready,validTarget,looked,offer,waiting; // offer: the main button switches Hyper-V on. waiting: for the restart after it
   void TargetChanged(){
    if(busy||done||waiting)return;
    validTarget=false;
    capacity.ForeColor=Color.FromArgb(91,87,80);
    capacity.Text="选择目录后检查空间";
    if(!String.IsNullOrWhiteSpace(path.Text)){
     try{capacity.Text=CheckCapacity(CheckFolder(path.Text));validTarget=true;}
     catch(InstallBusy){capacity.Text="上一次安装的程序还没有退出。请稍后点「继续安装」。";validTarget=true;}
     catch(IOException ex){capacity.Text=ex.Message.StartsWith("空间不足")?ex.Message:"请选择本机空目录";capacity.ForeColor=Color.Firebrick;}
     catch(Exception){capacity.Text="无法检查此目录";capacity.ForeColor=Color.Firebrick;}
    }
    next.Enabled=CheckOnly||offer||(ready&&validTarget);
    if(CheckOnly)return;
    bool again=validTarget&&Halfway(path.Text.Trim().TrimEnd('\\'));
    next.Text=offer?"启用 Hyper-V":again?"继续安装":"安装";title.Text=again?"上次没有装完":"选择安装目录";
   }
   void RefreshChecks(){
    if(done||busy||waiting)return;
    ready=offer=false;
    try{
     var report=Look(null);offer=!CheckOnly&&CanEnable(report);
     message.Text=offer?"ClaudeVM 的虚拟机要靠 Windows 自带的 Hyper-V 运行，这台电脑还没有启用。\n点「启用 Hyper-V」，同意一次权限，再重启一次 Windows 就好。":Judge(report);
     message.ForeColor=ForeColor;ready=!offer;
    }catch(Exception ex){message.ForeColor=Color.Firebrick;message.Text=ex.Message;}
    TargetChanged();
   }
   void Installed(string where,string version){
    installed=where;
    details.Text="这台电脑已经装过 ClaudeVM "+version+"，在 "+where+"\n要更新它，请点右上角「升级与备份」。在这里继续会另外装一套，同样需要固定公网出口 IPv4 和可用的线路。";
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
    if(busy||done||MessageBox.Show(this,"将请求管理员权限，使用 Windows 本地组件启用 "+name+" 及其依赖。可能影响其他虚拟化软件。不会自动重启。你重启并登录后，安装程序会自动再打开一次。是否继续？","更改 Windows 功能",MessageBoxButtons.YesNo,MessageBoxIcon.Warning,MessageBoxDefaultButton.Button2)!=DialogResult.Yes)return;
    busy=true;Enabled=false;message.Text="正在启用 "+name+"…  通常要一两分钟，请不要关闭窗口。";message.ForeColor=ForeColor;
    try{
     string sys=Environment.GetFolderPath(Environment.SpecialFolder.System);
     var start=new ProcessStartInfo(Path.Combine(sys,"dism.exe"),"/Online /Enable-Feature /FeatureName:"+(sandbox?"Containers-DisposableClientVM":"Microsoft-Hyper-V-All")+" /All /LimitAccess /NoRestart"){
      WorkingDirectory=sys,UseShellExecute=true,Verb="runas",WindowStyle=ProcessWindowStyle.Hidden};
     using(var proc=Process.Start(start)){
      await System.Threading.Tasks.Task.Run(()=>proc.WaitForExit());
      if(proc.ExitCode==3010)WaitForRestart(name);
      else if(proc.ExitCode==0){busy=false;RefreshChecks();if(offer&&!sandbox)WaitForRestart(name);} // switched on already, and still not there
      else throw new IOException("组件启用失败，代码 "+proc.ExitCode+"。请检查 Windows 版本和本地安装源。");
     }
    }catch(Exception ex){
     var refused=ex as System.ComponentModel.Win32Exception;
     message.ForeColor=Color.Firebrick;message.Text=refused!=null&&refused.NativeErrorCode==1223?"Windows 的权限提示没有得到同意，什么都没有改。":ex.Message;
    }
    finally{Enabled=true;busy=false;}
   }
   // The restart itself stays with the owner, who may have other work open.
   void WaitForRestart(string name){
    waiting=true;next.Enabled=features.Enabled=false;next.Text="重启后继续";
    message.Text=name+" 已经启用。请保存工作，重启一次 Windows。\n"+(Later()?"登录以后，安装程序会自动打开，接着装就行。":"重启以后，请再打开这个安装程序，接着装就行。");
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
   void ChooseMaintenance(){
    if(busy||done)return;
    var menu=new ContextMenuStrip();
    menu.Items.Add("更新已安装的 ClaudeVM…",null,delegate{using(var window=new UpdateWindow(""))window.ShowDialog(this);});
    menu.Items.Add("备份单条线路…",null,delegate{ProfilePicker(false);});
    menu.Items.Add("还原为备用线路…",null,delegate{ProfilePicker(true);});
    menu.Closed+=delegate{BeginInvoke((Action)(()=>menu.Dispose()));};
    menu.Show(maintenance,0,maintenance.Height);
   }
   // True when the uninstaller of that installation has been opened, or when there is another reason to stop here.
   internal bool OwnRemover(string folder){
    message.ForeColor=Color.Firebrick;
    try{
     if(Halfway(folder)){message.Text="这里只解开了一部分文件，还没有虚拟机。不想装了的话，可以直接删除这个文件夹。";return true;}
     if(!File.Exists(Remover(folder)))return false;
     string home=Home(folder);
     using(Process.Start(new ProcessStartInfo(Remover(home)){WorkingDirectory=Environment.SystemDirectory,UseShellExecute=false})){}
     message.ForeColor=ForeColor;message.Text="卸载窗口已经打开。要删除什么、保留什么，都在那里确认。";
    }catch(Exception ex){message.Text=ex is IOException?ex.Message:"没有打开卸载程序。";}
    return true;
   }
   TextBox path=new TextBox();
   Label message=new Label(),title=new Label(),details=new Label(),edition=new Label();
   string installed="";
   CheckBox deploy=new CheckBox();
   Button repair=new Button(),remove=new Button();
   Button browse=new Button(),next=new Button(),cancel=new Button();
   InstallBar progress=new InstallBar();
   bool busy,done;
   string root;
   void Add(Control c,string caption,int x,int y,int w,int h){
    c.Text=caption;c.SetBounds(x,y,w,h);Controls.Add(c);
   }
   public Wizard(){
    Text=CheckOnly?"ClaudeVM · 安装前检查":"安装 ClaudeVM "+Release;Icon=Icon.ExtractAssociatedIcon(Self.Location);
    Font=new Font("Microsoft YaHei UI",10);BackColor=Color.FromArgb(250,249,246);ForeColor=Color.FromArgb(40,39,36);
    AutoScaleDimensions=new SizeF(96,96);AutoScaleMode=AutoScaleMode.Dpi;
    ClientSize=new Size(635,468);StartPosition=FormStartPosition.CenterScreen;
    FormBorderStyle=FormBorderStyle.FixedDialog;MaximizeBox=false;
    Add(edition,"当前版本需要 Windows 10/11 专业版或企业版（家庭版暂不支持）",32,70,568,26);edition.Font=new Font(Font,FontStyle.Bold);edition.ForeColor=Color.FromArgb(178,79,48);
    var brand=new Label{Font=new Font("Georgia",20,FontStyle.Bold),ForeColor=Color.FromArgb(171,74,44)};
    Add(brand,"ClaudeVM",30,21,258,43);
    Add(features,"Windows 组件 ▾",304,22,154,36);features.Click+=delegate{ChooseFeature();};
    Add(maintenance,"升级与备份 ▾",467,22,133,36);maintenance.Click+=delegate{ChooseMaintenance();};
    Add(capacity,"",193,116,407,26);capacity.TextAlign=ContentAlignment.TopRight;
    path.TextChanged+=delegate{TargetChanged();};
    title.Font=new Font(Font,FontStyle.Bold);Add(title,"选择安装目录",32,116,153,26);
    Add(path,"",34,149,468,31);
    Add(browse,"浏览…",513,146,87,33);
    Add(details,LineRequirements+"\n\n"+(CheckOnly?"仅检查本机配置和目录，不安装、不联网。磁盘需求为估算值。":"程序、虚拟机和项目共用此目录。请为虚拟磁盘增长另留空间。"),32,197,570,88);
    Add(progress,"",35,299,564,6);progress.Visible=false;
    Add(deploy,"装好后接着部署：填一次线路，同意一次权限，其余自动完成（推荐）",34,287,560,28);deploy.Checked=true;deploy.Visible=!CheckOnly;
    deploy.CheckedChanged+=delegate{if(done)next.Text=deploy.Checked?"开始部署":"完成";};
    Add(message,"正在检查 Windows 组件…",32,319,568,65);
    Add(repair,"修复快捷方式",33,403,127,40);
    Add(remove,"卸载…",168,403,135,40);
    remove.Click+=async delegate{
     using(var picker=new FolderBrowserDialog{Description="选择要卸载的 ClaudeVM 所在的文件夹。下一步会先列出要删除的内容，再由你确认。",ShowNewFolderButton=false,SelectedPath=installed}){
      if(picker.ShowDialog(this)!=DialogResult.OK)return;
      string folder=Path.GetFullPath(picker.SelectedPath).TrimEnd('\\');
      if(OwnRemover(folder))return;
      if(MessageBox.Show(this,"确定永久移除以下未配置的全新安装？\n\n"+folder+"\n\n会校验全部文件。已有项目、线路或改动时将拒绝卸载。","卸载前确认",MessageBoxButtons.YesNo,MessageBoxIcon.Warning,MessageBoxDefaultButton.Button2)!=DialogResult.Yes)return;
      try{
       busy=true;remove.Enabled=repair.Enabled=next.Enabled=cancel.Enabled=browse.Enabled=path.Enabled=false;
       message.Text="正在核对原始安装内容，请稍候…";
       await System.Threading.Tasks.Task.Run(()=>RemoveFresh(folder));
       try{RemoveDesktopEntry(Path.GetFullPath(folder).TrimEnd('\\'),Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory));}catch(Exception){}
       message.ForeColor=ForeColor;message.Text="已移除未配置的安装。";
      }catch(Exception ex){message.ForeColor=Color.Firebrick;message.Text="卸载未完成。"+ex.Message;}
      finally{busy=false;remove.Enabled=repair.Enabled=cancel.Enabled=browse.Enabled=path.Enabled=true;
       TargetChanged();}
     }
    };
    repair.Click+=delegate{
     using(var picker=new FolderBrowserDialog{Description="选择已经安装的 ClaudeVM 根目录。只补建缺失的快捷方式，保留现有数据。",ShowNewFolderButton=false}){
      if(picker.ShowDialog(this)!=DialogResult.OK)return;
      try{Repair(picker.SelectedPath);message.ForeColor=ForeColor;message.Text="入口检查完成。已补建缺少的快捷方式，现有快捷方式和数据均保留。";}
      catch(Exception ex){message.ForeColor=Color.Firebrick;message.Text=ex.Message;}
     }
    };
    Activated+=delegate{if(looked&&!ready)RefreshChecks();}; // back from switching on a Windows component
    Shown+=async delegate{
     path.Text=Suggest();RefreshChecks();looked=true;
     if(CheckOnly)return;
     string[] old=await System.Threading.Tasks.Task.Run(()=>FindAll());
     if(busy||done||IsDisposed)return;
     if(old.Length==1)Installed(old[0],DisplayVersion(old[0]));
     else if(old.Length>1)details.Text="检测到多份安装。更新已有版本请在「升级与备份」里选择安装位置。\n此处继续会另外安装一份。\n"+LineRequirements;
    };
    Add(cancel,"取消",320,403,120,40);Add(next,"安装",453,403,147,40);
    next.BackColor=Color.FromArgb(170,74,44);next.FlatStyle=FlatStyle.Flat;next.ForeColor=Color.White;
    AcceptButton=next;CancelButton=cancel;
    next.Enabled=false;
    if(CheckOnly){
     features.Visible=maintenance.Visible=repair.Visible=remove.Visible=false;
     var checkTitle=new Label{TextAlign=ContentAlignment.MiddleRight,ForeColor=Color.FromArgb(91,87,80)};
     Add(checkTitle,"安装前检查    /    "+Release,311,26,289,30);
     cancel.Text="关闭";next.Text="重新检查";
    }
    FormClosing+=delegate(object o,FormClosingEventArgs a){a.Cancel=busy;};
    browse.Click+=delegate{using(var picker=new FolderBrowserDialog{Description="选择安装文件夹。已有内容的目录下将自动使用 ClaudeVM 子目录。",ShowNewFolderButton=true}){
     if(picker.ShowDialog(this)==DialogResult.OK){try{string s=picker.SelectedPath;path.Text=Directory.GetFileSystemEntries(s).Length==0?s:Path.Combine(s,"ClaudeVM");}catch{message.Text="所选文件夹不可用。";}}}};
    cancel.Click+=delegate{if(done)Process.Start("explorer.exe","\""+root+"\"");else Close();};
    next.Click+=async delegate{
     if(CheckOnly){RefreshChecks();return;}
     if(offer){EnableFeature(false);return;}
     // The same program as behind the icon. It skips its first question, because the answer has just been given here.
     if(done){try{if(deploy.Checked)using(Process.Start(new ProcessStartInfo(Daily(root),"--setup"){WorkingDirectory=Path.GetDirectoryName(Daily(root)),UseShellExecute=false})){}Close();}catch{message.Text="没有打开。请双击安装目录里的「ClaudeVM」。";}return;}
     try{
      root=CheckFolder(path.Text);path.Text=root;
      busy=true;remove.Enabled=repair.Enabled=next.Enabled=cancel.Enabled=browse.Enabled=path.Enabled=false;
      message.ForeColor=ForeColor;message.Text="正在检查安装条件…";deploy.Visible=false;progress.Visible=true;progress.Value=0;
      await System.Threading.Tasks.Task.Run(()=>Install(root,(n,s)=>BeginInvoke((Action)(()=>{progress.Value=n;message.Text=s;}))));
      List(root);
      done=true;features.Enabled=maintenance.Enabled=false;title.Text="安装完成";next.Text=deploy.Checked?"开始部署":"完成";cancel.Text="打开目录";
      progress.Visible=false;deploy.Visible=true;message.Text="部署会自动建好两台虚拟机，并从你的固定出口下载桌面和 Claude。\n途中 Windows 会问一次是否允许，点「是」。";
      details.Text=OpenWith(root)+
       "\n接下来请准备好你的固定 IP 线路，填一次就行，剩下的自动完成。";
     }catch(Exception ex){message.ForeColor=Color.Firebrick;path.Enabled=browse.Enabled=true;progress.Visible=false;deploy.Visible=true;
      message.Text=ex.Message+(root!=null&&Directory.Exists(root)&&Halfway(root)?"\n已经解开的文件都还在。点「继续安装」会接着装。":"");}
     finally{busy=false;remove.Enabled=repair.Enabled=!done;next.Enabled=cancel.Enabled=true;TargetChanged();}
     // Said yes to on the first page. This page only stays when the tick was taken away, or when the program did not start.
     if(done&&deploy.Checked)next.PerformClick();
    };
   }
  }
  [STAThread]static int Main(string[] args){
   if(args.Length==2&&(args[0]=="--look"||!CheckOnly&&(args[0]=="--update"||args[0]=="--rollback")))return UpdateCommand(args);
   if(args.Length==1&&args[0]=="--verify"){try{ReadPayload(null,delegate{});return 0;}catch{return 1;}}
   if((args.Length==1||args.Length==2)&&args[0]=="--preflight"){
    try{if(args.Length==2)CheckCapacity(CheckFolder(args[1]));Prerequisites();return 0;}catch{return 3;}
   }
   if((args.Length==1||args.Length==2)&&args[0]=="--report"){
    try{
     var report=Inspect(args.Length==2?args[1]:null);
     using(var output=new StreamWriter(Console.OpenStandardOutput(),new UTF8Encoding(false))){
      foreach(var item in report)output.WriteLine(item.Key+"\t"+item.Value);
     }
     return report["result"]=="ready"?0:3;
    }catch{return 3;}
   }
   if(args.Length!=0&&!(UpdateOnly&&args.Length==1&&!args[0].StartsWith("-")))return 2;
   Application.EnableVisualStyles();Application.SetCompatibleTextRenderingDefault(false);
   if(UpdateOnly){Application.Run(new UpdateWindow(args.Length==1?args[0]:null));return 0;}
   Application.Run(new Wizard());return 0;
  }
 }
}
