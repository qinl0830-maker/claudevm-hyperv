using System;
using System.Collections.Generic;
using System.Drawing;
using System.Globalization;
using System.Linq;
using System.Runtime.InteropServices;
using System.Text.RegularExpressions;

namespace ClaudeVM {
 // Decides when to repeat the complete admission check. It never admits anything itself.
 // Every attempt runs the same exit, DNS, IPv6 and firewall checks as a manual launch.
 internal sealed class RecoveryPlan {
  static readonly int[] Delays={2,6,15,30,60,120};
  // An exit or topology that contradicts the saved profile needs a person, not another attempt.
  static readonly string[] Final={"IPv4","IPv6","Firewall","Identity","Profile","Access","Power","WSOff","DesktopConfig","DesktopMedia","replaced","Interrupted","PictureWait","ShortSession"};
  int attempt;
  double due=-1,calm=-1,lastSignal=Double.NegativeInfinity;
  internal bool Active{get;private set;}
  internal bool Manual{get;private set;}
  internal string LastCode{get;private set;}
  internal RecoveryPlan(){LastCode="";}
  internal void Begin(double now,bool urgent=false){
   if(Active&&!urgent)return;
   Active=true;Manual=false;attempt=0;LastCode="";
   due=now+(urgent?0:Delays[0]);
  }
  // A network change or wake-up only brings the next check forward. It never lifts a final refusal.
  internal void Nudge(double now){
   if(!Active||(Manual&&Array.IndexOf(Final,LastCode)>=0))return;
   // Adapter changes arrive in bursts. A burst can bring a pending check
   // forward, but only a fresh event after a quiet gap can renew a spent budget.
   bool fresh=now-lastSignal>=5;lastSignal=now;
   if(!fresh)return;
   if(Manual){Manual=false;attempt=0;}
   if(due<0||due>now+1.5)due=now+1.5;
  }
  // The PC has just woken up, and its VPN needs a moment. For this long the same complete check simply comes again every few
  // seconds, and nobody is asked for anything. Nothing is let through before one of them has passed.
  internal const int Quiet=60;
  internal void Woke(double now,bool waiting){calm=now+Quiet;if(!waiting)Nudge(now);}
  internal bool Calm(double now){return now<calm;}
  internal bool Due(double now){return Active&&!Manual&&due>=0&&now>=due;}
  internal void Started(){due=-1;}
  internal void Failed(double now,string code){
   if(!Active)return;
   LastCode=String.IsNullOrEmpty(code)?"Failed":code;
   // What needs a person still ends it at once. Only another exit may be the VPN on its way back to the right one.
   if(Calm(now)&&(Array.IndexOf(Final,LastCode)<0||LastCode=="IPv4")){due=now+3;return;}
   if(Array.IndexOf(Final,LastCode)>=0){Manual=true;due=-1;return;}
   attempt++;
   if(attempt>=Delays.Length){Manual=true;due=-1;return;}
   due=now+Delays[attempt];
  }
  internal void Succeeded(){Active=Manual=false;attempt=0;due=-1;lastSignal=Double.NegativeInfinity;LastCode="";}
  internal void Hold(string code){Active=Manual=true;due=-1;LastCode=code;}
  internal int Remaining(double now){return due<0?0:Math.Max(0,(int)Math.Ceiling(due-now));}
  internal static string Explain(string code){
   switch(code){
    case "WizardVpn":return "没有找到 VPN 网卡，请打开 VPN 的 TUN 模式";
    case "WizardRelay":return "专用线路没有连上，请检查 VPN 或订阅";
    case "Tunnel":case "Probe":case "Gate":return "线路还没有通";
    case "DNS":return "域名解析还没有通过检查";
    case "IPv4":return "当前出口和你设置的固定 IP 不一致，已保持断网";
    case "IPv6":return "IPv6 没有被正确封锁，已保持断网";
    case "Firewall":return "防火墙规则不符合要求，已保持断网";
    case "Busy":return "另一项操作正在进行";
    case "GatewayCheckSilent":case "Serial":return "网关没有回应";
    case "DesktopCheckSilent":case "WSSerial":return "虚拟机还没有回应";
    case "WSOn":return "虚拟机还开着";
    case "Identity":return "虚拟机身份或网络连接方式有变化，已保持断网";
    case "Power":case "WSOff":return "虚拟机没有运行";
    case "DesktopTransport":return "虚拟机还没有就绪";
    case "Profile":return "线路设置不完整";
    case "ProfileChanged":return "启动时线路已更改";
    case "LinkWait":return "虚拟机的内部连接尚未就绪";
    case "Access":return "Windows 权限不足";
    case "replaced":return "Claude 已在另一个窗口打开";
    case "Interrupted":return "检查结果没有传回，已停止自动重试";
    case "ShortSession":return "远程桌面接通后连续断开，已暂停自动重连";
    case "PictureWait":return "桌面画面还没有就绪，已暂停重连";
    default:return "暂时没有连上";
   }
  }
  internal string Describe(double now){
   string cause=LastCode.Length==0?"":Explain(LastCode)+"。";
   if(Manual&&LastCode=="ShortSession")return cause+"\n请先点「立即重试」。仍未恢复时，保存工作后再安全关机。";
   if(Manual)return cause+(LastCode=="Serial"?"先点「立即重试」。仍未恢复时，保存工作后再安全关机。":"处理后请点「立即重试」。");
   int wait=Remaining(now);
   return cause+(wait>0?wait+" 秒后自动重试。":"正在检查线路和固定 IP…");
  }
 }

