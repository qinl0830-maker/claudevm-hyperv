using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.Drawing.Imaging;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using System.Windows.Forms;

namespace ClaudeVM {
 // Exercises the Claude window with the real Windows remote desktop control but without any VM.
 // All windows are created on a separate, invisible Windows desktop, so nothing appears on screen
 // and no key, mouse or clipboard input reaches the user's programs.
 internal static class SessionFixture {
  static int failed,passed;
  static void Check(string name,bool ok){
   if(ok)passed++;else failed++;
   Console.WriteLine((ok?"PASS ":"FAIL ")+name);
  }
  [StructLayout(LayoutKind.Sequential,CharSet=CharSet.Unicode)] struct Start{public int cb;public string reserved,desktop,title;public int x,y,w,h,cx,cy,fill,flags;public short show,cb2;public IntPtr res2,input,output,error;}
  [StructLayout(LayoutKind.Sequential)] struct Info{public IntPtr process,thread;public int pid,tid;}
  [DllImport("user32.dll",CharSet=CharSet.Unicode,SetLastError=true)] static extern IntPtr CreateDesktop(string name,IntPtr device,IntPtr mode,int flags,uint access,IntPtr security);
  [DllImport("user32.dll")] static extern bool CloseDesktop(IntPtr desktop);
  [DllImport("kernel32.dll",CharSet=CharSet.Unicode,SetLastError=true)] static extern bool CreateProcess(string app,StringBuilder line,IntPtr a,IntPtr b,bool inherit,uint flags,IntPtr env,string dir,ref Start start,out Info info);
  [DllImport("kernel32.dll")] static extern uint WaitForSingleObject(IntPtr handle,uint ms);
  [DllImport("kernel32.dll")] static extern bool GetExitCodeProcess(IntPtr handle,out uint code);
  [DllImport("kernel32.dll")] static extern bool TerminateProcess(IntPtr handle,uint code);
  [DllImport("user32.dll")] static extern bool PrintWindow(IntPtr window,IntPtr dc,uint flags);

