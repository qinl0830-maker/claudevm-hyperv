using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Runtime.InteropServices;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading.Tasks;
using System.Web.Script.Serialization;
using System.Windows.Forms;

namespace ClaudeVM {
 // What the first setup does just now, as its scripts leave it behind in small files.
 internal sealed class SetupState {
  internal int Step;internal string Word="",Text="",Detail="";internal double Part=-1;
 }

 // One run of the setup scripts. They have no window of their own any more. This only reads what they write and can ask them to stop.
 // Everything that needs the rights of an administrator stays in the scripts.
 internal sealed class SetupRun : IDisposable {
  readonly Func<bool> over;readonly Func<int> code;readonly IDisposable held;
  internal readonly DateTime Began;
  SetupState last=new SetupState();
  internal static Func<IntPtr,string,SetupRun> Begin=Start;
  internal static Func<SetupRun> Current=Going;
  internal SetupRun(Func<bool> over,Func<int> code,DateTime began,IDisposable held=null){this.over=over;this.code=code;Began=began;this.held=held;}
  internal bool Over{get{return over();}}
  internal int Code{get{return code();}}
  public void Dispose(){if(held!=null)held.Dispose();}

  static string Place(string part){string file=Path.Combine(Files.Root,part);Files.Local(file);return file;}
  // The end of a file, while somebody else may be writing it.
  static string Read(string part,int limit){
   try{
    using(var s=new FileStream(Place(part),FileMode.Open,FileAccess.Read,FileShare.ReadWrite|FileShare.Delete)){
     long skip=Math.Max(0,s.Length-limit);s.Position=skip;
     var raw=new byte[(int)Math.Min(limit,s.Length-skip)];int have=0,got;
     while(have<raw.Length&&(got=s.Read(raw,have,raw.Length-have))>0)have+=got;
     string text=new UTF8Encoding(false).GetString(raw,0,have).TrimStart('\uFEFF');
     return skip==0?text:text.Substring(text.IndexOf('\n')+1);
    }
   }catch(IOException){return "";}catch(UnauthorizedAccessException){return "";}
  }
  static void Clear(params string[] parts){foreach(string part in parts)try{File.Delete(Place(part));}catch(IOException){}catch(UnauthorizedAccessException){}}
  static SetupRun Of(Process p){
   var handle=p.Handle; // without it the exit code of a process that somebody else started is lost
   return new SetupRun(()=>p.HasExited,()=>p.ExitCode,p.StartTime,p);
  }
  static SetupRun Start(IntPtr window,string answer){
   Clear(@"state\setup.step",@"state\setup.progress",@"state\setup.stop");
   return Of(Process.Start(FirstUse.Setup(window,answer)));
  }
  // A setup that went on after its window was closed. The mark has the number and the birth of the process, so a stranger never counts.
  static SetupRun Going(){
   var row=Read(@"state\setup.run",128).Trim().Split(' ');int id;long born;
   if(row.Length!=2||!int.TryParse(row[0],out id)||!long.TryParse(row[1],out born))return null;
   Process p=null;
   try{
    p=Process.GetProcessById(id);
    if(p.ProcessName.Equals("powershell",StringComparison.OrdinalIgnoreCase)&&p.StartTime.ToUniversalTime().Ticks==born&&!p.HasExited)return Of(p);
   }catch(ArgumentException){}catch(InvalidOperationException){}catch(System.ComponentModel.Win32Exception){}
   if(p!=null)p.Dispose();return null;
  }
  internal void Stop(){try{File.WriteAllText(Place(@"state\setup.stop"),"1");}catch(IOException){}catch(UnauthorizedAccessException){}}
  internal SetupState Look(){
   string word=Read(@"state\setup.step",64).Trim();
   if(word!="work")return last=new SetupState{Word=word,Text=FirstUse.Say(word)};
   if(last.Word!="work")last=new SetupState{Word=word,Text="已经得到同意，正在核对环境。"};
   try{
    var row=new JavaScriptSerializer().Deserialize<Dictionary<string,object>>(Read(@"state\setup.progress",8192));
    if(row!=null)last=new SetupState{Word=word,Step=Math.Max(0,Math.Min(SetupPage.Steps.Length-1,Convert.ToInt32(row["step"]))),Text=(string)row["text"],Detail=(string)row["detail"],
     Part=Math.Min(1,Convert.ToDouble(row["part"],CultureInfo.InvariantCulture))};
   }catch(Exception){/* Half written: what was seen before still stands. */}
   return last;
  }
  // Why the last run ended. The scripts put the date in front of it.
  internal static string Problem(){return Regex.Replace(Read(@"logs\setup-status.txt",8192).Trim(),@"\A\d{4}-\d\d-\d\dT[0-9:]{8}\s+","");}
  internal static string Log(int lines){
   var all=Read(@"logs\deployment-progress.log",65536).Replace("\r","").TrimEnd('\n').Split('\n');
   return String.Join("\r\n",all.Skip(Math.Max(0,all.Length-lines)));
  }
 }

