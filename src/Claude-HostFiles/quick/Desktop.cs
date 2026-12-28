using System;
using System.IO;
using System.Linq;
using System.Threading.Tasks;
using System.Collections;
using System.Collections.Generic;
using System.Diagnostics;
using System.Reflection;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Markup;
using System.Windows.Media;
using System.Windows.Threading;
using System.Text.RegularExpressions;
using Microsoft.Win32;

namespace ClaudeVM {
 internal class Desktop {
  internal static bool Quick;
  System.Threading.EventWaitHandle reopen;
  System.Threading.RegisteredWaitHandle watcher;
  void WatchReopen(){
   reopen=new System.Threading.EventWaitHandle(false,System.Threading.EventResetMode.AutoReset,@"Local\ClaudeVMQuickReopen-"+Process.GetCurrentProcess().Id);
   watcher=System.Threading.ThreadPool.RegisterWaitForSingleObject(reopen,(state,timedOut)=>{
    win.Dispatcher.BeginInvoke(new Action(async delegate{
     if(!connected||busy||readingUpdate||!NameOK(active))return;
     win.WindowState=WindowState.Normal;win.Activate();
     await Act("open");
    }));
   },null,System.Threading.Timeout.Infinite,false);
  }
  Process projectHost;
  int recoveryBudget=2;
  async Task<bool> StartFiles(bool takeover=true){
   if(projectHost!=null&&!projectHost.HasExited)return true;
   string id=Guid.NewGuid().ToString("N");
   var start=Bridge.FileProcess("host.py","--workbench "+id);
   start.RedirectStandardOutput=true;start.StandardOutputEncoding=Bridge.Utf;
   var proc=Process.Start(start);
   var firstLine=proc.StandardOutput.ReadLineAsync();
   if(await Task.WhenAny(firstLine,Task.Delay(8000))!=firstLine||await firstLine==null)return false;
   var handshake=proc.StandardOutput.ReadLineAsync();
   if(await Task.WhenAny(handshake,Task.Delay(8000))!=handshake)return false;
   var state=await handshake;
   if(state=="active"){
    if(!takeover)return false;
    File.WriteAllText(@"@ROOT@\Claude-HostFiles\stop.flag","stop");
    await Task.Delay(2200);
    return await StartFiles(false);
   }
   if(state!="listening")return false;
   if(!OK(await Request(new{op="files",channel=id})))return false;
   var ready=proc.StandardOutput.ReadLineAsync();
   if(await Task.WhenAny(ready,Task.Delay(8000))!=ready||await ready!="ready")return false;
   projectHost=proc;
   Drain(proc);
   ObserveFiles(proc);
   return true;
  }
  static async void Drain(Process proc){try{while(await proc.StandardOutput.ReadLineAsync()!=null){}}catch(IOException){}catch(ObjectDisposedException){}}
  bool recovering;
  async void ObserveFiles(Process proc){
   try{
    await Task.Run(()=>proc.WaitForExit());
    if(proc.ExitCode!=9||projectHost!=proc||recoveryBudget<=0)return;
    recovering=true;
    try{
     recoveryBudget--;
     await Task.Delay(recoveryBudget==1?1200:2600);
     if(projectHost!=proc||!RecoveryAllowed())return;
     // Do not take over an existing service or repeat a command after an uncertain write.
     await StartFiles(false);
    }finally{recovering=false;}
   }catch(Exception){/* An explicit open is required after a failed recovery. */}
  }
  bool RecoveryAllowed(){return connected&&!busy&&Quick&&win.IsLoaded;}
  void StopFiles(){
   if(projectHost!=null&&!projectHost.HasExited){
    File.WriteAllText(@"@ROOT@\Claude-HostFiles\stop.flag","stop");
   }
   projectHost=null;
  }