  static int Main(string[] args){
   Console.OutputEncoding=new UTF8Encoding(false);
   if(args.Length==0||(args.Length==1&&args[0]=="--logic")){
    Plan();Notices();Placement();Keeper().GetAwaiter().GetResult();RecoveryEdges().GetAwaiter().GetResult();CheckBudget().GetAwaiter().GetResult();BriefDesktop().GetAwaiter().GetResult();
    if(args.Length!=0)return failed==0?0:1;
    string report=Path.Combine(Files.Root,"tmp","fixture.txt");
    string drop=Path.Combine(Files.Root,"tmp","drop.txt");
    var other=Task.Run(()=>OnHiddenDesktop(drop,"--drop"));
    int code=OnHiddenDesktop(report,"--hidden");
    Console.Write(File.Exists(report)?File.ReadAllText(report):"");
    Check("真实远程桌面控件的窗口测试",code==0);
    code=other.Result;
    Console.Write(File.Exists(drop)?File.ReadAllText(drop):"");
    Check("拖放层与附件规则测试",code==0);
    if(Environment.GetEnvironmentVariable("CVM_LIVE")!=null){
     Register(EntryFixture.Machine);
     report=Path.Combine(Files.Root,"tmp","live.txt");
     string typed=Path.Combine(Files.Root,"tmp","typing.txt");
     var typing=Task.Run(()=>OnHiddenDesktop(typed,"--typing"));
     string near=Path.Combine(Files.Root,"tmp","together.txt");
     var together=Task.Run(()=>OnHiddenDesktop(near,"--together"));
     string first=Path.Combine(Files.Root,"tmp","entry-first.txt"),later=Path.Combine(Files.Root,"tmp","entry-later.txt"),fresh=Path.Combine(Files.Root,"tmp","entry-fresh.txt"),pages=Path.Combine(Files.Root,"tmp","entry-pages.txt"),entry=Path.Combine(Files.Root,"tmp","entry.txt");
     var entering=Task.Run(()=>{var before=Task.Run(()=>Math.Max(Math.Max(OnHiddenDesktop(first,"--unpaired"),OnHiddenDesktop(later,"--upgraded")),OnHiddenDesktop(fresh,"--fresh")));int done=OnHiddenDesktop(pages,"--pages");return Math.Max(Math.Max(done,before.Result),OnHiddenDesktop(entry,"--entry"));});
     code=OnHiddenDesktop(report,"--live");
     Console.Write(File.Exists(report)?File.ReadAllText(report):"");
     Check("真实控件的端到端测试",code==0);
     code=typing.Result;
     Console.Write(File.Exists(typed)?File.ReadAllText(typed):"");
     Check("真实控件与 Windows 输入法的端到端测试",code==0);
     code=together.Result;
     Console.Write(File.Exists(near)?File.ReadAllText(near):"");
     Check("窗口按钮、通知、保存的文件和深浅色",code==0);
     code=entering.Result;
     foreach(string part in new[]{first,later,fresh,pages,entry})Console.Write(File.Exists(part)?File.ReadAllText(part):"");
     Check("双击、启动窗口、再次双击、标题栏和菜单",code==0);
    }
    Console.WriteLine("SessionFixture "+passed+" passed, "+failed+" failed");
    return failed==0?0:1;
   }
   // SessionFixture --alone --pages --entry   Only these parts, one after the other, each on an invisible desktop of its own.
   if(args[0]=="--alone"){
    Register(EntryFixture.Machine);
    foreach(string mode in args.Skip(1)){
     string part=Path.Combine(Files.Root,"tmp","alone"+mode+".txt");int code=OnHiddenDesktop(part,mode);
     Console.Write(File.Exists(part)?File.ReadAllText(part):"");Check(mode,code==0);
    }
    return failed==0?0:1;
   }
   using(var log=new StreamWriter(args[1],false,new UTF8Encoding(false)){AutoFlush=true}){
    Console.SetOut(log);
    try{if(args[0]=="--drop")DropFixture.Run();else if(args[0]=="--unpaired")EntryFixture.Unpaired(Environment.GetEnvironmentVariable("CVM_LIVE").Split(';')[3]);else if(args[0]=="--upgraded")EntryFixture.Upgraded(Environment.GetEnvironmentVariable("CVM_LIVE").Split(';')[3]);else if(args[0]=="--fresh")EntryFixture.Fresh(Environment.GetEnvironmentVariable("CVM_LIVE").Split(';')[3]);else if(args[0]=="--pages")EntryFixture.Before(Environment.GetEnvironmentVariable("CVM_LIVE").Split(';')[3]);else if(args[0]=="--entry")EntryFixture.Run(Environment.GetEnvironmentVariable("CVM_LIVE").Split(';')[3]);else if(args[0]=="--together")LiveFixture.Together(Environment.GetEnvironmentVariable("CVM_LIVE").Split(';')[2]);else if(args[0]=="--live"||args[0]=="--typing")LiveFixture.Run(Environment.GetEnvironmentVariable("CVM_LIVE").Split(';')[args[0]=="--live"?0:1],args[0]!="--live");else Real();}catch(Exception e){Check("窗口测试没有异常 "+e.GetType().Name+" "+e.Message,false);}
    log.Flush();
   }
   // The product window ends its own process when closed. Leave without closing it.
   Process.GetCurrentProcess().Kill();
   return 0;
  }
  // Only while no other part of the test is running, because they all read it.
  static void Register(Guid machine){foreach(string n in new[]{"WS.id","WS.ready"})File.WriteAllText(Path.Combine(Files.Root,"state",n),machine.ToString("D"));}
  static int OnHiddenDesktop(string report,string mode){
   string name="cvm-fixture-"+Process.GetCurrentProcess().Id+mode;
   IntPtr desktop=CreateDesktop(name,IntPtr.Zero,IntPtr.Zero,0,0x10000000,IntPtr.Zero);
   if(desktop==IntPtr.Zero)return 90;
   try{
    var start=new Start{desktop=name};start.cb=Marshal.SizeOf(typeof(Start));Info info;
    string exe=Process.GetCurrentProcess().MainModule.FileName;
    if(!CreateProcess(exe,new StringBuilder("\""+exe+"\" "+mode+" \""+report+"\""),IntPtr.Zero,IntPtr.Zero,false,0x08000000,IntPtr.Zero,Path.GetDirectoryName(exe),ref start,out info))return 91;
    if(WaitForSingleObject(info.process,55000)!=0){TerminateProcess(info.process,9);return 92;}
    string text=File.Exists(report)?File.ReadAllText(report):"";
    passed+=text.Split(new[]{"PASS "},StringSplitOptions.None).Length-1; // every line counts, not every group
    return text.Contains("END")&&!text.Contains("FAIL ")?0:93;
   }finally{CloseDesktop(desktop);}
  }