 // Plain words for whatever ended the setup, and what to do about it. The first line that fits counts.
 internal sealed class SetupFault {
  internal string Title,Reason,Advice,Said;internal bool Line;
  // pattern, title, reason, advice, "line" when changing the line is what usually helps
  static readonly string[][] Known={
   new[]{@"^denied$","需要你同意一次","Windows 的权限提示没有得到同意。","没有同意之前，什么都不会安装，也不会联网。\n点「重试」以后，请在 Windows 的提示里点「是」。",""},
   new[]{@"^later$","还没有准备完","随时可以接着来，已经装好的部分都会保留。","点「重试」接着装，或者关掉这个窗口，以后双击图标再继续。",""},
   new[]{@"^blocked$","安装没有启动","安装程序没有启动，可能被安全软件拦住了。","请看看安全软件的提示，允许以后再试一次。",""},
   new[]{@"^setup-stopped$","已经停下","是你要求停下的，网络也已经断开。","已经装好的部分都还在，点「重试当前步骤」会接着装。",""},
   new[]{@"(IPv4|exit) differs from selected profile","","实际出口和填写的固定 IP 不一致。","请核对服务商给你的固定公网 IPv4，填错了就修改线路。\n服务商刚刚换过节点时，可以先重试一次。","line"},
   new[]{@"wizard-vpn-unavailable","","没有检测到 VPN 连接。","请先连接 VPN，确认已经开启 TUN（虚拟网卡），并且代理服务器的地址走 VPN，再重试。",""},
   new[]{@"^Selected profile changed$","","启动时选择的线路已更改。","请确认当前线路，再重新检查。",""},
   new[]{@"^Workstation private link not ready$","","虚拟机的内部连接尚未就绪。","请稍等片刻再重试。",""},
   new[]{@"uplink ACL|firewall not loaded|wizard-relay-(firewall|rule)","","防火墙或网络规则和预期不一样，所以没有放行网络。","请确认 Windows 防火墙的三个配置都开着，安全软件没有改动 ClaudeVM 的规则，再重试。",""},
   new[]{@"Invalid (selected profile|profile selection|network profile)|Unsupported route profile|wizard-fields|部署线路无效|本人的网络线路","","保存的线路资料读不出来。","请点「修改线路」，重新填写一次。","line"},
   new[]{@"wizard-relay-|relay exited","","线路程序没有启动。","可能被安全软件拦住了。请看看它的提示，允许以后再重试。",""},
   new[]{@"Existing switch name conflict","","电脑里已经有同名的虚拟网络。","可能是另一套 ClaudeVM，或者以前删除时留下的。不会改动它。\n确认不再需要时，请在 Hyper-V 管理器的「虚拟交换机管理器」里删除 CVM-Claude 开头的两个，再重试。",""},
     new[]{@"WinNAT conflict|New subnet overlaps","","电脑上已有的虚拟网络占用了 ClaudeVM 的网段。","ClaudeVM 要用 172.29.251.x 和 172.29.252.x，占用者的名称写在详细日志里，不会自动改动它。\n可能是 Docker、其他虚拟机或 VPN。请先关掉或改掉那一个，再重试。",""},
   new[]{@"Existing VM name conflict","","电脑里已经有同名的虚拟机。","可能是另一套 ClaudeVM，请打开原来的那一套。不会改动已有的虚拟机。",""},
   new[]{@"0x80070070|not enough (disk )?space|(磁盘)?空间不足|There is not enough space","","磁盘空间不够。","请在安装 ClaudeVM 的磁盘上腾出空间，再重试。",""},
   new[]{@"0x8007000E|0x800705AA|not enough memory|内存不足|内存资源不足|could not allocate","","内存不够，虚拟机没有启动。","两台虚拟机启动需要约 2.5 GB 空闲内存。请关掉一些占内存的程序，再重试。",""},
   new[]{@"hypervisor is not running|hypervisor is not present|虚拟机监控程序|0xC0351000","","处理器的虚拟化没有打开。","请在电脑的 BIOS 设置里打开虚拟化（Intel VT-x 或 AMD-V），重启后再重试。",""},
   new[]{@"需要 Hyper-V|Hyper-V 虚拟机管理服务","","Windows 的 Hyper-V 还不能用。","请在「启用或关闭 Windows 功能」里打开 Hyper-V，重启电脑后再重试。Windows 家庭版没有这个功能。",""},
   new[]{@"需要 64 位","","这台电脑的 Windows 不是 64 位。","ClaudeVM 需要 64 位的 Windows 10 或 11。",""},
   new[]{@"Media integrity|Media manifest|desktop-package-missing|缺少部署文件|安装文件的版本不一致|media verification|readback|DVD (integrity|checksum)|Python 运行环境|VHDX verification","","安装文件不完整，或者被改动过。","可能是安全软件删了文件，或者磁盘有问题。请重新运行安装程序，装到一个新的空文件夹。",""},
   new[]{@"同一 Windows 账户|elevated Windows PowerShell","","同意权限的是另一个 Windows 账户。","请用现在登录的这个账户点「是」。它不是管理员时，需要先把它设为管理员。",""},
   new[]{@"operation\.lock|deployment\.lock|lock-busy|另一个 ClaudeVM 窗口","","另一个 ClaudeVM 窗口正在操作。","请等它做完，或者关掉它，再重试。",""},
   new[]{@"登录密码还没有设好|login-|password configuration","","虚拟机的登录密码还没有设好。","点「重试当前步骤」会从这一步继续。",""},
   new[]{@"没有按时关机|请先安全关闭|vm-state|not powered off|must be (Off|fully shut down)|state (changed|unsupported)","","虚拟机没有按时关机。","请等一两分钟，再重试。",""},
   new[]{@"WS \S+ failed at|WS installer timeout","","桌面或 Claude 没有装完，多半是下载中断。","已经下载的内容都还在，点「重试当前步骤」会接着装。",""},
   new[]{@"Gate denied|Gate:|HTTPS exit observation|DNS (Unbound|system resolver)|forwarding (lease|guard)|mihomo|unbound","","线路暂时没有通过校验。","可能是网络或代理节点一时不稳定，过一会儿重试就好。\n一直不通过时，再检查代理的账号、密码和服务器地址。","line"},
   new[]{@"bootstrap failed|ws-off|COM1|桌面会话更新超时|HvSocket|Guest operation failed","","虚拟机启动得太慢，或者没有回应。","请关掉占用处理器和磁盘的程序，再重试。已经建好的部分会保留。",""},
   new[]{@"volume|exchange|exFAT|mount|missing-disk|detach|challenge hash|file hash","","传文件用的虚拟磁盘没有准备好。","请重试一次。还是不行时，重启电脑后再继续。",""},
   new[]{@"identity|isolation|topology|regist|seed mismatch|unrecognized|unexpected|unknown|unsafe|incomplete|inconsistent|登记|旧部署|未知的|数量异常|部署入口|未确认部署完成|project root|migration|Mint disk|Redirected|Previous WS|WS (disk|boot|firmware|storage)|deployment context|Workstation (state|must)|no verified gateway","","虚拟机和当时登记的不一样。","可能有人改过虚拟机，或者移动过安装文件夹。为了安全，不会自动改动它们。\n请点「复制诊断信息」，发给帮你的人。",""}};
  static bool Fits(string[] row,string said){return Regex.IsMatch(said,row[0],RegexOptions.IgnoreCase|RegexOptions.CultureInvariant);}
  internal static bool Usual(string said){return Known.Any(row=>Fits(row,said));}
  internal static SetupFault Explain(string said,int step=-1){
   said=(said??"").Trim();
   var row=Known.FirstOrDefault(x=>Fits(x,said))??new[]{"","","安装没有完成。","已经装好的部分会保留，可以先重试一次。\n再次停在同一个地方时，请点「复制诊断信息」，发给帮你的人。",""};
   return new SetupFault{Said=said,Reason=row[2],Advice=row[3],Line=row[4]=="line",
    Title=row[1].Length!=0?row[1]:step<0?"没有装完":"停在「"+SetupPage.Steps[step]+"」"};
  }
  // For somebody who helps. No folder of this computer, no account name and no public address leaves with it.
  internal string Report(int step,string log){
   string version="";try{version=File.ReadAllText(Path.Combine(Files.Root,@"app\version.txt")).Trim();}catch(IOException){}catch(UnauthorizedAccessException){}
   return Mask("ClaudeVM "+version+" 首次部署\r\n时间："+DateTime.Now.ToString("yyyy-MM-dd HH:mm",CultureInfo.InvariantCulture)+"\r\nWindows："+Environment.OSVersion.Version+"\r\n步骤："+
    (step<0?"还没有开始":SetupPage.Steps[step])+"\r\n说明："+Reason+"\r\n原文："+Said+"\r\n\r\n最近的日志：\r\n"+log);
  }
  internal static string Mask(string text){
   text=Regex.Replace(text,Regex.Escape(Path.GetDirectoryName(Files.Root)),"<安装目录>",RegexOptions.IgnoreCase);
   if(Environment.UserName.Length>1)text=Regex.Replace(text,@"(?<![\w-])"+Regex.Escape(Environment.UserName)+@"(?![\w-])","<用户>",RegexOptions.IgnoreCase);
   text=Regex.Replace(text,@"S-1-5-21(-\d+)+","<账户>");
   // Only the addresses of the private network between the machines are the same everywhere.
   return Regex.Replace(text,@"(?<![\d.])(?!172\.29\.25[12]\.|0\.0\.0\.0|127\.)\d{1,3}(\.\d{1,3}){3}(?![\d.])","x.x.x.x");
  }
 }

