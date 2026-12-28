using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.Drawing.Imaging;
using System.IO;
using System.Linq;
using System.Net.Sockets;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;
using System.Windows.Forms;

namespace ClaudeVM {
 // The daily way in: double click, start window, Claude window, second double click, menu.
 // The real programs' windows and the real remote desktop control on an invisible desktop. The elevated side and the
 // machines are played by a script here, so permission prompt, gateway and exit check are not part of this test.
 internal static class EntryFixture {
  [DllImport("user32.dll")] static extern bool PrintWindow(IntPtr window,IntPtr dc,uint flags);
  [DllImport("user32.dll")] static extern IntPtr GetSystemMenu(IntPtr window,bool revert);
  [DllImport("user32.dll")] static extern int GetMenuItemCount(IntPtr menu);
  static bool Adding(){DropPanel p=null;bool there=false;On(()=>{p=Field<DropPanel>(form.Tray,"attachments");there=p!=null&&!p.IsDisposed&&p.Visible;});return there;}
  [DllImport("user32.dll")] static extern int TrackPopupMenu(IntPtr menu,uint flags,int x,int y,int zero,IntPtr window,IntPtr area);
  [StructLayout(LayoutKind.Sequential)] struct Box{public int L,T,R,B;}
  [DllImport("user32.dll")] static extern bool GetWindowRect(IntPtr window,out Box box);
  [DllImport("user32.dll",CharSet=CharSet.Unicode)] static extern int GetMenuString(IntPtr menu,uint item,StringBuilder text,int size,uint flags);
  [DllImport("user32.dll",CharSet=CharSet.Unicode)] static extern IntPtr FindWindow(string name,string title);
  [DllImport("user32.dll")] static extern bool PostMessageW(IntPtr window,int message,IntPtr a,IntPtr b);
  const BindingFlags Any=BindingFlags.Instance|BindingFlags.Static|BindingFlags.NonPublic;
  internal static readonly Guid Machine=new Guid("5f0c1b1e-9a3d-4f62-8d53-2f1f6a7b9c10");
  static readonly List<string> log=new List<string>();
  static readonly object pipe=new object();
  static Desktop form;static SessionWindow w;static int command;
  static void Check(string name,bool ok){Console.WriteLine((ok?"PASS ":"FAIL ")+name);}
  static T Field<T>(object o,string name){return (T)o.GetType().GetField(name,Any).GetValue(o);}
  static bool Until(int ms,Func<bool> done){var t=Stopwatch.StartNew();while(t.ElapsedMilliseconds<ms){if(done())return true;Thread.Sleep(15);}return done();}
  static string State(string name){return Path.Combine(Files.Root,"state",name);}
  static void Mark(string name,bool there){if(there)File.WriteAllText(State(name),"1");else File.Delete(State(name));}
  static Dictionary<string,object> Row(object value){return Bridge.Read(Bridge.Json(value));}
  static SessionWindow Current(){return (SessionWindow)typeof(SessionWindow).GetField("current",Any).GetValue(null);}
  static string Phase(){return w==null?"":Field<object>(w,"phase").ToString();}
  static Dictionary<string,object> View(){return Row(SessionWindow.View(new Dictionary<string,object>{{"op","view"}}));}
  static string[] Log(){lock(log)return log.ToArray();}
  static void Ready(string ports){
   var p=ports.Split(',').Select(int.Parse).ToArray();command=p[1];SessionWindow.FixturePort=p[0];
   Application.EnableVisualStyles();
   Until(5000,()=>{try{return File.ReadAllText(State("WS.id")).Trim()==Machine.ToString("D");}catch(IOException){return false;}});
   Entry.Prefix=@"Local\cvm-fixture-"+Process.GetCurrentProcess().Id+"-";
   Mark("claude-ready.txt",false);Mark("setup.owner",false);Mark("setup.complete",false);
  }

  // Runs as its own process, because a Claude window that was shown once behaves differently on purpose.
  internal static void Unpaired(string ports){
   Ready(ports);Desktop.FixtureSend=m=>11;
   SessionWindow.Open(Machine,"1366x768",true);w=Current();
   bool said=Until(15000,()=>11.Equals(View()["helper"]));Thread.Sleep(700);
   double seen=1;w.Invoke((Action)(()=>seen=w.Opacity));
   Check("从没连接过时，不会把虚拟机桌面当成 Claude 显示出来",said&&"connecting".Equals(View()["state"])&&seen==0);
   Console.WriteLine("END");
  }
  // From an earlier version: connected long ago, but without the mark that 1.4.1 keeps.
  internal static void Upgraded(string ports){
   Ready(ports);bool strange=FirstUse.Connected();
   FirstUse.Updated=Path.Combine(Files.Root,"tmp","updated.dat");File.WriteAllText(FirstUse.Updated,"1");
   int asked=0;Desktop.FixtureSend=m=>m=="connect"&&Interlocked.Increment(ref asked)==1?11:0;
   SessionWindow.Open(Machine,"1366x768",true);w=Current();
   bool live=Until(15000,Claude);double seen=0;w.Invoke((Action)(()=>seen=w.Opacity));
   Check("从旧版升级后，虚拟机启动得慢时多等一会儿，不会当成第一次使用",!strange&&live&&asked==2&&seen==1&&!File.Exists(State("claude-ready.txt")));
   Console.WriteLine("END");
  }
  // The first opening after a setup that has already connected both sides. The very first start of the desktop takes its time.
  internal static void Fresh(string ports){
   Ready(ports);FirstUse.Paired="setup.paired-"+Process.GetCurrentProcess().Id;Mark(FirstUse.Paired,true);
   int asked=0;Desktop.FixtureSend=m=>m=="connect"&&Interlocked.Increment(ref asked)<=3?11:0;
   SessionWindow.Open(Machine,"1366x768",true);w=Current();
   bool live=Until(15000,Claude);double seen=0;w.Invoke((Action)(()=>seen=w.Opacity));Mark(FirstUse.Paired,false);
   Check("部署时已经连好的，第一次打开会多等几轮，等到 Claude 再显示",live&&asked==4&&seen==1);
   Console.WriteLine("END");
  }
  // Also its own process: threads with windows end here, and the real program that holds the remote desktop has none that do.
  internal static void Before(string ports){
   Ready(ports);
   Signals();Pages();Words();Preparing();LastStep();
   Console.WriteLine("END");
  }
  internal static void Run(string ports){
   Ready(ports);
   Start();Second();Parking();TitleBar();Menu();Folder();CodeAccess();Renewing();SwitchingOff();Rejoining();Expiry();
   Console.WriteLine("END");
  }

  // ---- one program, whatever the timing ----
  static Entry.Found Against(string kind,int wait,out long took){
   var ready=new ManualResetEventSlim();var stop=new ManualResetEventSlim();
   var holder=new Thread(()=>{
    using(var single=new Mutex(false,Entry.Prefix+"Entry"))using(var shown=new EventWaitHandle(false,EventResetMode.AutoReset,Entry.Prefix+"Shown"))using(var again=new EventWaitHandle(false,EventResetMode.AutoReset,Entry.Prefix+"Again")){
     single.WaitOne();shown.Set();ready.Set(); // an answer to an earlier start may still be there
     if(again.WaitOne(5000)){if(kind=="answers")shown.Set();else if(kind=="ends"){Thread.Sleep(300);single.ReleaseMutex();stop.Wait(5000);return;}}
     stop.Wait(5000);single.ReleaseMutex();
    }
   });
   holder.Start();ready.Wait();
   using(var mine=new Mutex(false,Entry.Prefix+"Entry")){
    var t=Stopwatch.StartNew();var found=Entry.Again(mine,wait);took=t.ElapsedMilliseconds;
    if(found==Entry.Found.First)mine.ReleaseMutex();
    stop.Set();holder.Join();return found;
   }
  }
  static void Signals(){
   long took;
   using(var free=new Mutex(false,Entry.Prefix+"Entry")){Check("没有别的程序在运行时正常启动",Entry.Again(free,1000)==Entry.Found.First);free.ReleaseMutex();}
   Check("已经打开时交给原来的程序（"+Against("answers",4000,out took)+"，"+took+" ms）",Against("answers",4000,out took)==Entry.Found.Shown&&took<1000);
   Check("原来的程序正好在退出时，这一次接着启动",Against("ends",4000,out took)==Entry.Found.First&&took<2500);
   Check("原来的程序没有反应时如实返回，不会再开一个",Against("silent",700,out took)==Entry.Found.Busy);
  }