  // ---- decisions ----
  static void Plan(){
   var p=new RecoveryPlan();
   Check("空闲时不会自行检查",!p.Active&&!p.Due(1000));
   p.Begin(100);
   Check("断开后先等 2 秒",!p.Due(101)&&p.Due(102));
   p.Started();
   Check("检查进行时不会重复发起",!p.Due(500));
   p.Failed(110,"WizardVpn");
   Check("暂时失败后逐步放慢",!p.Due(115)&&p.Due(116));
   double t=116;int tries=1;
   while(!p.Manual){p.Started();p.Failed(t,"Probe");tries++;t+=200;}
   Check("自动重试有上限（"+tries+" 次）",tries==6&&!p.Due(1e9));
   p.Nudge(t);
   Check("网络变化后重新开始",!p.Manual&&p.Due(t+2));
   p.Started();p.Failed(t+3,"IPv4");
   Check("出口 IP 不符立即停止自动重试",p.Manual&&!p.Due(1e9));
   p.Nudge(t+4);
   Check("出口 IP 不符时网络变化也不会自动放行",p.Manual&&!p.Due(1e9));
   p.Begin(t+5);
   Check("重复的断开通知不会绕过停止状态",p.Manual);
   p.Begin(t+5,true);
   Check("用户主动重试立即检查",p.Due(t+5));
   p.Succeeded();
   Check("恢复后回到空闲",!p.Active&&p.LastCode=="");
   p.Begin(0);p.Started();for(int i=0;i<6;i++)p.Failed(i,"Serial");
   Check("网关一直不回答时，窗口里说明用安全关机恢复",p.Manual&&p.Describe(9).Contains("安全关机"));
   foreach(string code in new[]{"IPv4","IPv6","Firewall","Identity","Profile","Access"}){
    var q=new RecoveryPlan();q.Begin(0);q.Started();q.Failed(1,code);
    Check("不自动重试 "+code,q.Manual);
   }
  }
  static void Notices(){
   var at=DateTimeOffset.Now;
   Func<int,string> stamp=s=>at.AddSeconds(s).ToString("o");
   Check("放行之后的异常需要复查",NetworkNotice.NeedsCheck("manual-check-required",stamp(5),at));
   Check("探测失败需要复查",NetworkNotice.NeedsCheck("recovery-error network-probe",stamp(5),at));
   Check("放行之前的旧记录不算",!NetworkNotice.NeedsCheck("manual-check-required",stamp(-5),at));
   Check("正常记录不算",!NetworkNotice.NeedsCheck("healthy",stamp(5),at));
   Check("无法识别的时间不算",!NetworkNotice.NeedsCheck("manual-check-required","昨天",at));
  }
  static void Placement(){
   var screens=new[]{new Rectangle(0,0,1920,1040)};var min=new Size(760,520);
   var p=WindowPlacement.Parse("100,80,1400,900,1",screens,min);
   Check("记住窗口位置",p!=null&&p.Maximized&&p.Format()=="100,80,1400,900,1");
   Check("拔掉副屏后不会跑到屏幕外",WindowPlacement.Parse("2500,80,1400,900,0",screens,min)==null);
   Check("标题栏在屏幕外时忽略",WindowPlacement.Parse("100,1030,1400,900,0",screens,min)==null);
   Check("损坏的记录会忽略",WindowPlacement.Parse("1,2,3",screens,min)==null&&WindowPlacement.Parse(null,screens,min)==null);
   Check("大于屏幕时收回",WindowPlacement.Parse("0,0,3000,2000,0",screens,min).Bounds.Size==new Size(1920,1040));
   Check("首次打开不超过屏幕",WindowPlacement.Default("1920x1080",new Rectangle(0,0,1366,728),1).Width<=1366);
   Func<int,int,double,Size> free=(w,h,s)=>WindowPlacement.Default("auto",new Rectangle(0,0,w,h),s);
   Check("默认大小跟着屏幕走",free(1366,728,1)==new Size(1284,684)&&free(1920,1040,1)==new Size(1536,894)&&free(2560,1400,1)==new Size(2000,1204));
   Check("2K、4K 高分屏也按缩放和屏幕定大小",free(3840,2100,1.5)==new Size(3000,1806)&&free(3840,2080,2)==new Size(3072,1788)&&free(2880,1720,2)==new Size(2707,1616));
   Check("150% 缩放按比例放大",WindowPlacement.Default("1366x768",new Rectangle(0,0,3840,2080),1.5)==new Size(2049,1152));
   var large=new Rectangle(20,10,1960,1280);
   Check("200% 在 4K 屏保留建议位置和尺寸",WindowPlacement.OnScale(large,new Rectangle(0,0,3840,2080))==large);
   var small=new Rectangle(0,0,1024,720);
   Check("建议尺寸大于小屏时收回到工作区",WindowPlacement.OnScale(large,small)==small);
   Check("副屏保留负坐标和任务栏位置",WindowPlacement.OnScale(new Rectangle(-1270,48,1470,960),new Rectangle(-1280,40,1280,984))==new Rectangle(-1280,48,1280,960));
   Check("只限制溢出的高度",WindowPlacement.OnScale(new Rectangle(64,22,980,960),new Rectangle(0,0,1366,728))==new Rectangle(64,0,980,728));
   Check("画面宽度与控件取整一致",DisplayFit.Remote(new Size(1367,769))==new Size(1364,769));
   Check("文字缩放档位",DisplayFit.Scale(96)==100&&DisplayFit.Scale(144)==150&&DisplayFit.Scale(168)==175&&DisplayFit.Scale(400)==300);
  }