 // Why Claude did not open, in the words of the first setup: what happened, what usually causes it, what helps.
 // Remedy is what one more button can do here. It never lifts a check: afterwards the whole start runs again.
 internal sealed class Trouble {
  internal const string Closed="检查通过之前，Claude 会一直保持断网。";
  internal string Heading,Words,Remedy="",Order="";
  static Trouble Say(string heading,string words){return new Trouble{Heading=heading,Words=words};}
  // ws and gw: the states of the two machines, only asked for where they change the answer.
  internal static Trouble Of(string code,string ws="",string gw=""){
   switch(code){
    case "Interrupted":return Say("没有收到操作结果","已停止自动重试，请先到「后台管理」核对状态。");
    case "WizardVpn":return Say("没有找到 VPN 网卡","请打开 VPN 软件，开启 TUN（虚拟网卡）模式，\n确认已经连上，再试一次。");
    case "WizardRelay":return Say("专用线路没有连上","多半是 VPN 没有连上，或者刚换过节点。\n也可能是安全软件拦住了线路程序。\n请检查后再试一次。");
    case "Tunnel":case "Probe":case "Gate":return Say("线路还没有通","多半是 VPN 没有连上、节点不稳定，\n或者线路服务已经到期。\n请先确认 VPN 正常，过一会儿再试。");
    case "DNS":return Say("域名解析没有通过检查","多半是线路刚切换，还不稳定。\n请过一会儿再试，一直不行就换一个 VPN 节点。");
    case "IPv4":return Say("出口和你的固定 IP 不一致","可能是线路换了节点，或者 VPN 走了别的路。\n恢复原来的线路后再试；固定 IP 真的换了，\n请到「后台管理」里修改线路。");
    case "IPv6":return Say("IPv6 没有被正确封锁","这样可能露出真实网络，所以没有打开。\n请再试一次，一直不行时到「后台管理」看诊断。");
    case "Firewall":return Say("防火墙规则和预期不一样","请确认 Windows 防火墙的三个配置都开着，\n安全软件没有改动 ClaudeVM 的规则，再试一次。");
    case "Busy":return Say("另一项操作正在进行","可能是「后台管理」正在检查、传文件或关机。\n等它做完，再试一次。");
    case "Serial":
     if(gw=="Running"&&ws=="Off")return new Trouble{Heading="网关没有回应",Words="暂时没有收到回应。\n可以重启网关并重连，或稍后再试。\n检查固定出口通过后才会打开 Claude。",Remedy="重启网关并重连",Order="gateway-restart"};
     if(gw=="Running"&&ws=="Running")return new Trouble{Heading="网关没有回应",Words="Claude 还在运行，线路尚未通过检查。\n先点「再试一次」，保留当前工作。\n关机可能中断未完成的任务。",Remedy="关机并重新打开",Order="stop"};
     return Say("网关没有回应","它可能还在启动。请过一分钟再试一次。\n一直不行时，到「后台管理」看诊断。");
    case "WSSerial":return Say("虚拟机还没有回应","它可能还在启动。请过一分钟再试一次。\n一直不行时，到「后台管理」安全关机，再打开。");
    case "WSOn":return Say("虚拟机还开着","网关只在虚拟机关着的时候重启。\n请先安全关机，再打开 Claude。");
    case "Identity":return Say("虚拟机和当时登记的不一样","可能有人改过虚拟机，或者改过它的网络连接。\n为了安全不会自动改动，请到「后台管理」看诊断。");
    case "Power":case "WSOff":return Say("虚拟机没有正常启动或关闭","请等一两分钟再试一次。\n一直不行时，重启电脑后再打开。");
    case "DesktopTransport":return Say("虚拟机的桌面还没有就绪","它可能还在启动。请过一分钟再试一次。");
    case "DesktopConfig":return Say("窗口大小不兼容","请在后台管理里选择固定分辨率后再打开。");
    case "DesktopMedia":return Say("安装文件不完整","可能是安全软件删了文件。\n请用安装包更新一次，再打开。");
    case "Profile":return Say("线路设置不完整","请到「后台管理」里重新填写或选择线路。");
    case "ProfileChanged":return Say("启动时线路已更改","请确认当前线路，再重新检查。");
    case "LinkWait":return Say("虚拟机的内部连接尚未就绪","请稍等片刻再重试，软件会重新检查线路。");
    case "Access":return Say("Windows 权限不足","请用安装时的那个 Windows 账户打开，\n并在权限提示里点「是」。");
    default:return Say("Claude 还没有打开","检查没有完成，请先再试一次。\n一直不行时，到「后台管理」看诊断。");
   }
  }
  // The machines did not switch off. Nothing is forced, because the workstation may still be writing.
  internal static Trouble Stopping(string code){
   switch(code){
    case "Busy":return Say("还不能关机","其他操作仍在使用虚拟机，尚未开始关机。\n等检查或文件传输结束，再点「再试一次」。");
    case "Access":return Say("没有关机权限","请用安装时的 Windows 账户打开，\n并在系统询问时允许操作。");
    case "GuestBusy":case "VolumeBusy":case "Detach":return Say("还不能关机","传文件用的虚拟磁盘正在使用。\n请等文件传完，再试一次。");
    case "Power":return Say("虚拟机没有按时关好","它可能还在保存数据，没有强行断电。\n请等一两分钟，再试一次。");
    default:return Say("没有确认关机完成",RecoveryPlan.Explain(code)+"。\n请再试一次，一直不行时到「后台管理」看状态。");
   }
  }
 }