  // ---- the start window ----
  static bool Fits(StartPage page){return Fits(page,page.Answers);}
  static bool Fits(SetupPage page){return Fits(page,page.Answers);}
  static bool Fits(Panel page,IList<Button> answers){
   foreach(Label label in page.Controls.OfType<Label>()){
    if(!label.Visible||label.Text.Length<2)continue;
    var need=TextRenderer.MeasureText(label.Text,label.Font,new Size(label.Width,0),TextFormatFlags.WordBreak|TextFormatFlags.NoPrefix);
    if(need.Width>label.Width+2||need.Height>label.Height+2){Console.WriteLine("INFO cut: "+label.Text+" "+need+" in "+label.Size);return false;}
   }
   var area=page.ClientRectangle;var boxes=answers.Select(b=>b.Bounds).ToArray();
   return boxes.All(b=>area.Contains(b))&&!boxes.Any(a=>boxes.Any(b=>a!=b&&a.IntersectsWith(b)));
  }
  static void Pages(){
   var t=new Thread(()=>{
    foreach(bool dark in new[]{false,true})using(var f=new Form{FormBorderStyle=FormBorderStyle.None,ClientSize=new Size(StartPage.Wide,StartPage.High),AutoScaleMode=AutoScaleMode.None,StartPosition=FormStartPosition.Manual}){
     var page=new StartPage(1,dark){Dock=DockStyle.Fill};f.Controls.Add(page);f.Show();
     Action<int> pump=ms=>{var end=DateTime.UtcNow.AddMilliseconds(ms);do{Application.DoEvents();Thread.Sleep(8);}while(DateTime.UtcNow<end);};
     var seen=new List<double>();
     foreach(string stage in new[]{"","GWStart","SerialWait","Seal","WSOffline","Probing"}){
      page.Busy(StartPage.Step(stage),SessionWindow.Stage(stage));pump(400);seen.Add(page.Done);
      if(stage=="WSOffline")Check("说明工作机正在断网启动",page.Words.Contains("断网")&&Fits(page));
     }
     bool grows=true;for(int i=1;i<seen.Count;i++)grows&=seen[i]>=seen[i-1];
     Check("进度只往前走，没做完不会显示做完"+(dark?"（深色）":""),grows&&seen.Last()>.2&&seen.Last()<.7&&Fits(page));
     SessionFixture.Shot(f,"start-busy"+(dark?"-dark":""));
     bool told=true;double reached=page.Done;var words=new HashSet<string>{SessionWindow.Stage("")};
     foreach(string stage in new[]{"Admitted","WSStart","WSExit","TransferCheck","FinalExit","Again","Answers"}){
      page.Busy(StartPage.Step(stage),SessionWindow.Stage(stage));pump(250);told&=words.Add(page.Words)&&Fits(page)&&page.Done>=reached;reached=page.Done;
      if(stage=="Again")SessionFixture.Shot(f,"start-again"+(dark?"-dark":""));
     }
     Check("虚拟机启动慢或正在重新连接时说清楚，进度不倒退"+(dark?"（深色）":""),told&&reached>.6&&reached<.9);
     page.Busy(4,Desktop.Slow);pump(60);Check("等得久时的说明能完整显示",Fits(page));
     if(dark)continue;
     var first=page.Ask("第一次使用，先准备一次","填好你的固定 IP 线路，剩下的会自动安装并核对出口。\n没有做完时，再双击图标就能接着来。\n准备好以后，双击图标就直接进入 Claude。","开始准备","以后再说");
     pump(60);bool fits=Fits(page);SessionFixture.Shot(f,"start-first");
     var old=page.Answers[0];page.Answers[1].PerformClick();pump(40);
     Check("第一次使用的说明完整，回答只算一次",fits&&first.IsCompleted&&first.Result==1&&page.Answers.Count==0&&old.IsDisposed);
     // Every word the elevated side can answer with, taken from its own list.
     string list=File.ReadAllText(Path.Combine(Files.Root,"app","Operations.ps1"));list=list.Substring(0,list.IndexOf("function SendStage"));
     var codes=System.Text.RegularExpressions.Regex.Matches(list,@"\{(?:return )?'([A-Za-z0-9]+)'\}").Cast<System.Text.RegularExpressions.Match>().Select(m=>m.Groups[1].Value).Distinct().ToArray();
     var heads=new HashSet<string>();fits=true;
     foreach(string code in codes){var why=Trouble.Of(code);heads.Add(why.Heading);page.AskWith(Trouble.Closed,why.Heading,why.Words,"再试一次","后台管理","关闭");pump(15);if(!Fits(page)){fits=false;Console.WriteLine("INFO does not fit: "+code);}}
     Check("日常打不开的 "+codes.Length+" 种结果都有白话说明，而且能完整显示",fits&&codes.Length>25&&heads.Count>=15);
     var restart=Trouble.Of("Serial","Off","Running");page.AskWith(Trouble.Closed,restart.Heading,restart.Words,restart.Remedy,"再试一次","后台管理","关闭");pump(40);fits=Fits(page);SessionFixture.Shot(f,"start-gateway");
     var both=Trouble.Of("Serial","Running","Running");page.AskWith(Trouble.Closed,both.Heading,both.Words,"再试一次",both.Remedy,"后台管理","关闭");pump(40);fits&=Fits(page);
     Check("虚拟机关着才提供重启网关，开着时优先重试并保留关机选项",fits&&restart.Order=="gateway-restart"&&both.Order=="stop"&&Trouble.Of("Serial","Off","Off").Remedy==""&&Trouble.Of("Serial").Remedy==""&&codes.Where(c=>c!="Serial").All(c=>Trouble.Of(c,"Off","Running").Remedy==""));
     fits=true;
     foreach(string code in new[]{"Busy","GuestBusy","Power","Serial","WSSerial","Identity","Access","Failed"}){var why=Trouble.Stopping(code);page.Ask(why.Heading,why.Words,"再试一次","重新打开 Claude","关闭");pump(15);fits&=Fits(page);}
     foreach(string phase in new[]{"close-app","expired","network-check","error-signature","error-busy","plan","package-check","interrupted","install","other"}){var why=ClaudeNews.Failed(phase);page.Ask(why.Heading,why.Words,"再试一次","以后再说");pump(15);fits&=Fits(page);}
     page.Begin("只从 Claude 的官方签名源更新，经过你的固定出口。");
     foreach(string phase in new[]{"queued","signed-index","download","verify-download","install"}){page.Busy(1,ClaudeNews.Doing("installing",phase,"19.39161.7"));pump(15);fits&=Fits(page);}
     page.Begin("正在关机，请不要断开电源。");foreach(string stage in new[]{"StopWait","Release","StopWS","StopGW","GWRestart"}){page.Busy(StartPage.Step(stage),SessionWindow.Stage(stage));pump(15);fits&=Fits(page)&&page.Foot.Contains("断开电源");}
     Check("关机等待有时限，占用提示不推测具体原因",SessionWindow.Stage("StopWait").Contains("20 秒")&&Trouble.Stopping("Busy").Words.Contains("尚未开始关机")&&!Trouble.Stopping("Busy").Words.Contains("可能是"));
     Check("关机和更新的说明都能完整显示",fits);
    }
   });
   t.SetApartmentState(ApartmentState.STA);t.Start();t.Join();
  }
  static Thread Launch(bool straight=false){
   var up=new ManualResetEventSlim();
   var t=new Thread(()=>{form=(Desktop)Activator.CreateInstance(typeof(Desktop),Any,null,new object[]{"open",straight},null);form.Shown+=delegate{up.Set();};Application.Run(form);});
   t.SetApartmentState(ApartmentState.STA);t.IsBackground=true;t.Start();up.Wait(5000);return t;
  }
  static string Ask(){string s="";try{form.Invoke((Action)(()=>s=form.Page.Answers.Count==0?"":form.Page.Heading+"|"+form.Page.Words+"|"+form.Page.Foot));}catch(InvalidOperationException){}return s;}
  static bool Asked(string text){return Until(6000,()=>Ask().Contains(text));}
  static void Answer(int number){form.Invoke((Action)(()=>form.Page.Answers[number].PerformClick()));}