  // ---- owner process against a scripted elevated side ----
  static async Task Keeper(){
   double clock=0;var day=DateTimeOffset.Now;
   string state="live",openCode="";bool retry=false,replaced=false;
   var history=new[]{"","","healthy",day.ToString("o")};
   int opens=0,restores=0;var notes=new List<string>();var told=new List<string>();
   Func<object,Task<Dictionary<string,object>>> send=q=>{
    var row=Bridge.Read(Bridge.Json(q));object result;
    if((string)row["op"]=="view"){
     if(row.ContainsKey("note"))notes.Add((string)row["note"]);
     bool deliver=retry&&row.ContainsKey("poll")&&true.Equals(row["poll"]);
     result=new{ok=true,data=new{state=state,retry=deliver,replaced=replaced,reason=0}};
     if(deliver)retry=false;
    }else{
     opens++;
     Check("重连使用原线路和原窗口设置",(string)row["op"]=="open"&&(string)row["name"]=="home"&&(string)row["resolution"]=="1600x900");
     if(openCode=="")state="connecting";
     result=openCode==""?(object)new{ok=true,data=new{machine="x"}}:new{ok=false,code=openCode};
    }
    return Task.FromResult(Bridge.Read(Bridge.Json(result)));
   };
   var keeper=new SessionKeeper(send,()=>history,()=>clock,()=>day.AddSeconds(clock),()=>{restores++;return Task.FromResult(0);},(a,b)=>told.Add(b));
   await keeper.Step();
   Check("首次放行之前不动作",opens==0&&notes.Count==0);
   keeper.Admitted("home","1600x900");
   for(int i=0;i<20;i++){clock+=1;await keeper.Step();}
   Check("正常使用时没有任何重连",opens==0);

   state="lost";
   await keeper.Step();
   Check("桌面断开后说明会自动重试",opens==0&&notes.Last().Contains("秒后自动重试"));
   clock+=3;await keeper.Step();
   Check("桌面断开后自动重连一次",opens==1);
   await keeper.Step();clock+=30;await keeper.Step();
   Check("等待画面时不会重复重连",opens==1);
   state="live";await keeper.Step();await keeper.Step();
   Check("恢复后清除提示并恢复文件连接",notes.Last()==""&&restores==1&&!keeper.Plan.Active);

   history=new[]{"","","manual-check-required",day.AddSeconds(clock+1).ToString("o")};openCode="WizardVpn";
   clock+=2;await keeper.Step();
   Check("断网保护触发后明确告诉用户",notes.Last().StartsWith("Claude 已暂停联网"));
   int before=opens;
   for(int i=0;i<600;i++){clock+=1;await keeper.Step();}
   Check("VPN 一直没恢复时，自动检查 6 次后停下（"+(opens-before)+" 次）",opens-before==6&&keeper.Plan.Manual);
   Check("停下时只提醒一次并说明原因",told.Count==1&&told[0].Contains("VPN"));
   openCode="";keeper.Nudge();clock+=2;await keeper.Step();clock+=2;await keeper.Step();
   Check("VPN 恢复、网络变化后自动重新检查",opens-before==7);
   state="live";await keeper.Step();
   Check("重新放行后恢复正常",!keeper.Plan.Active&&restores==2);

   history=new[]{"","","recovery-error exit-mismatch",day.AddSeconds(clock+1).ToString("o")};openCode="IPv4";before=opens;
   for(int i=0;i<300;i++){clock+=1;keeper.Nudge();await keeper.Step();}
   Check("出口 IP 不符时只检查一次，之后保持断网",opens-before==1&&keeper.Plan.Manual);
   retry=true;await keeper.Step();
   Check("用户点重试后才再次检查",opens-before==2);
   openCode="";retry=true;await keeper.Step();state="live";await keeper.Step();
   Check("用户处理后可以恢复",!keeper.Plan.Active);

   // ---- the PC has slept ----
   Action<string> cut=code=>{state="live";history=new[]{"","","manual-check-required",day.AddSeconds(clock+1).ToString("o")};openCode=code;};
   Func<int,Task> pass=async seconds=>{for(int i=0;i<seconds;i++){clock+=1;await keeper.Step();}};
   notes.Clear();told.Clear();clock+=5;keeper.Woke();cut("WizardVpn");before=opens;int back=restores;
   await pass(5);
   Check("刚唤醒的几秒里只在后台核对，不打扰用户",opens>before&&notes.All(n=>n=="")&&!keeper.Plan.Manual);
   await pass(15);
   Check("稍久一点只说正在恢复，不说断网，也不要用户处理",notes.Last()==SessionKeeper.Waking&&!notes.Any(n=>n.Contains("暂停"))&&told.Count==0);
   Check("没有通过核验之前一直没有放行",keeper.Plan.Active&&restores==back);
   openCode="";await pass(4);state="live";await keeper.Step();await keeper.Step();
   Check("VPN 一回来就通过完整核验恢复",!keeper.Plan.Active&&restores==back+1&&notes.Last()==""&&told.Count==0);
   notes.Clear();clock+=8*3600;cut("IPv4");before=opens;await keeper.Step();await pass(12);
   Check("系统没有报告唤醒时，也能从时间跳跃看出来",opens-before>=3&&!notes.Any(n=>n.Contains("暂停")));
   Check("刚唤醒时出口还没换回来，会再核对，期间保持断网",keeper.Plan.Active&&!keeper.Plan.Manual&&restores==back+1);
   await pass(70);
   Check("一分钟后出口仍然不符，照旧停下并说明",keeper.Plan.Manual&&told.Count==1&&notes.Last().Contains("固定 IP 不一致"));
   before=opens;await pass(100);
   Check("之后不再自己重试",opens==before);
   openCode="";retry=true;await keeper.Step();state="live";await keeper.Step();
   foreach(string code in new[]{"IPv6","Firewall","Identity"}){
    clock+=5;keeper.Woke();cut(code);before=opens;await pass(30);
    Check("刚唤醒时也不重试 "+code,opens-before==1&&keeper.Plan.Manual);
    openCode="";retry=true;await keeper.Step();state="live";await keeper.Step();
   }
   clock+=5;notes.Clear();told.Clear();keeper.Woke();cut("WizardVpn");before=opens;await pass(400);
   Check("VPN 一直不回来，一分钟后恢复成平时的说明和次数（"+(opens-before)+" 次）",keeper.Plan.Manual&&told.Count==1&&notes.Any(n=>n.StartsWith("Claude 已暂停联网"))&&opens-before<=26);
   openCode="";retry=true;await keeper.Step();state="live";await keeper.Step();

   state="lost";replaced=true;before=opens;
   for(int i=0;i<200;i++){clock+=1;await keeper.Step();}
   Check("另一处打开桌面时不会来回抢占",opens==before&&keeper.Plan.Manual);
  }