 // The update of Claude inside the workstation, as its own script reports it. Only fixed words are ever shown.
 internal static class ClaudeNews {
  internal static bool Going(string state){return state=="checking"||state=="installing";}
  internal static string Doing(string state,string phase,string target){
   switch(phase){
    case "signed-index":case "candidate-check":case "candidate":return "正在读取官方的更新目录…";
    case "download":return "正在下载 Claude "+target+"…\n经过你的固定出口，快慢取决于线路。";
    case "verify-download":return "正在核对官方签名和文件…";
    case "pre-install":case "install":case "verify-install":case "readback":return "正在安装，请不要关机…";
    default:return state=="installing"?"正在准备更新…":"正在核对线路和官方签名…";
   }
  }
  internal static Trouble Failed(string phase){
   string head="没有更新成功",words="仍在用原来的版本，不影响使用。\n请过一会儿再试。";
   switch(phase){
    case "close-app":head="Claude 还在运行";words="请先在虚拟机里完全退出 Claude，\n终端里开着的 claude 也要关掉，再试一次。";break;
    case "expired":head="检查结果过期了";words="请重新检查一次。";break;
    case "network-check":case "error-dns":case "error-timeout":case "error-connect":case "error-fetch":case "signed-index":case "download":
     head="没有连上官方更新源";words="线路暂时不通，过一会儿再试。\n现在的版本照常能用。";break;
    case "error-signature":case "error-hash":case "error-certificate":case "key-check":case "verify-download":
     head="没有通过官方签名核对";words="所以没有安装。请过一会儿再试。\n现在的版本照常能用。";break;
    case "error-busy":head="虚拟机正在安装别的软件";words="等它做完，再试一次。";break;
    case "error-depends":case "plan":head="这个新版还需要别的组件";words="没有自动安装。请等 ClaudeVM 的新版安装包，\n现在的版本照常能用。";break;
    case "package-check":head="虚拟机里的软件状态不对";words="可能是空间不够，或上次安装没有做完。\n请到「后台管理」看诊断。";break;
    case "interrupted":head="没有收到结果";words="更新可能中断了。请再检查一次。";break;
    case "install":case "verify-install":case "readback":head="安装没有确认完成";words="请再检查一次。Claude 打不开时，\n到「后台管理」看诊断。";break;
   }
   return new Trouble{Heading=head,Words=words};
  }
 }