  // ---- the first setup ----
  // The scripts are played by the files they leave behind. The real ones would ask Windows for rights and build machines.
  static T See<T>(Func<T> read){T v=default(T);try{form.Invoke((Action)(()=>v=read()));}catch(InvalidOperationException){}return v;}
  static bool Titled(string text){return Until(6000,()=>See(()=>form.Setting!=null&&form.Setting.Heading.Contains(text)));}
  static bool Told(string text){return Until(6000,()=>See(()=>form.Setting!=null&&form.Setting.Words==text));}
  static bool Whole(string shot){Thread.Sleep(60);bool fits=See(()=>Fits(form.Setting));SessionFixture.Shot(form,shot);return fits;}
  static void Press(string label){form.Invoke((Action)(()=>form.Setting.Answers.First(b=>b.Text==label).PerformClick()));}
  static string Labels(){return See(()=>String.Join("|",form.Setting.Answers.Select(b=>b.Text)));}
  static void Preparing(){
   string step=State("setup.step"),progress=State("setup.progress"),stop=State("setup.stop"),logs=Path.Combine(Files.Root,"logs"),book=Path.Combine(logs,"deployment-progress.log");
   var begin=SetupRun.Begin;var current=SetupRun.Current;var copy=SetupPage.Copy;var runner=Desktop.Runner;int pace=SetupPage.Pace,code=0;bool over=false;
   string copied="";var asked=new List<string>();var started=new List<string>();
   SetupPage.Pace=20;SetupPage.Copy=x=>copied=x;Desktop.Runner=x=>started.Add(Path.GetFileName(x.FileName)+" "+x.Arguments);
   Func<SetupRun> run=()=>new SetupRun(()=>Volatile.Read(ref over),()=>code,DateTime.Now.AddSeconds(-3965));
   SetupRun.Current=()=>null;
   SetupRun.Begin=(window,answer)=>{File.Delete(progress);File.Delete(stop);Volatile.Write(ref over,false);asked.Add((window==IntPtr.Zero?"none ":"")+answer);return run();};
   Action<int,string,string,double> tell=(at,text,small,part)=>File.WriteAllText(progress,Bridge.Json(new{step=at,text=text,detail=small,part=part}));
   Action<int,string> end=(c,why)=>{File.WriteAllText(Path.Combine(logs,"setup-status.txt"),"2026-12-25T10:00:00  "+why,Encoding.UTF8);code=c;Volatile.Write(ref over,true);};
   File.WriteAllText(book,"[2026-12-25 10:00:01] 正在核对系统文件，确认下载完整。\r\n[2026-12-25 10:03:07] entry 172.29.251.1 exit 203.0.113.9 "+Files.Root+" "+Environment.UserName+"\r\n[2026-12-25 10:04:00] 最后一行\r\n",Encoding.UTF8);
   try{
    Mark("setup.owner",true);File.WriteAllText(step,"form");
    var t=Launch();bool ok=Asked("上次还没有准备完");Answer(0);
    ok&=Told(FirstUse.Say("form"))&&Whole("setup-form");
    File.WriteAllText(step,"uac");ok&=Told(FirstUse.Say("uac"))&&Whole("setup-uac");
    Check("准备期间只有这一个窗口，一直说明现在在等什么",ok&&asked.Count==1&&asked[0]==""&&See(()=>form.ClientSize.Width)>=SetupPage.Wide&&!See(()=>form.Page.Visible));

    File.WriteAllText(step,"work");tell(2,"正在核对出口 IP、IPv6、防火墙和 DNS。","全部通过之前，安全工作机一直断网。",-1);
    ok=Told("正在核对出口 IP、IPv6、防火墙和 DNS。")&&See(()=>form.Setting.Heading)=="校验固定出口"&&See(()=>form.Setting.Reached)==2&&Whole("setup-exit-check");
    File.WriteAllText(progress,"{\"step\":3,");Thread.Sleep(150);ok&=See(()=>form.Setting.Reached)==2&&See(()=>form.Setting.Words).StartsWith("正在核对出口");
    tell(4,"正在下载桌面组件 42%","第 75 个，共 180 个",.42);
    ok&=Told("正在下载桌面组件 42%")&&See(()=>form.Setting.Done)>.57&&See(()=>form.Setting.Done)<.6&&See(()=>form.Setting.Spent).StartsWith("已用 1 小时 6 分")&&Whole("setup-work");
    double before=See(()=>form.Setting.Done);tell(2,"线路断开过，正在重新核对。","",-1);
    ok&=Told("线路断开过，正在重新核对。")&&See(()=>form.Setting.Reached)==4&&See(()=>form.Setting.Done)>=before;
    Check("步骤、百分比和已用时间来自脚本，进度不倒退，写到一半的文件不影响显示",ok);
    int low=See(()=>form.ClientSize.Height);form.Invoke((Action)(()=>form.Setting.Fold(true)));
    ok=See(()=>form.Setting.LogText).Contains("最后一行")&&See(()=>form.ClientSize.Height)>low&&Whole("setup-log");
    File.AppendAllText(book,"[2026-12-25 10:05:00] 新的一行\r\n",Encoding.UTF8);ok&=Until(3000,()=>See(()=>form.Setting.LogText).Contains("新的一行"));
    form.Invoke((Action)(()=>form.Setting.Fold(false)));
    Check("详细日志可以展开，会跟着更新，也能收起",ok&&See(()=>form.ClientSize.Height)==low&&!See(()=>form.Setting.LogOpen));

    form.Invoke((Action)(()=>form.Close()));
    ok=Titled("安装还没有完成")&&Labels()=="回到进度|在后台继续|停止安装"&&Whole("setup-leave");
    Press("回到进度");ok&=Titled(SetupPage.Steps[4])&&Labels()=="";
    form.Invoke((Action)(()=>form.Close()));Press("在后台继续");ok&=Until(2000,()=>See(()=>form.WindowState)==FormWindowState.Minimized)&&t.IsAlive&&!File.Exists(stop);
    form.Invoke((Action)(()=>{form.WindowState=FormWindowState.Normal;form.Close();}));Press("停止安装");
    ok&=Titled("正在停下")&&File.Exists(stop)&&Whole("setup-stopping");end(1,"setup-stopped");ok&=Titled("已经停下")&&Labels().StartsWith("重试当前步骤|");
    Check("安装途中关窗口会先问，可以留在后台，也可以停下，不会悄悄中断",ok);

    Press("重试当前步骤");ok=Until(3000,()=>asked.Count==2)&&asked[1]=="retry";
    tell(2,"正在核对出口 IP、IPv6、防火墙和 DNS。","",-1);ok&=Titled("校验固定出口");
    end(1,"Gate denied. Guest operation failed: GW/probe (guest refused: observed IPv4 differs from selected profile)");
    ok&=Titled("停在「校验固定出口」")&&Labels()=="修改线路|重试当前步骤|复制诊断信息"&&Whole("setup-failed");
    Press("复制诊断信息");
    Check("出错时在窗口里说明原因和办法，不用去翻文件",ok&&See(()=>form.Setting.Words).Contains("固定 IP")&&See(()=>form.Setting.Detail).Length>20);
    Check("诊断信息说清楚停在哪里，不带公网 IP、账号和文件夹位置",copied.Contains("校验固定出口")&&copied.Contains("differs from selected profile")&&copied.Contains("新的一行")&&copied.Contains("172.29.251.1")&&
     !copied.Contains("203.0.113.9")&&copied.IndexOf(Path.GetDirectoryName(Files.Root),StringComparison.OrdinalIgnoreCase)<0&&copied.IndexOf(Environment.UserName,StringComparison.OrdinalIgnoreCase)<0);
    Press("修改线路");ok=Until(3000,()=>asked.Count==3)&&asked[2]=="change";
    end(4,"");ok&=Titled("需要你同意一次")&&Labels()=="重试|以后再说"&&Whole("setup-denied");Press("以后再说");
    Check("修改线路和没有同意权限时都能接着来",ok&&t.Join(4000)&&Environment.ExitCode==4&&started.Count==0);

    Environment.ExitCode=9;SetupRun.Current=()=>{Volatile.Write(ref over,false);return run();};
    t=Launch();ok=Until(4000,()=>See(()=>form.Setting!=null&&form.Setting.Working))&&asked.Count==3;
    tell(5,"全部完成。","",1);ok&=Told("全部完成。")&&See(()=>form.Setting.Done)>.99;end(0,"");
    Check("窗口关掉以后安装还在进行时，再打开会接上，做完就打开连接窗口",ok&&t.Join(4000)&&Environment.ExitCode==0&&started.Count==1&&started[0]=="ClaudeVM.exe --quick");

    FirstUse.Paired="setup.paired-"+Process.GetCurrentProcess().Id;Mark(FirstUse.Paired,true);
    t=Launch();ok=Until(4000,()=>See(()=>form.Setting!=null&&form.Setting.Working));end(0,"");
    Check("部署时已经自动连好的，做完就直接打开 Claude，不经过后台管理",ok&&t.Join(4000)&&Environment.ExitCode==0&&started.Count==2&&started[1]==Path.GetFileName(Application.ExecutablePath)+" ");
    Mark(FirstUse.Paired,false);

    SetupRun.Current=()=>null;
    t=Launch(true);ok=Until(4000,()=>asked.Count==4)&&asked[3]==""&&!See(()=>form.Page.Visible);end(2,"");ok&=Titled("还没有准备完");
    form.Invoke((Action)(()=>form.Close()));
    Check("从安装程序直接进来时不再多问一次",ok&&t.Join(4000));
    var real=FirstUse.Setup((IntPtr)4711,"change");var plain=FirstUse.Setup((IntPtr)4711,"");
    Check("部署在后台运行，没有控制台窗口",real.CreateNoWindow&&!real.UseShellExecute&&real.Arguments.EndsWith("SetupLauncher.ps1\" -Window 4711 -Answer change")&&plain.Arguments.EndsWith(" -Window 4711"));
   }finally{
    SetupRun.Begin=begin;SetupRun.Current=current;SetupPage.Copy=copy;SetupPage.Pace=pace;Desktop.Runner=runner;
    foreach(string file in new[]{step,progress,stop,book,Path.Combine(logs,"setup-status.txt")})File.Delete(file);
    Mark("setup.owner",false);Environment.ExitCode=0;
   }
  }
  // Everything the scripts can say must have its place on the page, and everything they can stop with an explanation.
  static void Words(){
   var scripts=new[]{"Common","WorkstationBootstrap","LauncherDeployment","SetupLauncher","GuidedRelay","Exchange"}.Select(n=>Path.Combine(Files.Root,"host",n+".ps1")).Concat(new[]{Path.Combine(Files.Root,"Deploy-ClaudeVM.ps1")}).Select(f=>File.ReadAllText(f)).ToArray();
   // Caught inside the function that throws them, or the last words of the console, which the window never asks for.
   var inner=new HashSet<string>{"empty","machine","ambiguous route","no IPv4","unverified tunnel adapter","pairing-unsure","部署尚未完成。请查看 $Root\\logs\\setup-status.txt 或部署进度日志。"};
   var thrown=scripts.SelectMany(s=>System.Text.RegularExpressions.Regex.Matches(s,"throw\\s*\\(?(['\"])((?:(?!\\1).)+)\\1").Cast<System.Text.RegularExpressions.Match>()).Select(m=>m.Groups[2].Value).Where(x=>!inner.Contains(x)).Distinct().ToArray();
   foreach(string x in thrown.Where(x=>!SetupFault.Usual(x)))Console.WriteLine("INFO no explanation: "+x);
   Check("脚本里 "+thrown.Length+" 种出错原因都有对应的说明",thrown.Length>90&&thrown.All(SetupFault.Usual));
   var windows=new[]{"无法启动虚拟机，因为虚拟机监控程序未运行。","由于磁盘空间不足，操作失败。(0x80070070)","内存资源不足，无法启动。","The process cannot access the file 'operation.lock' because it is being used by another process."};
   Check("Windows 自己报的常见错误也认得",windows.All(SetupFault.Usual)&&windows.Select(x=>SetupFault.Explain(x).Reason).Distinct().Count()==4&&!SetupFault.Usual("something new")&&SetupFault.Explain("something new",3).Title=="停在「准备安全工作机」");
   var said=scripts.SelectMany(s=>System.Text.RegularExpressions.Regex.Matches(s,"Set-SetupProgress (\\d) '([^']+)'(?: '([^']*)')?").Cast<System.Text.RegularExpressions.Match>()).ToArray();
   var known=(string[][])typeof(SetupFault).GetField("Known",Any).GetValue(null);bool fits=true,lines=true;
   var t=new Thread(()=>{
    foreach(bool dark in new[]{false,true})using(var f=new Form{FormBorderStyle=FormBorderStyle.None,ClientSize=new Size(SetupPage.Wide,SetupPage.High),AutoScaleMode=AutoScaleMode.None,StartPosition=FormStartPosition.Manual}){
     var page=new SetupPage(1,dark){Dock=DockStyle.Fill};f.Controls.Add(page);f.Show();
     var show=typeof(SetupPage).GetMethod("Tell",Any);var offer=typeof(SetupPage).GetMethod("Offer",Any);
     typeof(SetupPage).GetField("reached",Any).SetValue(page,0);
     foreach(var m in said){show.Invoke(page,new object[]{new SetupState{Word="work",Step=int.Parse(m.Groups[1].Value),Text=m.Groups[2].Value,Detail=m.Groups[3].Value}});lines&=Fits(page);}
      // The longest lines of the packages. They are put together from numbers, so they are not in the scripts as they are shown.
      foreach(var row in new[]{new[]{"正在下载中文输入法和浏览器 100%（第 1288 个，共 1288 个）","全部经过你的固定出口下载，快慢取决于线路。"},new[]{"正在安装并配置中文输入法和浏览器 100%","文件已经下载好，正在解压和配置。"},new[]{"正在下载 Claude 需要的组件 100%（第 188 个，共 188 个）","全部经过你的固定出口下载，快慢取决于线路。"},new[]{"正在下载中文输入法和浏览器 100%（第 1288 个，共 1288 个）","自带的 1430 个软件包有 1428 个可直接使用，其余经过你的固定出口下载。"}}){show.Invoke(page,new object[]{new SetupState{Word="work",Step=4,Text=row[0],Detail=row[1],Part=.5}});lines&=Fits(page);}
     foreach(var row in known)foreach(string word in new[]{"x","differs from selected profile"}){offer.Invoke(page,new object[]{new SetupFault{Said=word,Title=row[1].Length==0?"停在「安装桌面与 Claude」":row[1],Reason=row[2],Advice=row[3],Line=row[4]=="line"}});fits&=Fits(page);}
     Application.DoEvents();SessionFixture.Shot(f,"setup-reason"+(dark?"-dark":""));
    }
   });
   t.SetApartmentState(ApartmentState.STA);t.Start();t.Join();
   Check("脚本的 "+said.Length+" 句进度和 "+known.Length+" 种说明都能完整显示",said.Length>=15&&lines&&fits);
  }
  static void LastStep(){
   Mark("setup.owner",true);
   var t=Launch();bool asked=Asked("上次还没有准备完");
   Answer(1);Check("没有准备好时先说明，用户不想继续就安静退出",asked&&t.Join(3000)&&Environment.ExitCode==4);
   Mark("setup.owner",false);Environment.ExitCode=0;
   File.Delete(State("active.txt"));
   int calls=0;
   Desktop.FixtureFiles=()=>true;
   Desktop.FixtureLink=(q,progress)=>{
    string op=(string)Row(q)["op"];
    if(op=="status"&&calls++==0)throw new System.ComponentModel.Win32Exception(1223);
    if(op=="status")return Row(new{ok=true,data=new{active="home"}});
    return Row(new{ok=true,data=new{state="connecting",retry=false,replaced=false,reason=0,helper=11}});
   };
   t=Launch();asked=Asked("需要你同意一次");SessionFixture.Shot(form,"start-denied");
   Answer(0);Check("没有同意权限提示时说明原因，可以马上再试",asked&&Asked("还差最后一步"));
   SessionFixture.Shot(form,"start-last-step");
   Answer(2);Check("还没连接过时，说清楚差哪一步",t.Join(3000)&&!File.Exists(State("claude-ready.txt")));
   Environment.ExitCode=0;
  }