  // Exercise the real owner timer logic with a deterministic clock. No VM, account or Windows prompt.
  static async Task CheckBudget(){
   foreach(string code in new[]{"GatewayCheckSilent","DesktopCheckSilent","IPv4","IPv6","DNS","Firewall","Identity","Access","Profile","Interrupted","Busy","Serial","Power","DesktopConfig","Failed"}){
    bool retryable=code=="GatewayCheckSilent"||code=="DesktopCheckSilent";
    int calls=0,pauses=0;
    Func<Task<Dictionary<string,object>>> check=()=>{
     calls++;return Task.FromResult(Bridge.Read(Bridge.Json(new{ok=false,code=code})));
    };
    Func<Task> pause=()=>{pauses++;return Task.FromResult(0);};
    var answer=await Desktop.CheckOpening(check,pause,()=>false);
    Check("启动复核次数与故障匹配 "+code,SessionKeeper.CodeOf(answer)==code&&calls==(retryable?2:1)&&pauses==calls-1);
   }
   int checks=0;bool gone=false;
   Func<Task<Dictionary<string,object>>> reading=()=>{
    checks++;return Task.FromResult(Bridge.Read(Bridge.Json(new{ok=checks==2,code="GatewayCheckSilent"})));
   };
   var result=await Desktop.CheckOpening(reading,()=>Task.FromResult(0),()=>false);
   Check("临时超时只在新一轮核验通过后继续",true.Equals(result["ok"])&&checks==2);
   checks=0;
   result=await Desktop.CheckOpening(reading,()=>{gone=true;return Task.FromResult(0);},()=>gone);
   Check("关闭启动窗口会取消尚未开始的检查",!true.Equals(result["ok"])&&checks==1);
   checks=1;
   result=await Desktop.CheckOpening(reading,()=>{throw new InvalidOperationException();},()=>false);
   Check("正常时只发一份完整请求",true.Equals(result["ok"])&&checks==2);
  }

  // The field trace repeatedly reached a live frame for 602..936 ms and lost it with reason 2.
  static async Task BriefDesktop(){
   Check("只计算连上后三秒内因代码 2 反复断开",
     SessionWindow.EarlyLoss(2,true,602)&&SessionWindow.EarlyLoss(2,true,936)&&
     !SessionWindow.EarlyLoss(2,true,3000)&&!SessionWindow.EarlyLoss(2,false,0)&&!SessionWindow.EarlyLoss(3,true,850));
   foreach(string path in new[]{"quick","between","new","blocked","another","manual"}){
    int launches=0,hints=0;double now=0;
    var day=DateTimeOffset.UtcNow;
    string state="lost",last="";
    bool pressed=false,replaced=false,shortDrop=false;
    Func<object,Task<Dictionary<string,object>>> send=request=>{
     var row=Bridge.Read(Bridge.Json(request));
     if((string)row["op"]=="view"){
      if(row.ContainsKey("note"))last=(string)row["note"];
      bool click=pressed&&row.ContainsKey("poll");
      if(click)pressed=false;
      return Task.FromResult(Bridge.Read(Bridge.Json(new{ok=true,data=new{state=state,retry=click,replaced=replaced,reason=2,brief=shortDrop}})));
     }
     launches++;
     if(path=="blocked"&&launches==2)return Task.FromResult(Bridge.Read(Bridge.Json(new{ok=false,code="Firewall"})));
     state="connecting";
     return Task.FromResult(Bridge.Read(Bridge.Json(new{ok=true})));
    };
    var keeper=new SessionKeeper(send,()=>new[]{"","","healthy",""},()=>now,()=>day.AddSeconds(now),
      ()=>Task.FromResult(0),(a,b)=>hints++);
    keeper.Admitted("test","auto");
    await keeper.Step();now=3;await keeper.Step();
    for(int cycle=0;cycle<18;cycle++){
     if(state=="connecting"){
      if(path!="between"){state="live";now+=.1;await keeper.Step();}
      shortDrop=path!="new"||cycle<1;
      replaced=path=="another"&&cycle==1;
      state="lost";
     }
     now+=.7;await keeper.Step();
     now+=7;keeper.Nudge();await keeper.Step();
     now+=3;await keeper.Step();
    }
    if(path=="new")Check("恢复后正常使用再断线仍能自动复核",launches>2);
    else if(path=="blocked")Check("断线后防火墙拒绝优先，禁止后台重试",launches==2&&keeper.Plan.LastCode=="Firewall"&&keeper.Plan.Manual);
    else if(path=="another")Check("其他窗口接管时不争抢旧桌面",launches==2&&keeper.Plan.LastCode=="replaced");
    else{
     keeper.Woke();await keeper.Step();now+=5;await keeper.Step();
     Check("短时间反复断线只自动核对两次 "+path,launches==2&&keeper.Plan.Manual&&keeper.Plan.LastCode=="ShortSession"&&hints==1&&last.Contains("桌面"));
     if(path=="manual"){
      pressed=true;await keeper.Step();
      Check("用户选择立即重试仍然重新开票",launches==3&&state=="connecting");
      shortDrop=false;state="live";await keeper.Step();
      Check("恢复后清除暂停和提示",!keeper.Plan.Active&&last=="");
     }
    }
   }
  }