  readonly Window win; readonly Bridge link=new Bridge(); readonly List<string> picked=new List<string>();
  readonly List<string> records=new List<string>(); readonly List<string> events=new List<string>();
  string active="", mount="", lastStage="", workstationState="", gatewayState="", pickFolder=Files.Root;bool busy,connected;
  const string Runtime=Bridge.Home+@"\runtime";
  // One sentence on what happened and at most one thing to do.
  static readonly Dictionary<string,string> labels=new Dictionary<string,string>{
   {"WizardVpn","没有检测到通往代理的 VPN 网卡。请打开 VPN 客户端的 TUN 模式，或改用订阅链接。"},
   {"WizardFields","线路没有保存。请核对服务器地址、固定 IP、账号和密码。"},
   {"WizardRelay","没有连上专用网关。请确认 VPN 已连接，再试一次。"},
   {"HandoffPolicy","同步已停止：有文件受保护、太大或无法安全检查。原文件没有被覆盖。"},
   {"DesktopTransport","工作机桌面没有连上。请再点一次「打开虚拟机桌面」；仍不行时，先安全关机再打开。"},
   {"DesktopConfig","桌面设置没有保存，所以没有打开桌面。请检查安装目录是否可写。"},
   {"DesktopMedia","工作机的更新文件不完整，没有打开桌面。请重新运行安装程序选择修复。"},
   {"GWStart","正在启动网关"},
   {"SerialWait","正在等待网关就绪"},
   {"Seal","正在确认断网保护"},
   {"Probing","正在核对固定出口、DNS 和防火墙"},
   {"Admitted","出口正确，正在打开工作机"},
   {"WSStart","出口正确，工作机还在启动"},
   {"Release","正在让工作机保存文件"},
   {"HostMount","正在连接传输盘"},
   {"Verifying","正在传输并逐个核对文件"},
   {"Dismount","正在保存并断开传输盘"},
   {"Mounting","正在把传输盘交给工作机"},
   {"LoginSet","正在给工作机换登录密码"},
   {"LoginFile","密码没有改。新密码没能在这台电脑上加密保存，请检查安装目录的磁盘空间和权限。"},
   {"LoginRefused","密码没有改，工作机没有接受新密码。请换一个再试。"},
   {"LoginUnsure","没有收到工作机的确认，不能确定密码改了没有。请再改一次。"},
   {"StopWait","正在等待其他操作结束，最多等 20 秒"},
   {"StopWS","正在关闭工作机"},
   {"StopGW","正在关闭网关"},
   {"IPv4","实际出口和这条线路登记的固定 IP 不一样，已阻止联网。请向代理服务商核对 IP。"},
   {"IPv6","IPv6 没有被完全挡住，已阻止联网。请安全关机后重新打开。"},
   {"DNS","域名解析没有通过检查，已阻止联网。请检查 VPN 和代理，再重新打开。"},
   {"Firewall","断网保护规则不完整，已阻止联网。请安全关机后重新打开。"},
   {"Probe","通过代理查不到出口。请确认 VPN 已连接、代理没有到期，再重新打开。"},
   {"Gate","联网前的检查没有全部通过，已阻止联网。请检查 VPN 和代理，再重新打开。"},
   {"Tunnel","通往代理的连接没有建立。请确认 VPN 已连接，再重新打开。"},
   {"Serial","网关没有应答。请先重试，仍未恢复时再安全关机。"},
   {"WSSerial","工作机没有应答。请等一会儿再打开；仍然不行时，先安全关机再打开。"},
   {"Identity","虚拟机和登记的不一致，为安全起见没有继续。请不要改动 Hyper-V 里的虚拟机和网络。"},
   {"Profile","线路无效、重名或已被修改。请重新添加这条线路。"},
   {"ProfileChanged","启动时线路已更改。请确认当前线路，再重新检查。"},
   {"LinkWait","虚拟机的内部连接尚未就绪。请稍等片刻再重试。"},
   {"Busy","另一项操作还没结束，请稍后重试。"},
   {"GuestBusy","工作机还在使用传输盘里的文件。请关闭这些文件后重试。"},
   {"VolumeBusy","电脑还在使用传输盘。请关闭该盘的窗口和文件后重试。"},
   {"VolumeIdentity","认不出传输盘，为免写错盘已停止。请安全关机后重新打开。"},
   {"Detach","传输盘没有确认断开，已停止，避免两边同时写入。请稍后重试。"},
   {"Mount","工作机还没有确认传输盘。请在「设置」的「手动传文件」里点「连接传输盘」重试。"},
   {"Conflict","有同名但内容不同的文件。请改名后重试，原文件没有被覆盖。"},
   {"Hash","传输后核对内容不一致，这个文件没有放进目标文件夹。请重新传输。"},
   {"Power","请先安全关机，再切换线路。"},
   {"WSOff","请先打开虚拟机桌面。"},
   {"Path","只能选择本机的普通文件和文件夹，不支持快捷链接和网络位置。"},
   {"Access","没有权限完成这一步。请用安装时的 Windows 账户打开。"},
   {"Failed","操作没有完成。请看看磁盘空间和文件是否被占用，再试一次。"}
  };
  static string Label(string key){return key!=null&&labels.ContainsKey(key)?labels[key]:labels["Failed"];}
  static Brush Color(string hex){return (Brush)new BrushConverter().ConvertFromString(hex);}
  static bool NameOK(string value){return value!=null && Regex.IsMatch(value,@"^[A-Za-z0-9_-]{1,42}$");}
  T Get<T>(string name) where T:FrameworkElement {return (T)win.FindName(name);}
  void Text(string name,string text){Get<TextBlock>(name).Text=text;}
  void Notice(string text,bool bad){var field=Get<TextBlock>("Notice");field.Text=text;field.Foreground=Color(bad?"#A23629":"#48453D");}
  void Event(string text){events.Add(DateTime.Now.ToString("HH:mm:ss")+"  "+text);if(events.Count>80)events.RemoveAt(0);var area=Get<TextBox>("Log");area.Text=String.Join(Environment.NewLine,events);area.ScrollToEnd();}
  static void Store(string name,string[] lines){var file=Path.Combine(Runtime,name);Files.Local(file);var staging=file+"-"+Guid.NewGuid().ToString("N");try{File.WriteAllLines(staging,lines,Bridge.Utf);if(File.Exists(file))File.Replace(staging,file,null);else File.Move(staging,file);}finally{File.Delete(staging);}}
  static string[] Load(string name){var path=Path.Combine(Runtime,name);Files.Local(path);return File.Exists(path)&&new FileInfo(path).Length<8192?File.ReadAllLines(path):new string[0];}
  bool ValidRecord(string line){return Regex.IsMatch(line,@"^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d\|(send|receive)\|\d{1,7}(\|\d{1,7})?$");}
  static string TransferSummary(string direction,int total,int added){
   string title=direction=="send"?"发送到虚拟机":"取回到电脑";
   if(total==0)return direction=="send"?"未选择发送文件":"虚拟机的交回目录中没有文件";
   return title+"：新增 "+added+" 个，相同文件跳过 "+(total-added)+" 个";
  }
  void RecordTransfer(string direction,int total,int added){
   if(total==0)return;
   records.Insert(0,DateTime.Now.ToString("yyyy-MM-dd HH:mm:ss")+"|"+direction+"|"+total+"|"+added);
   if(records.Count>8)records.RemoveAt(8);
  }
  void ShowRecords(){
   Text("History",records.Count==0?"暂无已完成的传输":String.Join("\n",records.Select(line=>{
    var part=line.Split('|');
    string summary=part.Length==4?TransferSummary(part[1],int.Parse(part[2]),int.Parse(part[3])):
                   (part[1]=="send"?"发送":"取回")+"已核对 "+part[2]+" 个文件";
    return part[0]+"    "+summary;
   })));
  }
  // What the user sees first. Uses only what was already read; it never decides about the network.
  internal static string[] Overview(bool linked,string ws,string gw,string lease,bool hasRoute,string denied){
   if(!linked)return new[]{"没有连上管理程序","请关闭这个窗口，重新打开，并用安装时的 Windows 账户确认权限。"};
   if(!hasRoute)return new[]{"还差一条网络线路","在下面的「高级设置」里点「添加网络线路」，填好固定 IP 代理就能使用。"};
   if(ws=="Starting"||gw=="Starting")return new[]{"正在启动","通常不到一分钟，请稍候。"};
   if(ws=="Stopping"||gw=="Stopping")return new[]{"正在关机","完成前请不要关闭电脑。"};
   if(ws=="Running"&&(lease=="closed"||gw=="Off"))return new[]{"已自动断网","工作机还开着，里面的内容没有丢。点「重新校验并恢复」，出口核对正确后继续使用。"};
   if(ws=="Running"&&lease=="unknown")return new[]{"联网状态还没确认","正在自动更新。仍然没有确认时，点「重新校验并恢复」。"};
   if(ws=="Running"&&gw=="Running")return new[]{"已开机，可以使用","点「打开 Claude」接着用。窗口已经开着时，会直接回到那个窗口。"};
   if(denied!=null)return new[]{"上次没有打开",denied};
   if(ws=="Off")return new[]{"已关机，可以打开","点「打开 Claude」就会开机。先核对固定出口，通过后才联网。"};
   return new[]{"状态还没确认","稍后会自动更新。"};
  }
  // The workstation is on, but its way out is closed or not confirmed.
  internal static bool Cut(string ws,string gw,string lease){return ws=="Running"&&gw!="Starting"&&gw!="Stopping"&&(gw=="Off"||lease=="closed"||lease=="unknown");}
  string leaseSeen="",deniedText;
  bool Route(){return Regex.IsMatch(Get<TextBlock>("IP").Text,@"\A[0-9.]+\z");}
  void ShowOverview(){
   bool route=Route(),cut=connected&&route&&Cut(workstationState,gatewayState,leaseSeen);
   var text=Overview(connected,workstationState,gatewayState,leaseSeen,route,deniedText);
   bool last=LastStep();
   if(last)text=LastWords(joined,sentPair);
   Get<Button>("OpenClaude").Content=last&&!joined?"连接 Claude":"打开 Claude";
   Text("Headline",text[0]);Text("Advice",text[1]);
   // Claude comes first. After a cut the new check is the only step that helps, so that button takes its place.
   var openButton=Get<Button>("Open");
   var slot=Get<StackPanel>(cut?"RecoverySlot":"DesktopSlot");
   if(openButton.Parent!=slot){((Panel)openButton.Parent).Children.Remove(openButton);slot.Children.Add(openButton);}
   if(!connected||!route)Badge("未连接","#EEECE7","#625F55");
   else if(leaseSeen=="closed"||workstationState=="Running"&&gatewayState=="Off")Badge("已断网","#F9E8E2","#A23629");
   else if(deniedText!=null)Badge("已拦截","#F9E8E2","#A23629");
   else if(leaseSeen=="active"&&workstationState=="Running"&&gatewayState=="Running")Badge("已保护","#F0EAE0","#78503A");
   else if(workstationState=="Off")Badge("已关机","#EEECE7","#625F55");
   else Badge("状态未确认","#FFF0CE","#846023");
   if(cut)openButton.Content="重新校验并恢复";else openButton.Content="打开虚拟机桌面";
   Get<Button>("OpenClaude").Visibility=cut?Visibility.Collapsed:Visibility.Visible;
   openButton.Tag=cut?"accent":null;openButton.FontWeight=cut?FontWeights.SemiBold:FontWeights.Normal;openButton.FontSize=cut?17:14;
   openButton.Padding=cut?new Thickness(30,12,30,12):new Thickness(16,8,16,8);
   openButton.Background=Color(cut?"#AA492D":"#F6F5F1");openButton.BorderBrush=Color(cut?"#AA492D":"#E5E2DC");openButton.Foreground=Color(cut?"#FFFFFF":"#302E29");
   if(connected&&!route)Get<Expander>("Settings").IsExpanded=true;
  }
  void Badge(string text,string bg,string fg){Text("GateBadge",text);Get<TextBlock>("GateBadge").Foreground=Color(fg);Get<Border>("Badge").Background=Color(bg);}
  readonly DispatcherTimer historyTimer=new DispatcherTimer{Interval=TimeSpan.FromSeconds(4)};
  bool readingHistory;
  string[] displayedEvents;
  readonly StatusReport statusReport=new StatusReport();
  void ShowReport(){
   var now=DateTimeOffset.Now;
   Text("ForwardCheck",statusReport.Forward(now,displayedEvents));
   var value=statusReport.Summary(now,displayedEvents);
   if(Get<TextBlock>("ReportText").Text!=value)Text("ReportCopied","");
   Text("ReportText",value);
  }
  void CopyReport(){
   ShowReport();
   try{Clipboard.SetText(Get<TextBlock>("ReportText").Text);Text("ReportCopied","摘要已复制");}
   catch{Text("ReportCopied","剪贴板正忙，请重试");}
  }
  void RenderEvents(string[] value){
   if(displayedEvents!=null&&displayedEvents.SequenceEqual(value)){ShowReport();return;}
   displayedEvents=value;ShowReport();
   Text("LastEvent",value[0]);Text("HistoryBody",value[1]);
   Get<TextBlock>("LastEvent").Foreground=Color(value[0].EndsWith("校验通过")?"#654D3E":
      value[0].Contains("异常")||value[0].Contains("失败")||value[0].Contains("不符")||value[0].Contains("需要重新")?"#A23629":"#625F55");
  }
  async void ReadHistory(){
   bool live=false;
   try{live=projectHost!=null&&!projectHost.HasExited;}catch{}
   Text("ServiceCheck",!Quick?"管理模式":live?"服务运行中":recovering?"正在恢复":"未连接");
   if(readingHistory||win.WindowState==WindowState.Minimized)return;
   readingHistory=true;
   try{
    var items=await Task.Run(()=>WatchHistory.Read(Path.Combine(Files.Root,@"logs\network-watch.log")));
    if(historyTimer.IsEnabled)RenderEvents(items);
   }finally{readingHistory=false;}
  }
  void ShowGate(){deniedText=null;Text("DNSCheck","暂无记录");var data=Load("gate.txt");Badge("尚未校验","#EEECE7","#625F55");Text("GateInfo","上次校验：这条线路还没有记录");if(data.Length!=4 || data[0]!=active || !Regex.IsMatch(data[1],@"^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d$"))return;
   if(data[2]=="pass"){Text("DNSCheck","通过 · "+data[1].Substring(11));Badge("等待确认","#F0EAE0","#78503A");Text("GateInfo","上次校验："+data[1]+" · 固定出口一致，IPv6 已挡住，DNS 和断网保护正常");}
   if(data[2]=="deny"){Text("DNSCheck","未确认");Badge("上次已拦截","#F9E8E2","#A23629");deniedText=Label(data[3]);Text("GateInfo","上次校验："+data[1]+" · "+deniedText);}
  }
  string handoffPrompt="";
  void Toggle(){Get<FrameworkElement>("LoginControls").IsEnabled=!busy;foreach(var name in new[]{"Open","Stop","NewProfile","SelectProfile","Profiles"})Get<FrameworkElement>(name).IsEnabled=!busy&&connected;Get<Button>("CopyPrompt").IsEnabled=!busy&&handoffPrompt.Length!=0;var selected=Get<ComboBox>("Profiles").SelectedItem as ComboBoxItem;Get<Button>("Open").IsEnabled=!busy&&connected&&selected!=null&&(string)selected.Tag==active;
   Get<Button>("OpenClaude").IsEnabled=!busy&&!readingUpdate&&!starting&&connected&&Route();
   bool canTransfer=!busy&&!readingUpdate&&connected&&workstationState=="Running";
   bool canCheck=canTransfer && gatewayState=="Running";
   foreach(var name in new[]{"ResetLogin","UseLogin"})Get<Button>(name).IsEnabled=canTransfer;
   Get<Button>("ClientCheck").IsEnabled=canCheck&&!readingUpdate;
   Get<Button>("ClientInstall").IsEnabled=canCheck && updateTicket!=null;
   Get<Button>("ClientStatus").IsEnabled=canCheck&&!readingUpdate;
   if(readingUpdate)foreach(var name in new[]{"Open","Stop","NewProfile","SelectProfile","Profiles"})
    Get<FrameworkElement>(name).IsEnabled=false;
   foreach(var name in new[]{"Send","Pair","Receive","Prepare","Sync","Pack"})Get<Button>(name).IsEnabled=canTransfer;
   Get<Button>("Pick").IsEnabled=!busy&&connected;
   Get<Border>("DropBox").AllowDrop=canTransfer;
   Get<Button>("Send").Content=picked.Count==0?"选择文件并发送…":"发送已选文件";
  }
  void ShowTransferPaths(){
   bool running=workstationState=="Running";
   if(!running)mount="";
   Get<Button>("Prepare").Visibility=running&&mount.Length==0?Visibility.Visible:Visibility.Collapsed;
   string unavailable=running?"连接传输盘后显示":"工作机启动后可用";
   Get<TextBox>("InboxPath").Text=mount.Length==0?unavailable:mount+"/to-vm";
   Get<TextBox>("OutboxPath").Text=mount.Length==0?unavailable:mount+"/from-vm";
   Text("TransferHint",!running?"工作机开机后才能传。":
        mount.Length==0?"传输盘会在打开工作机桌面时自动连接，也可以点「连接传输盘」。":
        "到虚拟机桌面打开「电脑发来的文件」就能看到。要取回的文件，放进虚拟机的「发回电脑的文件」。");
  }
  static string State(object raw){switch(Convert.ToString(raw)){case "Running":return "运行中";case "Off":return "已关机";case "Starting":return "启动中";case "Stopping":return "关机中";case "Saved":return "已保存";case "Paused":return "已暂停";default:return "未知";}}
  async Task<Dictionary<string,object>> Request(object command){return await Task.Run(()=>link.Run(command,stage=>win.Dispatcher.Invoke(()=>{if(stage!=lastStage&&labels.ContainsKey(stage)){lastStage=stage;Notice(Label(stage),false);Event(Label(stage));}})));}
  static bool OK(Dictionary<string,object> reply){return reply.ContainsKey("ok")&&reply["ok"] is bool && (bool)reply["ok"];}
  async Task Status(bool checkLease=false,bool automatic=false){
   string previous=leaseSeen;
   if(!automatic){statusReport.Reset();ShowReport();}var reply=await Request(new{op="status",checkLease=checkLease});if(!OK(reply))throw new IOException();var data=(Dictionary<string,object>)reply["data"];active=(string)data["active"];if(!NameOK(active))throw new IOException();var box=Get<ComboBox>("Profiles");box.Items.Clear();Text("IP","未配置");foreach(Dictionary<string,object> profile in (IEnumerable)data["profiles"]){string name=(string)profile["name"],ip=(string)profile["ip"];if(!NameOK(name))continue;var item=new ComboBoxItem{Content=name+"   ·   "+(ip==""?"无有效 IPv4":ip),Tag=name};box.Items.Add(item);if(name==active){box.SelectedItem=item;Text("IP",ip==""?"无有效 IPv4":ip);}}Text("WS",State(data["WS"]));Text("GW",State(data["GW"]));ShowGate();
   workstationState=Convert.ToString(data["WS"]);gatewayState=Convert.ToString(data["GW"]);ShowTransferPaths();
   Text("SnapshotTime","虚拟机状态  "+DateTime.Now.ToString("HH:mm:ss"));
   string lease=checkLease&&data.ContainsKey("leaseState")?Convert.ToString(data["leaseState"]):"";
   statusReport.Update(workstationState,gatewayState,lease,DateTimeOffset.Now);
   ShowReport();
   Get<Button>("Open").ToolTip="先核对固定出口和 DNS，通过后才联网。";
   leaseSeen=lease;ShowOverview();
   if(!checkLease||automatic&&lease==previous)return;
   if(lease=="closed"||lease=="unknown"){bool closed=lease=="closed";string text=closed?"工作机已自动断网。":"没能确认联网状态。";Badge(closed?"已断网":"状态未确认",closed?"#F9E8E2":"#FFF0CE",closed?"#A23629":"#846023");Notice(text,true);Event(text);}
   else Notice(lease=="active"?"状态已刷新，刚才检查时联网正常。":"状态已刷新。",false);
  }
  void ShowPicked(){
   var names=picked.Select(Path.GetFileName).ToArray();
   Text("Picked",names.Length==0?"把电脑上的文件拖到这里，就会发到虚拟机。":
        "已选 "+names.Length+" 个："+String.Join("、",names.Take(2))+(names.Length>2?" 等":""));
  }
  bool Choose(IEnumerable<string> paths){try{var unique=new HashSet<string>(StringComparer.OrdinalIgnoreCase);foreach(var src in paths){Files.Local(src);if(!File.Exists(src))throw new IOException();unique.Add(src);}if(unique.Count==0)return false;picked.Clear();picked.AddRange(unique);pickFolder=Path.GetDirectoryName(picked[0]);ShowPicked();Toggle();return true;}catch{Notice(Label("Path"),true);return false;}}
  bool ChooseFiles(string title){
   var dialog=new OpenFileDialog{Multiselect=true,CheckFileExists=true,AddExtension=false,Title=title,InitialDirectory=pickFolder};
   return dialog.ShowDialog(win)==true&&Choose(dialog.FileNames);
  }
  class Batch : IDisposable {public string Id=Guid.NewGuid().ToString("N");readonly List<string> created=new List<string>();string folder;
   public void Stage(string[] paths,bool review){folder=Files.Box(Runtime,"send-"+Id);foreach(string src in paths){Files.Local(src);var dst=Path.Combine(folder,Path.GetFileName(src));Files.Local(dst);using(var input=new FileStream(src,FileMode.Open,FileAccess.Read,FileShare.Read)){if(review)Files.Review(src);using(var output=new FileStream(dst,FileMode.CreateNew,FileAccess.Write,FileShare.None)){created.Add(dst);input.CopyTo(output);output.Flush(true);}input.Position=0;using(var second=File.OpenRead(dst))using(var sha=System.Security.Cryptography.SHA256.Create()){if(!sha.ComputeHash(input).SequenceEqual(sha.ComputeHash(second)))throw new IOException();}}}}
   public void Dispose(){foreach(var file in created)File.Delete(file);if(folder!=null)Directory.Delete(folder,false);}
  }
  static Dictionary<string,object> Package(string folder){
   var start=new ProcessStartInfo(Path.Combine(Environment.SystemDirectory,@"WindowsPowerShell\v1.0\powershell.exe"),"-NoProfile -NonInteractive -ExecutionPolicy Bypass -Command \"[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false); & '.\\Handoff-ClaudeProject.ps1' -Action Push -ProjectPath $env:CVM_PROJECT -NoSend -Json; exit $LASTEXITCODE\""){
    WorkingDirectory=Files.Root,UseShellExecute=false,CreateNoWindow=true,RedirectStandardOutput=true,StandardOutputEncoding=Bridge.Utf};
   start.EnvironmentVariables["CVM_PROJECT"]=folder;
   using(var child=Process.Start(start)){var output=child.StandardOutput.ReadToEnd();child.WaitForExit();if(child.ExitCode!=0)throw new IOException();return Bridge.Read(output);}
  }
  async Task<bool> Act(string op,object custom=null,string project=null){if(busy||readingUpdate||!connected)return false;busy=true;Toggle();Get<ComboBox>("Resolution").IsEnabled=false;lastStage="";Batch batch=null;try{
   statusReport.Reset();ShowReport();
   if(op=="status"||op=="poll"){
    try{await Status(true,op=="poll");}
    catch{
     statusReport.Reset();ShowReport();leaseSeen="unknown";ShowOverview();
     Badge("状态未确认","#FFF0CE","#846023");Notice("状态更新失败，稍后自动重试。",true);return false;
    }
    if(op=="status"){ReadHistory();Components(false);}return true;
   }
   if(op=="open"){Badge("校验中","#FFF0CE","#846023");Notice("正在核对固定出口，通过后才打开桌面。",false);}
   else Notice("正在执行本地操作…",false);
   string[] files=picked.ToArray();object command=custom??new{op=op,name=active};
   if(op=="open")command=new{op=op,name=active,resolution=(string)((ComboBoxItem)Get<ComboBox>("Resolution").SelectedItem).Tag};
   if(project!=null){
    Notice("正在筛选项目文件并生成交接包。",false);handoffPrompt="";
    Dictionary<string,object> pack;try{pack=await Task.Run(()=>Package(project));}catch{Notice("交接包未生成。请检查项目路径、文件筛选规则和 Git 元数据。",true);return false;}
    files=new[]{(string)pack["archivePath"]};Files.Local(files[0]);handoffPrompt=(string)pack["promptText"];picked.Add(files[0]);ShowPicked();
   }
   if(op=="send"||(op=="sync"&&files.Length>0)){batch=new Batch();Notice("正在暂存并校验所选文件…",false);await Task.Run(()=>batch.Stage(files,op=="sync"));command=new{op=op,batch=batch.Id};}
   var reply=await Request(command);bool ok=OK(reply);string code=!ok&&reply.ContainsKey("code")?(string)reply["code"]:"Failed";answered=ok?"OK":code;
   if(op=="open"&&code!="Busy"&&code!="DesktopMedia"&&code!="DesktopConfig"&&(code!="DesktopTransport"||reply.ContainsKey("admitted"))&&NameOK(active)){Store("gate.txt",new[]{active,DateTime.Now.ToString("yyyy-MM-dd HH:mm:ss"),(ok||reply.ContainsKey("admitted"))?"pass":"deny",ok?"OK":(labels.ContainsKey(code)?code:"Failed")});ShowGate();}
   string message=Label(code);
   if(!ok&&(op=="send"||op=="receive"||op=="sync"||op=="prepare")){mount="";ShowTransferPaths();}
   if(ok){var data=(Dictionary<string,object>)reply["data"];
    if(op=="stop")StopFiles();
    if(op=="open"){workstationState="Running";mount="";}
    if(data.ContainsKey("mount")){var observed=data["mount"] as string;mount=new[]{"/mnt/CVMFILES","/media/claude/CVMFILES","/run/media/claude/CVMFILES"}.Contains(observed)?observed:"";ShowTransferPaths();}
    switch(op){
     case "sync":
      int sent=Convert.ToInt32(data["sent"]),sentAdded=Convert.ToInt32(data["sentAdded"]);
      int received=Convert.ToInt32(data["received"]),receivedAdded=Convert.ToInt32(data["receivedAdded"]);
      message=TransferSummary("send",sent,sentAdded)+"。"+TransferSummary("receive",received,receivedAdded)+"。";
      RecordTransfer("send",sent,sentAdded);RecordTransfer("receive",received,receivedAdded);
      picked.Clear();ShowPicked();break;
     case "send":case "receive":
      int count=Convert.ToInt32(data["count"]),added=Convert.ToInt32(data["added"]);
      message=TransferSummary(op,count,added)+"。";RecordTransfer(op,count,added);
      if(op=="send"){foreach(var path in files)picked.Remove(path);ShowPicked();}break;
     case "prepare":message="传输盘已连接。";break;
     case "login":message="工作机的登录密码已换好，并加密保存。以后自动登录。";break;
     case "open":message=mount.Length>0?"桌面已打开。":"桌面已打开。要手动传文件时，先到「设置」里点「连接传输盘」。";break;
     case "select":message="线路已切换，下次打开时会重新核对出口。";break;case "create":message="线路已保存，正在使用的线路没有改变。";break;default:message="已安全关机。";break;}
    if(op=="send"||op=="receive"||op=="sync"){ShowRecords();try{Store("transfers.txt",records.ToArray());}catch(IOException){message+=" 传输记录未保存。";}catch(UnauthorizedAccessException){message+=" 传输记录未保存。";}}
   }
   if(ok&&op=="open"&&Quick){
    recoveryBudget=2;
    bool online=false;
    try{online=await StartFiles();}catch(Exception){online=false;}
    message+=online?" 项目文件服务已启动。":" 文件服务未就绪，请单独启动项目读写。";
    joining=online&&await Helper()==11;
    if(joining)WatchHelper();else if(online)win.WindowState=WindowState.Minimized;
   }
   Notice(message,!ok);Event(message);await Status();return ok;
  }catch(IOException error){Notice(error.Message=="handoff-policy"?Label("HandoffPolicy"):"文件操作未完成，请检查空间、占用或重名。",true);Event("文件操作未完成。");}
  catch{Notice("未取得完整结果。请检查暂存空间、文件占用或重名；不要强制摘盘。",true);Event("操作结果未确认。");}
  finally{if(batch!=null)try{batch.Dispose();}catch{Event("暂存文件未完全清理。");}busy=false;Toggle();Get<ComboBox>("Resolution").IsEnabled=true;}return false;}
  void Button(string name,Action action){Get<Button>(name).Click+=delegate{action();};}
  string updateTicket,updateFrom,updateTarget;
  bool readingUpdate;
  async Task CheckClient(string op) {
   if(!connected||busy||readingUpdate)return;
   if(op=="desktop-install"){
    if(updateTicket==null)return;
    string detail="将 Claude 桌面端从 "+updateFrom+" 更新到 "+updateTarget+"。\n\n"+
      "请先保存工作，然后在工作机托盘完全退出 Claude。不要退出登录。\n"+
      "仅通过工作机的官方软件源安装这个版本。安装期间请勿关闭工作机。\n\n确认继续？";
    if(MessageBox.Show(win,detail,"确认本次更新",MessageBoxButton.YesNo,MessageBoxImage.Question,
          MessageBoxResult.No)!=MessageBoxResult.Yes)return;
   }
   readingUpdate=true;busy=true;Toggle();
   try {
    object query=op=="desktop-install"?(object)new{op=op,ticket=updateTicket}:(object)new{op=op};
    updateTicket=null;
    Get<Button>("ClientInstall").Visibility=Visibility.Collapsed;
    Text("ClientResult",op=="desktop-state"?"正在读取上次检查…":"复核出口和 DNS 后由工作机处理…");
    string tracked=null;
    for(int i=0;i<120;i++) {
     var response=await Request(query);
     if(!OK(response))throw new IOException();
     var data=(Dictionary<string,object>)response["data"];
     var state=(string)data["state"];var stage=(string)data["phase"];var ticket=(string)data["ticket"];
     if(tracked!=null && tracked!=ticket)throw new IOException();
     var version=(string)data["installed"];var target=(string)data["target"];
     switch(state){
      case "idle":Text("ClientResult","本次开机后还没有检查过更新。");return;
      case "current":Text("ClientResult","当前版本 "+version+"，本次软件源未提供更新。");return;
      case "updated":Text("ClientResult","已回读版本 "+version+"。请打开 Claude，桌面断开时点击「重新校验并连接」。");return;
      case "available":
       updateTicket=ticket;updateFrom=version;updateTarget=target;
       Get<Button>("ClientInstall").Visibility=Visibility.Visible;
       Text("ClientResult",version+" 可更新至 "+target+"。确认有效期为检查完成后 15 分钟。");return;
      case "failed":
       Text("ClientResult",stage=="expired"?"版本确认已过期，请重新检查更新。":
         stage=="interrupted"?"工作机上的更新已中断。请重新检查已安装版本，切勿重复安装。":
         stage=="close-app"?"请在工作机托盘退出 Claude，再重新检查。":
         "更新未确认（"+stage+"）。请核对线路或软件源，再查询进度。");return;
      case "checking":case "installing":
       tracked=ticket;
       Text("ClientResult",state=="checking"?"正在核对官方签名、版本及依赖…":
            stage=="install"?"正在安装，请保持工作机运行…":"正在准备已确认的版本，请勿关机…");break;
      default:throw new IOException();
     }
     // A lost response may only trigger a status read, never another installation.
     query=new{op="desktop-state"};
     busy=false;Toggle();
     await Task.Delay(i<3?2200:5500);
     if(!win.IsLoaded||!connected||busy)return;
     busy=true;Toggle();
    }
    Text("ClientResult","未在等待时间内确认结果。请点「查询进度」，不要重复安装。");
   }catch{
    Text("ClientResult","未确认更新。请先查询进度，核对转发授权和 DNS。旧工作机可能未安装此组件。");
   }finally{readingUpdate=false;busy=false;Toggle();}
  }
  bool checkingComponents;
  async void Components(bool probe){
   if(checkingComponents)return;
   checkingComponents=true;Get<Button>("CheckComponents").IsEnabled=false;
   if(probe)Text("ComponentStatus","正在发送空探测，不读取剪贴板…");
   try{
    string report=await Task.Run(()=>{
     var start=Bridge.FileProcess("component_status.py",probe?"--probe":"--summary");
     start.RedirectStandardOutput=true;start.StandardOutputEncoding=Bridge.Utf;
     using(var p=Process.Start(start)){
      if(!p.WaitForExit(10000)){p.Kill();throw new IOException();}
      string data=p.StandardOutput.ReadToEnd().Trim();
      if(p.ExitCode!=0||data.Length>1024||data.Length==0)throw new IOException();
      return data;
     }
    });
    Text("ComponentStatus",report);
   }catch{Text("ComponentStatus","未读取到组件状态。请检查安装目录，再点「复查粘贴」。");}
   finally{checkingComponents=false;Get<Button>("CheckComponents").IsEnabled=true;}
  }
  // The same program as the entry 启动 Claude. It checks the fixed exit itself and asks Windows for its own permission.
  const string ClaudeProgram=@"@ROOT@\Claude-HostFiles\view\ClaudeView.exe";
  bool starting,gone;
  static bool ClaudeOpen(){
   int session=Process.GetCurrentProcess().SessionId;bool found=false;
   foreach(var p in Process.GetProcessesByName("ClaudeView"))using(p){
    try{found|=p.SessionId==session&&(p.MainWindowTitle=="Claude"||p.MainWindowTitle.StartsWith("Claude · "));}catch(InvalidOperationException){}
   }
   return found;
  }
  internal static string NotOpened(int code){
   return code==4?"已取消打开 Claude。":code==1223?"没有同意 Windows 的权限提示，所以没有打开 Claude。":code==3?"Claude 正在打开，请稍等一会儿。":"Claude 没有打开，原因在刚才的提示里。";
  }
  async Task StartClaude(){
   if(starting||busy||readingUpdate||!connected)return;
   starting=true;Toggle();
   try{
    Files.Local(ClaudeProgram);
    bool before=ClaudeOpen(),shown=before;
    using(var child=Process.Start(new ProcessStartInfo(ClaudeProgram){WorkingDirectory=Path.GetDirectoryName(ClaudeProgram),UseShellExecute=false})){
     Notice(before?"正在回到 Claude 窗口。":"正在打开 Claude。固定出口核对通过后，窗口才会出现。",false);Event("打开 Claude。");
     while(!child.HasExited&&(before||!(shown=ClaudeOpen())))await Task.Delay(500);
     if(gone)return;
     int code=child.HasExited?child.ExitCode:0;
     await Act("status");
     if(code!=0)Notice(NotOpened(code),true);
     else if(shown)win.WindowState=WindowState.Minimized;
    }
   }catch(Exception){Notice("没有打开 Claude。请双击桌面图标，或安装目录里的「启动 Claude」。",true);}
   finally{starting=false;Toggle();}
  }

