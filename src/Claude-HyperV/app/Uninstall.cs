using System;
using System.Collections.Generic;
using System.ComponentModel;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Linq;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using System.Windows.Forms;

namespace ClaudeVM {
 // Takes ClaudeVM off this PC. Opened from the list of installed programs of Windows or from the entry in the installation folder.
 // It works from a copy in the temporary folder, because a program cannot delete the file it runs from. The part that needs an
 // administrator is host\Remove-ClaudeVM.ps1, everything else is done as the ordinary user.
 internal sealed class Uninstall:Form {
  const string Place="ClaudeVM-卸载-";
  internal static string Listed=@"Software\Microsoft\Windows\CurrentVersion\Uninstall";
  internal static Func<string,bool,int> Remove=Elevated;
  internal static Action<string> Quit=StopPrograms;
  internal static Action<string> Prepare=TakeBack;
  internal static Func<string[]> Entries=delegate{
   string pins=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData),@"Microsoft\Internet Explorer\Quick Launch\User Pinned");
   return new[]{Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory),Environment.GetFolderPath(Environment.SpecialFolder.Programs),pins};
  };
  internal static Func<IWin32Window,string,bool> Sure=delegate(IWin32Window owner,string text){
   return MessageBox.Show(owner,text,"卸载 ClaudeVM",MessageBoxButtons.YesNo,MessageBoxIcon.Warning,MessageBoxDefaultButton.Button2)==DialogResult.Yes;
  };

  // ---------- where it is ----------
  static bool Link(string path){
   for(string part=Path.GetFullPath(path);part!=null;part=Path.GetDirectoryName(part)){
    try{if((File.GetAttributes(part)&FileAttributes.ReparsePoint)!=0)return true;}
    catch(FileNotFoundException){}catch(DirectoryNotFoundException){}
   }
   return false;
  }
  // The folder of a whole installation that still lies where it was set up. Null for everything else.
  internal static string Installation(string folder){
   try{
    string root=Path.GetFullPath(folder).TrimEnd('\\');
    if(root.Length<4||Link(root))return null;
    foreach(string name in new[]{@"Claude-HyperV\host\Remove-ClaudeVM.ps1",@"Claude-HyperV\host\Common.ps1",@"Claude-HyperV\state\python.txt"})if(!File.Exists(Path.Combine(root,name)))return null;
    string python=File.ReadAllText(Path.Combine(root,@"Claude-HyperV\state\python.txt")).Trim();
    return python.Equals(Path.Combine(root,@"Claude-HyperV\tools\setup-python\python.exe"),StringComparison.OrdinalIgnoreCase)?root:null;
   }catch(Exception){return null;}
  }
  // The remover discards only identical copies of the bundled source. Treat edits and unknown entries as personal.
  static bool OriginalSource(string root,string folder){
   if(Path.GetFileName(folder)!="工作台源码"||Link(folder)||!Directory.Exists(folder))return false;
   foreach(string path in Directory.EnumerateFileSystemEntries(folder)){
    string original=Path.Combine(root,@"Claude-HostFiles\dev\baseline",Path.GetFileName(path));
    if(Link(path)||Link(original)||!File.Exists(original)||!File.Exists(path))return false;
    using(var a=File.OpenRead(path))using(var b=File.OpenRead(original))using(var sha=SHA256.Create()){
     if(a.Length!=b.Length||!sha.ComputeHash(a).SequenceEqual(sha.ComputeHash(b)))return false;
    }
   }
   return true;
  }
  internal static int Projects(string root){
   try{
    string folder=Path.Combine(root,"Projects");
    if(Link(folder))return -1;
    string[] entries;
    try{entries=Directory.GetFileSystemEntries(folder);}catch(DirectoryNotFoundException){return 0;}
    return entries.Count(p=>!OriginalSource(root,p));
   }catch(IOException){return -1;}catch(UnauthorizedAccessException){return -1;}catch(System.Security.SecurityException){return -1;}
  }

  // ---------- the steps ----------
  [DllImport("kernel32.dll",SetLastError=true)]static extern IntPtr OpenProcess(int access,bool inherit,int id);
  [DllImport("kernel32.dll",SetLastError=true,CharSet=CharSet.Unicode)]static extern bool QueryFullProcessImageName(IntPtr process,int flags,StringBuilder name,ref int size);
  [DllImport("kernel32.dll")]static extern bool CloseHandle(IntPtr handle);
  static string ImageOf(int id){
   IntPtr handle=OpenProcess(0x1000,false,id);if(handle==IntPtr.Zero)return null;
   try{var text=new StringBuilder(1024);int size=text.Capacity;return QueryFullProcessImageName(handle,0,text,ref size)?text.ToString():null;}finally{CloseHandle(handle);}
  }
  // Only programs that were started out of this very folder. The relay belongs to the administrator's part.
  internal static List<Process> Programs(string root){
   var found=new List<Process>();
   foreach(var process in Process.GetProcesses()){
    string image=process.Id==Process.GetCurrentProcess().Id?null:ImageOf(process.Id);
    if(image!=null&&image.StartsWith(root+"\\",StringComparison.OrdinalIgnoreCase)&&!Path.GetFileName(image).StartsWith("CVM-Route-",StringComparison.OrdinalIgnoreCase))found.Add(process);else process.Dispose();
   }
   return found;
  }
  internal static void StopPrograms(string root){
   for(int round=0;round<4;round++){
    // The windows first, they would start their helpers again.
    var open=Programs(root).OrderBy(p=>{try{return p.ProcessName.StartsWith("Claude",StringComparison.OrdinalIgnoreCase)?0:1;}catch(InvalidOperationException){return 2;}}).ToArray();
    if(open.Length==0)return;
    foreach(var process in open)using(process){try{process.Kill();process.WaitForExit(5000);}catch(InvalidOperationException){}catch(Win32Exception){}}
    Thread.Sleep(250);
   }
  }
  static void TakeBack(string root){
   string python=Path.Combine(root,@"Claude-HyperV\tools\setup-python\python.exe"),script=Path.Combine(root,@"Claude-HostFiles\leave.py");
   if(!File.Exists(python)||!File.Exists(script))return;
   try{using(var process=Process.Start(new ProcessStartInfo(python,"-I -B -X utf8 \""+script+"\""){WorkingDirectory=Environment.SystemDirectory,UseShellExecute=false,CreateNoWindow=true}))if(!process.WaitForExit(60000))process.Kill();}
   catch(Exception){} // what is left opens nothing for anybody
  }
  static int Elevated(string root,bool keep){
   string shell=Path.Combine(Environment.SystemDirectory,@"WindowsPowerShell\v1.0\powershell.exe");
   var start=new ProcessStartInfo(shell,"-NoProfile -NonInteractive -ExecutionPolicy Bypass -WindowStyle Hidden -File \""+Path.Combine(root,@"Claude-HyperV\host\Remove-ClaudeVM.ps1")+"\""+(keep?" -KeepProjects":"")){WorkingDirectory=Environment.SystemDirectory,UseShellExecute=true,Verb="runas",WindowStyle=ProcessWindowStyle.Hidden};
   using(var process=Process.Start(start)){process.WaitForExit();return process.ExitCode;}
  }
  internal static string[] Report(string root){
   try{using(var stream=new FileStream(Path.Combine(root,@"Claude-HyperV\state\removal.txt"),FileMode.Open,FileAccess.Read,FileShare.ReadWrite|FileShare.Delete))using(var reader=new StreamReader(stream,Encoding.UTF8)){var row=reader.ReadToEnd().Split('\t');return row.Length==2?row:null;}}
   catch(IOException){return null;}catch(UnauthorizedAccessException){return null;}
  }
  static void Forget(string root){try{File.Delete(Path.Combine(root,@"Claude-HyperV\state\removal.txt"));}catch(Exception){}}

  // ---------- what Windows knows about it ----------
  static dynamic shellObject;
  static bool LeadsInto(string link,string root){
   try{
    if(shellObject==null)shellObject=Activator.CreateInstance(Type.GetTypeFromProgID("WScript.Shell"));
    string to=(string)shellObject.CreateShortcut(link).TargetPath;
    return to.Length!=0&&Path.GetFullPath(to).StartsWith(root+"\\",StringComparison.OrdinalIgnoreCase);
   }catch(Exception){return false;}
  }
  internal static int RemoveEntries(string root){
   int gone=0;string desk=Entries()[0];
   foreach(string folder in Entries()){
    string[] links;try{links=Directory.Exists(folder)?Directory.GetFiles(folder,"*.lnk",folder==desk?SearchOption.TopDirectoryOnly:SearchOption.AllDirectories):new string[0];}catch(Exception){continue;}
    foreach(string link in links)if(LeadsInto(link,root))try{File.Delete(link);gone++;}catch(IOException){}catch(UnauthorizedAccessException){}
   }
   return gone;
  }
  internal static int Unlist(string root){
   int gone=0;
   try{
    using(var list=Microsoft.Win32.Registry.CurrentUser.OpenSubKey(Listed,true)){
     if(list==null)return 0;
     foreach(string name in list.GetSubKeyNames().Where(n=>n.StartsWith("ClaudeVM-",StringComparison.Ordinal))){
      string where;using(var key=list.OpenSubKey(name))where=key==null?null:key.GetValue("InstallLocation") as string;
      if(where!=null&&where.TrimEnd('\\').Equals(root,StringComparison.OrdinalIgnoreCase)){list.DeleteSubKeyTree(name,false);gone++;}
     }
    }
   }catch(Exception){}
   return gone;
  }
  // Our own folders that are still there, and things that are not ours.
  internal static bool Remains(string root,bool keep,out string[] others){
   others=new string[0];
   if(!Directory.Exists(root))return false;
   var ours=new[]{"Claude-HyperV","Claude-HostFiles","首次接入","更新备份"};
   var names=Directory.GetFileSystemEntries(root).Select(Path.GetFileName).ToArray();
   others=names.Where(n=>!ours.Contains(n,StringComparer.OrdinalIgnoreCase)&&!n.Equals("Projects",StringComparison.OrdinalIgnoreCase)).ToArray();
   return names.Any(n=>ours.Contains(n,StringComparer.OrdinalIgnoreCase)||!keep&&n.Equals("Projects",StringComparison.OrdinalIgnoreCase));
  }

  // ---------- the window ----------
  readonly string root;int count;
  readonly Label title=new Label(),where=new Label(),gone=new Label{BackColor=Look.Card},stays=new Label{BackColor=Look.Card,ForeColor=Look.Muted};
  readonly CheckBox keep=new CheckBox();
  readonly SoftCard card=new SoftCard();
  readonly SoftNote note=new SoftNote();
  readonly SoftBar bar=new SoftBar();
  readonly SoftButton go=new SoftButton{Main=true},close=new SoftButton();
  readonly System.Windows.Forms.Timer watch=new System.Windows.Forms.Timer{Interval=300};
  bool busy,done;
  internal bool Finished{get{return done;}}
  void Add(Control parent,Control c,string text,int x,int y,int w,int h){c.Text=text;c.SetBounds(x,y,w,h);parent.Controls.Add(c);}
  internal Uninstall(string installation){
   root=installation;count=Projects(root);
   Text="卸载 ClaudeVM";try{Icon=Icon.ExtractAssociatedIcon(Application.ExecutablePath);}catch(Exception){}
   Font=new Font("Microsoft YaHei UI",10);BackColor=Look.Paper;ForeColor=Look.Ink;AutoScaleDimensions=new SizeF(96,96);AutoScaleMode=AutoScaleMode.Dpi;
   ClientSize=new Size(560,452);StartPosition=FormStartPosition.CenterScreen;FormBorderStyle=FormBorderStyle.FixedDialog;MaximizeBox=false;
   title.Font=new Font("Microsoft YaHei UI",18);Add(this,title,"卸载 ClaudeVM",27,20,500,42);
   where.ForeColor=Look.Muted;where.AutoEllipsis=true;where.UseMnemonic=false;Add(this,where,root,31,64,498,24);
   Add(this,card,"",30,98,500,152);
   gone.Font=new Font(Font,FontStyle.Bold);Add(card,gone,"卸载范围",20,14,120,24);
   Add(card,new Label{BackColor=Look.Card},"专用虚拟机及其中的登录信息和文件（如已部署）\n专用网络、转发设置和防火墙规则（如已配置）\n程序、快捷方式和已保存的线路与密码",20,40,462,68);
   Add(card,stays,"不会动  别的虚拟机、Hyper-V，以及你另外添加的文件夹",20,114,462,24);
   keep.Checked=true;Add(this,keep,"保留 Projects 里的个人项目文件"+(count<0?"（数量无法核对）":count==0?"（暂无个人文件）":"（"+count+" 项）"),33,266,494,28);
   keep.CheckedChanged+=delegate{Explain();};
   Add(this,note,"",30,304,500,58);Add(this,bar,"",32,376,496,6);bar.Visible=false;
   Add(this,close,"取消",290,394,112,38);Add(this,go,"卸载",414,394,116,38);
   CancelButton=close;AcceptButton=close;
   close.Click+=delegate{Close();};
   go.Click+=async delegate{
    if(done){try{using(Process.Start("explorer.exe","\""+(Directory.Exists(root)?root:Path.GetPathRoot(root))+"\"")){}}catch(Exception){}Close();return;}
    if(!keep.Checked){
     count=Projects(root);
     if(count!=0&&!Sure(this,DeletionWarning()+"\n\n"+Path.Combine(root,"Projects")+"\n\n确定要一起删除吗？"))return;
    }
    await Work();
   };
   watch.Tick+=delegate{var now=Report(root);int part;if(busy&&now!=null&&Int32.TryParse(now[0],out part)&&part>=0){bar.Value=Math.Max(bar.Value,part);note.Say(SoftNote.Kind.Busy,now[1]);}else if(busy&&bar.Value>=70)bar.Value=Math.Min(96,bar.Value+1);};
   FormClosing+=delegate(object sender,FormClosingEventArgs a){a.Cancel=busy;};FormClosed+=delegate{watch.Dispose();};
   Explain();
  }
  string DeletionWarning(){
   return count<0?"无法核对 Projects 里的文件。继续会永久删除整个项目文件夹，不能恢复。":"Projects 里的 "+count+" 项会一起永久删除，不能恢复。";
  }
  void Explain(){
   if(keep.Checked||count==0)note.Say(SoftNote.Kind.Quiet,"虚拟机里还有要留的文件时，请先在 Claude 里把它们存到项目文件夹。Windows 会问一次是否允许。");
   else note.Say(SoftNote.Kind.Bad,DeletionWarning());
  }
  internal async Task Work(){
   if(busy||done)return;
   busy=true;bool kept=keep.Checked;string said=null;
   go.Enabled=close.Enabled=keep.Enabled=false;bar.Value=1;bar.Visible=true;note.Say(SoftNote.Kind.Busy,"正在关闭 ClaudeVM 的窗口。");
   Forget(root);watch.Start();
   try{
    int code=await Task.Run(delegate{Quit(root);Prepare(root);return Remove(root,kept);});
    if(code!=0){var last=Report(root);said=last!=null&&last[0]=="-1"?last[1]:"卸载程序中途停止了（代码 "+code+"）。";}
   }catch(Win32Exception ex){said=ex.NativeErrorCode==1223?"Windows 的权限提示没有得到同意，什么都没有删除。":"没有得到管理员权限，什么都没有删除。";}
   catch(Exception){said="卸载没有完成。请重启电脑后再试一次。";}
   watch.Stop();
   // Shell links can pump messages. Keep the close guard in force through the last registry change.
   try{FinishRemoval(kept,said);}
   finally{bar.Visible=false;close.Enabled=true;busy=false;if(done)close.Focus();}
  }
  void FinishRemoval(bool kept,string said){
   if(said!=null){Forget(root);go.Enabled=keep.Enabled=true;go.Text="再试一次";note.Say(SoftNote.Kind.Bad,said);return;}
   note.Say(SoftNote.Kind.Busy,"正在整理快捷方式和已安装的应用列表。");
   string[] others;bool left=Remains(root,kept,out others);
   RemoveEntries(root);
   if(left&&Installation(root)!=null){go.Enabled=keep.Enabled=true;go.Text="再试一次";note.Say(SoftNote.Kind.Bad,"还有文件正被别的程序占用，请重启电脑后再卸载一次。");return;}
   Unlist(root);done=true;title.Text="已经卸载";stays.Text=stays.Text.Replace("不会动","没有动");keep.Visible=false;close.Text="完成";
   // Reuse the space left by the checkbox when a retained project path wraps.
   note.SetBounds(note.Left,keep.Top,note.Width,bar.Top-keep.Top-(close.Top-bar.Bottom));
   int retained=kept?Projects(root):0;
   bool files=retained!=0;
   go.Visible=files||left||others.Length!=0;go.Enabled=true;go.Main=false;go.Text="打开文件夹";
   if(left){note.Say(SoftNote.Kind.Bad,"还有程序文件未清理。请先检查 Projects 和其他个人文件，保留需要的内容。");return;}
   if(retained<0){note.Say(SoftNote.Kind.Bad,"无法核对保留的项目。请点「打开文件夹」检查 Projects。");return;}
   note.Say(SoftNote.Kind.Good,files?"项目文件都还在："+Path.Combine(root,"Projects"):others.Length!=0?"其他个人文件已保留。":"没有留下任何文件。");
   if(note.Needs()>note.Height&&files)note.Say(SoftNote.Kind.Good,"项目文件已保留。点「打开文件夹」查看 Projects。");
  }

  // ---------- the way in ----------
  static bool Copied(string folder){return Path.GetFileName(folder).StartsWith(Place,StringComparison.Ordinal)&&Path.GetFullPath(Path.GetDirectoryName(folder)).TrimEnd('\\').Equals(Path.GetFullPath(Path.GetTempPath()).TrimEnd('\\'),StringComparison.OrdinalIgnoreCase);}
  static void Sweep(){
   string folder=Path.GetDirectoryName(Application.ExecutablePath);
   if(!Copied(folder))return;
   try{using(Process.Start(new ProcessStartInfo(Path.Combine(Environment.SystemDirectory,"cmd.exe"),"/d /c ping -n 4 127.0.0.1 >nul & rd /s /q \""+folder+"\""){WorkingDirectory=Environment.SystemDirectory,UseShellExecute=false,CreateNoWindow=true})){}}catch(Exception){}
  }
  [STAThread]static int Main(string[] args){
   Application.EnableVisualStyles();Application.SetCompatibleTextRenderingDefault(false);
   string self=Application.ExecutablePath;
   if(args.Length==0){
    string home=Installation(Path.Combine(Path.GetDirectoryName(self),@"..\.."));
    if(home==null){MessageBox.Show("这个文件夹里的 ClaudeVM 不完整，或者被移动过。请先用安装程序更新一次，再卸载。","卸载 ClaudeVM",MessageBoxButtons.OK,MessageBoxIcon.Information);return 2;}
    try{
     string folder=Path.Combine(Path.GetTempPath(),Place+Guid.NewGuid().ToString("N").Substring(0,8)),copy=Path.Combine(folder,"Uninstall.exe");
     Directory.CreateDirectory(folder);File.Copy(self,copy);
     using(Process.Start(new ProcessStartInfo(copy,"--from \""+home+"\""){WorkingDirectory=Environment.SystemDirectory,UseShellExecute=false})){}
     return 0;
    }catch(Exception){MessageBox.Show("没有打开卸载程序。请检查临时文件夹是否可用。","卸载 ClaudeVM",MessageBoxButtons.OK,MessageBoxIcon.Information);return 1;}
   }
   if(args.Length!=2||args[0]!="--from"||!Copied(Path.GetDirectoryName(self)))return 2;
   string root=Installation(args[1]);if(root==null)return 2;
   string id;using(var sha=SHA256.Create())id=BitConverter.ToString(sha.ComputeHash(Encoding.UTF8.GetBytes(root.ToUpperInvariant())),0,8).Replace("-","");
   bool first;using(var one=new Mutex(true,@"Local\ClaudeVM-Uninstall-"+id,out first)){if(first)Application.Run(new Uninstall(root));}
   Sweep();return 0;
  }
 }
}