  static async Task RecoveryEdges(){
   foreach(string path in new[]{"note","unknown","taken","delayed","stalled","pause","halt","denied","flap"}){
    double t=0;var day=DateTimeOffset.UtcNow;
    string surface="lost";bool replaced=false,broken=false,blocked=false;
    int opened=0,restored=0;
    Func<object,Task<Dictionary<string,object>>> send=q=>{
     var row=Bridge.Read(Bridge.Json(q));
     if((string)row["op"]=="view"){
      if(path=="note"&&!broken&&t>=2&&row.ContainsKey("note")){broken=true;throw new IOException();}
      return Task.FromResult(Bridge.Read(Bridge.Json(new{ok=true,data=new{state=surface,retry=false,replaced=replaced}})));
     }
     opened++;
     if(path=="unknown")throw new IOException();
     if(path=="denied"||path=="flap")return Task.FromResult(Bridge.Read(Bridge.Json(new{ok=false,code=path=="denied"?"Access":"Busy"})));
     surface="connecting";return Task.FromResult(Bridge.Read(Bridge.Json(new{ok=true})));
    };
    var k=new SessionKeeper(send,()=>new[]{"","",blocked?"manual-check-required":"healthy",day.AddSeconds(3).ToString("o")},
     ()=>t,()=>day.AddSeconds(t),()=>{restored++;return Task.FromResult(0);},(a,b)=>{});
    k.Admitted("home","auto");
    for(int i=0;i<260;i++,t++){
     if(path=="taken"&&i==1)replaced=true;
     if(path=="halt"&&i==1)k.Halt();
     if(path=="note"&&opened>0)surface="live";
     if(path=="pause"&&i==3){surface="live";blocked=true;}
     if(path=="pause"&&opened>1){surface="live";blocked=false;}
     if(path=="delayed"&&i==55)surface="live";
     if(i>3&&(path=="flap"||path=="denied"||path=="unknown"))k.Nudge();
     try{await k.Step();}catch(IOException){}
    }
    switch(path){
     case "note":Check("提示通道短暂异常不会吞掉下一次重连",broken&&opened==1&&restored==1&&!k.Plan.Active);break;
     case "unknown":Check("正式请求结果不明时停止并给出手动恢复入口",opened==1&&k.Plan.Manual&&!k.Opening&&restored==0);break;
     case "taken":Check("等待重连期间被其他窗口接管，不抢回会话",opened==0&&k.Plan.Manual&&k.Plan.LastCode=="replaced");break;
     case "delayed":Check("画面慢到也只打开一次",opened==1&&restored==1&&!k.Plan.Active);break;
     case "stalled":Check("画面长期没有就绪时有明确恢复入口",k.Plan.Manual&&!k.Opening&&restored==0&&opened==1);break;
     case "pause":Check("刚放行又有新的断网记录时重新完整检查",opened==2&&restored==1&&!k.Plan.Active);break;
     case "halt":Check("关机开始后不再重连",opened==0);break;
     case "denied":Check("无权限时网络事件不会引发反复授权",opened==1&&k.Plan.Manual);break;
     case "flap":Check("连续网络变化不会把重试预算无限重置",opened<=6&&k.Plan.Manual);break;
    }
   }
  }