  // ---- the whole way from the double click to Claude ----
  static bool Claude(){return w!=null&&Phase()=="Live";}
  static readonly Stopwatch run=Stopwatch.StartNew();
  static readonly List<string> line=new List<string>();
  static void Step(string text){lock(line)line.Add(run.ElapsedMilliseconds+" "+text);}
  static void Start(){
   string active=State("active.txt");
   File.WriteAllText(active,"../invalid");
   Check("启动不能采用非线路名称",Desktop.SelectedProfile()==null);
   File.WriteAllText(active,new string('a',160));
   Check("启动不能采用超过长度的线路名称",Desktop.SelectedProfile()==null);
   File.WriteAllText(active,"home\r\n",Encoding.UTF8);
   Check("普通启动直接确定要核对的线路",Desktop.SelectedProfile()=="home");
   int tries=0;bool silentOnce=true;Desktop.FixtureFiles=()=>true;
   Desktop.FixtureSend=m=>{if(m=="connect"){Step("helper asked");Thread.Sleep(900);Step("helper answers");}return 0;};
   Desktop.FixtureLink=(q,progress)=>{
    lock(pipe){
     var row=Row(q);string op=(string)row["op"];
     if(op=="view"){
      if(row.ContainsKey("act"))lock(log){
       if((string)row["act"]=="quit")quitRequest=row.ContainsKey("tag")?(string)row["tag"]:"";
       log.Add("act "+row["act"]);
      }
      return Row(new{ok=true,data=SessionWindow.View(row)});
     }
     lock(log)log.Add(op);Step(op);
     if(op=="stop"&&ending)return End();
     if(op.StartsWith("desktop-"))return Maintain(op,row);
     if(op=="status")return Row(new{ok=true,data=new{active="home",WS=tries==2?"Running":"Off",GW="Running"}});
     if(op=="open"&&!Object.Equals(row["name"],"home"))throw new InvalidOperationException("profile changed");
    if(op=="gateway-restart"){progress("GWRestart");Thread.Sleep(200);return Row(new{ok=true,data=new{restarted=true}});}
     progress("GWStart");Thread.Sleep(250);progress("Probing");Thread.Sleep(350);
     if(silentOnce){silentOnce=false;return Row(new{ok=false,code="GatewayCheckSilent"});}
    if(tries++==0)return Row(new{ok=false,code="WizardVpn"});
     if(tries==2||tries==3)return Row(new{ok=false,code="Serial"});
     progress("Admitted");Step("admitted");SessionWindow.Open(Machine,"1366x768",true);Step("window made");return Row(new{ok=true,data=new{}});
    }
   };
   new Thread(()=>{var held=new Mutex(true,Entry.Prefix+"Entry");Thread.Sleep(Timeout.Infinite);GC.KeepAlive(held);}){IsBackground=true}.Start();
   Launch();
   bool asked=Asked("VPN");SessionFixture.Shot(form,"start-refused");
   using(var mine=new Mutex(false,Entry.Prefix+"Entry"))Check("网关检查丢回执后仅追加一轮核验，再双击只回到当前窗口",Entry.Again(mine,4000)==Entry.Found.Shown&&Log().Count(x=>x=="open")==2);
   Check("检查没通过时，就在启动窗口里说明原因和办法",asked&&Ask().Contains("保持断网")&&Current()==null);
   Answer(0);bool silent=Asked("网关没有回应");string labels=See(()=>String.Join("|",form.Page.Answers.Select(b=>b.Text)));
   Check("两台都开着时首选重试",silent&&labels=="再试一次|关机并重新打开|后台管理|关闭"&&Ask().Contains("保留当前工作"));
   SessionFixture.Shot(form,"warm-retry");
   Answer(1);bool warning=Asked("关机并重新打开？")&&See(()=>Fits(form.Page));
   SessionFixture.Shot(form,"warm-confirm");
   bool declined=See(()=>form.Page.Decline());
   Check("确认页点叉不会关机",warning&&declined&&Asked("网关没有回应")&&!Log().Contains("stop"));
   Answer(1);warning=Asked("关机并重新打开？");Answer(0);
   Check("确认页点返回不会关机",warning&&Asked("网关没有回应")&&!Log().Contains("stop"));
   Answer(0);silent=Asked("网关没有回应");labels=See(()=>String.Join("|",form.Page.Answers.Select(b=>b.Text)));
   Check("重试保留任务，仍须通过全部检查",Log().Count(x=>x=="open")==4&&!Log().Contains("stop")&&!Log().Contains("gateway-restart"));
   Check("工作机关着时仍可重启网关并重连",silent&&labels=="重启网关并重连|再试一次|后台管理|关闭");
   var clock=Stopwatch.StartNew();int gaps=0;lock(line)line.Clear();Answer(0);
   new Thread(()=>{string before="";while(run.IsRunning){string now=Phase()+(form.Visible?" start window":"");if(now!=before)Step(before=now);Thread.Sleep(5);}}){IsBackground=true}.Start();
   bool shown=Until(20000,()=>{w=Current();bool claude=Claude(),start=form.Visible;if(!claude&&!start&&!Claude())gaps++;return claude&&!start;});
   Console.WriteLine("INFO 检查通过到看见 Claude "+(clock.ElapsedMilliseconds-600)+" ms（模拟的窗口助手 900 ms 与画面准备并行）");
   lock(line)Console.WriteLine("INFO 时间线 "+String.Join(" | ",line));
   Check("从双击到 Claude 出现，屏幕上一直有窗口（空档 "+gaps+" 次）",shown&&gaps==0);
   Check("重试时重新做了完整检查，之后没有多余的请求",String.Join(",",Log().Where(x=>!x.StartsWith("act")))=="open,open,open,status,open,status,gateway-restart,open");
   Check("记住已经连接成功，托盘菜单随后就绪",Until(3000,()=>File.Exists(State("claude-ready.txt"))&&form.Tray!=null));
   Timing();
  }
  static void Timing(){
   var probe=new OpenTiming();probe.Begin(true);probe.At("never-record-this");
   // A log viewer may have the file open just when the worker posts the final time.
   using(var viewer=new FileStream(OpenTiming.Log,FileMode.OpenOrCreate,FileAccess.Read,FileShare.Read)){
    probe.End("never-record-this");Thread.Sleep(100);
   }
   string[] rows=null;
   bool saved=Until(3000,()=>{
    try{
     using(var stream=new FileStream(OpenTiming.Log,FileMode.Open,FileAccess.Read,FileShare.ReadWrite|FileShare.Delete))
     using(var reader=new StreamReader(stream))rows=reader.ReadToEnd().Split(new[]{'\r','\n'},StringSplitOptions.RemoveEmptyEntries);
     return rows.Any(r=>r.Contains(" Recheck=")&&r.Contains(" refused="))&&rows.Any(r=>r.Contains(" Helper=")&&r.Contains(" live="))&&rows.Any(r=>r.Contains(" retry=0 interrupted="));
    }catch(IOException){return false;}
   });
   Check("启动计时区分授权等待、线路重查、桌面与窗口助手",saved&&rows.Any(r=>r.Contains(" Worker=")&&r.Contains(" Probing="))
    &&rows.Any(r=>r.Contains(" Ticket=")&&r.Contains(" live=")));
   Check("计时仅包含时间与约定标签，不含线路名称或任意参数",saved&&rows.All(r=>!r.Contains("never-record-this")&&!r.Contains("home")&&
    System.Text.RegularExpressions.Regex.IsMatch(r,@"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ( [A-Za-z]+=[0-9]+){2,40}$")));
   Check("启动阶段累计耗时按序记录",saved&&rows.All(r=>{var ms=r.Split(' ').Skip(1).Select(p=>Int64.Parse(p.Split('=')[1])).ToList();
    return ms.First()==0&&ms.SequenceEqual(ms.OrderBy(x=>x));}));
   if(saved)Console.WriteLine("INFO timing "+rows.Last(r=>r.Contains(" Helper=")&&r.Contains(" live=")));
  }
  static bool InViewer(Func<bool> see){return (bool)w.Invoke(see);}
  static bool Held(){
   return InViewer(()=>!w.Visible&&Field<Stopwatch>(w,"parkedFor").IsRunning&&Field<System.Windows.Forms.Timer>(w,"trayTimer").Enabled);
  }
  static bool Caption(){
   return Until(3000,()=>InViewer(()=>Field<bool>(w,"trayAvailable")))&&InViewer(()=>{
    var hit=typeof(SessionWindow).GetMethod("CaptionClick",Any);
    for(int y=10;y<34;y+=4)for(int x=12;x<46;x+=6){
     IntPtr point=(IntPtr)(((w.Top+y)<<16)|((w.Right-x)&0xFFFF));
     if((bool)hit.Invoke(w,new object[]{point}))return PostMessageW(w.Handle,0x112,(IntPtr)0xF060,point);
    }
    return false;
   });
  }
  static void Parking(){
   lock(log)log.Clear();
   var original=w;int restored=0;var times=new List<long>();
   bool ready=Until(3000,()=>InViewer(()=>Field<bool>(w,"trayAvailable")));
   Check("收到普通用户托盘已就绪信号",ready);
   Check("键盘和程序关闭不会触发短时保留",InViewer(()=>{
    var hit=typeof(SessionWindow).GetMethod("CaptionClick",Any);
    return new[]{0,65536,-1}.All(p=>!(bool)hit.Invoke(w,new object[]{(IntPtr)p}));
   }));
   for(int i=0;i<12;i++){
    if(!Caption()||!Until(2000,Held))break;
    if(i==0){
     w.Invoke((Action)(()=>typeof(SessionWindow).GetMethod("ExpirePark",Any).Invoke(w,new object[]{TimeSpan.FromSeconds(599)})));
     Check("保留未到期时连接和窗口都在",Held()&&Phase()=="Live");
    }
    using(var mine=new Mutex(false,Entry.Prefix+"Entry")){
     var start=Stopwatch.StartNew();
     if(Entry.Again(mine,3500)!=Entry.Found.Shown||!Until(2500,()=>InViewer(()=>w.Visible&&!Field<Stopwatch>(w,"parkedFor").IsRunning)))break;
     if(Current()!=original||!Claude()||form.Visible)break;
     times.Add(start.ElapsedMilliseconds);restored++;
    }
   }
   Console.WriteLine("INFO caption-roundtrip-ms "+String.Join(",",times));
   Check("点叉再双击连续 12 次复用原窗口，未重新打开、检查或要求授权",restored==12&&Log().Count(x=>x=="act show")==12&&Log().All(x=>x.StartsWith("act")));
   Action option=()=>On(()=>Find(Find(form.Tray.Menu.Items,"设置").DropDownItems,"点 ×").PerformClick());
   option();
   Check("关闭托盘保留后点叉走正常退出",File.ReadAllText(State("close-to-tray.txt"))=="0"&&!InViewer(()=>(bool)typeof(SessionWindow).GetMethod("Park",Any).Invoke(w,null)));
   option();
   Check("关闭选项可重新启用",File.ReadAllText(State("close-to-tray.txt"))=="1");
  }
  static void Expiry(){
   ending=false;Environment.ExitCode=0;var t=Launch();
   bool ready=Until(12000,()=>{w=Current();return Claude()&&!form.Visible&&form.Tray!=null;});
   lock(log)log.Clear();bool parked=ready&&Caption()&&Until(2000,Held);
   if(parked){
    w.Invoke((Action)(()=>{
     typeof(SessionWindow).GetField("leaving",Any).SetValue(w,true);
     typeof(SessionWindow).GetMethod("ExpirePark",Any).Invoke(w,new object[]{TimeSpan.FromMinutes(10)});
    }));
   }
   Check("保留到期关闭连接，不关闭或再启动虚拟机",parked&&Until(2000,()=>Current()==null)&&!Log().Contains("stop")&&!Log().Contains("open"));
   if(!form.IsDisposed)On(form.Close);
   t.Join(2000);
  }