 // The only window of the first setup: which step, how far, what is going on, how long already, and what helps when it stops.
 internal sealed class SetupPage : Panel {
  [DllImport("user32.dll")] static extern bool ReleaseCapture();
  [DllImport("user32.dll")] static extern IntPtr SendMessageW(IntPtr window,int message,IntPtr a,IntPtr b);
  [StructLayout(LayoutKind.Sequential)] struct Flash{internal int Size;internal IntPtr Window;internal uint How,Count,Pace;}
  [DllImport("user32.dll")] static extern bool FlashWindowEx(ref Flash what);
  internal static readonly string[] Steps={"核对环境","准备网关","校验固定出口","准备安全工作机","安装桌面与 Claude","完成启动"};
  // Where each step begins on the bar. Almost all of the time goes into the packages.
  static readonly double[] Marks={0,.05,.14,.22,.32,.93,1};
  internal const int Wide=720,High=420,LogHigh=200;
  internal static int Pace=400;
  internal static Action<string> Copy=text=>Clipboard.SetText(text);
  readonly double ui;readonly bool dark;
  readonly Color ink,soft,accent,line,good;
  readonly Label brand=new Label(),spent=new Label(),heading=new Label(),words=new Label(),detail=new Label(),foot=new Label(),close=new Label(),small=new Label(),more=new Label();
  readonly TextBox log=new TextBox();
  readonly List<Button> answers=new List<Button>();
  readonly Timer clock=new Timer{Interval=60};
  readonly Stopwatch silent=new Stopwatch();
  int reached=-1;double done,part=-1;bool failed,asking,stopping;
  SetupRun following;TaskCompletionSource<string> chosen;string shown="";
  internal bool Working{get{return following!=null;}}
  internal bool Settled{get;private set;}
  internal string Heading{get{return heading.Text;}}
  internal string Words{get{return words.Text;}}
  internal string Detail{get{return detail.Text;}}
  internal string Spent{get{return spent.Text;}}
  internal double Done{get{return done;}}
  internal int Reached{get{return reached;}}
  internal IList<Button> Answers{get{return answers;}}
  internal bool LogOpen{get{return log.Visible;}}
  internal string LogText{get{return log.Text;}}