  // ---- real control, invisible desktop, no VM ----
  static T Field<T>(object target,string name){return (T)target.GetType().GetField(name,BindingFlags.Instance|BindingFlags.NonPublic).GetValue(target);}
  static string State(object extra=null){
   var q=Bridge.Read(Bridge.Json(extra??new{op="view"}));
   return (string)Bridge.Read(Bridge.Json(SessionWindow.View(q)))["state"];
  }
  static bool Until(int ms,Func<bool> test){
   var t=Stopwatch.StartNew();
   while(t.ElapsedMilliseconds<ms){if(test())return true;Thread.Sleep(40);}
   return test();
  }
  internal static void Shot(Form w,string name){
   w.Invoke((Action)(()=>{
    using(var b=new Bitmap(w.Width,w.Height)){
     using(var g=Graphics.FromImage(b)){IntPtr dc=g.GetHdc();try{PrintWindow(w.Handle,dc,2);}finally{g.ReleaseHdc(dc);}}
     // PrintWindow on a form omits its owned title buttons. Capture only this fixture's controls.
     foreach(var title in w.OwnedForms.OfType<TitleButton>().Where(t=>t.Visible)){
      using(var image=new Bitmap(title.Width,title.Height)){
       using(var g=Graphics.FromImage(image)){IntPtr dc=g.GetHdc();try{PrintWindow(title.Handle,dc,2);}finally{g.ReleaseHdc(dc);}}
       using(var g=Graphics.FromImage(b))g.DrawImageUnscaled(image,title.Left-w.Left,title.Top-w.Top);
      }
     }
     b.Save(Path.Combine(Files.Root,"tmp",name+".png"),ImageFormat.Png);
    }
   }));
  }
  [StructLayout(LayoutKind.Sequential)] struct Box{public int L,T,R,B;}
  [DllImport("user32.dll")] static extern IntPtr SendMessage(IntPtr window,int message,IntPtr a,ref Box b);
  [DllImport("user32.dll")] static extern IntPtr GetWindowDpiAwarenessContext(IntPtr window);
  [DllImport("user32.dll")] static extern bool AreDpiAwarenessContextsEqual(IntPtr a,IntPtr b);
  // The message Windows sends when a window comes to a screen with another scale. The screen itself stays as it is.
  static void Scales(SessionWindow w){
   Check("窗口自己跟随每块屏幕的缩放",(bool)w.Invoke((Func<bool>)(()=>AreDpiAwarenessContextsEqual(GetWindowDpiAwarenessContext(w.Handle),(IntPtr)(-4))||AreDpiAwarenessContextsEqual(GetWindowDpiAwarenessContext(w.Handle),(IntPtr)(-3)))));
   Rectangle before=Rectangle.Empty;float words=0;double first=Field<double>(w,"ui");
   w.Invoke((Action)(()=>{before=w.Bounds;words=Field<Label>(w,"coverTitle").Font.Size;}));
   foreach(int percent in new[]{150,200,100}){
    int dpi=96*percent/100;var box=new Box{L=20,T=10,R=20+980*percent/100,B=10+640*percent/100};
    bool size=false,text=false,inside=false,least=false;
    w.Invoke((Action)(()=>{
     SendMessage(w.Handle,0x2E0,(IntPtr)(dpi|dpi<<16),ref box);
     var dest=Screen.FromRectangle(Rectangle.FromLTRB(box.L,box.T,box.R,box.B)).WorkingArea;
     int width=box.R-box.L,height=box.B-box.T;
     size=Math.Abs(w.Width-Math.Min(width,dest.Width))<4&&w.Height==Math.Min(height,dest.Height)
       &&w.Left==(width>dest.Width?dest.Left:box.L)&&w.Top==(height>dest.Height?dest.Top:box.T);
     Console.WriteLine("DPI "+percent+" window="+w.Bounds+" workspace="+dest+" requested="+width+"x"+height);
     var title=Field<Label>(w,"coverTitle");text=Math.Abs(title.Font.Size-words*dpi/96/first)<.1&&Field<double>(w,"ui")==percent/100.0;
     var area=Screen.FromHandle(w.Handle).WorkingArea;least=w.MinimumSize.Width<area.Width&&w.MinimumSize.Height<area.Height;
     inside=true;
     foreach(var label in new[]{title,Field<Label>(w,"coverText")}){
      var need=TextRenderer.MeasureText(label.Text,label.Font,new Size(label.Width,0),TextFormatFlags.WordBreak);
      if(need.Height>label.Height+2){inside=false;Console.WriteLine("INFO cut at "+percent+": "+label.Text+" "+need+" in "+label.Size);}
     }
     var b=Field<Button>(w,"coverRetry");if(!w.ClientRectangle.Contains(b.Bounds)||TextRenderer.MeasureText(b.Text,b.Font).Width>b.Width-8)inside=false;
    }));
    Check("缩放变成 "+percent+"% 时，窗口跟随系统建议尺寸且不大于可用屏幕",size&&least);
    Check("缩放变成 "+percent+"% 时，文字和按钮一起变化，没有裁切",text&&inside);
    Thread.Sleep(120);Shot(w,"scale-"+percent);
   }
   w.Invoke((Action)(()=>{var box=new Box{L=before.Left,T=before.Top,R=before.Right,B=before.Bottom};int dpi=(int)Math.Round(first*96);SendMessage(w.Handle,0x2E0,(IntPtr)(dpi|dpi<<16),ref box);}));
  }
  static void Real(){
   Application.EnableVisualStyles();
   var id=Guid.NewGuid();
   Register(id);
   Check("没有窗口时如实返回",State()=="none");
   SessionWindow.Open(id,"1366x768",true);
   var w=(SessionWindow)typeof(SessionWindow).GetField("current",BindingFlags.Static|BindingFlags.NonPublic).GetValue(null);
   Check("窗口可以自由拉伸和最大化",w.FormBorderStyle==FormBorderStyle.Sizable&&w.MaximizeBox);
   Check("连不上时转入恢复界面，窗口不会消失",Until(40000,()=>State()=="lost"));
   Thread.Sleep(200);
   State(new{op="view",note="没有找到 VPN 网卡，请打开 VPN 的 TUN 模式。15 秒后自动重试。",again=true});
   Thread.Sleep(250);
   Check("恢复界面显示原因",Field<Label>(w,"coverText").Text.Contains("VPN"));
   Check("恢复界面可点重试",Field<Button>(w,"coverRetry").Enabled);
   Shot(w,"lost-large");
   w.Invoke((Action)(()=>Field<Button>(w,"coverRetry").PerformClick()));
   var q=Bridge.Read(Bridge.Json(new{op="view",poll=true}));
   var first=Bridge.Read(Bridge.Json(SessionWindow.View(q)));var second=Bridge.Read(Bridge.Json(SessionWindow.View(q)));
   Check("一次点击只请求一次重试",true.Equals(first["retry"])&&false.Equals(second["retry"]));
   State(new{op="view",act="show"});
   w.Invoke((Action)(()=>{}));
   Check("回到原窗口只展示状态，不替用户点击重试",false.Equals(Bridge.Read(Bridge.Json(SessionWindow.View(q)))["retry"]));
   foreach(var side in new object[]{new{op="view",act="tray"},new{op="view",note="线路未通过",again=false},new{op="view"}}){
    State(new{op="view",note="可重新校验",again=true});
    bool clicked=false;
    w.Invoke((Action)(()=>{var retry=Field<Button>(w,"coverRetry");clicked=retry.Enabled;retry.PerformClick();}));
    var other=Bridge.Read(Bridge.Json(SessionWindow.View(Bridge.Read(Bridge.Json(side)))));
    var once=Bridge.Read(Bridge.Json(SessionWindow.View(q)));
    var twice=Bridge.Read(Bridge.Json(SessionWindow.View(q)));
    string tag=Bridge.Read(Bridge.Json(side)).ContainsKey("act")?"托盘动作":Bridge.Read(Bridge.Json(side)).ContainsKey("note")?"更新提示":"启动页读状态";
    Check(tag+"不会抢走用户的重试，控制器仅收到一次",clicked&&false.Equals(other["retry"])&&true.Equals(once["retry"])&&false.Equals(twice["retry"]));
   }
   SessionWindow.Progress("Probing");Thread.Sleep(200);
   Check("检查过程有进度说明",Field<Label>(w,"coverText").Text.Contains("固定 IP"));
   IntPtr handle=IntPtr.Zero;w.Invoke((Action)(()=>handle=w.Handle));
   SessionWindow.Open(id,"1366x768",true);
   IntPtr again=IntPtr.Zero;w.Invoke((Action)(()=>again=w.Handle));
   Check("放行后在原窗口内重新连接",handle==again&&!w.IsDisposed);
   Check("再次连不上时仍停在恢复界面",Until(40000,()=>State()=="lost"));
   w.Invoke((Action)(()=>w.Size=new Size(1000,700)));
   Thread.Sleep(200);Shot(w,"lost-small");
   var button=Field<Button>(w,"coverRetry");Rectangle place=Rectangle.Empty,area=Rectangle.Empty;
   w.Invoke((Action)(()=>{place=button.Bounds;area=w.ClientRectangle;}));
   Check("缩小后按钮仍在窗口内",area.Contains(place));
   Scales(w);
   State(new{op="view",act="woke"});Thread.Sleep(250);
   Check("唤醒后断开的画面只说正在恢复",Field<Label>(w,"coverTitle").Text=="正在恢复 Claude"&&Field<Label>(w,"coverText").Text==SessionKeeper.Waking);
   SessionWindow.Progress("Probing");Thread.Sleep(150);
   Check("唤醒后的核对在后台进行，说明不跳动",Field<Label>(w,"coverText").Text==SessionKeeper.Waking);
   Shot(w,"lost-waking");
   bool refused=false;try{SessionWindow.Open(Guid.NewGuid(),"1366x768",true);}catch{refused=true;}
   Check("拒绝未登记的虚拟机",refused);
   Console.WriteLine("END");
  }
 }
}