  static void Second(){
   lock(log)log.Clear();
   w.Invoke((Action)(()=>w.WindowState=FormWindowState.Minimized));
   var clock=Stopwatch.StartNew();
   using(var mine=new Mutex(false,Entry.Prefix+"Entry")){
    var found=Entry.Again(mine,4000);
    bool back=Until(3000,()=>w.WindowState!=FormWindowState.Minimized);
    Check("再次双击直接回到原来的窗口（"+clock.ElapsedMilliseconds+" ms）",found==Entry.Found.Shown&&back&&clock.ElapsedMilliseconds<1500);
   }
   Thread.Sleep(300);
   Check("再次双击不重新检查，也不再打开一次",Log().All(x=>x.StartsWith("act"))&&Log().Contains("act show")&&!form.Visible);
  }

  // ---- title bar ----
  static TitleButton Knob(){TitleButton b=null;w.Invoke((Action)(()=>b=w.OwnedForms.OfType<TitleButton>().First()));return b;}
  // The menu that Windows itself shows after a right click on the title bar.
  static void RightClick(TitleButton knob){
   IntPtr h=IntPtr.Zero,menu=IntPtr.Zero;w.Invoke((Action)(()=>h=w.Handle));
   w.BeginInvoke((Action)(()=>TrackPopupMenu(GetSystemMenu(h,false),0,w.Left+120,w.Top+20,0,h,IntPtr.Zero)));
   Until(3000,()=>(menu=FindWindow("#32768",null))!=IntPtr.Zero);Thread.Sleep(350);
   Box b=new Box();if(menu!=IntPtr.Zero)GetWindowRect(menu,out b);
   Bitmap seen=null;
   if(b.R>b.L){seen=new Bitmap(b.R-b.L,b.B-b.T);using(var g=Graphics.FromImage(seen)){IntPtr dc=g.GetHdc();try{PrintWindow(menu,dc,2);}finally{g.ReleaseHdc(dc);}}}
   PostMessageW(h,0x1F,IntPtr.Zero,IntPtr.Zero);Thread.Sleep(200);
   Check("右键标题栏时菜单能打开",seen!=null);
   if(seen!=null)using(seen)Together("entry-right-click",seen,new Point(120,20),knob);
  }
  static void TitleBar(){
   // The other tests write their paste notices into the same stage. They do not belong into these pictures.
   w.Invoke((Action)(()=>Field<System.Windows.Forms.Timer>(w,"pasteTimer").Stop()));
   var knob=Knob();Rectangle a=Rectangle.Empty,all=Rectangle.Empty;
   Check("标题栏上有菜单按钮",Until(2000,()=>knob.Visible));
   int gap=0,below=0;
   w.Invoke((Action)(()=>{a=knob.Bounds;all=w.Bounds;gap=all.Right-a.Right;below=a.Top-all.Top;w.Location=new Point(w.Left+37,w.Top+23);}));Thread.Sleep(150);
   Rectangle b=Rectangle.Empty;w.Invoke((Action)(()=>b=knob.Bounds));
   Check("按钮在最小化左边、标题栏里面，并跟着窗口移动",a.Right<all.Right-100&&a.Left>all.Left+100&&a.Top>=all.Top&&a.Height<48&&b.X==a.X+37&&b.Y==a.Y+23);
   w.Invoke((Action)(()=>w.Size=new Size(900,640)));Thread.Sleep(200);
   w.Invoke((Action)(()=>{b=knob.Bounds;all=w.Bounds;}));
   Check("改变窗口大小后仍在原来的位置",all.Right-b.Right==gap&&b.Top-all.Top==below&&b.Size==a.Size);
   var menu=new List<string>();
   w.Invoke((Action)(()=>{IntPtr m=GetSystemMenu(w.Handle,false);for(int i=0;i<GetMenuItemCount(m);i++){var s=new StringBuilder(128);GetMenuString(m,(uint)i,s,128,0x400);if(s.Length>0)menu.Add(s.ToString());}}));
   Console.WriteLine("INFO 标题栏右键："+String.Join(" / ",menu));
   Check("标题栏右键区分附件和文件夹授权",new[]{"添加附件…","授权文件夹…","查看改动和撤销…","设置和更多…"}.All(menu.Contains)&&!menu.Any(x=>x.Contains("工作机")||x.Contains("线路")));
   w.Invoke((Action)(()=>w.Size=new Size(1366,768)));Thread.Sleep(900);RightClick(knob);
  }