 // Turns the network watch history into one question: is a new admission required?
 internal static class NetworkNotice {
  internal static bool NeedsCheck(string code,string stamp,DateTimeOffset admitted){
   if(code!="manual-check-required"&&!(code??"").StartsWith("recovery-error ",StringComparison.Ordinal))return false;
   DateTimeOffset at;
   return DateTimeOffset.TryParseExact(stamp,"o",CultureInfo.InvariantCulture,DateTimeStyles.None,out at)&&at>admitted;
  }
 }

 // Window geometry in physical pixels. A stale or off-screen record is ignored.
 internal sealed class WindowPlacement {
  internal Rectangle Bounds;
  internal bool Maximized;
  internal static WindowPlacement Parse(string text,Rectangle[] screens,Size minimum){
   var m=Regex.Match(text??"",@"\A(-?\d{1,5}),(-?\d{1,5}),(\d{3,5}),(\d{3,5}),([01])\s*\z");
   if(!m.Success)return null;
   var r=new Rectangle(Int32.Parse(m.Groups[1].Value),Int32.Parse(m.Groups[2].Value),
      Int32.Parse(m.Groups[3].Value),Int32.Parse(m.Groups[4].Value));
   if(r.Width<minimum.Width||r.Height<minimum.Height)return null;
   foreach(var area in screens){
    var seen=Rectangle.Intersect(area,r);
    // The title bar must stay reachable with the mouse.
    if(seen.Width>=200&&r.Top>=area.Top-8&&r.Top<=area.Bottom-60){
     r.Width=Math.Min(r.Width,area.Width);r.Height=Math.Min(r.Height,area.Height);
     return new WindowPlacement{Bounds=r,Maximized=m.Groups[5].Value=="1"};
    }
   }
   return null;
  }
  internal string Format(){
   return Bounds.X+","+Bounds.Y+","+Bounds.Width+","+Bounds.Height+","+(Maximized?"1":"0");
  }
  // A DPI change can request a window larger than the destination screen.
  // Keep ordinary multi-monitor dragging intact when the suggested size already fits.
  internal static Rectangle OnScale(Rectangle suggested,Rectangle area){
   if(suggested.Width>area.Width){suggested.X=area.Left;suggested.Width=area.Width;}
   if(suggested.Height>area.Height){suggested.Y=area.Top;suggested.Height=area.Height;}
   return suggested;
  }
  internal static Size Default(string mode,Rectangle area,double scale){
   // Follows the screen: nearly all of a small one, comfortable on a large one.
   if(mode=="auto")return new Size((int)Math.Min(area.Width*.94,Math.Max(1400*scale,Math.Min(area.Width*.8,2000*scale))),
                                   (int)Math.Min(area.Height*.94,Math.Max(860*scale,Math.Min(area.Height*.86,1240*scale))));
   int w=1600,h=960;
   if(mode=="1920x1080"){w=1920;h=1080;}else if(mode=="1366x768"){w=1366;h=768;}
   return new Size(Math.Min((int)(w*scale),(int)(area.Width*.94)),Math.Min((int)(h*scale),(int)(area.Height*.94)));
  }
 }