  internal SetupPage(double scale,bool night){
   ui=scale;dark=night;DoubleBuffered=true;ResizeRedraw=true;
   BackColor=night?Color.FromArgb(38,37,34):Color.FromArgb(250,249,245);
   ink=night?Color.FromArgb(240,236,228):Color.FromArgb(48,45,42);soft=night?Color.FromArgb(165,159,149):Color.FromArgb(118,111,101);
   accent=night?Color.FromArgb(217,119,87):Color.FromArgb(178,79,48);line=night?Color.FromArgb(70,67,62):Color.FromArgb(222,217,208);good=night?Color.FromArgb(190,184,174):Color.FromArgb(96,90,82);
   Put(brand,"正在准备 Claude",new Font("Microsoft YaHei UI",15,FontStyle.Bold),ink,ContentAlignment.MiddleLeft);
   Put(spent,"",new Font("Microsoft YaHei UI",9.5f),soft,ContentAlignment.MiddleRight);
   Put(heading,"",new Font("Microsoft YaHei UI",12.5f,FontStyle.Bold),ink,ContentAlignment.MiddleLeft);
   Put(words,"正在准备…",new Font("Microsoft YaHei UI",10.5f),ink,ContentAlignment.TopLeft);
   Put(detail,"",new Font("Microsoft YaHei UI",9.5f),soft,ContentAlignment.TopLeft);
   Put(foot,"",new Font("Microsoft YaHei UI",9),soft,ContentAlignment.MiddleLeft);
   Put(close,"×",new Font("Segoe UI",13),soft,ContentAlignment.MiddleCenter);Put(small,"—",new Font("Segoe UI",9),soft,ContentAlignment.MiddleCenter);
   Put(more,"",new Font("Microsoft YaHei UI",9.5f),accent,ContentAlignment.MiddleLeft);
   close.Cursor=small.Cursor=more.Cursor=Cursors.Hand;close.AccessibleName="关闭";close.Click+=delegate{Quit();};
   small.AccessibleName="最小化";small.Click+=delegate{Shrink();};
   more.Click+=delegate{Fold(!log.Visible);};
   log.Multiline=log.ReadOnly=true;log.ScrollBars=ScrollBars.Vertical;log.WordWrap=true;log.Visible=false;log.BorderStyle=BorderStyle.FixedSingle;log.TabStop=false;
   log.Font=new Font("Microsoft YaHei UI",9);log.BackColor=night?Color.FromArgb(30,29,27):Color.White;log.ForeColor=ink;Controls.Add(log);
   foreach(Control c in new Control[]{this,brand,heading,words,detail,foot,spent})c.MouseDown+=Drag;
   clock.Tick+=delegate{Advance();};clock.Start();
   Caption(false);Arrange();
  }
  int Px(double value){return (int)Math.Round(value*ui);}
  void Caption(bool open){more.Text=open?"收起详细日志 ▴":"查看详细日志 ▾";}
  void Put(Label label,string text,Font font,Color colour,ContentAlignment align){
   label.Text=text;label.Font=font;label.ForeColor=colour;label.TextAlign=align;label.BackColor=Color.Transparent;label.UseMnemonic=false;Controls.Add(label);
  }
  void Drag(object sender,MouseEventArgs e){
   var form=FindForm();
   if(e.Button==MouseButtons.Left&&form!=null){ReleaseCapture();SendMessageW(form.Handle,0xA1,(IntPtr)2,IntPtr.Zero);}
  }
  void Shrink(){var form=FindForm();if(form!=null)form.WindowState=FormWindowState.Minimized;}
  // Somebody is needed. The button in the task bar blinks until the window is in front again.
  void Call(){
   var form=FindForm();if(form==null||Form.ActiveForm==form)return;
   var what=new Flash{Window=form.Handle,How=15,Count=UInt32.MaxValue};what.Size=Marshal.SizeOf(what);FlashWindowEx(ref what);
  }
  internal void Fold(bool open){
   log.Visible=open;Caption(open);var form=FindForm();
   if(form!=null){
    int high=Px(open?High+LogHigh:High);var area=Screen.FromControl(form).WorkingArea;
    form.ClientSize=new Size(form.ClientSize.Width,high);
    if(form.Bottom>area.Bottom)form.Top=Math.Max(area.Top,area.Bottom-form.Height);
   }
   if(open)Tail(true);
   Arrange();
  }
  void Tail(bool always){
   if(!log.Visible)return;
   string now=SetupRun.Log(200);
   if(!always&&now==shown)return;
   shown=now;log.Text=now;log.SelectionStart=log.TextLength;log.ScrollToCaret();
  }
  // The whole way, from the first question of rights to the end or to an answer that ends it. 0: done, 4: later.
  internal async Task<int> Go(SetupRun run){
   string answer="";
   for(;;){
    string fault=null;int code=1;
    if(run==null){
     try{Entry.Yield();run=SetupRun.Begin(FindForm().Handle,answer);}catch(Exception){fault="blocked";}
    }
    if(fault==null){
     try{code=await Follow(run);}finally{run.Dispose();run=null;}
     if(IsDisposed){Settled=true;return 4;}
     if(code==0){Settled=true;return 0;}
     fault=code==2?"later":code==4?"denied":SetupRun.Problem();
    }
    answer=await Offer(SetupFault.Explain(fault,code==1?reached:-1));
    if(IsDisposed||answer.Length==0){Settled=true;return 4;}
   }
  }
  async Task<int> Follow(SetupRun run){
   following=run;failed=asking=stopping=false;reached=0;done=0;part=-1;Buttons();silent.Reset();
   while(!run.Over){
    var now=run.Look();if(!asking)Tell(now);
    // Another window opens now, and only the program in front may pass its place on.
    if(now.Word!="work"&&Form.ActiveForm==FindForm())Entry.Yield();
    if(now.Word!="uac")silent.Reset();else if(!silent.IsRunning)silent.Restart();else if(silent.Elapsed.TotalSeconds>15){Call();silent.Restart();}
    Time(run.Began);Tail(false);
    await Task.Delay(Pace);
    if(IsDisposed)return -1;
   }
   following=null;asking=false;Tail(false);return run.Code;
  }
  void Tell(SetupState now){
   if(IsDisposed)return;
   // A line that has to be checked again is part of the step that needs it. Steps never run backwards.
   if(now.Word=="work"&&now.Step>reached)reached=now.Step;
   bool here=now.Word=="work"&&now.Step==reached;part=here?now.Part:-1;
   string title=now.Word=="work"?Steps[Math.Max(0,reached)]:"等你操作",text=now.Text,small=now.Detail,
    end=now.Word=="work"?"安装期间可以正常使用电脑，请保持网络连接。":"";
   if(stopping){title="正在停下";text="做完手上这一步就停，可能要等几分钟。";small="已经装好的部分会保留。";end="";}
   if(heading.Text!=title)heading.Text=title;if(words.Text!=text)words.Text=text;if(detail.Text!=small)detail.Text=small;if(foot.Text!=end)foot.Text=end;
   if(here&&part>=0)done=Math.Max(done,Marks[reached]+(Marks[reached+1]-Marks[reached])*part);
   Invalidate();
  }
  void Time(DateTime began){
   var gone=DateTime.Now-began;if(gone<TimeSpan.Zero)gone=TimeSpan.Zero;
   string text="已用 "+(gone.TotalHours>=1?(int)gone.TotalHours+" 小时 ":"")+(gone.TotalMinutes>=1?gone.Minutes+" 分 ":"")+gone.Seconds+" 秒";
   if(spent.Text!=text)spent.Text=text;
  }
  // Without a number from the scripts the bar creeps, so a long step still looks alive, but never reaches the end of the step.
  void Advance(){
   if(following==null||reached<0)return;
   double from=Marks[reached],to=Marks[reached+1];
   if(done<from)done=Math.Min(from,done+.01);
   else if(part<0)done+=Math.Max(0,(from+(to-from)*.8-done)*.0008);
   Invalidate(Track());
  }
  Rectangle Track(){return new Rectangle(Px(252),Px(226),Width-Px(252+34),Math.Max(4,Px(6)));}

