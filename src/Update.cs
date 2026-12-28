using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.IO.Compression;
using System.Linq;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text;
using System.Threading.Tasks;
using System.Windows.Forms;

namespace ClaudeVM.Setup {
 // Replaces the programs of an existing installation in place. Virtual machines, projects, network lines, the
 // saved login and the pairing are never opened for writing here. Every replaced file is kept for going back.
 internal static partial class Launcher {
  internal const string Release="1.7";
  const string Store="更新备份",Journal="进行中.txt",Undoing="退回中.txt",Patch="ClaudeVM-update.dat";
  static readonly string[] Kept={@"Claude-HyperV\tools\",@"Claude-HyperV\media\",@"Claude-HyperV\state\"};
  const string ClientDisc=@"Claude-HyperV\ClaudeDesktop.iso";
  static readonly string[] ProgramTypes={".exe",".dll",".cs",".py",".ps1",".xaml",".in",".bin",".txt",".tsv",".lnk",".dat",".json",".svg",".sh"};

  static string Sha(string path){
   using(var sha=SHA256.Create())using(var stream=new FileStream(path,FileMode.Open,FileAccess.Read,FileShare.Read))return Hex(sha.ComputeHash(stream));
  }
  static void Put(string source,string target){
   Local(target);Directory.CreateDirectory(Path.GetDirectoryName(target));
   string temp=target+"."+Guid.NewGuid().ToString("N").Substring(0,8)+".tmp";
   try{File.Copy(source,temp,false);File.SetAttributes(temp,FileAttributes.Normal);
    if(File.Exists(target))File.Replace(temp,target,null);else File.Move(temp,target);
   }finally{if(File.Exists(temp))File.Delete(temp);}
  }
  static void Write(string path,IEnumerable<string> lines){
   string temp=path+".tmp";
   using(var stream=new FileStream(temp,FileMode.Create,FileAccess.Write,FileShare.None)){
    var data=new UTF8Encoding(false).GetBytes(String.Join("\n",lines.ToArray()));stream.Write(data,0,data.Length);stream.Flush(true);
   }
   if(File.Exists(path))File.Replace(temp,path,null);else File.Move(temp,path);
  }
  static string[] Lines(string path){return File.ReadAllText(path,Encoding.UTF8).Split(new[]{'\n'},StringSplitOptions.RemoveEmptyEntries);}

  // Written while ClaudeVM is in use, such as added project folders and receipts. Never part of an update.
  static bool Data(string name){
   return name.StartsWith(@"Claude-HostFiles\")&&!name.StartsWith(@"Claude-HostFiles\original\")&&!name.StartsWith(@"Claude-HostFiles\dev\")&&
          !new[]{".exe",".dll",".cs",".py",".ps1",".xaml",".in",".bin"}.Contains(Path.GetExtension(name).ToLowerInvariant());
  }
  // The folders that hold programs. Folders with the owner's data are not listed, so nothing in them is touched.
  static IEnumerable<string> Area(string root){
   // At the top level only our own entries count. Anything else there was put in by the owner.
   var top=new HashSet<string>(Entries.Concat(Former).Concat(new[]{"configure.py",Patch}),StringComparer.OrdinalIgnoreCase);
   var folders=new List<KeyValuePair<string,bool>>{
    new KeyValuePair<string,bool>("",false),new KeyValuePair<string,bool>("首次接入",false),new KeyValuePair<string,bool>(@"Projects\工作台源码",false),
    new KeyValuePair<string,bool>("Claude-HyperV",false),new KeyValuePair<string,bool>(@"Claude-HyperV\app",false)};
   foreach(string name in new[]{"host","gateway","workstation"})folders.Add(new KeyValuePair<string,bool>(@"Claude-HyperV\"+name,true));
   folders.Add(new KeyValuePair<string,bool>("Claude-HostFiles",false));
   foreach(string name in new[]{"clipboard","quick","review","view","dev"})folders.Add(new KeyValuePair<string,bool>(@"Claude-HostFiles\"+name,false));
   foreach(string name in new[]{"original",@"dev\baseline",@"dev\jobs",@"dev\releases"})folders.Add(new KeyValuePair<string,bool>(@"Claude-HostFiles\"+name,true));
   foreach(var item in folders){
    string path=Path.Combine(root,item.Key);
    if(!Directory.Exists(path))continue;
    Local(path);
    foreach(string file in Directory.GetFiles(path,"*",item.Value?SearchOption.AllDirectories:SearchOption.TopDirectoryOnly)){
     string name=file.Substring(root.Length+1);
     if(item.Key==""&&!top.Contains(name)||name=="Claude-HostFiles\\pair.bin"||Data(name))continue;
     Local(file);yield return name;
    }
   }
  }
  static bool Bulky(string name){return name.StartsWith(@"Claude-HostFiles\dev\jobs\")||name.StartsWith(@"Claude-HostFiles\dev\releases\");}

  internal static string VersionOf(string root){
   string file=Path.Combine(root,@"Claude-HyperV\app\version.txt");Local(file);
   if(!File.Exists(file))return "1.1";
   string text=File.ReadAllText(file).Trim();
   return System.Text.RegularExpressions.Regex.IsMatch(text,@"^[0-9.]{1,12}$")?text:"未知版本";
  }
  internal static string Home(string input){
   string root=CheckFolder(input,true);
   if(new System.Security.Principal.WindowsPrincipal(System.Security.Principal.WindowsIdentity.GetCurrent()).IsInRole(System.Security.Principal.WindowsBuiltInRole.Administrator))
    throw new IOException("请直接双击运行，不要选「以管理员身份运行」。");
   string python=Path.Combine(root,@"Claude-HyperV\tools\setup-python\python.exe"),state=Path.Combine(root,@"Claude-HyperV\state\python.txt");
   foreach(string file in new[]{python,state,Path.Combine(root,@"Claude-HostFiles\pair.bin"),Path.Combine(root,@"Claude-HostFiles\original\entry-check.txt"),Path.Combine(root,"configure.py")}){
    Local(file);if(!File.Exists(file))throw new IOException("这里没有找到 ClaudeVM。请选择安装时的那个文件夹。");
   }
   if(!String.Equals(File.ReadAllText(state).Trim(),python,StringComparison.OrdinalIgnoreCase))throw new IOException("这个文件夹被移动过。请把它移回原来的位置，再更新。");
   return root;
  }
  // Desktop aliases and the current user's registration can point below the volume root.
  // They are hints only. Every candidate still has to pass the usual installation checks.
  internal static string[] ValidHomes(IEnumerable<string> paths){
   var seen=new HashSet<string>(StringComparer.OrdinalIgnoreCase);
   var result=new List<string>();
   foreach(string item in paths){
    try{
     if(String.IsNullOrEmpty(item)||!System.Text.RegularExpressions.Regex.IsMatch(item,@"^[A-Za-z]:\\")||!seen.Add(item.TrimEnd('\\')))continue;
     string path=CheckFolder(item,true);
     if(Directory.Exists(Path.Combine(path,"Claude-HyperV"))&&Directory.Exists(Path.Combine(path,"Claude-HostFiles")))result.Add(Home(path));
    }catch(Exception){}
   }
   return result.Distinct(StringComparer.OrdinalIgnoreCase).ToArray();
  }
  static string DisplayVersion(string root){try{return VersionOf(root);}catch(Exception){return "无法读取版本";}}
  internal static string[] FindAll(){
   var tries=new List<string>{AppDomain.CurrentDomain.BaseDirectory.TrimEnd('\\')};
   try{tries.Add(Path.GetDirectoryName(tries[0]));}catch(ArgumentException){}
   try{
    using(var list=Microsoft.Win32.Registry.CurrentUser.OpenSubKey(Listed)){
     if(list!=null)foreach(string key in list.GetSubKeyNames().Where(k=>k.StartsWith("ClaudeVM-",StringComparison.OrdinalIgnoreCase))){
      using(var app=list.OpenSubKey(key))if(app!=null)tries.Add(app.GetValue("InstallLocation",null,Microsoft.Win32.RegistryValueOptions.DoNotExpandEnvironmentNames) as string);
     }
    }
   }catch(Exception){}
   try{
    string desktop=Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory);
    if(desktop.Length>=3&&desktop[1]==':'&&new DriveInfo(desktop.Substring(0,3)).DriveType==DriveType.Fixed){
     Local(desktop);
     dynamic shell=Activator.CreateInstance(Type.GetTypeFromProgID("WScript.Shell"));
     const string tail=@"\Claude-HostFiles\view\ClaudeView.exe";
     foreach(var file in Directory.GetFiles(desktop,"*Claude*.lnk")){
      try{
       Local(file);
       string target=(string)shell.CreateShortcut(file).TargetPath;
       if(target!=null&&target.EndsWith(tail,StringComparison.OrdinalIgnoreCase))tries.Add(target.Substring(0,target.Length-tail.Length));
      }catch(Exception){}
     }
    }
   }catch(Exception){}
   foreach(var drive in DriveInfo.GetDrives()){
    try{if(drive.DriveType==DriveType.Fixed&&drive.IsReady)tries.AddRange(Directory.GetDirectories(drive.RootDirectory.FullName));}
    catch(IOException){}catch(UnauthorizedAccessException){}
   }
   return ValidHomes(tries);
  }

  [DllImport("kernel32.dll",SetLastError=true)]static extern IntPtr OpenProcess(int access,bool inherit,int id);
  [DllImport("kernel32.dll",SetLastError=true,CharSet=CharSet.Unicode)]static extern bool QueryFullProcessImageName(IntPtr process,int flags,StringBuilder name,ref int size);
  [DllImport("kernel32.dll")]static extern bool CloseHandle(IntPtr handle);
  static string ImageOf(int id){
   IntPtr handle=OpenProcess(0x1000,false,id);
   if(handle==IntPtr.Zero)return null;
   try{var text=new StringBuilder(1024);int size=text.Capacity;return QueryFullProcessImageName(handle,0,text,ref size)?text.ToString():null;}
   finally{CloseHandle(handle);}
  }
  // The two virtual machines and their network relay may keep running. Only our own windows and file service count.
  internal static string[] Running(string root){
   var found=new SortedSet<string>();
   foreach(var process in Process.GetProcesses()){
    using(process){
     string name=process.ProcessName,path=ImageOf(process.Id);
     bool ours=path!=null&&path.StartsWith(root+"\\",StringComparison.OrdinalIgnoreCase)&&!name.StartsWith("CVM-Route-",StringComparison.OrdinalIgnoreCase);
     if(path==null&&(name=="ClaudeView"||name=="ClaudeVM"))ours=true;
     if(!ours||process.Id==Process.GetCurrentProcess().Id)continue;
     found.Add(name=="ClaudeView"?"Claude 窗口":name=="ClaudeVM"?"管理工作台":name.StartsWith("python")?"文件服务":name=="ReviewWindow"||name=="BatchWindow"?"项目与改动":name=="CopyDesk"?"文件工作台":name=="AccessDesk"?"授权与工具":name);
    }
   }
   return found.ToArray();
  }

  static void ExtractPrograms(string target){
   var expected=Manifest();
   using(var stream=File.OpenRead(Self.Location))
   using(var archive=new ZipArchive(stream,ZipArchiveMode.Read)){
    foreach(var entry in archive.Entries){
     string name=entry.FullName.Replace('/','\\'),hash;
     if(!expected.TryGetValue(entry.FullName,out hash)||name.Contains(":")||name.Split('\\').Any(p=>p==""||p=="."||p==".."))throw new InvalidDataException("更新文件里有未登记的内容。");
     expected.Remove(entry.FullName);
     if(Kept.Any(p=>name.StartsWith(p,StringComparison.OrdinalIgnoreCase)))continue;
     string path=Path.GetFullPath(Path.Combine(target,name));
     if(!path.StartsWith(target+"\\",StringComparison.OrdinalIgnoreCase))throw new InvalidDataException("更新文件路径无效。");
     Directory.CreateDirectory(Path.GetDirectoryName(path));
     using(var data=entry.Open())using(var output=new FileStream(path,FileMode.CreateNew,FileAccess.Write,FileShare.None))data.CopyTo(output);
     if(Sha(path)!=hash)throw new InvalidDataException("更新文件不完整，请重新获取。");
    }
   }
   if(expected.Count!=0)throw new InvalidDataException("更新文件不完整，请重新获取。");
  }
  static void Configure(string root,string temp){
   string engine=Path.Combine(root,@"Claude-HyperV\tools\setup-python\python.exe");
   var start=new ProcessStartInfo(engine,"-I -B -X utf8 \""+Path.Combine(root,"configure.py")+"\" --update"){WorkingDirectory=root,UseShellExecute=false,CreateNoWindow=true,RedirectStandardOutput=true,RedirectStandardError=true,StandardOutputEncoding=Encoding.UTF8,StandardErrorEncoding=Encoding.UTF8};
   foreach(var k in new[]{"TMP","TEMP","APPDATA","LOCALAPPDATA"})start.EnvironmentVariables[k]=temp;
   using(var process=Process.Start(start)){
    var errors=process.StandardError.ReadToEndAsync();var output=process.StandardOutput.ReadToEndAsync();
    if(!process.WaitForExit(240000)){process.Kill();throw new IOException("生成本机程序超时。");}
    if(process.ExitCode!=0||!output.Result.Contains("LOCAL_SETUP_OK")){
     File.WriteAllText(Path.Combine(root,@"Claude-HyperV\logs\update-error.txt"),errors.Result+output.Result);
     throw new IOException("生成本机程序时出错，详情在 Claude-HyperV\\logs\\update-error.txt。");
    }
   }
  }
  // The owner may have changed the copy of the program source in the project folder. Keep those files next to the new ones.
  static void KeepEdited(string root,string files,string from){
   string copy=@"Projects\工作台源码",baseline=Path.Combine(files,@"Claude-HostFiles\dev\baseline"),mine=Path.Combine(files,copy);
   if(!Directory.Exists(mine))return;
   foreach(string file in Directory.GetFiles(mine)){
    string original=Path.Combine(baseline,Path.GetFileName(file));
    if(File.Exists(original)&&Sha(original)==Sha(file))continue;
    string keep=Path.Combine(root,copy,"更新前 "+from,Path.GetFileName(file));
    if(!File.Exists(keep)||Sha(keep)!=Sha(file))Put(file,keep);
   }
  }
  static void CheckLedger(string root){
   foreach(string line in File.ReadAllText(Path.Combine(root,@"Claude-HostFiles\original\entry-check.txt"),Encoding.UTF8).TrimStart('\uFEFF').Split(new[]{'\n','\r'},StringSplitOptions.RemoveEmptyEntries)){
    string[] item=line.Split('\t');
    if(item.Length!=2||Sha(Path.Combine(root,item[1]))!=item[0])throw new IOException("程序文件校验没有通过。");
   }
  }

  internal static string Pending(string root){
   string file=Path.Combine(root,Store,Journal);Local(file);
   if(!File.Exists(file))return null;
   string id=File.ReadAllText(file).Trim();
   if(!System.Text.RegularExpressions.Regex.IsMatch(id,@"^\d{8}-\d{6}$"))throw new IOException("更新记录损坏，请保留整个文件夹。");
   return id;
  }
  // Going back was cut off. Some files are already the earlier ones, so it has to be finished before anything else.
  internal static bool Returning(string root){string file=Path.Combine(root,Store,Undoing);Local(file);return File.Exists(file);}
  static string[] Finished(string root){
   string store=Path.Combine(root,Store);Local(store);
   if(!Directory.Exists(store))return new string[0];
   return Directory.GetDirectories(store).Where(p=>System.Text.RegularExpressions.Regex.IsMatch(Path.GetFileName(p),@"^\d{8}-\d{6}$")&&File.Exists(Path.Combine(p,"changes.tsv"))).OrderBy(p=>p,StringComparer.Ordinal).ToArray();
  }
  // "1.1" when the newest finished update can be taken back, otherwise null.
  internal static string Earlier(string root){
   var all=Finished(root);
   return all.Length==0||Pending(root)!=null?null:Lines(Path.Combine(all.Last(),"changes.tsv"))[0].Split('\t')[1];
  }

  // The journal is visible during backup too. A second updater must never recover a live transaction.
  static T ChangeInstallation<T>(string input,Func<string,T> action){
   string root=Home(input),key;
   using(var sha=SHA256.Create())key=Hex(sha.ComputeHash(Context(root.ToUpperInvariant())));
   using(var gate=new System.Threading.Mutex(false,@"Local\ClaudeVM-Update-"+key)){
    try{if(!gate.WaitOne(0))throw new IOException("这个文件夹正在更新或退回，请等它完成。");}
    catch(System.Threading.AbandonedMutexException){} // acquired after an interrupted run
    try{return action(root);}finally{gate.ReleaseMutex();}
   }
  }
  // An older update file would replace newer programs without a word. Going back is what the backup is for.
  internal static bool Newer(string root){Version have;return Version.TryParse(VersionOf(root),out have)&&have>new Version(Release);}
  internal static void Apply(string input,Action<int,string> report){
   ChangeInstallation(input,root=>{ApplyLocked(root,report);return true;});
  }
  static void ApplyLocked(string root,Action<int,string> report){
   var busy=Running(root);
   if(busy.Length!=0)throw new IOException("请先关闭："+String.Join("、",busy)+"。虚拟机可以继续开着。");
   if(Returning(root))throw new IOException("上次退回还没有完成。请先点「退回上一版」。");
   if(Pending(root)!=null)Recover(root,report);
   if(Newer(root))throw new IOException("已经装的是更新的 "+VersionOf(root)+"，这个更新包是 "+Release+"，没有改动任何内容。");
   string id=DateTime.Now.ToString("yyyyMMdd-HHmmss"),store=Path.Combine(root,Store),box=Path.Combine(store,id),files=Path.Combine(box,"files");
   Local(box);
   if(Directory.Exists(box)||File.Exists(box))throw new IOException("同一时间的备份已存在，请稍后再试。");
   string temp=Path.Combine(box,"stage"),preparing=Path.Combine(box,"preparing");
   long size=Area(root).Where(n=>!Bulky(n)).Sum(n=>new FileInfo(Path.Combine(root,n)).Length);
   // The staging copy and atomic destination copy can coexist until the ledger is committed.
   long required=checked(2*size+2*Bytes.Value+200*MiB);
   if(new DriveInfo(root.Substring(0,3)).AvailableFreeSpace<required)throw new IOException("磁盘空间不足，更新需要约 "+(required/MiB)+" MB。");
   string from=VersionOf(root);
   Directory.CreateDirectory(box);
   try{
    // Preparation never writes to the installed programs. Keep its scratch data in this backup only.
    Write(preparing,new[]{id});
    Write(Path.Combine(store,Journal),new[]{id});
    Directory.CreateDirectory(temp);
    report(5,"正在检查更新文件…");
    ExtractPrograms(temp);
    report(20,"正在备份当前版本…");
    Directory.CreateDirectory(files);
    var before=new SortedDictionary<string,string>(StringComparer.OrdinalIgnoreCase);
    foreach(string name in Area(root).ToArray()){
     string source=Path.Combine(root,name);
     if(Bulky(name)){before[name]="*";continue;}
     string copy=Path.Combine(files,name);
     Directory.CreateDirectory(Path.GetDirectoryName(copy));File.Copy(source,copy,false);
     before[name]=Sha(copy);
     if(Sha(source)!=before[name])throw new IOException("备份时文件发生了变化，请重试。");
    }
    Write(Path.Combine(box,"before.tsv"),before.Select(p=>p.Value+"\t"+p.Key));
    // Only a complete, flushed ledger permits the first replacement.
    File.Delete(preparing);
    report(40,"正在替换程序文件…");
    foreach(string file in Directory.GetFiles(temp,"*",SearchOption.AllDirectories))Put(file,Path.Combine(root,file.Substring(temp.Length+1)));
    report(50,"正在为这台电脑生成程序，大约需要半分钟…");
    Configure(root,temp);
    Directory.Delete(temp,true);
    report(85,"正在核对…");
    CheckLedger(root);
    UpdateLinks(root);
    KeepEdited(root,files,from);
    var changes=new List<string>{"from\t"+from+"\t"+Release};
    var seen=new HashSet<string>(StringComparer.OrdinalIgnoreCase);
    var patch=new List<string>();
    foreach(string name in Area(root).ToArray()){
     seen.Add(name);
     string old;before.TryGetValue(name,out old);
     if(old=="*"||name==Patch)continue;
     string now=Sha(Path.Combine(root,name));
     if(now==old)continue;
     changes.Add((old??"-")+"\t"+now+"\t"+name);patch.Add(now+"\t"+name);
    }
    foreach(var item in before)if(!seen.Contains(item.Key)&&item.Value!="*"){changes.Add(item.Value+"\t-\t"+item.Key);patch.Add("X\t"+item.Key);}
    foreach(string line in PatchLines(root))if(!patch.Any(p=>p.Split('\t')[1]==line.Split('\t')[1]))patch.Add(line);
    string mark=Path.Combine(root,Patch);
    File.WriteAllBytes(mark+".tmp",ProtectedData.Protect(Encoding.UTF8.GetBytes(String.Join("\n",patch.ToArray())),Context(root),DataProtectionScope.CurrentUser));
    Put(mark+".tmp",mark);File.Delete(mark+".tmp");
    string earlier;changes.Add((before.TryGetValue(Patch,out earlier)?earlier:"-")+"\t"+Sha(mark)+"\t"+Patch);
    if(VersionOf(root)!=Release)throw new IOException("更新后的版本号不对。");
    Write(Path.Combine(box,"changes.tsv"),changes);
    File.Delete(Path.Combine(store,Journal));
    report(96,"正在整理…");
    var needed=new HashSet<string>(changes.Skip(1).Where(c=>!c.StartsWith("-\t")).Select(c=>c.Split('\t')[2]),StringComparer.OrdinalIgnoreCase);
    foreach(string file in Directory.GetFiles(files,"*",SearchOption.AllDirectories))if(!needed.Contains(file.Substring(files.Length+1)))File.Delete(file);
    var all=Finished(root);
    foreach(string old in all.Take(Math.Max(0,all.Length-3)))Directory.Delete(old,true);
    report(100,"已更新到 "+Release+"。");
   }catch(Exception ex){
    if(Pending(root)==id)Recover(root,report);
    else if(Directory.Exists(box)&&!File.Exists(Path.Combine(box,"changes.tsv"))){Directory.Delete(box,true);Tidy(store);}
    throw new IOException("更新没有完成，已恢复为更新前的版本。"+(ex is IOException||ex is InvalidDataException?ex.Message:"("+ex.GetType().Name+")"),ex);
   }finally{if(Directory.Exists(temp))Directory.Delete(temp,true);}
  }
  static void Tidy(string folder){if(Directory.Exists(folder)&&Directory.GetFileSystemEntries(folder).Length==0)Directory.Delete(folder);}
  static void Prune(string root,string name){
   // Remove folders the update created, never one that still holds something.
   for(string folder=Path.GetDirectoryName(name);!String.IsNullOrEmpty(folder)&&folder.Contains("\\");folder=Path.GetDirectoryName(folder)){
    string path=Path.Combine(root,folder);
    if(!Directory.Exists(path))continue;
    if(Directory.GetFileSystemEntries(path).Length!=0||path.EndsWith("\\dev\\jobs")||path.EndsWith("\\dev\\releases"))return;
    Directory.Delete(path);
   }
  }
  // A copy that was cut off half way is still called files.py.1a2b3c4d.tmp. Windows leaves files.py~RF1a2b3c4.TMP when it
  // is stopped while swapping two files. That one holds the replaced file, so it goes only when the file is there again.
  // Only the updater's own portal packages belong to an interrupted update.
  static bool PickerPackage(string name){
   return name.StartsWith(@"Claude-HyperV\workstation\picker-packages\",StringComparison.OrdinalIgnoreCase)
    &&name.EndsWith(".deb",StringComparison.OrdinalIgnoreCase)&&Manifest().ContainsKey(name.Replace('\\','/'));
  }
  static void Leftovers(string root,string[] names){
   foreach(string folder in names.Select(Path.GetDirectoryName).Distinct(StringComparer.OrdinalIgnoreCase).ToArray()){
    string path=Path.Combine(root,folder);
    if(!Directory.Exists(path))continue;
    foreach(string file in Directory.GetFiles(path,"*.tmp")){
     var half=System.Text.RegularExpressions.Regex.Match(Path.GetFileName(file),@"\A(.+?)(\.[0-9a-f]{8}|(~RF[0-9a-f]{1,8}))\.tmp\z",System.Text.RegularExpressions.RegexOptions.IgnoreCase);
     string cut=half.Groups[1].Value;
     if(!half.Success||half.Groups[3].Success&&!File.Exists(Path.Combine(path,cut)))continue;
     // At the top level the owner may keep files of any name. Only our own entries count there.
     if(!ProgramTypes.Contains(Path.GetExtension(cut).ToLowerInvariant())&&Path.Combine(folder,cut)!=ClientDisc&&!PickerPackage(Path.Combine(folder,cut))||folder==""&&!names.Contains(cut,StringComparer.OrdinalIgnoreCase))continue;
     Local(file);File.Delete(file);
    }
   }
  }
  // After a failure or a power cut: put back every program file exactly as it was before the update began.
  internal static void Recover(string root,Action<int,string> report){
   string id=Pending(root);if(id==null)return;
   report(60,"正在恢复到更新前的版本…");
   string store=Path.Combine(root,Store),box=Path.Combine(store,id),files=Path.Combine(box,"files");
   string preparing=Path.Combine(box,"preparing");Local(preparing);
   if(File.Exists(preparing)){
    if(File.ReadAllText(preparing)!=id||File.Exists(Path.Combine(box,"changes.tsv")))
     throw new IOException("备份记录不一致，已停止恢复，请保留整个文件夹。");
    // The interruption occurred before any replacement. Do not replay a partial backup.
    File.Delete(Path.Combine(store,Journal));
    Directory.Delete(box,true);Tidy(store);return;
   }
   var before=Lines(Path.Combine(box,"before.tsv")).Select(l=>l.Split('\t')).ToDictionary(l=>l[1],l=>l[0],StringComparer.OrdinalIgnoreCase);
   foreach(var item in before){
    if(item.Value=="*")continue;
    string target=Path.Combine(root,item.Key);
    if(File.Exists(target)&&Sha(target)==item.Value)continue;
    string copy=Path.Combine(files,item.Key);
    if(Sha(copy)!=item.Value)throw new IOException("备份文件不完整，已停止恢复。请保留整个文件夹。");
    Put(copy,target);
   }
   var now=Area(root).ToArray();
   Leftovers(root,before.Keys.Concat(now).ToArray());
   foreach(string name in now){
    if(before.ContainsKey(name)||!ProgramTypes.Contains(Path.GetExtension(name).ToLowerInvariant())&&!Bulky(name)&&name!=ClientDisc&&!PickerPackage(name))continue;
    File.Delete(Path.Combine(root,name));Prune(root,name);
   }
   File.Delete(Path.Combine(store,Journal));
   Directory.Delete(box,true);Tidy(store);
  }
  // Take back the newest finished update. Files that changed again afterwards stay as they are.
  internal static string[] Rollback(string input,Action<int,string> report){
   return ChangeInstallation(input,root=>RollbackLocked(root,report));
  }
  static string[] RollbackLocked(string root,Action<int,string> report){
   var busy=Running(root);
   if(busy.Length!=0)throw new IOException("请先关闭："+String.Join("、",busy)+"。虚拟机可以继续开着。");
   if(Pending(root)!=null){Recover(root,report);return new string[0];}
   var all=Finished(root);
   if(all.Length==0)throw new IOException("没有可以退回的版本。");
   string box=all.Last(),files=Path.Combine(box,"files");
   var rows=Lines(Path.Combine(box,"changes.tsv")).Skip(1).Select(l=>l.Split('\t')).ToArray();
   report(10,"正在核对备份…");
   foreach(var row in rows)if(row[0]!="-"&&Sha(Path.Combine(files,row[2]))!=row[0])throw new IOException("备份文件不完整，没有改动任何内容。");
   string mark=Path.Combine(root,Store,Undoing);
   Write(mark,new[]{Path.GetFileName(box)});
   var kept=new List<string>();int done=0;
   foreach(var row in rows){
    string target=Path.Combine(root,row[2]);Local(target);
    string now=File.Exists(target)?Sha(target):"-";
    report(20+70*done++/rows.Length,"正在退回上一版…");
    if(now==row[0])continue;
    // A missing file is one that was being swapped when going back was cut off.
    if(now!=row[1]&&now!="-"){kept.Add(row[2]);continue;}
    if(row[0]=="-"){File.Delete(target);Prune(root,row[2]);}
    else Put(Path.Combine(files,row[2]),target);
   }
   Leftovers(root,rows.Select(r=>r[2]).ToArray());
   // Everything that was put back has to be exactly the earlier file. Until then going back can be repeated.
   foreach(var row in rows){
    string target=Path.Combine(root,row[2]);
    if(!kept.Contains(row[2])&&(File.Exists(target)?Sha(target):"-")!=row[0])throw new IOException("程序文件校验没有通过。请再点一次「退回上一版」。");
   }
   var edited=Edited(root,box,rows.Select(r=>r[2]));
   File.Delete(mark);
   if(kept.Count==0){File.Delete(Path.Combine(box,"changes.tsv"));Directory.Delete(box,true);Tidy(Path.Combine(root,Store));}
   // The earlier copies of files that were kept stay available by hand.
   else File.Move(Path.Combine(box,"changes.tsv"),Path.Combine(box,"rolled-back.tsv"));
   report(100,"已退回 "+VersionOf(root)+"。");
   return kept.Concat(edited).ToArray();
  }
  // Programs that are the same in both versions and were changed by the owner afterwards. They stay as they are.
  static string[] Edited(string root,string box,IEnumerable<string> touched){
   string list=Path.Combine(box,"before.tsv"),ledger=Path.Combine(root,@"Claude-HostFiles\original\entry-check.txt");
   if(!File.Exists(list)||!File.Exists(ledger))return new string[0];
   var before=Lines(list).Select(l=>l.Split('\t')).ToDictionary(l=>l[1],l=>l[0],StringComparer.OrdinalIgnoreCase);
   var known=new HashSet<string>(touched,StringComparer.OrdinalIgnoreCase);var found=new List<string>();
   foreach(string line in File.ReadAllText(ledger,Encoding.UTF8).TrimStart('\uFEFF').Split(new[]{'\n','\r'},StringSplitOptions.RemoveEmptyEntries)){
    string[] item=line.Split('\t');string name=item[item.Length-1].Replace('/','\\'),path=Path.Combine(root,name),old;
    if(!known.Contains(name)&&before.TryGetValue(name,out old)&&(File.Exists(path)?Sha(path):"-")!=old)found.Add(name);
   }
   return found.ToArray();
  }
  static bool Inside(string link,string root){
   try{
    dynamic shell=Activator.CreateInstance(Type.GetTypeFromProgID("WScript.Shell"));dynamic entry=shell.CreateShortcut(link);
    return (((string)entry.TargetPath)+"\n"+(string)entry.Arguments).IndexOf(root+"\\",StringComparison.OrdinalIgnoreCase)>=0;
   }catch(Exception){return false;}
  }
  static void UpdateLinks(string root){
   string cache=Path.Combine(root,CacheDir);Directory.CreateDirectory(cache);
   // Entries of earlier versions. All of it is in the menu now. A shortcut goes only when it leads into this installation.
   foreach(string name in Former.Concat(new[]{@"Claude-HyperV\ClaudeVM.lnk"})){
    string old=Path.Combine(root,name),kept=Path.Combine(cache,Path.GetFileName(name)+".dat");
    if(File.Exists(old)&&(!name.EndsWith(".lnk")||Inside(old,root)))File.Delete(old);
    if(File.Exists(kept))File.Delete(kept);
   }
   Links(root);
   foreach(string name in Entries){
    string link=Path.Combine(root,name),copy=Path.Combine(cache,Path.GetFileName(name)+".dat");
    if(File.Exists(link)&&(!File.Exists(copy)||Sha(copy)!=Sha(link)))Put(link,copy);
   }
  }
  static string[] PatchLines(string root){
   string file=Path.Combine(root,Patch);Local(file);
   if(!File.Exists(file))return new string[0];
   return Encoding.UTF8.GetString(ProtectedData.Unprotect(ReadBounded(file,4194304),Context(root),DataProtectionScope.CurrentUser)).Split(new[]{'\n'},StringSplitOptions.RemoveEmptyEntries);
  }

  sealed class UpdateWindow:Form {
   readonly TextBox place=new TextBox();
   string[] choices=new string[0];
   readonly Label found=new Label(),message=new Label();
   readonly Button go=new Button(),back=new Button(),close=new Button(),browse=new Button();
   readonly InstallBar bar=new InstallBar();
   readonly Timer watch=new Timer{Interval=1500};
   bool busy,done,looking;string root;
   // Poll availability without dismissing the result of a rollback or a failed attempt.
   string result="";bool resultBad;
   void Add(Control c,string text,int x,int y,int w,int h){c.Text=text;c.SetBounds(x,y,w,h);Controls.Add(c);}
   internal UpdateWindow(string start){
    var ink=Color.FromArgb(40,39,36);var soft=Color.FromArgb(107,104,96);var accent=Color.FromArgb(171,74,44);
    Text="ClaudeVM 更新";Icon=Icon.ExtractAssociatedIcon(Self.Location);
    Font=new Font("Microsoft YaHei UI",10);BackColor=Color.FromArgb(250,249,246);ForeColor=ink;
    AutoScaleDimensions=new SizeF(96,96);AutoScaleMode=AutoScaleMode.Dpi;ClientSize=new Size(560,396);
    StartPosition=FormStartPosition.CenterScreen;FormBorderStyle=FormBorderStyle.FixedDialog;MaximizeBox=false;
    Add(new Label{Font=new Font("Microsoft YaHei UI",18),AutoEllipsis=true},"更新到 ClaudeVM "+Release,30,24,500,42);
    Add(found,"",32,70,496,24);found.ForeColor=soft;
    Add(place,"",34,104,404,30);place.AccessibleName="安装位置";
    Add(browse,"更改…",448,101,80,34);
    Add(new Label(),"会更新    Claude 窗口和文件协作，附带官方客户端离线盘",32,156,500,24);
    Add(new Label(),"不会动    虚拟机、固定 IP、项目文件、登录和配对",32,184,500,24);
    Add(new Label{ForeColor=soft},"自动备份 Windows 程序。工作机里的 Claude 需单独更新。",32,216,500,24);
    Add(bar,"",34,254,494,6);bar.Visible=false;
    Add(message,"",32,270,496,52);
    Add(back,"退回上一版",32,336,130,38);Add(close,"取消",286,336,108,38);Add(go,"更新",404,336,124,38);
    go.BackColor=accent;go.ForeColor=Color.White;go.FlatStyle=FlatStyle.Flat;go.FlatAppearance.BorderSize=0;
    foreach(var b in new[]{back,close,browse}){b.FlatStyle=FlatStyle.Flat;b.BackColor=Color.White;b.FlatAppearance.BorderColor=Color.FromArgb(222,218,210);}
    back.Visible=false;AcceptButton=go;CancelButton=close;
    place.TextChanged+=delegate{if(!busy){result="";resultBad=false;bar.Visible=false;Look();}};
    browse.Click+=delegate{
     if(choices.Length<2){BrowseFolder();return;}
     var menu=new ContextMenuStrip();
     foreach(string folder in choices){
      string chosen=folder;
      menu.Items.Add("ClaudeVM "+DisplayVersion(chosen)+"    "+chosen,null,delegate{place.Text=chosen;});
     }
     menu.Items.Add(new ToolStripSeparator());
     menu.Items.Add("浏览其他位置…",null,delegate{BrowseFolder();});
     menu.Closed+=delegate{BeginInvoke((Action)(()=>menu.Dispose()));};
     menu.Show(browse,0,browse.Height);
    };
    close.Click+=delegate{Close();};
    go.Click+=delegate{if(done){try{using(Process.Start(new ProcessStartInfo(Daily(root)){WorkingDirectory=Path.GetDirectoryName(Daily(root)),UseShellExecute=false})){}}catch(Exception){}Close();return;}Work(false);};
    back.Click+=delegate{
     if(MessageBox.Show(this,"退回到更新前的程序？项目、登录和虚拟机都不受影响。","退回上一版",MessageBoxButtons.OKCancel,MessageBoxIcon.Question,MessageBoxDefaultButton.Button2)==DialogResult.OK)Work(true);
    };
    watch.Tick+=delegate{if(!busy&&!done)Look();};
    FormClosing+=delegate(object sender,FormClosingEventArgs a){a.Cancel=busy;};FormClosed+=delegate{watch.Dispose();};
    place.Text=start??"";
    if(place.Text.Length==0){go.Enabled=false;found.Text="正在查找已安装的 ClaudeVM…";}
    Shown+=async delegate{
     if(place.Text.Length==0){
      var targets=await Task.Run(()=>FindAll());
      if(IsDisposed||Disposing||busy||done)return;
      choices=targets;
      if(choices.Length>1)browse.Text="选择…";
      if(place.Text.Length==0&&choices.Length==1)place.Text=choices[0];
     }
     Look();watch.Start();
    };
   }
   void BrowseFolder(){
    using(var picker=new FolderBrowserDialog{Description="选择安装 ClaudeVM 的文件夹",ShowNewFolderButton=false})
     if(picker.ShowDialog(this)==DialogResult.OK)place.Text=picker.SelectedPath;
   }
   void Say(string text,bool bad){message.Text=text;message.ForeColor=bad?Color.Firebrick:ForeColor;}
   void Outcome(string text,bool bad){result=text;resultBad=bad;Say(text,bad);}
   internal void Look(){
    if(looking)return;looking=true;
    try{
     go.Enabled=false;back.Visible=false;
     if(place.Text.Trim().Length==0){root=null;found.Text=choices.Length>1?"检测到多份安装。请点「选择」确认要更新的版本和位置。":"请选择安装 ClaudeVM 的文件夹。";Say("",false);return;}
     root=Home(place.Text);
     string now=VersionOf(root),earlier=Earlier(root);
     string marker=Path.Combine(root,@"Claude-HyperV\workstation\desktop_offline.py");
     Local(marker);
     bool revision=now==Release&&!File.Exists(marker);
     found.Text="已安装 "+now+(revision?" 初版，可更新到本次修订版。":now==Release?"，已经是这个版本。":Newer(root)?"，比这个更新包还新，不用更新。":"");
     back.Visible=earlier!=null;if(earlier!=null)back.Text=earlier==now?"退回上一版":"退回 "+earlier;
     var open=Running(root);
     if(resultBad)Say(result,true);
     else if(Pending(root)!=null)Say("上次更新中断了。点「更新」会先恢复原来的版本，再重新更新。",false);
     else if(Returning(root))Say("上次退回中断了。点「"+back.Text+"」继续完成。",false);
     else Say(result,false);
     if(open.Length!=0){Say("请先关闭："+String.Join("、",open)+"。关闭后这里会自动继续，虚拟机可以继续开着。",true);back.Enabled=false;return;}
     back.Enabled=true;go.Enabled=!Returning(root)&&(revision||now!=Release&&!Newer(root)||Pending(root)!=null);
    }catch(Exception ex){root=null;found.Text="";Say(ex is IOException?ex.Message:"无法读取这个文件夹。",true);}
    finally{looking=false;}
   }
   async void Work(bool undo){
    if(busy||root==null)return;
    busy=true;foreach(var c in new Control[]{go,back,close,browse,place})c.Enabled=false;
    bar.Value=0;bar.Visible=true;Say("请稍候…",false);
    try{
     Action<int,string> report=(n,s)=>BeginInvoke((Action)(()=>{if(busy){bar.Value=n;Say(s,false);}}));
     string[] kept=null;Version before;bool older=Version.TryParse(VersionOf(root),out before)&&before<new Version(1,4,1);
     if(undo)kept=await Task.Run(()=>Rollback(root,report));else await Task.Run(()=>Apply(root,report));
     List(root);
     done=!undo;bool added=false;string icon=done?OnDesktop(root,older,out added):null; // from 1.4.1 on it is the user who decides about the icon
     found.Text="已安装 "+VersionOf(root)+(done&&before!=null&&before<new Version(1,5)?"。原来的几个快捷方式都收进了 Claude 窗口的菜单。":"");
     Outcome(undo?(kept.Length==0?"已退回 "+VersionOf(root)+"。":"已退回，但这些文件后来又改过，已保留："+String.Join("、",kept)):
       "已更新到 "+Release+"。原来的版本已备份。\n"+(added?"桌面上多了一个 "+icon+" 图标，双击就直接进入 Claude。":icon!=null?"原来的「"+icon+"」照常使用，双击就直接进入 Claude。":"请在菜单中单独更新工作机里的 Claude。"),false);
     close.Text="关闭";if(done)go.Text="打开 Claude";
    }catch(Exception ex){Outcome(ex.Message,true);bar.Visible=false;}
    finally{busy=false;foreach(var c in new Control[]{go,close,browse,place})c.Enabled=true;if(done){browse.Enabled=place.Enabled=false;back.Visible=false;}else Look();}
   }
  }
  // Also usable without a window, for administrators and for tests.
  static int UpdateCommand(string[] args){
   using(var output=new StreamWriter(Console.OpenStandardOutput(),new UTF8Encoding(false)){AutoFlush=true}){
    try{
     string root=Home(args[1]);
     if(args[0]=="--look")output.WriteLine(VersionOf(root)+"\t"+(Earlier(root)??"-")+"\t"+(Pending(root)??(Returning(root)?"back":"-"))+"\t"+String.Join(",",Running(root)));
     else if(args[0]=="--update")Apply(root,(n,s)=>output.WriteLine(n+"\t"+s));
     else foreach(string name in Rollback(root,(n,s)=>{}))output.WriteLine("kept\t"+name);
     if(args[0]!="--look")List(root,true);
     return 0;
    }catch(Exception ex){output.WriteLine("error\t"+ex.Message);return 3;}
   }
  }
 }
}