  // ---- the last step of the first use: Claude in the workstation and this computer get to know each other, once ----
  bool joining,joined,sentPair,watchingHelper;
  // The daily window reads the same mark.
  static string JoinMark=Files.Root+@"\state\claude-ready.txt";
  static Func<int> AskHelper=()=>{
   using(var p=Process.Start(Bridge.FileProcess(@"view\window_host.py","check"))){if(!p.WaitForExit(15000)){p.Kill();return 19;}return p.ExitCode;}
  };
  // 0, 13 and 14: the helper over there answers. 11: nobody does. Everything else says nothing about the first use.
  async Task<int> Helper(){
   int code;
   try{Files.Local(JoinMark);if(File.Exists(JoinMark))return 0;code=await Task.Run(AskHelper);}catch(Exception){return -1;}
   if(code==0||code==13||code==14)try{File.WriteAllText(JoinMark,"1",Bridge.Utf);}catch(IOException){}catch(UnauthorizedAccessException){}
   return code;
  }
  bool LastStep(){return (joining||joined)&&connected&&workstationState=="Running"&&!Cut(workstationState,gatewayState,leaseSeen);}
  internal static string[] LastWords(bool done,bool sent){
   if(done)return new[]{"已经连上","等虚拟机里显示完成后，点「打开 Claude」。以后双击桌面上的 ClaudeVM 就直接进入。"};
   if(sent)return new[]{"还差最后一步","在虚拟机里按 Alt + F2，粘贴命令并按回车，再按提示完成。连上以后，这里会自己变化。"};
   return new[]{"还差最后一步","先在虚拟机里打开并登录 Claude，再点「连接 Claude」。只需要做这一次。"};
  }
  async void WatchHelper(){
   if(watchingHelper)return;
   watchingHelper=true;
   try{
    while(joining&&!gone){
     await Task.Delay(3000);
     if(gone||busy||workstationState!="Running")continue;
     int code=await Helper();
     if(gone||code!=0&&code!=13&&code!=14)continue;
     joining=false;joined=true;ShowOverview();Toggle();
     win.WindowState=WindowState.Normal;win.Activate();
    }
   }finally{watchingHelper=false;}
  }
  // The same as the button in the settings.
  async Task Pair(){
   if(busy)return;
   if(!Quick||projectHost==null||projectHost.HasExited){Notice("文件服务还没有就绪。请从安装目录打开「接入工作台」，稍等一会儿再发送。",true);return;}
   if(picked.Count>0){Notice("请先完成列表中已有的传输，再发送接入向导。",true);return;}
   var file=Path.Combine(Directory.GetParent(Files.Root).FullName,"首次接入","connect.py");
   if(!Choose(new[]{file}))return;
   if(!await Act("send"))return;
   const string start="/usr/bin/python3 /mnt/CVMFILES/to-vm/connect.py";
   bool copied=false;try{Clipboard.SetText(start);copied=true;}catch(System.Runtime.InteropServices.ExternalException){}
   sentPair=true;ShowOverview();
   Notice("已发送。请在虚拟机里按 Alt + F2，"+(copied?"粘贴刚复制好的命令":"输入 "+start)+"，再按回车。",false);
  }
  static bool WholeOpen(){
   bool found=false;
   foreach(var p in Process.GetProcessesByName("ClaudeVM"))using(p){try{found|=p.MainWindowTitle.StartsWith("Claude VM · ");}catch(InvalidOperationException){}}
   return found;
  }
  // The whole desktop makes room for the Claude window. The machines keep running, and the daily window checks the exit itself.
  async Task HandOver(){
   if(starting||busy||readingUpdate)return;
   starting=true;Toggle();Notice("正在打开 Claude。虚拟机的完整桌面会关上，里面的内容不受影响。",false);
   try{
    Files.Local(ClaudeProgram);if(!File.Exists(ClaudeProgram))throw new IOException();
    StopFiles();connected=false;await Task.Run(()=>link.Dispose());
    for(int i=0;i<60&&WholeOpen();i++)await Task.Delay(250);
    using(Process.Start(new ProcessStartInfo(ClaudeProgram){WorkingDirectory=Path.GetDirectoryName(ClaudeProgram),UseShellExecute=false})){}
    win.Close();
   }catch(Exception){starting=false;Notice("没有打开 Claude。请关闭这个窗口，再双击桌面上的 ClaudeVM。",true);}
  }
  async Task GoOn(){
   if(LastStep()&&!joined)await Pair();else if(LastStep())await HandOver();else await StartClaude();
  }