  Task<string> Offer(SetupFault fault){
   failed=true;chosen=new TaskCompletionSource<string>();var answer=chosen;int step=reached;
   heading.Text=fault.Title;words.Text=fault.Reason;detail.Text=fault.Advice;foot.Text="";
   bool plain=fault.Said=="denied"||fault.Said=="later"||fault.Said=="blocked";
   Action<string> say=x=>{Settled=x.Length==0;answer.TrySetResult(x);};
   var retry=new KeyValuePair<string,Action>(plain?"重试":"重试当前步骤",()=>say("retry"));
   var change=new KeyValuePair<string,Action>("修改线路",()=>say("change"));
   var copy=new KeyValuePair<string,Action>("复制诊断信息",()=>{
    try{Copy(fault.Report(failed?step:-1,SetupRun.Log(60)));foot.Text="已经复制，不含公网 IP、账号和文件夹位置。";}
    catch(Exception){foot.Text="剪贴板正被别的程序占用，请再点一次。";}
   });
   if(plain)Buttons(retry,new KeyValuePair<string,Action>("以后再说",()=>say("")));
   else if(fault.Line&&fault.Said.Contains("differs from selected profile"))Buttons(change,retry,copy);
   else Buttons(retry,change,copy);
   Invalidate();Call();return answer.Task;
  }
  // The cross, or Alt+F4.
  internal void Quit(){
   // Not at once: the answer closes the window, and the window may just be asking whether it may close.
   if(following==null){if(chosen!=null){Settled=true;var end=chosen;BeginInvoke((Action)(()=>end.TrySetResult("")));}return;}
   if(asking||stopping)return;
   asking=true;heading.Text="安装还没有完成";words.Text="可以先最小化，它会接着装。需要你的时候，任务栏上的图标会闪。";
   detail.Text="停止安装时，会先做完手上这一步，再断开网络。\n已经装好的部分会保留。";foot.Text="";
   Buttons(new KeyValuePair<string,Action>("回到进度",()=>{asking=false;Buttons();}),
    new KeyValuePair<string,Action>("在后台继续",()=>{asking=false;Buttons();Shrink();}),
    new KeyValuePair<string,Action>("停止安装",()=>{if(following!=null)following.Stop();stopping=true;asking=false;Buttons();}));
   Invalidate();
  }
  void Buttons(params KeyValuePair<string,Action>[] choices){
   foreach(var b in answers){Controls.Remove(b);b.Dispose();}
   answers.Clear();
   for(int i=0;i<choices.Length;i++){
    var act=choices[i].Value;bool main=i==0;
    var b=new Button{Text=choices[i].Key,FlatStyle=FlatStyle.Flat,Font=new Font("Microsoft YaHei UI",10),Cursor=Cursors.Hand,TabIndex=i,UseMnemonic=false};
    b.BackColor=main?Color.FromArgb(169,73,45):dark?Color.FromArgb(56,54,50):Color.White;b.ForeColor=main?Color.White:ink;
    b.FlatAppearance.BorderColor=main?b.BackColor:dark?Color.FromArgb(82,79,73):line;
    b.Click+=delegate{act();};answers.Add(b);Controls.Add(b);
   }
   Arrange();
   if(answers.Count>0)answers[0].Select();
  }
  void Arrange(){
   SuspendLayout();
   int left=Px(252),wide=Width-left-Px(34);bool ask=answers.Count!=0;
   brand.SetBounds(Px(31),Px(22),Px(360),Px(34));spent.SetBounds(Width-Px(34+230),Px(46),Px(230),Px(26));close.SetBounds(Width-Px(44),Px(8),Px(34),Px(30));small.SetBounds(Width-Px(78),Px(8),Px(34),Px(30));
   heading.SetBounds(left,Px(84),wide,Px(30));words.SetBounds(left,Px(120),wide,Px(ask?56:96));
   detail.SetBounds(left,ask?Px(180):Px(242),wide,Px(ask?110:60));detail.ForeColor=ask?ink:soft;
   foot.SetBounds(left,Px(ask?296:316),wide,Px(26));more.SetBounds(Px(34),Px(364),Px(150),Px(28));
   int x=left;
   foreach(var b in answers){int w=Math.Max(Px(92),TextRenderer.MeasureText(b.Text,b.Font).Width+Px(28));b.SetBounds(x,Px(358),w,Px(38));x+=w+Px(10);}
   log.SetBounds(Px(34),Px(High),Width-Px(68),Px(LogHigh-24));
   ResumeLayout();Invalidate();
  }
  protected override void OnSizeChanged(EventArgs e){base.OnSizeChanged(e);if(more.Parent!=null)Arrange();}
  protected override void OnPaint(PaintEventArgs e){
   base.OnPaint(e);var g=e.Graphics;g.SmoothingMode=SmoothingMode.AntiAlias;
   using(var edge=new Pen(line)){g.DrawRectangle(edge,0,0,Width-1,Height-1);g.DrawLine(edge,Px(226),Px(84),Px(226),Px(330));}
   using(var plain=new Font("Microsoft YaHei UI",10))using(var bold=new Font("Microsoft YaHei UI",10,FontStyle.Bold))for(int i=0;i<Steps.Length;i++){
    int y=Px(98+i*42),r=Px(9);bool past=i<reached,now=i==reached;var spot=new Rectangle(Px(36),y-r,2*r,2*r);
    var tone=now?failed?Color.Firebrick:accent:past?good:line;
    if(i<Steps.Length-1)using(var link=new Pen(past?good:line,Math.Max(1,Px(1.5))))g.DrawLine(link,Px(36)+r,y+r+Px(4),Px(36)+r,y+Px(42)-r-Px(4));
    if(now||past)using(var fill=new SolidBrush(tone))g.FillEllipse(fill,spot);else using(var ring=new Pen(tone,Math.Max(1,Px(1.5))))g.DrawEllipse(ring,spot);
    if(past)using(var tick=new Pen(BackColor,Math.Max(1,Px(2))))g.DrawLines(tick,new[]{new Point(Px(36)+r-Px(4),y),new Point(Px(36)+r-Px(1),y+Px(3)),new Point(Px(36)+r+Px(4),y-Px(3))});
    TextRenderer.DrawText(g,Steps[i],now?bold:plain,new Rectangle(Px(64),y-Px(13),Px(156),Px(26)),now||past?ink:soft,TextFormatFlags.VerticalCenter|TextFormatFlags.Left|TextFormatFlags.NoPrefix);
   }
   if(answers.Count!=0)return;
   var bar=Track();
   using(var rest=new SolidBrush(dark?Color.FromArgb(66,63,58):Color.FromArgb(232,228,220)))g.FillRectangle(rest,bar);
   using(var full=new SolidBrush(accent))g.FillRectangle(full,bar.X,bar.Y,(int)(bar.Width*done),bar.Height);
  }
  protected override void Dispose(bool disposing){if(disposing){clock.Dispose();if(chosen!=null)chosen.TrySetResult("");}base.Dispose(disposing);}
 }
}