  // ---- the menu ----
  static Bitmap Picture(Control c){
   Bitmap b=null;c.Invoke((Action)(()=>{b=new Bitmap(c.Width,c.Height);using(var g=Graphics.FromImage(b)){IntPtr dc=g.GetHdc();try{PrintWindow(c.Handle,dc,2);}finally{g.ReleaseHdc(dc);}}}));
   return b;
  }
  static void Together(string name,params Control[] parts){Together(name,null,Point.Empty,parts);}
  static void Together(string name,Bitmap extra,Point where,params Control[] parts){
   using(var all=Picture(w)){
    Point zero=Point.Empty;w.Invoke((Action)(()=>zero=w.Location));
    using(var g=Graphics.FromImage(all)){
     using(var font=new Font("Microsoft YaHei UI",14))using(var centre=new StringFormat{Alignment=StringAlignment.Center,LineAlignment=StringAlignment.Center})
      g.DrawString("这里是虚拟机里的官方 Claude Desktop\n（测试时没有虚拟机，用纯色代替）",font,Brushes.White,new RectangleF(0,0,all.Width,all.Height),centre);
     foreach(var part in parts)using(var one=Picture(part)){Point at=Point.Empty;part.Invoke((Action)(()=>at=part.PointToScreen(Point.Empty)));g.DrawImage(one,at.X-zero.X,at.Y-zero.Y);}
     if(extra!=null)g.DrawImage(extra,where);
    }
    all.Save(Path.Combine(Files.Root,"tmp",name+".png"),ImageFormat.Png);
   }
  }
  static ToolStripMenuItem Find(ToolStripItemCollection rows,string text){return rows.OfType<ToolStripMenuItem>().FirstOrDefault(x=>x.Text.StartsWith(text));}
  static void On(Action a){form.Invoke(a);}
  static void Menu(){
   var menu=form.Tray.Menu;var knob=Knob();Thread.Sleep(300);
   typeof(TitleButton).GetMethod("OnMouseDown",Any).Invoke(knob,new object[]{new MouseEventArgs(MouseButtons.Left,1,8,8,0)});
   typeof(TitleButton).GetMethod("OnMouseUp",Any).Invoke(knob,new object[]{new MouseEventArgs(MouseButtons.Left,1,8,8,0)});
   bool open=Until(2000,()=>menu.Visible);Rectangle box=Rectangle.Empty,at=Rectangle.Empty;var top=new List<string>();
   On(()=>{Field<System.Windows.Forms.Timer>(form.Tray,"watch").Stop();box=menu.Bounds;foreach(ToolStripItem i in menu.Items)if(i.Available&&!(i is ToolStripSeparator))top.Add(i.Text);});
   w.Invoke((Action)(()=>at=knob.Bounds));
   Check("点标题栏的菜单，就在按钮下面打开",open&&Math.Abs(box.Right-at.Right)<=3&&Math.Abs(box.Top-at.Bottom)<=3);
   Console.WriteLine("INFO 窗口里的菜单："+String.Join(" / ",top));
   Check("常用操作都在第一层，后台放在最后",top.Take(6).SequenceEqual(new[]{"添加附件…","授权文件夹…","查看改动和撤销…","Claude 保存的文件","文件夹权限和工具…","用 Windows 输入法打字"})&&top.Skip(6).SequenceEqual(new[]{"设置","更新虚拟机里的 Claude…","后台管理","关闭窗口（虚拟机继续运行）","安全关机（关闭虚拟机，释放内存）…"}));
   ToolStripMenuItem settings=null,behind=null;On(()=>{settings=Find(menu.Items,"设置");behind=Find(menu.Items,"后台管理");});
   Together("entry-menu",knob,menu);
   On(()=>settings.ShowDropDown());Thread.Sleep(250);Together("entry-settings",knob,menu,settings.DropDown);On(()=>settings.HideDropDown());
   On(()=>behind.ShowDropDown());Thread.Sleep(250);Together("entry-behind",knob,menu,behind.DropDown);
   var low=new List<string>();On(()=>{foreach(ToolStripItem i in behind.DropDownItems)low.Add(i.Text);behind.HideDropDown();});
   Entry.Ask("Menu");Check("再点一次「菜单」就收起来",Until(2000,()=>!menu.Visible));
   Console.WriteLine("INFO 后台管理："+String.Join(" / ",low));
   Check("网络和诊断只在后台管理里，第一层只多了关机和更新",low.Any(x=>x.Contains("虚拟机、网络和诊断"))&&!top.Any(x=>x.Contains("网络")||x.Contains("诊断")||x.Contains("线路"))&&top.Count(x=>x.Contains("虚拟机"))==3);
   bool here=false,there=false;string kept=State("windows-ime.txt");
   var spare=File.Exists(kept)?File.ReadAllText(kept):null;
   Func<bool> marks=()=>{On(()=>menu.Show(new Point(60,60)));bool a=false,b=false;On(()=>{Field<System.Windows.Forms.Timer>(form.Tray,"watch").Stop();a=Find(menu.Items,"用 Windows 输入法").Checked;b=Find(settings.DropDownItems,"用 Windows 输入法").Checked;menu.Close();});if(a!=b)throw new Exception("the two switches differ");return a;};
   here=marks();lock(log)log.Clear();On(()=>Find(menu.Items,"用 Windows 输入法").PerformClick());On(()=>Find(settings.DropDownItems,"用 Windows 输入法").PerformClick());
   there=Until(2000,()=>Log().Count(x=>x=="act ime")==2);
   Check("输入法开关在菜单第一层和设置里各有一个，状态一致（现在"+(here?"开":"关")+"，文件 "+(spare??"没有")+"）",there);
   On(()=>Find(menu.Items,"添加附件").PerformClick());bool adding=Until(3000,Adding);Thread.Sleep(250);
   DropPanel files=null;On(()=>files=Field<DropPanel>(form.Tray,"attachments"));
   if(adding)using(var b=Picture(files))b.Save(Path.Combine(Files.Root,"tmp","entry-attachments.png"),ImageFormat.Png);
   On(()=>files.Close());
   IntPtr h=IntPtr.Zero;w.Invoke((Action)(()=>h=w.Handle));PostMessageW(h,0x112,(IntPtr)0x1020,IntPtr.Zero);
   Check("从菜单和标题栏右键都能添加附件",adding&&Until(3000,Adding));
   On(()=>Field<DropPanel>(form.Tray,"attachments").Close());
   lock(log)log.Clear();
   On(()=>Find(settings.DropDownItems,"全屏").PerformClick());
   bool full=Until(3000,()=>w.FormBorderStyle==FormBorderStyle.None&&!knob.Visible);
   On(()=>Find(settings.DropDownItems,"全屏").PerformClick());
   Check("全屏从菜单进出，全屏时按钮收起来",full&&Until(3000,()=>w.FormBorderStyle==FormBorderStyle.Sizable&&knob.Visible)&&Log().All(x=>x.StartsWith("act")));
   Thread.Sleep(1200);
   On(()=>{menu.Show(new Point(60,60));});Thread.Sleep(200);
   bool first=false;On(()=>{first=menu.Items[0].Available&&menu.Items[0].Text=="返回 Claude";Field<System.Windows.Forms.Timer>(form.Tray,"watch").Stop();});
   On(()=>{using(var b=new Bitmap(menu.Width,menu.Height)){
    menu.DrawToBitmap(b,new Rectangle(0,0,b.Width,b.Height));
    b.Save(Path.Combine(Files.Root,"tmp","entry-tray.png"),ImageFormat.Png);
   }});
   On(()=>menu.Close());
   Check("托盘用同一份菜单，多一项「返回 Claude」",first);
   w.Invoke((Action)(()=>{typeof(SessionWindow).GetMethod("Dress",Any).Invoke(w,new object[]{true});typeof(SessionWindow).GetMethod("Do",Any).Invoke(w,new object[]{"news"});}));
   On(()=>{menu.Renderer=new MenuLook(true);});Thread.Sleep(300);Together("entry-dark",knob);
   bool news=false;w.Invoke((Action)(()=>news=knob.News));Check("有新改动时按钮上有一个小点",news);
   lock(log)log.Clear();
   Tell("cut");bool lost=Until(8000,()=>Phase()=="Lost");
   Check("连接断开时，菜单按钮还在",lost&&knob.Visible);
   Check("断开后自己重新检查并恢复，不用回后台",Until(15000,()=>Phase()=="Live")&&Log().Contains("open"));
  }
  static void CodeAccess(){
   ToolStripMenuItem tool=null;
   On(()=>tool=Find(Find(form.Tray.Menu.Items,"后台管理").DropDownItems,"Code 授权"));
   Check("后台管理可单独找回 Code 授权窗口",tool!=null);if(tool==null)return;
   Action start=()=>{lock(log)log.Clear();On(()=>tool.PerformClick());};
   Func<string,bool> page=text=>Asked(text)&&form.Visible&&See(()=>Fits(form.Page));
   Func<string,string> reply=outcome=>{
    string tag="";var heard=typeof(SessionWindow).GetMethod("Heard",Any);
    Until(2000,()=>{w.Invoke((Action)(()=>tag=Field<string>(w,"codeTag")));return tag.Length==32;});
    w.Invoke((Action)(()=>heard.Invoke(w,new object[]{Row(new{t="code",tag=tag,result=outcome})})));
    return tag;
   };
   start();bool fits=page("Code 授权窗口");Thread.Sleep(80);SessionFixture.Shot(form,"code-choices");Answer(2);
   Check("关闭帮助不退出、不请求授权、不重开虚拟机",fits&&Until(2000,()=>!form.Visible)&&!Log().Any(x=>x=="act quit"||x=="act approval"||x=="act reopen"||x=="open"));
   start();fits=page("Code 授权窗口");Answer(0);
   fits&=Until(2000,()=>Log().Contains("act approval"));string previous=reply("found");
   Check("只找回已有窗口，既不代点批准也不退出",fits&&Until(3000,()=>!form.Visible)&&!Log().Contains("act reopen")&&!Log().Contains("act quit"));
   start();fits=page("Code 授权窗口");Answer(1);
   fits&=page("只重开 Claude 客户端？");Thread.Sleep(80);SessionFixture.Shot(form,"code-confirm");Answer(1);
   Check("重开之前确认风险，取消后原任务不受干扰",fits&&Until(2000,()=>!form.Visible)&&!Log().Contains("act reopen"));
   start();fits=page("Code 授权窗口");Answer(1);fits&=page("只重开 Claude 客户端？");Answer(0);
   fits&=Until(2000,()=>Log().Contains("act reopen"));
   w.Invoke((Action)(()=>typeof(SessionWindow).GetMethod("Heard",Any).Invoke(w,new object[]{Row(new{t="code",tag=previous,result="started"})})));
   Thread.Sleep(250);fits&=form.Visible;fits&=reply("busy")!=previous;
   fits&=page("Claude 还在运行");Answer(0);
   Check("旧回执无效，退出超时不强停，不重启虚拟机",fits&&Until(2000,()=>!form.Visible)&&Log().Count(x=>x=="act reopen")==1&&!Log().Contains("stop")&&!Log().Contains("open"));
   start();fits=page("Code 授权窗口");Answer(1);fits&=page("只重开 Claude 客户端？");Answer(0);
   fits&=Until(2000,()=>Log().Contains("act reopen"));reply("started");
   Check("重开只发一次，窗口继续使用原显示连接",fits&&Until(3000,()=>!form.Visible)&&Phase()=="Live"&&Log().Count(x=>x=="act reopen")==1&&!Log().Contains("open"));
  }
  // ---- an update of Claude, played by the words of the real script ----
  static readonly Queue<object> rows=new Queue<object>();static volatile bool ending;static int failures;
  static readonly string ticket=new String('a',32),next=new String('b',32);
  static object Report(string state,string phase,string number,string old="19.1",string fresh="19.2"){return new{ok=true,data=new{state=state,phase=phase,ticket=number,installed=old,target=fresh}};}
  static Dictionary<string,object> Maintain(string op,Dictionary<string,object> row){
   if(op=="desktop-install")lock(log)log.Add("ticket "+((string)row["ticket"]==ticket));
   lock(rows)return Row(rows.Count>1?rows.Dequeue():rows.Peek());
  }
  static void Play(params object[] all){lock(rows){rows.Clear();foreach(var r in all)rows.Enqueue(r);}}
  static void Pick(string text){On(()=>Find(form.Tray.Menu.Items,text).PerformClick());}
  static volatile string quitRequest="";
  static void Renewing(){
   Desktop.Beat=60;bool fits=true;Func<string,string,bool> page=(text,shot)=>{bool ok=Asked(text)&&form.Visible;Thread.Sleep(60);ok&=See(()=>Fits(form.Page));SessionFixture.Shot(form,shot);return ok;};
   lock(log)log.Clear();Play(new{ok=false,code="Busy"},Report("checking","signed-index",ticket),Report("current","complete",ticket,"19.2"));
   Pick("更新虚拟机里的");fits=page("已经是最新版","renew-current");Answer(0);
   Check("已经是最新版时直接说明，不动虚拟机里的 Claude",fits&&Until(2000,()=>!form.Visible)&&!Log().Contains("act quit")&&!Log().Contains("desktop-install")&&Phase()=="Live");

   lock(log)log.Clear();Play(Report("available","complete",ticket));
   Pick("更新虚拟机里的");fits=page("Claude 有新版 19.2","renew-offer");
   On(()=>typeof(Desktop).GetMethod("Dismiss",Any).Invoke(form,null));
   Check("有新版时先问，关掉小窗口就等于以后再说",fits&&Until(2000,()=>!form.Visible)&&!Log().Contains("act quit")&&Phase()=="Live"&&!Field<bool>(form,"gone"));

   lock(log)log.Clear();Pick("更新虚拟机里的");fits=Asked("Claude 有新版 19.2");
   Play(Report("installing","download",next),Report("installing","download",next),Report("installing","install",next),Report("updated","complete",next,"19.2"));
   Answer(0);bool asked=Until(3000,()=>Log().Contains("act quit"));
   string bar="";Until(2000,()=>{w.Invoke((Action)(()=>bar=Field<Panel>(w,"strip").Visible?Field<Label>(w,"stripText").Text:""));return bar.Contains("正在更新");});
   var heard=typeof(SessionWindow).GetMethod("Heard",Any);
   w.Invoke((Action)(()=>{heard.Invoke(w,new object[]{Row(new{t="window",s="closed",name=""})});heard.Invoke(w,new object[]{Row(new{t="window",s="gone",name=""})});}));
   string priorQuit=quitRequest;bool ignored=false;
   w.Invoke((Action)(()=>{
    heard.Invoke(w,new object[]{Row(new{t="quit",ok=true})});
    heard.Invoke(w,new object[]{Row(new{t="quit",tag=Guid.NewGuid().ToString("N"),ok=true})});
    ignored=Field<string>(w,"quit")=="";
   }));
   Check("更新只接受本轮的退出确认，忽略缺少编号和迟到的成功答复",ignored&&quitRequest.Length==32);
   bool waits=!Log().Contains("desktop-install")&&Phase()=="Live";
   w.Invoke((Action)(()=>heard.Invoke(w,new object[]{Row(new{t="quit",tag=quitRequest,ok=true})})));
   fits&=page("已更新到 19.2","renew-done");
   Check("更新时先等 Claude 自己退出，窗口不会跟着关掉",asked&&bar.Contains("正在更新")&&waits);
   Check("装好后用核对过的版本号说明，并自动重新打开 Claude",fits&&Log().Contains("ticket True")&&Log().Last(x=>x.StartsWith("act"))=="act show"&&Log().IndexOf2("act quit")<Log().IndexOf2("desktop-install"));
   Answer(0);Until(2000,()=>!form.Visible);

   lock(log)log.Clear();Play(Report("available","complete",ticket));Pick("更新虚拟机里的");fits=Asked("Claude 有新版 19.2");Answer(0);Until(3000,()=>Log().Contains("act quit"));
   w.Invoke((Action)(()=>{
    heard.Invoke(w,new object[]{Row(new{t="quit",tag=priorQuit,ok=true})});
    bool clean=Field<string>(w,"quit")=="";
    heard.Invoke(w,new object[]{Row(new{t="quit",tag=quitRequest,ok=false})});
    heard.Invoke(w,new object[]{Row(new{t="quit",tag=quitRequest,ok=true})});
    ignored=clean&&Field<string>(w,"quit").EndsWith("no");
   }));
   Check("两次更新编号不同，同一轮拒绝后不可改成通过",ignored&&priorQuit!=quitRequest);
   fits&=page("Claude 还在运行","renew-running");Answer(1);
   Check("Claude 没有退出时不强关、不安装，说明要做什么",fits&&Until(2000,()=>!form.Visible)&&!Log().Contains("desktop-install")&&Log().Last(x=>x.StartsWith("act"))=="act show");
   w.Invoke((Action)(()=>heard.Invoke(w,new object[]{Row(new{t="window",s="live",name=""})})));
   lock(log)log.Clear();Play(Report("checking","queued",ticket),Report("current","complete",next,"19.2"));
   Pick("更新虚拟机里的");fits=Asked("没有收到结果");Answer(1);
   Check("检查过程中换了任务编号，不能用别的回执宣布最新版",fits&&Until(2000,()=>!form.Visible)&&!Log().Contains("act quit"));
   lock(log)log.Clear();Play(Report("available","complete",ticket));Pick("更新虚拟机里的");fits=Asked("Claude 有新版 19.2");
   Play(Report("installing","download",next),Report("updated","complete",next,"19.3","19.3"));Answer(0);
   fits&=Until(3000,()=>Log().Contains("act quit"));
   w.Invoke((Action)(()=>heard.Invoke(w,new object[]{Row(new{t="quit",tag=quitRequest,ok=true})})));
   fits&=Asked("安装没有确认完成");Answer(1);
   Check("回读与用户同意的版本不符，不能报告成功",fits&&Until(2500,()=>!form.Visible));
  }
  // ---- switching off ----
  static Dictionary<string,object> End(){
   var t=Stopwatch.StartNew();SessionWindow.Vanish(); // as the real program does before it asks the machines
   Console.WriteLine("INFO 收起 Claude 窗口 "+t.ElapsedMilliseconds+" ms，"+(Current()==null?"已经关闭":"还在"));
   if(failures++==0)return Row(new{ok=false,code="GuestBusy"});
   Thread.Sleep(150);return Row(new{ok=true,data=new{}});
  }
  static void SwitchingOff(){
   lock(log)log.Clear();
   Pick("安全关机");bool asked=Asked("安全关机？")&&form.Visible;Thread.Sleep(60);asked&=See(()=>Fits(form.Page));SessionFixture.Shot(form,"off-ask");Answer(1);
   Check("安全关机先问一次，取消后什么都不变",asked&&Until(2000,()=>!form.Visible)&&!Log().Contains("stop")&&Phase()=="Live"&&See(()=>Field<System.Windows.Forms.Timer>(form,"monitor").Enabled));
   ending=true;Desktop.Pause=300;Pick("安全关机");Asked("安全关机？");Answer(0);
   bool told=Asked("还不能关机");if(!told)Console.WriteLine("INFO "+Ask()+"|"+String.Join(",",Log().Skip(Math.Max(0,Log().Length-6)))+"|"+Current());string labels=See(()=>String.Join("|",form.Page.Answers.Select(b=>b.Text)));
   Check("关不了时说明原因，可以再试，也可以重新打开 Claude",told&&labels=="再试一次|重新打开 Claude|关闭"&&Current()==null&&w.IsDisposed);
   lock(log)log.Clear();var one=form;Answer(0);
   bool over=Until(8000,()=>one.IsDisposed);
   Check("关机时先收起 Claude 窗口，虚拟机关好以后程序才结束，期间不会重新连接",over&&Current()==null&&!Log().Contains("open")&&Log().Count(x=>x=="stop")==1&&Environment.ExitCode==0);
  }
  // ---- the first connection once more ----
  static void Rejoining(){
   var started=new List<string>();var runner=Desktop.Runner;Desktop.Runner=x=>started.Add(Path.GetFileName(x.FileName)+" "+x.Arguments);
   try{
    ending=false;Environment.ExitCode=9;var t=Launch();
    bool ready=Until(20000,()=>{w=Current();return Claude()&&!form.Visible&&form.Tray!=null;});
    Action pick=()=>On(()=>Find(Find(form.Tray.Menu.Items,"后台管理").DropDownItems,"重新接入").PerformClick());
    lock(log)log.Clear();pick();bool asked=Asked("重新接入？")&&form.Visible;Thread.Sleep(60);asked&=See(()=>Fits(form.Page));SessionFixture.Shot(form,"rejoin");Answer(1);
    Check("重新接入先问一次，取消后什么都不变",ready&&asked&&Until(2000,()=>!form.Visible)&&started.Count==0&&!Log().Contains("act close")&&Phase()=="Live");
    typeof(SessionWindow).GetField("leaving",Any).SetValue(w,true); // both windows live in one program here. The real ones do not, and there the Claude window ends its own
    pick();asked=Asked("重新接入？");Answer(0);bool over=t.Join(8000);Until(3000,()=>Current()==null);
    Check("同意后先收起 Claude，再打开接入窗口，虚拟机不关",asked&&over&&started.SequenceEqual(new[]{"ClaudeVM.exe --quick"})&&Log().Contains("act close")&&!Log().Contains("stop")&&Current()==null&&Environment.ExitCode==0);
   }finally{Desktop.Runner=runner;}
  }
  static int IndexOf2(this string[] all,string x){return Array.IndexOf(all,x);}
  static void Tell(string name){
   using(var c=new TcpClient()){c.Connect("127.0.0.2",command);var s=c.GetStream();s.ReadTimeout=5000;var b=Encoding.UTF8.GetBytes(name+"\n");s.Write(b,0,b.Length);s.ReadByte();}
  }
  delegate bool VisitShell(IntPtr hwnd,IntPtr data);
  [DllImport("user32.dll")] static extern bool EnumChildWindows(IntPtr window,VisitShell visitor,IntPtr data);
  [DllImport("user32.dll",CharSet=CharSet.Unicode)] static extern int GetClassNameW(IntPtr h,StringBuilder name,int count);
  static void Folder(){
   foreach(string mode in new[]{"menu","folder","file","files"}){
    string[] chosen=null;
    var t=new Thread(()=>{
     if(mode=="menu"){if(FolderPicker.Choose()==null)chosen=new string[0];}
     else chosen=FolderPicker.Select(mode,IntPtr.Zero,true);
    });t.SetApartmentState(ApartmentState.STA);t.IsBackground=true;t.Start();
    string title=mode=="menu"?FolderPicker.Title:mode=="folder"?"选择文件夹，允许 Claude 读写其中的文件":"为 Claude 选择附件";
    IntPtr h=IntPtr.Zero;bool open=Until(12000,()=>(h=FindWindow("#32770",title))!=IntPtr.Zero);
    bool shell=false,modern=false;
    if(open){
     Until(3500,()=>{
      EnumChildWindows(h,(child,data)=>{
       var name=new StringBuilder(128);GetClassNameW(child,name,128);
       shell|=name.ToString()=="SHELLDLL_DefView";modern|=name.ToString()=="DirectUIHWND";
       return true;
      },IntPtr.Zero);
      return shell&&modern;
     });
     PostMessageW(h,0x111,(IntPtr)2,IntPtr.Zero);
    }
    Check("Windows 资源管理器选框取消 "+mode,open&&t.Join(8000)&&shell&&modern&&chosen!=null&&chosen.Length==0);
   }
  }
 }
}