  // In standard mode a list of granted projects would understate read access.
  bool readingFolders,sharing;
  void ShowFolders(Dictionary<string,object> reply){
   var area=Get<StackPanel>("FolderList");area.Children.Clear();
   object mode,projects;
   bool known=reply.TryGetValue("strict",out mode)&&mode is bool;
   bool strict=known&&true.Equals(mode);
   Get<Border>("FileModeBadge").Visibility=known?Visibility.Visible:Visibility.Collapsed;
   Get<TextBlock>("FileMode").Text=known?(strict?"严格隔离模式":"标准模式"):"";
   Get<TextBlock>("FileAccess").Text=!known?"未能读取文件访问设置，请打开「授权与工具」查看。":
    strict?"Claude 只能访问已授权的文件夹。可以把文件夹拖到这里授权。":
    "Claude 可以直接查找和读取本机普通文件。首次修改未授权文件夹里的文件时，会请你确认。";
   Get<Button>("AddFolder").Visibility=strict?Visibility.Visible:Visibility.Collapsed;
   area.Visibility=Visibility.Collapsed;
   if(!strict||!reply.TryGetValue("projects",out projects))return;
   var rows=((IEnumerable)projects).Cast<Dictionary<string,object>>().ToArray();
   if(rows.Length==0)return;
   area.Visibility=Visibility.Visible;
   Func<string,string,string,Border> line=(name,folder,tip)=>{
    var words=new TextBlock{TextTrimming=TextTrimming.CharacterEllipsis};
    if(name!=null)words.Inlines.Add(new System.Windows.Documents.Run(name+"    "){FontWeight=FontWeights.SemiBold});
    words.Inlines.Add(new System.Windows.Documents.Run(folder){Foreground=Color("#6B6860"),FontSize=name==null?14:12});
    return new Border{Background=Color("#FAF9F5"),CornerRadius=new CornerRadius(8),Padding=new Thickness(14,9,14,9),Margin=new Thickness(0,0,0,6),Child=words,ToolTip=tip};
   };
   foreach(var row in rows.Take(rows.Length>5?4:5)){
    string folder=Convert.ToString(row["folder"]);bool offline=row.ContainsKey("offline")&&true.Equals(row["offline"]);
    area.Children.Add(line(Convert.ToString(row["name"]),offline?"现在找不到，可能是磁盘没有接上":folder,folder));
   }
   if(rows.Length>5)area.Children.Add(line(null,"还有 "+(rows.Length-4)+" 个，在「授权与工具」里查看",null));
  }
  void Said(string text,bool bad){
   var area=Get<TextBlock>("FolderSaid");area.Text=text;area.Foreground=Color(bad?"#A23629":"#48453D");area.Visibility=text.Length==0?Visibility.Collapsed:Visibility.Visible;
  }
  async Task ReadFolders(){
   if(readingFolders||sharing)return;
   readingFolders=true;
   try{ShowFolders(await Task.Run(()=>Bridge.Places("--overview","")));}
   catch(Exception){ShowFolders(new Dictionary<string,object>());}
   finally{readingFolders=false;}
  }
  async Task Share(string[] paths){
   var chosen=paths.Where(Directory.Exists).ToArray();
   if(chosen.Length==0){Said("这里放文件夹。单个文件请直接拖进 Claude 窗口。",true);return;}
   if(sharing)return;
   sharing=true;Get<Button>("AddFolder").IsEnabled=false;
   var done=new List<string>();string problem="";
   try{
    foreach(string path in chosen){
     string one=path;var reply=await Task.Run(()=>Bridge.Places("--add",one));
     if(reply.ContainsKey("name"))done.Add("「"+reply["name"]+"」");else problem=Convert.ToString(reply["error"]);
    }
   }catch(Exception){problem="文件夹授权未完成，请在「授权与工具」里重试。";}
   finally{sharing=false;Get<Button>("AddFolder").IsEnabled=true;}
   Said((done.Count==0?"":"已把"+String.Concat(done)+"交给 Claude。在对话里说出名字就能用。")+problem,problem.Length>0);
   while(readingFolders)await Task.Delay(100);
   await ReadFolders();
  }
  void BindFolders(){
   var area=Get<Border>("Folders");var calm=area.BorderBrush;
   DragEventHandler over=(sender,evt)=>{
    bool good=(evt.AllowedEffects&DragDropEffects.Copy)!=0&&evt.Data.GetDataPresent(DataFormats.FileDrop);
    evt.Effects=good?DragDropEffects.Copy:DragDropEffects.None;evt.Handled=true;area.BorderBrush=good?Color("#AA492D"):calm;
   };
   area.PreviewDragEnter+=over;area.PreviewDragOver+=over;area.PreviewDragLeave+=delegate{area.BorderBrush=calm;};
   area.PreviewDrop+=async (sender,evt)=>{over(sender,evt);area.BorderBrush=calm;if(evt.Effects==DragDropEffects.Copy)await Share((string[])evt.Data.GetData(DataFormats.FileDrop));};
   Button("AddFolder",async ()=>{
    string chosen=null;
    using(var dialog=new System.Windows.Forms.FolderBrowserDialog{Description="选择要交给 Claude 的文件夹。它会留在原来的位置。",ShowNewFolderButton=true})
     if(dialog.ShowDialog()==System.Windows.Forms.DialogResult.OK)chosen=dialog.SelectedPath;
    if(chosen!=null)await Share(new[]{chosen});
   });
   win.Loaded+=async delegate{await ReadFolders();};win.Activated+=async delegate{if(win.IsLoaded)await ReadFolders();};
  }
  void LocalTool(string script){
   try{using(var child=Process.Start(Bridge.FileProcess(script,""))){}}
   catch{Notice("未打开本机工具。请检查安装目录和当前 Windows 用户权限。",true);}
  }
  void BindHandoff(){
   Button("Sync",async ()=>await Act("sync"));Button("Pack",async ()=>{using(var dialog=new System.Windows.Forms.FolderBrowserDialog()){dialog.Description="选择需要交接的项目目录";dialog.ShowNewFolderButton=false;if(dialog.ShowDialog()==System.Windows.Forms.DialogResult.OK)await Act("send",null,dialog.SelectedPath);}});
   Button("CopyPrompt",()=>{try{Clipboard.SetText(handoffPrompt);Notice("交接提示词已复制。请在工作机中手动粘贴。",false);}catch{Notice("剪贴板正被占用，请重试。",true);}});
  }
  static void BindResolution(ComboBox modes,string pref,Action failed){
   var previous=modes.Items.Cast<ComboBoxItem>().First();
   try{Files.Local(pref);if(File.Exists(pref)&&new FileInfo(pref).Length<64){string saved=File.ReadAllText(pref).Trim();previous=modes.Items.Cast<ComboBoxItem>().FirstOrDefault(item=>(string)item.Tag==saved)??previous;}}catch(IOException){failed();}catch(UnauthorizedAccessException){failed();}
   modes.SelectedItem=previous;modes.SelectionChanged+=delegate{var chosen=modes.SelectedItem as ComboBoxItem;if(chosen==null||chosen==previous)return;string tmp=pref+"."+Guid.NewGuid().ToString("N");try{Files.Local(pref);File.WriteAllText(tmp,(string)chosen.Tag);if(File.Exists(pref))File.Replace(tmp,pref,null);else File.Move(tmp,pref);previous=chosen;}catch{modes.SelectedItem=previous;failed();}finally{if(File.Exists(tmp))File.Delete(tmp);}};
  }
  static Func<Login> Account=()=>new Login(Files.Root+@"\state",Login.Registered());
  void LoginState(){
   HideLogin();var show=Get<Button>("ShowLogin");show.IsEnabled=false;
   try{
    var account=Account();string user=account.Read(null);bool unclear=account.Staged();
    Text("LoginStatus",unclear?"上次改密码时，没有收到工作机的确认。请打开工作机，再点一次「重设密码」。":user==null?"没有保存，打开桌面时要自己输入。忘了密码时，在工作机开机后点「重设密码」。":"已加密保存在你的 Windows 账户里（用户名 "+user+"），打开时自动登录，不用记。");
    if(user!=null){Get<TextBox>("LoginName").Text=user;show.IsEnabled=true;}
   }catch{Text("LoginStatus","保存的密码读不出来。请在工作机开机后点「重设密码」。");}
  }
  // ---- the password of the workstation. It is shown for a short time only, and never in a notice, a log or a request ----
  readonly DispatcherTimer loginTimer=new DispatcherTimer{Interval=TimeSpan.FromSeconds(30)};
  string answered;
  static Func<Window,string,string,bool> Ask=(owner,title,text)=>MessageBox.Show(owner,text,title,MessageBoxButton.YesNo,MessageBoxImage.Question,MessageBoxResult.No)==MessageBoxResult.Yes;
  void HideLogin(){loginTimer.Stop();var shown=Get<TextBox>("LoginShown");shown.Clear();shown.Visibility=Visibility.Collapsed;Get<Button>("ShowLogin").Content="查看密码";}
  void ShowLogin(){
   var shown=Get<TextBox>("LoginShown");
   if(shown.Visibility==Visibility.Visible){HideLogin();return;}
   try{
    string user=Account().Read((name,secret)=>{IntPtr bstr=System.Runtime.InteropServices.Marshal.SecureStringToBSTR(secret);try{shown.Text=System.Runtime.InteropServices.Marshal.PtrToStringBSTR(bstr);}finally{System.Runtime.InteropServices.Marshal.ZeroFreeBSTR(bstr);}});
    if(user==null){LoginState();return;}
   }catch{LoginState();return;}
   shown.Visibility=Visibility.Visible;Get<Button>("ShowLogin").Content="隐藏密码";loginTimer.Start();
  }
  // Own: the one that was typed. Otherwise a new random one. The program with the rights for the machines hands it over.
  async Task SetLogin(bool own){
   var box=Get<PasswordBox>("LoginPassword");Login account;bool unclear;
   try{
    using(var typed=own?box.SecurePassword:null){
     string fault=!own?null:Get<TextBox>("LoginName").Text.Trim()!="claude"?"这里只能改用户 claude 的密码。":Login.Fault(typed);
     if(fault!=null){Notice(fault,true);return;}
     if(!Ask(win,"改工作机的登录密码",(own?"把工作机的登录密码改成刚才输入的这个？":"给工作机换一个新的随机密码？")+"\n\n新密码会加密保存，以后自动登录。已经打开的 Claude 和桌面不受影响，原来的密码不能再用。"))return;
     if(busy||readingUpdate||!connected)return;
     account=Account();unclear=account.Staged();account.Stage(typed);
    }
   }catch{Notice(Label("LoginFile"),true);return;}
   finally{box.Clear();}
   answered=null;await Act("login",new{op="login"});
   // Without a clear answer the new one stays beside the old one, and the settings say so.
   if(answered==null)Notice(Label("LoginUnsure"),true);
   else if(answered!="OK"&&answered!="LoginUnsure"&&!unclear)try{account.Drop();}catch{}
   LoginState();
  }
  void ForgetLogin(){
   if(!Ask(win,"清除保存的密码","清除后，每次打开桌面都要自己输入密码。请先点「查看密码」记下来。\n\n忘了也没关系，工作机开机后可以在这里重设。\n\n现在清除？"))return;
   ChangeLogin(false);
  }
  void ChangeLogin(bool save){var box=Get<PasswordBox>("LoginPassword");try{var account=Account();if(save){using(var loginValue=box.SecurePassword)account.Save(Get<TextBox>("LoginName").Text.Trim(),loginValue);}else account.Clear();LoginState();}catch{Notice(save?"未能保存凭据。请检查 Linux 用户名、密码和目录权限。":"凭据未能清除。请检查目录权限。",true);}finally{box.Clear();}}
  internal Desktop(){using(var stream=Assembly.GetExecutingAssembly().GetManifestResourceStream("Desktop.xaml"))win=(Window)XamlReader.Load(stream);
   UserGuide.Bind(Get<Button>("Help"),win,false);
   Button("SaveLogin",()=>ChangeLogin(true));Button("ClearLogin",ForgetLogin);Button("ShowLogin",ShowLogin);
   Button("ResetLogin",async ()=>await SetLogin(false));Button("UseLogin",async ()=>await SetLogin(true));LoginState();
   loginTimer.Tick+=delegate{HideLogin();};Get<Expander>("Settings").Collapsed+=delegate{HideLogin();};
   win.StateChanged+=delegate{if(win.WindowState==WindowState.Minimized)HideLogin();};win.Closed+=delegate{HideLogin();};
   BindResolution(Get<ComboBox>("Resolution"),Files.Root+@"\state\desktop-resolution.txt",()=>Notice("分辨率设置无法读写；本次保留原选项。",true));
   Button("CopyReport",CopyReport);
   Get<Expander>("Diagnostics").Expanded+=delegate{ShowReport();};
   var nextPoll=DateTimeOffset.MinValue;
   historyTimer.Tick+=async delegate{
    ShowReport();ReadHistory();
    if(Get<TextBlock>("GateBadge").Text=="已保护"&&statusReport.NeedsRefresh(DateTimeOffset.Now,displayedEvents))
     Badge("状态待更新","#FFF0CE","#846023");
    if(!connected||busy||readingUpdate||win.WindowState==WindowState.Minimized||!win.IsActive||DateTimeOffset.UtcNow<nextPoll)return;
    var profiles=Get<ComboBox>("Profiles");
    var selected=profiles.SelectedItem as ComboBoxItem;
    if(profiles.IsDropDownOpen||(selected!=null&&(string)selected.Tag!=active))return;
    nextPoll=DateTimeOffset.UtcNow.AddSeconds(10);
    await Act("poll");
   };
   win.Loaded+=delegate{historyTimer.Start();ReadHistory();Components(false);};
   Button("ClientCheck",async ()=>await CheckClient("desktop-check"));
   Button("ClientStatus",async ()=>await CheckClient("desktop-state"));
   Button("ClientInstall",async ()=>await CheckClient("desktop-install"));
   Button("CopyDesk",()=>LocalTool("copy_desk.py"));
   Button("ReviewFiles",()=>LocalTool("review_local.py"));
   Button("ProjectTools",()=>LocalTool("owner_desk.py"));
   Button("CheckComponents",()=>Components(true));
   win.StateChanged+=delegate{if(historyTimer.IsEnabled)ReadHistory();};
   win.Closed+=delegate{historyTimer.Stop();};
   win.MaxHeight=SystemParameters.WorkArea.Height;win.Height=Math.Min(win.Height,win.MaxHeight);win.Closing+=(sender,evt)=>{if(busy){evt.Cancel=true;System.Media.SystemSounds.Beep.Play();}};win.Closed+=delegate{if(watcher!=null)watcher.Unregister(null);if(reopen!=null)reopen.Dispose();try{StopFiles();}finally{link.Dispose();}};
   win.Closed+=delegate{gone=true;};
   BindFolders();Button("OpenClaude",async ()=>await GoOn());
   BindHandoff();Button("Open",async ()=>await Act("open"));Button("Stop",async ()=>{if(MessageBox.Show(win,"将关闭工作机和网关。请先保存虚拟机里的工作。","安全关机",MessageBoxButton.OKCancel,MessageBoxImage.Question)==MessageBoxResult.OK)await Act("stop");});
   Button("Pick",()=>ChooseFiles("选择待同步文件"));
   var dropBox=Get<Border>("DropBox");
   DragEventHandler copyFiles=(sender,evt)=>{
    evt.Effects=(evt.AllowedEffects & DragDropEffects.Copy)!=0&&evt.Data.GetDataPresent(DataFormats.FileDrop)
                ?DragDropEffects.Copy:DragDropEffects.None;
    evt.Handled=true;
   };
   dropBox.PreviewDragEnter+=copyFiles;dropBox.PreviewDragOver+=copyFiles;
   dropBox.PreviewDrop+=async (sender,evt)=>{
    copyFiles(sender,evt);
    if(busy||readingUpdate||!connected||workstationState!="Running"||evt.Effects!=DragDropEffects.Copy){evt.Effects=DragDropEffects.None;return;}
    if(Choose((string[])evt.Data.GetData(DataFormats.FileDrop)))await Act("send");
   };
   Button("Pair",async ()=>await Pair());
   Button("Send",async ()=>{if(picked.Count>0||ChooseFiles("选择要发送到虚拟机的文件"))await Act("send");});Button("Receive",async ()=>await Act("receive"));Button("Prepare",async ()=>await Act("prepare"));Button("Folder",()=>{try{string folder=Files.Box(Files.Root+@"\shared","from-vm");Process.Start(Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.Windows),"explorer.exe"),"\""+folder+"\"");}catch{Notice(Label("Path"),true);}});
   Button("SelectProfile",async ()=>{var item=Get<ComboBox>("Profiles").SelectedItem as ComboBoxItem;if(item==null)return;if((string)item.Tag==active){Notice("正在使用的就是这条线路。",false);return;}await Act("select",new{op="select",name=(string)item.Tag});});Button("NewProfile",async ()=>{
    var setup=NetworkForm.Show(win,workstationState=="Off"&&gatewayState=="Off");
    if(setup==null||!await Act("create",setup.Request))return; // refused: the next click shows the same values again
    NetworkForm.Forget(true);if(!setup.Open)return;
    if(await Act("select",new{op="select",name=setup.Name})&&active==setup.Name)await Act("open");
   });
   Get<ComboBox>("Profiles").SelectionChanged+=delegate{Toggle();var selected=Get<ComboBox>("Profiles").SelectedItem as ComboBoxItem;if(!busy&&selected!=null&&(string)selected.Tag!=active)Notice("线路还没有切换。请先安全关机，再点「切换到这条」。",false);};Toggle();win.ContentRendered+=Start;
  }
  async void Start(object sender,EventArgs args){win.ContentRendered-=Start;busy=true;try{
   Files.Box(Bridge.Home,"runtime");records.AddRange(Load("transfers.txt").Where(ValidRecord).Take(8));ShowRecords();await Task.Run(()=>link.Connect());connected=true;await Status(true);Event("本地控制进程已连接。");
  }catch{connected=false;ShowOverview();Notice("没有连上管理程序，所有操作都已停用。",true);}finally{busy=false;Toggle();}
   if(Quick&&connected&&NameOK(active)){WatchReopen();await Act("open");}}
  [STAThread]static int Main(string[] args){try{foreach(var key in new[]{"TMP","TEMP"})Environment.SetEnvironmentVariable(key,Files.Root+@"\tmp");Quick=args.Length==1&&args[0]=="--quick";if(!Quick&&args.Length!=0){if(args[0]=="--worker")Bridge.Broker(args);return 0;}new Application().Run(new Desktop().win);return 0;}catch{return 1;}}
 }
}