 // Turns the paste helper's fixed status words into one sentence. Unknown words show nothing.
 internal static class PasteNotice {
  internal static string Explain(string record){
   var m=Regex.Match(record??"",@"\A\d\d:\d\d:\d\d (text|mixed-text|web-mixed|files|image) ([a-z-]{2,20}) (focused|background)\s*\z");
   return m.Success&&m.Groups[2].Value!="hotkey-busy"?Say(m.Groups[2].Value):m.Success?
    "Ctrl+V 被另一个程序占用。图片和文件可以直接拖到这里，或从右下角图标添加。":"";
  }
  internal static string Say(string state){
   switch(state){
    case "guest-unfocused":return "没有粘贴。请先点一下 Claude 的输入框，再按 Ctrl+V。";
    case "focus-lost":return "没有粘贴，窗口刚刚切换了。请点一下输入框再试一次。";
    case "changed":return "没有粘贴，剪贴板刚刚换了内容。请再按一次 Ctrl+V。";
    case "unavailable":return "没有粘贴，虚拟机里的粘贴助手没有响应。文字仍可正常粘贴。";
    case "access-denied":case "unreadable":return "没有粘贴，这个文件正被占用或没有读取权限。";
    case "failed":return "没有收到粘贴结果。请先核对输入框里有没有附件，避免重复添加。";
    case "too-many":return "没有粘贴，一次最多 10 个文件。更多文件请放进已授权的项目文件夹。";
    case "too-large":return "没有粘贴，内容合计超过 32 MB。大文件请放进已授权的项目文件夹，Claude 可以直接读取。";
    case "empty":return "没有粘贴，其中有空文件。";
    case "folder":return "文件夹不能作为附件。标准模式下可直接告诉 Claude 文件路径。需要授权时，点「菜单 → 授权文件夹」。";
    case "file-type":return "没有粘贴，程序、脚本和密钥类文件不能作为附件。";
    case "maybe-keys":return "没有粘贴。从文件名看，里面可能记着账号或密码。确实要交给 Claude 的话，请改个文件名再添加。";
    case "file-place":return "没有粘贴，文件在网盘、U 盘或受保护的位置。请先复制到普通文件夹。";
    case "same-name":return "没有粘贴，其中有同名文件，请先改名。";
    case "refused":return "没有粘贴，这个内容没有通过检查。可以保存成文件后再拖进来。";
    default:return "";
   }
  }
 }

