using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Security.Principal;
using System.Threading;
using System.Threading.Tasks;
using System.Text;
using System.Windows.Forms;

namespace ClaudeVM {
 // The one menu of the program, for the tray and for the title bar of the Claude window.
 // It lives exclusively in the original, non-elevated window process.
 internal sealed class OwnerTray : IDisposable {
  readonly Process viewer;
  readonly NotifyIcon tray;
  readonly ContextMenuStrip menu;
  readonly Icon icon;
  DropPanel attachments;
  readonly DropOverlay overlay;
  readonly ChangeNews news=new ChangeNews(Path.Combine(Files.Root,@"Claude-HostFiles\changes"));
  readonly System.Windows.Forms.Timer look=new System.Windows.Forms.Timer{Interval=5000};
  readonly Stopwatch clock=Stopwatch.StartNew();
  readonly ToolStripMenuItem settings=new ToolStripMenuItem("设置"),behind=new ToolStripMenuItem("后台管理");
  readonly ToolStripMenuItem back,changes,remind,ime,typing,colours,saved=new ToolStripMenuItem("Claude 保存的文件");
  readonly Func<object,Task<Dictionary<string,object>>> send;
  readonly Action quit;
  readonly double ui;
  readonly List<Entry.Ear> ears=new List<Entry.Ear>();
  readonly System.Windows.Forms.Timer watch=new System.Windows.Forms.Timer{Interval=60};
  DateTime closed;
  bool choosing,own,marked;
  IntPtr behindMenu;
  readonly SynchronizationContext owner=SynchronizationContext.Current??new WindowsFormsSynchronizationContext();
  readonly Arrivals arrivals;
  volatile bool fetch;
  Action answer;
  bool looking;
  bool disposed,explainedPark;
  [DllImport("user32.dll")] static extern bool SetForegroundWindow(IntPtr h);
  [DllImport("user32.dll")] static extern IntPtr GetForegroundWindow();
  [DllImport("user32.dll")] static extern bool ShowWindowAsync(IntPtr h,int command);
  [DllImport("user32.dll")] static extern bool IsIconic(IntPtr h);
  [StructLayout(LayoutKind.Sequential)] struct Box{public int L,T,R,B;}
  [DllImport("user32.dll")] static extern bool GetWindowRect(IntPtr h,out Box box);
  [DllImport("user32.dll")] static extern bool IsWindowVisible(IntPtr h);
  [DllImport("user32.dll")] static extern int GetWindowThreadProcessId(IntPtr h,out int process);
  [DllImport("user32.dll")] static extern IntPtr WindowFromPoint(Point p);
  [DllImport("user32.dll")] static extern short GetAsyncKeyState(int key);
  [DllImport("user32.dll",CharSet=CharSet.Unicode)] static extern IntPtr FindWindowEx(IntPtr parent,IntPtr after,string kind,string title);
  internal ContextMenuStrip Menu{get{return menu;}}
  internal OwnerTray(Process broker,Icon appIcon,Func<object,Task<Dictionary<string,object>>> ask,Action end,Action off,Action renew,Action rejoin=null,Action codeHelp=null) {
   if(broker==null||broker.HasExited||new WindowsPrincipal(WindowsIdentity.GetCurrent()).IsInRole(WindowsBuiltInRole.Administrator))
     throw new InvalidOperationException();
   viewer=broker;icon=(Icon)appIcon.Clone();send=ask;quit=end;
   using(var g=Graphics.FromHwnd(IntPtr.Zero))ui=Math.Max(1,g.DpiX/96.0);
   menu=new ContextMenuStrip{Font=new Font("Microsoft YaHei UI",9.5f)};
   back=Item("返回 Claude",Return);back.Font=new Font(menu.Font,FontStyle.Bold);
   changes=Item("查看改动和撤销…",()=>Local("review_local.py"));
   remind=new ToolStripMenuItem("Claude 改完文件后提醒我"){CheckOnClick=true,Checked=Kept("change-news.txt",true)};
   remind.CheckedChanged+=delegate{Keep("change-news.txt",remind.Checked);};
   // The same switch twice: at hand while writing, and where the other settings are.
   typing=Item("用 Windows 输入法打字",()=>Act("ime",true));ime=Item("用 Windows 输入法打字",()=>Act("ime",true));
   colours=Item("跟随 Windows 的深浅色",()=>Act("colours",true));
   var full=Item("全屏",()=>Act("full",true));full.ShortcutKeyDisplayString="Ctrl+Alt+Break";
   var park=new ToolStripMenuItem("点 × 后在托盘保留 10 分钟"){CheckOnClick=true,Checked=Kept("close-to-tray.txt",true)};
   park.Click+=delegate{
    Keep("close-to-tray.txt",park.Checked);
    if(Kept("close-to-tray.txt",true)!=park.Checked){
     park.Checked=!park.Checked;
     Tell("设置没有保存","请检查安装目录是否可写。");
    }
   };
   settings.DropDownItems.AddRange(new ToolStripItem[]{full,ime,colours,remind,park,new ToolStripSeparator(),Item("只让 Claude 改副本…",()=>Local("copy_desk.py"))});
   behind.DropDownItems.AddRange(new ToolStripItem[]{Item("虚拟机、网络和诊断…",Background),Item("重新检查线路并连接",()=>Act("again",true)),Item("显示虚拟机的完整桌面…",Whole)});
   if(codeHelp!=null)behind.DropDownItems.Add(Item("Code 授权窗口…",codeHelp));
   if(rejoin!=null)behind.DropDownItems.Add(Item("重新接入这台电脑…",rejoin));
   menu.Items.AddRange(new ToolStripItem[]{back,Item("添加附件…",Drop),Item("添加文件夹…",Choose),new ToolStripSeparator(),
    changes,saved,Item("文件夹权限和工具…",()=>Local("owner_desk.py")),new ToolStripSeparator(),
    typing,settings,Item("更新虚拟机里的 Claude…",renew),behind,new ToolStripSeparator(),
    Item("关闭窗口（虚拟机继续运行）",Quit),Item("安全关机（关闭虚拟机，释放内存）…",off)});
   MenuLook.Style(menu,ui,true);MenuLook.Style((ToolStripDropDownMenu)settings.DropDown,ui,true);MenuLook.Style((ToolStripDropDownMenu)behind.DropDown,ui,false);
   foreach(var part in new ToolStripDropDown[]{menu,settings.DropDown,behind.DropDown,saved.DropDown}){var shown=part;shown.Opened+=delegate{MenuLook.Corners(shown.Handle);};}
   menu.Opening+=delegate{
    menu.Renderer=new MenuLook(Shade.Dark());
    changes.Text=news.Waiting()?"查看改动和撤销…（有新改动）":"查看改动和撤销…";
    ime.Checked=typing.Checked=Kept("windows-ime.txt",true);colours.Checked=Kept("colours.txt",true);ListSaved();
   };
   menu.Closed+=(s,e)=>{Side(ToolStripDropDownDirection.Default);watch.Stop();closed=DateTime.UtcNow;bool window=!back.Available;back.Available=true;if(window&&e.CloseReason==ToolStripDropDownCloseReason.Keyboard)FocusViewer();};
   watch.Tick+=delegate{Watch();};
   tray=new NotifyIcon{Text="ClaudeVM · 点一下回到 Claude，右键看更多",ContextMenuStrip=menu,Icon=icon,Visible=true};
   tray.MouseClick+=(s,e)=>{if(e.Button==MouseButtons.Left)Return();};
   tray.BalloonTipClicked+=delegate{var go=answer;answer=null;if(go!=null&&!disposed)go();};
   overlay=new DropOverlay(Viewer,Submit,Share);
   look.Tick+=delegate{Look();};look.Start();
   ears.Add(new Entry.Ear("Parked",delegate{
    if(disposed||explainedPark)return;
    explainedPark=true;
    Tell("Claude 已收到托盘","10 分钟内双击桌面图标可回到原窗口。要立即退出，请在托盘菜单选「关闭窗口」。",Return);
   }));
   ears.Add(new Entry.Ear("Menu",FromWindow));ears.Add(new Entry.Ear("Attach",Drop));ears.Add(new Entry.Ear("Folder",Choose));ears.Add(new Entry.Ear("Changes",()=>Local("review_local.py")));
   fetch=Kept("saved-files.txt",false);ListSaved();
   // Names and words come from the workstation. They are shown, never run.
   try{
    arrivals=new Arrivals(()=>TextChannel.Connect(Login.Registered(),LiveLine.Port),Desktop.Pair(),SavedFile.Folder(),InFront,()=>fetch,
     (title,text,go)=>owner.Post(delegate{Tell(title,text,go);},null),()=>FocusViewer(),path=>Explore("/select,\""+path+"\""));
   }catch(IOException){}catch(UnauthorizedAccessException){}
  }
  static ToolStripMenuItem Item(string text,Action go){return new ToolStripMenuItem(text,null,delegate{go();});}
  // ---- the same menu below the button in the title bar ----
  static int Owner(IntPtr window){int id;GetWindowThreadProcessId(window,out id);return id;}
  Rectangle Button(){
   IntPtr found=IntPtr.Zero;Box box;
   while((found=FindWindowEx(IntPtr.Zero,found,null,TitleButton.Caption))!=IntPtr.Zero)
    if(Owner(found)==viewer.Id&&IsWindowVisible(found)&&GetWindowRect(found,out box))return Rectangle.FromLTRB(box.L,box.T,box.R,box.B);
   return Rectangle.Empty;
  }
  // The button is near the right edge, so the sub menus open to the left and stay over the Claude window.
  void Side(ToolStripDropDownDirection way){foreach(var item in new[]{settings,behind,saved})item.DropDownDirection=way;}
  void FromWindow(){
   if(disposed)return;
   if(menu.Visible){menu.Close();return;}
   // The same click that closed the menu must not open it again.
   if((DateTime.UtcNow-closed).TotalMilliseconds<400)return;
   var place=Button();back.Available=false;Side(ToolStripDropDownDirection.Left);
   if(place.IsEmpty)menu.Show(Cursor.Position);else menu.Show(new Point(place.Right,place.Bottom),ToolStripDropDownDirection.BelowLeft);
   SetForegroundWindow(menu.Handle);own=false;behindMenu=GetForegroundWindow();watch.Start();
  }
  // Windows tells a menu nothing about clicks into other programs, so this looks for them itself.
  void Watch(){
   int me=Process.GetCurrentProcess().Id;bool front=Owner(GetForegroundWindow())==me;
   bool pressed=(GetAsyncKeyState(1)&0x8000)!=0||(GetAsyncKeyState(2)&0x8000)!=0;
   if(own&&!front||!own&&!front&&GetForegroundWindow()!=behindMenu||pressed&&Owner(WindowFromPoint(Cursor.Position))!=me)menu.Close(ToolStripDropDownCloseReason.AppFocusChange);
   own|=front;
  }
  // ---- wishes for the Claude window ----
  internal void Return(){Act("show",true);}
  async void Act(string wish,bool front){await Send(wish,front);}
  async Task Send(string wish,bool front){
   if(disposed)return;
   if(front){Entry.Yield();FocusViewer();}
   try{await send(new{op="view",act=wish});}catch(Exception){/* The window is closing, or a check is running and the next click works. */}
  }
  // Closing the window normally keeps its size. If it does not answer, the program ends with everything that belongs to it.
  async void Quit(){
   await Task.WhenAny(Send("close",false),Task.Delay(2500));
   await Task.Delay(1500);
   if(!disposed)quit();
  }
  internal void Background(){Local(null);}
  void Whole(){
   try{using(var p=Process.Start(new ProcessStartInfo(Application.ExecutablePath,"--desktop"){WorkingDirectory=Application.StartupPath,UseShellExecute=false})){}}
   catch(System.ComponentModel.Win32Exception){}
  }
  void Choose(){
   if(disposed||choosing)return;
   choosing=true;
   try{string folder=FolderPicker.Choose();if(folder!=null)Share(folder);}finally{choosing=false;}
  }
  void Drop(){
   if(disposed)return;
   if(attachments==null||attachments.IsDisposed)attachments=new DropPanel(Submit);
   if(!attachments.Visible)attachments.Show();
   if(attachments.WindowState==FormWindowState.Minimized)attachments.WindowState=FormWindowState.Normal;
   attachments.Activate();
  }
  bool InFront(){var target=Viewer();return target!=IntPtr.Zero&&GetForegroundWindow()==target;}
  static void Explore(string arguments){try{using(var p=Process.Start("explorer.exe",arguments)){}}catch(System.ComponentModel.Win32Exception){}}
  static string Size(long bytes){return bytes>=1048576?(bytes/1048576.0).ToString("0.0")+" MB":Math.Max(1,bytes/1024)+" KB";}
  void ListSaved(){
   var rows=saved.DropDownItems;rows.Clear();
   var offers=arrivals==null?new Arrivals.Offer[0]:arrivals.Offers;
   foreach(var o in offers){var offer=o;rows.Add(new ToolStripMenuItem("取回 "+offer.Name.Replace("&","&&")+"（"+Size(offer.Size)+"）",null,delegate{arrivals.Fetch(offer);}));}
   if(offers.Length==0)rows.Add(new ToolStripMenuItem("打开窗口后保存的文件会列在这里"){Enabled=false});
   rows.Add(new ToolStripSeparator());
   rows.Add("打开「下载\\Claude」",null,delegate{try{Directory.CreateDirectory(SavedFile.Folder());Explore("\""+SavedFile.Folder()+"\"");}catch(IOException){}catch(UnauthorizedAccessException){}});
   var always=new ToolStripMenuItem("以后自动放到「下载\\Claude」"){CheckOnClick=true,Checked=fetch};
   always.CheckedChanged+=delegate{fetch=always.Checked;Keep("saved-files.txt",fetch);};
   rows.Add(always);
   MenuLook.Style((ToolStripDropDownMenu)saved.DropDown,ui,true);
  }
  static string StateFile(string name){string file=Path.Combine(Files.Root,"state",name);Files.Local(file);return file;}
  static bool Kept(string name,bool otherwise){
   try{string file=StateFile(name);if(File.Exists(file)&&new FileInfo(file).Length<=16)return File.ReadAllText(file).Trim()!="0";}
   catch(IOException){}catch(UnauthorizedAccessException){}
   return otherwise;
  }
  static void Keep(string name,bool wanted){
   try{File.WriteAllText(StateFile(name),wanted?"1":"0",new UTF8Encoding(false));}catch(IOException){}catch(UnauthorizedAccessException){}
  }
  async void Look(){
   if(looking||disposed)return;
   looking=true;
   try{
    double now=clock.Elapsed.TotalSeconds;
    bool waiting=false;
    var found=await Task.Run(()=>{var next=news.Next(now);waiting=news.Waiting();return next;});
    if(waiting!=marked){marked=waiting;Act(waiting?"news":"seen",false);}
    if(found!=null&&!disposed&&remind.Checked)
     Tell(found.Title,"点这里查看，不满意可以撤销。",()=>Local("review_local.py","--project "+Quoted(found.Project)));
   }catch(Exception){/* The next look comes soon. */}
   finally{looking=false;}
  }
  static string Quoted(string name){return "\""+name.Replace("\"","")+"\"";}
  // The owner dropped a folder on Claude. It stays where it is and becomes a project.
  async void Share(string folder){
   string title="没有添加文件夹",text="没有完成，请在「查看改动和撤销」里添加。";Action go=()=>Local("review_local.py");
   try{
    var reply=await Task.Run(()=>Bridge.Places("--add",folder));
    if(reply.ContainsKey("name")){
     string name=Convert.ToString(reply["name"]);
     title="已把「"+name+"」交给 Claude";text="在对话里说出这个名字就能用。点这里查看或移除。";
     go=()=>Local("review_local.py","--project "+Quoted(name));
    }else if(reply.ContainsKey("error"))text=Convert.ToString(reply["error"]);
   }catch(Exception){/* The words above explain what to do. */}
   Tell(title,text,go);
  }
  void Local(string module,string arguments=""){
   if(disposed)return;
   try{
    ProcessStartInfo start;
    if(module==null){
     string exe=Path.Combine(Files.Root,@"app\ClaudeVM.exe");Files.Local(exe);
     start=new ProcessStartInfo(exe){WorkingDirectory=Files.Root,UseShellExecute=false};
    }else start=Bridge.FileProcess(module,arguments);
    using(var p=Process.Start(start)){}
   }catch{MessageBox.Show("没有打开，可能是安装目录里少了文件。请用安装包更新一次。","ClaudeVM");}
  }
  // The small helpers inside the workstation take over the version installed here, after a backup of their own.
  internal async void Follow(){
   try{
    await Send("tray",false);
    await Task.Delay(8000);
    if(disposed)return;
    int code=await Task.Run(()=>Desktop.Send("update"));
    var words=HelperNews(code);
    if(words==null||disposed||code!=20&&!FirstTime(code))return;
    Tell(words[0],words[1],()=>Local(null));
   }catch(Exception){/* Claude is already open. The next start tries again. */}
  }
  internal static string[] HelperNews(int code){
   switch(code){
    case 20:return new[]{"粘贴和中文输入已更新","现在就能用。文件工具在下次完全退出并重开 Claude 后更新。"};
    case 21:return new[]{"虚拟机里的助手是旧版","在菜单的「后台管理」里点「重新接入这台电脑」，以后会自动更新。"};
    case 22:return new[]{"虚拟机里的助手被改动过","没有自动替换。需要更新时，在虚拟机里重新运行接入向导。"};
    case 23:return new[]{"虚拟机里的助手没有更新成功","仍在用原来的版本，不影响使用。下次打开会再试。"};
   }
   return null;
  }
  // The same advice once per version is enough.
  static bool FirstTime(int code){
   try{
    string file=Path.Combine(Files.Root,@"state\helper-news.txt"),version=Path.Combine(Files.Root,@"app\version.txt");Files.Local(file);Files.Local(version);
    string mark=(File.Exists(version)?File.ReadAllText(version).Trim():"")+" "+code;
    if(File.Exists(file)&&new FileInfo(file).Length<64&&File.ReadAllText(file)==mark)return false;
    File.WriteAllText(file,mark,new UTF8Encoding(false));
   }catch(IOException){}catch(UnauthorizedAccessException){}
   return true;
  }
  internal void Tell(string title,string text,Action click=null){
   if(disposed)return;
   answer=click;
   tray.BalloonTipTitle=title;tray.BalloonTipText=text;tray.ShowBalloonTip(6000);
  }
  // The Claude window as it is now, or nothing when it is minimized or not connected.
  IntPtr Viewer(){
   try{
    if(disposed||viewer.HasExited)return IntPtr.Zero;
    viewer.Refresh();
    IntPtr target=viewer.MainWindowHandle;
    return target==IntPtr.Zero||viewer.MainWindowTitle!="Claude"||IsIconic(target)?IntPtr.Zero:target;
   }catch(InvalidOperationException){return IntPtr.Zero;}
  }
  IntPtr FocusViewer(){
   try{
    if(disposed||viewer.HasExited)return IntPtr.Zero;
    viewer.Refresh();
    IntPtr target=viewer.MainWindowHandle;
    string title=viewer.MainWindowTitle;
    if(target==IntPtr.Zero||title!="Claude"&&!title.StartsWith("Claude · "))return IntPtr.Zero;
    if(IsIconic(target))ShowWindowAsync(target,9);
    SetForegroundWindow(target);
    return target;
   }catch{return IntPtr.Zero;}
  }
  async Task<string> Submit(string[] paths){
   var target=FocusViewer();
   if(target==IntPtr.Zero)return "focus-lost";
   await Task.Delay(220);
   if(disposed||viewer.HasExited||Viewer()!=target||GetForegroundWindow()!=target)return "focus-lost";
   int id=viewer.Id;
   var status=await Task.Run(()=>DropFile(paths,id,target));
   // The Claude window explains every result it hears about. This one never reached it.
   if(status=="failed"||status=="unknown")Tell("ClaudeVM · 附件",PasteNotice.Say("failed"));
   return status;
  }
  static string DropFile(string[] paths,int id,IntPtr target){
   var start=Bridge.FileProcess(@"view\paste_host.py",id+" --drop");
   start.RedirectStandardInput=true;start.RedirectStandardOutput=true;
   string script=Path.Combine(start.WorkingDirectory,@"view\paste_host.py");
   using(var input=File.OpenRead(script))using(var hash=SHA256.Create()){
    if(BitConverter.ToString(hash.ComputeHash(input)).Replace("-","")!=Desktop.PasteHash)return "refused";
    if(GetForegroundWindow()!=target)return "focus-lost";
    using(var child=Process.Start(start)){
     try{
      // Paths stay in this private pipe, off the process command line and logs.
      var request=Bridge.Utf.GetBytes(Bridge.Json(paths));
      child.StandardInput.BaseStream.Write(request,0,request.Length);
      child.StandardInput.Close();
      if(!child.WaitForExit(30000)||child.ExitCode!=0)return "failed";
      return child.StandardOutput.ReadToEnd().Trim();
     }finally{
      if(!child.HasExited){try{child.Kill();}catch{}}
     }
    }
   }
  }
  public void Dispose(){
   if(disposed)return;
   disposed=true;foreach(var ear in ears)ear.Dispose();watch.Dispose();
   tray.Visible=false;tray.Dispose();menu.Dispose();icon.Dispose();
   overlay.Dispose();look.Dispose();if(arrivals!=null)arrivals.Dispose();
   if(attachments!=null)attachments.Dispose();
  }
 }
}