 // Text that did not get into the input box, in the order it was typed. Never written to disk or to the clipboard.
 internal sealed class MissedText {
  sealed class Item{internal string Text;internal bool Unsure;internal char Why;internal int Dropped;}
  readonly List<Item> items=new List<Item>();
  bool enter; // Enter was withheld because of these texts
  internal bool EnterHeld{get{return enter;}}
  internal bool Empty{get{return items.Count==0;}}
  static bool Alone(Item i){return "SXE".IndexOf(i.Why)>=0;}
  // An uncertain text is asked about alone. Texts that certainly did not arrive are handled together.
  List<Item> Group(){return items.Count!=0&&(items[0].Unsure||Alone(items[0]))?items.Take(1).ToList():items.TakeWhile(i=>!i.Unsure&&!Alone(i)).ToList();}
  internal void Add(string text,bool unsure,char why,int dropped){
   if(why=='E'){enter=true;if(!Empty)return;}
   else enter=false;
   // Whatever was meant for a password box is not kept and not shown.
   if(why=='S')text="";
   if(items.Count>=200)return;
   items.Add(new Item{Text=text,Unsure=unsure,Why=why,Dropped=dropped});
  }
  internal string Put{get{return Empty||Alone(items[0])?"":items[0].Unsure?"没有，放到光标处":"放到光标处";}}
  internal string Done{get{return Empty||items[0].Why=='S'||items[0].Why=='E'?"知道了":items[0].Unsure?"已经有了":"不要了";}}
  // Never display the draft in a notification. Only a deliberate click can reveal it.
  internal string Preview(){
   if(Put.Length==0)return "";
   var raw=new StringInfo(string.Concat(Group().Select(i=>i.Text)));
   return raw.LengthInTextElements<=40?raw.String:raw.SubstringByTextElements(0,24)+"…"+raw.SubstringByTextElements(raw.LengthInTextElements-12);
  }
  internal string Say(){
   var now=Group();
   if(now.Count==0)return "";
   string rest=enter?"　回车已拦下，未发送。":now.Any(i=>i.Dropped>0)?"　后续按键已拦下。":"";
   switch(now[0].Why){
    case 'E':return "请先确认输入。"+rest;
    case 'S':return "密码框里的文字不会保留。"+rest;
    case 'X':return "不支持的字符未输入。"+rest;
    case 'U':return "请核对是否已输入。"+rest;
    case 'M':return "输入框已切换，文字未输入。"+rest;
    case 'N':return "请点回输入框后再补入。"+rest;
    case 'P':return "文字暂未输入。"+rest;
    default:return "连接中断，文字未输入。"+rest;
   }
  }
  // Returns the text to type once more, or nothing. The group is forgotten either way.
  internal string Take(bool put){
   var now=Group();
   string text=put&&Put.Length!=0?string.Concat(now.Select(i=>i.Text)):null;
   items.RemoveRange(0,now.Count);enter=false;
   return text;
  }
 }

 // The Claude window and the drop layer above it follow the scale of the screen they are on, so their picture is never enlarged
 // by Windows. All other small windows keep the scale Windows was started with. Before Windows 10 1607 nothing changes.
 internal static class EveryScreen {
  [DllImport("user32.dll")] static extern IntPtr SetThreadDpiAwarenessContext(IntPtr context);
  [DllImport("user32.dll")] static extern uint GetDpiForWindow(IntPtr window);
  internal static IntPtr On(){
   try{IntPtr was=SetThreadDpiAwarenessContext((IntPtr)(-4));return was!=IntPtr.Zero?was:SetThreadDpiAwarenessContext((IntPtr)(-3));}
   catch(EntryPointNotFoundException){return IntPtr.Zero;}
  }
  internal static void Back(IntPtr was){if(was!=IntPtr.Zero)SetThreadDpiAwarenessContext(was);}
  internal static double Of(IntPtr window,double otherwise){
   try{uint dpi=GetDpiForWindow(window);return dpi==0?otherwise:Math.Max(1,dpi/96.0);}catch(EntryPointNotFoundException){return otherwise;}
  }
 }

 internal static class DisplayFit {
  // The Windows control rounds the width down to a multiple of four. Both sides must use the same rule.
  internal static Size Remote(Size client){
   return new Size(Math.Max(200,Math.Min(8192,client.Width))&~3,Math.Max(200,Math.Min(8192,client.Height)));
  }
  internal static bool Changed(Size current,Size wanted){
   return Math.Abs(current.Width-wanted.Width)>1||Math.Abs(current.Height-wanted.Height)>1;
  }
  // Text size steps understood by the workstation helper.
  internal static int Scale(double dpi){
   int percent=(int)Math.Round(dpi/96*100),best=100;
   foreach(int step in new[]{100,125,150,175,200,225,250,300})
    if(Math.Abs(step-percent)<Math.Abs(best-percent))best=step;
   return best;
  }
 }
}
