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
     if(!connected||busy||!NameOK(active))return;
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
  static readonly Dictionary<string,string> labels=new Dictionary<string,string>{
   {"WizardVpn","找不到接管该地址的 VPN 网卡。请开启 VPN 客户端的 TUN 模式，或使用订阅链接。"},{"WizardFields","未能保存线路。请核对服务器地址、固定出口和代理资料。"},{"WizardRelay","未能建立专用网关连接。请检查 Windows 防火墙、VPN 与专用端口。"},
   {"HandoffPolicy","同步已停止：文件受保护、超过限制或无法安全检查。原文件未被覆盖。"},
   {"DesktopTransport","工作机桌面连接未建立。请确认 HvSocket 已就绪、Windows 账户与保存凭据时相同，再重新连接。"},
   {"DesktopConfig","未能保存本工作机的 VMConnect 设置，未打开桌面。"},{"DesktopMedia","工作机桌面更新介质未通过校验，未打开桌面。"},
   {"GWStart","正在启动隔离网关"},{"SerialWait","正在等待串口代理"},{"Seal","正在核验隔离规则"},{"Probing","正在核验出口、IPv6、DNS 和防火墙"},{"Admitted","网关检查通过，正在打开工作机"},
   {"Release","正在请求工作机卸载并刷盘"},{"HostMount","正在确认并接管交换卷"},{"Verifying","正在处理共享目录并校验文件内容"},{"Dismount","正在独占刷盘并卸载宿主卷"},{"Mounting","正在确认 Cinnamon 共享目录"},{"StopWS","正在关闭工作机"},{"StopGW","正在关闭网关"},
   {"IPv4","实测 IPv4 与选中配置不一致。"},{"IPv6","IPv6 阻断检查未通过。"},{"DNS","网关 DNS 解析或服务检查失败。"},{"Firewall","防火墙或出口 ACL 不符合要求。"},{"Probe","无法完成独立公网出口探测。"},{"Gate","IPv4、IPv6、DNS、防火墙或转发许可未全部通过。"},{"Tunnel","隧道转发未就绪。请点击「校验 IP 并打开虚拟机」重新校验。"},{"Serial","串口代理未应答或启动超时。"},{"Identity","项目虚拟机或网络拓扑身份不符。"},{"Profile","配置无效、名称已存在、配置已变更或凭据来源不匹配。"},{"Busy","另一项操作持有项目锁，请稍后重试。"},
   {"GuestBusy","工作机未确认卸载和刷盘；请关闭占用共享目录的文件后重试。"},{"VolumeBusy","宿主卷仍被占用；请关闭该盘的窗口和文件后重试。"},{"VolumeIdentity","无法确认现有交换卷身份或盘符，操作已中止。"},{"Detach","未确认交换卷已卸载，未将其交给另一端。"},{"Mount","虚拟机尚未确认传输盘。请重试「连接传输盘」。"},{"Conflict","存在同名而内容不同的文件；请改名后重试，原文件未覆盖。"},{"Hash","SHA-256 校验失败，未发布该文件。"},{"Power","请确认虚拟机状态；切换出口前两台虚拟机均须完全关机。"},{"WSOff","请先通过门禁打开工作机。"},{"Path","仅支持本地普通文件和目录；不接受链接、网络路径或保留名称。"},{"Access","缺少操作权限。"},{"Failed","操作未完成；请检查磁盘空间、文件占用和 Hyper-V 状态。"}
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
  void Badge(string text,string bg,string fg){Text("GateBadge",text);Get<TextBlock>("GateBadge").Foreground=Color(fg);Get<Border>("Badge").Background=Color(bg);}
  readonly DispatcherTimer historyTimer=new DispatcherTimer{Interval=TimeSpan.FromSeconds(4)};
  bool readingHistory;
  string[] displayedEvents;
  void RenderEvents(string[] value){
   if(displayedEvents!=null && displayedEvents[0]==value[0] && displayedEvents[1]==value[1])return;
   displayedEvents=value;
   Text("LastEvent",value[0]);Text("HistoryBody",value[1]);
   Get<TextBlock>("LastEvent").Foreground=Color(value[0].EndsWith("校验通过")?"#395D4A":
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
  void ShowGate(){Text("DNSCheck","暂无记录");var data=Load("gate.txt");Badge("尚未校验","#EEECE7","#625F55");Text("GateInfo","上次门禁：当前配置暂无记录");if(data.Length!=4 || data[0]!=active || !Regex.IsMatch(data[1],@"^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d$"))return;
   if(data[2]=="pass"){Text("DNSCheck","通过 · "+data[1].Substring(11));Badge("上次通过","#E4F0E6","#376746");Text("GateInfo","上次门禁："+data[1]+" · IPv4 精确匹配，IPv6 已阻断，DNS 与防火墙正常");}
   if(data[2]=="deny"){Text("DNSCheck","未确认");Badge("上次已拦截","#F9E8E2","#A23629");Text("GateInfo","上次门禁："+data[1]+" · "+Label(data[3]));}
  }
  string handoffPrompt="";
  void Toggle(){Get<FrameworkElement>("LoginControls").IsEnabled=!busy;foreach(var name in new[]{"Open","Stop","NewProfile","SelectProfile","Profiles","Refresh"})Get<FrameworkElement>(name).IsEnabled=!busy&&connected;Get<Button>("CopyPrompt").IsEnabled=!busy&&handoffPrompt.Length!=0;var selected=Get<ComboBox>("Profiles").SelectedItem as ComboBoxItem;Get<Button>("Open").IsEnabled=!busy&&connected&&selected!=null&&(string)selected.Tag==active;
   bool canTransfer=!busy&&connected&&workstationState=="Running";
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
   Text("TransferHint",!running?"请先点击上方「校验 IP 并打开虚拟机」。":
        mount.Length==0?"打开工作机桌面时自动连接传输盘。如需重试，可点「连接传输盘」。":
        "虚拟机桌面和应用菜单提供两个文件夹入口。已有桌面会话可先在文件管理器中按 Ctrl+L 粘贴下方路径。");
  }
  static string State(object raw){switch(Convert.ToString(raw)){case "Running":return "运行中";case "Off":return "已关机";case "Starting":return "启动中";case "Stopping":return "关机中";case "Saved":return "已保存";case "Paused":return "已暂停";default:return "未知";}}
  async Task<Dictionary<string,object>> Request(object command){return await Task.Run(()=>link.Run(command,stage=>win.Dispatcher.Invoke(()=>{if(stage!=lastStage&&labels.ContainsKey(stage)){lastStage=stage;Notice(Label(stage),false);Event(Label(stage));}})));}
  static bool OK(Dictionary<string,object> reply){return reply.ContainsKey("ok")&&reply["ok"] is bool && (bool)reply["ok"];}
  async Task Status(bool checkLease=false){var reply=await Request(new{op="status",checkLease=checkLease});if(!OK(reply))throw new IOException();var data=(Dictionary<string,object>)reply["data"];active=(string)data["active"];if(!NameOK(active))throw new IOException();var box=Get<ComboBox>("Profiles");box.Items.Clear();Text("IP","未配置");foreach(Dictionary<string,object> profile in (IEnumerable)data["profiles"]){string name=(string)profile["name"],ip=(string)profile["ip"];if(!NameOK(name))continue;var item=new ComboBoxItem{Content=name+"   ·   "+(ip==""?"无有效 IPv4":ip),Tag=name};box.Items.Add(item);if(name==active){box.SelectedItem=item;Text("IP",ip==""?"无有效 IPv4":ip);}}Text("WS",State(data["WS"]));Text("GW",State(data["GW"]));ShowGate();
   workstationState=Convert.ToString(data["WS"]);gatewayState=Convert.ToString(data["GW"]);ShowTransferPaths();
   Text("SnapshotTime","虚拟机状态  "+DateTime.Now.ToString("HH:mm:ss"));
   Text("ForwardCheck",workstationState=="Off"||gatewayState=="Off"?"未运行":"请刷新状态");
   var openButton=Get<Button>("Open");
   openButton.Content="校验 IP 并打开虚拟机";
   openButton.ToolTip="使用当前线路，校验 IP 和 DNS 通过后才连接。";
   if(!checkLease)return;string lease=data.ContainsKey("leaseState")?Convert.ToString(data["leaseState"]):"";
   if(workstationState=="Running"&&gatewayState=="Running")
    Text("ForwardCheck",WatchHistory.Lease(lease)+" · "+DateTime.Now.ToString("HH:mm:ss"));
   if(lease=="closed"||lease=="unknown"){bool closed=lease=="closed";openButton.Content="重新校验并恢复";string text=closed?"工作机转发已关闭。请点「重新校验并恢复」，使用当前线路复核 IP 和 DNS。":"无法确认转发状态。请稍后刷新或重新校验。";Badge(closed?"转发已关闭":"状态未确认",closed?"#F9E8E2":"#FFF0CE",closed?"#A23629":"#846023");Notice(text,true);Event(text);}
   else Notice(lease=="active"?"当前转发租约有效。":"状态已刷新。",false);
  }
  void ShowPicked(){
   var names=picked.Select(Path.GetFileName).ToArray();
   Text("Picked",names.Length==0?"把电脑上的文件拖到这里即可发送。":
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
  async Task<bool> Act(string op,object custom=null,string project=null){if(busy||!connected)return false;busy=true;Toggle();Get<ComboBox>("Resolution").IsEnabled=false;lastStage="";Batch batch=null;try{
   if(op=="status"){Text("ForwardCheck","未确认");await Status(true);ReadHistory();return true;}
   if(op=="open"){Badge("校验中","#FFF0CE","#846023");Notice("正在校验当前出口，门禁通过后才打开桌面。",false);}
   else Notice("正在执行本地操作…",false);
   string[] files=picked.ToArray();object command=custom??new{op=op,name=active};
   if(op=="open")command=new{op=op,name=active,resolution=(string)((ComboBoxItem)Get<ComboBox>("Resolution").SelectedItem).Tag};
   if(project!=null){
    Notice("正在筛选项目文件并生成交接包。",false);handoffPrompt="";
    Dictionary<string,object> pack;try{pack=await Task.Run(()=>Package(project));}catch{Notice("交接包未生成。请检查项目路径、文件筛选规则和 Git 元数据。",true);return false;}
    files=new[]{(string)pack["archivePath"]};Files.Local(files[0]);handoffPrompt=(string)pack["promptText"];picked.Add(files[0]);ShowPicked();
   }
   if(op=="send"||(op=="sync"&&files.Length>0)){batch=new Batch();Notice("正在暂存并校验所选文件…",false);await Task.Run(()=>batch.Stage(files,op=="sync"));command=new{op=op,batch=batch.Id};}
   var reply=await Request(command);bool ok=OK(reply);string code=!ok&&reply.ContainsKey("code")?(string)reply["code"]:"Failed";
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
     case "open":message=mount.Length>0?"桌面已打开，传输盘已连接。":"桌面已打开，传输盘连接未确认。请点「连接传输盘」重试。";break;
     case "select":message="出口配置已切换；下次打开桌面时将重新校验。";break;case "create":message="配置已保存。当前出口未改变。";break;default:message="交换卷已卸载，工作机与网关均已关机。";break;}
    if(op=="send"||op=="receive"||op=="sync"){ShowRecords();try{Store("transfers.txt",records.ToArray());}catch(IOException){message+=" 传输记录未保存。";}catch(UnauthorizedAccessException){message+=" 传输记录未保存。";}}
   }
   if(ok&&op=="open"&&Quick){
    recoveryBudget=2;
    bool online=false;
    try{online=await StartFiles();}catch(Exception){online=false;}
    message+=online?" 项目文件服务已启动。":" 文件服务未就绪，请单独启动项目读写。";
    if(online)win.WindowState=WindowState.Minimized;
   }
   Notice(message,!ok);Event(message);await Status();return ok;
  }catch(IOException error){Notice(error.Message=="handoff-policy"?Label("HandoffPolicy"):"文件操作未完成，请检查空间、占用或重名。",true);Event("文件操作未完成。");}
  catch{Notice("未取得完整结果。请刷新状态并检查暂存空间、文件占用或重名；不要强制摘盘。",true);Event("操作结果未确认。");}
  finally{if(batch!=null)try{batch.Dispose();}catch{Event("暂存文件未完全清理。");}busy=false;Toggle();Get<ComboBox>("Resolution").IsEnabled=true;}return false;}
  void Button(string name,Action action){Get<Button>(name).Click+=delegate{action();};}
  void BindHandoff(){
   Button("Sync",async ()=>await Act("sync"));Button("Pack",async ()=>{using(var dialog=new System.Windows.Forms.FolderBrowserDialog()){dialog.Description="选择需要交接的项目目录";dialog.ShowNewFolderButton=false;if(dialog.ShowDialog()==System.Windows.Forms.DialogResult.OK)await Act("send",null,dialog.SelectedPath);}});
   Button("CopyPrompt",()=>{try{Clipboard.SetText(handoffPrompt);Notice("交接提示词已复制。请在工作机中手动粘贴。",false);}catch{Notice("剪贴板正被占用，请重试。",true);}});
  }
  static void BindResolution(ComboBox modes,string pref,Action failed){
   var previous=modes.Items.Cast<ComboBoxItem>().First();
   try{Files.Local(pref);if(File.Exists(pref)&&new FileInfo(pref).Length<64){string saved=File.ReadAllText(pref).Trim();previous=modes.Items.Cast<ComboBoxItem>().FirstOrDefault(item=>(string)item.Tag==saved)??previous;}}catch(IOException){failed();}catch(UnauthorizedAccessException){failed();}
   modes.SelectedItem=previous;modes.SelectionChanged+=delegate{var chosen=modes.SelectedItem as ComboBoxItem;if(chosen==null||chosen==previous)return;string tmp=pref+"."+Guid.NewGuid().ToString("N");try{Files.Local(pref);File.WriteAllText(tmp,(string)chosen.Tag);if(File.Exists(pref))File.Replace(tmp,pref,null);else File.Move(tmp,pref);previous=chosen;}catch{modes.SelectedItem=previous;failed();}finally{if(File.Exists(tmp))File.Delete(tmp);}};
  }
  Login Account(){return new Login(Files.Root+@"\state",Login.Registered());}
  void LoginState(){try{string user=Account().Read(null);Text("LoginStatus",user==null?"未保存，登录时手动输入":"已加密保存 · "+user);if(user!=null)Get<TextBox>("LoginName").Text=user;}catch{Text("LoginStatus","凭据不可读取，请清除后重新保存。");}}
  void ChangeLogin(bool save){var box=Get<PasswordBox>("LoginPassword");try{var account=Account();if(save){using(var loginValue=box.SecurePassword)account.Save(Get<TextBox>("LoginName").Text.Trim(),loginValue);}else account.Clear();LoginState();}catch{Notice(save?"未能保存凭据。请检查 Linux 用户名、密码和目录权限。":"凭据未能清除。请检查目录权限。",true);}finally{box.Clear();}}
  internal Desktop(){using(var stream=Assembly.GetExecutingAssembly().GetManifestResourceStream("Desktop.xaml"))win=(Window)XamlReader.Load(stream);
   UserGuide.Bind(Get<Button>("Help"),win,false);
   Button("SaveLogin",()=>ChangeLogin(true));Button("ClearLogin",()=>ChangeLogin(false));LoginState();
   BindResolution(Get<ComboBox>("Resolution"),Files.Root+@"\state\desktop-resolution.txt",()=>Notice("分辨率设置无法读写；本次保留原选项。",true));
   historyTimer.Tick+=delegate{ReadHistory();};
   win.Loaded+=delegate{historyTimer.Start();ReadHistory();};
   win.StateChanged+=delegate{if(historyTimer.IsEnabled)ReadHistory();};
   win.Closed+=delegate{historyTimer.Stop();};
   win.MaxHeight=SystemParameters.WorkArea.Height;win.Height=Math.Min(win.Height,win.MaxHeight);win.Closing+=(sender,evt)=>{if(busy){evt.Cancel=true;System.Media.SystemSounds.Beep.Play();}};win.Closed+=delegate{if(watcher!=null)watcher.Unregister(null);if(reopen!=null)reopen.Dispose();try{StopFiles();}finally{link.Dispose();}};
   BindHandoff();Button("Refresh",async ()=>await Act("status"));Button("Open",async ()=>await Act("open"));Button("Stop",async ()=>{if(MessageBox.Show(win,"将卸载交换卷，并依次关闭工作机与网关。请先保存桌面内的工作。","安全关机",MessageBoxButton.OKCancel,MessageBoxImage.Question)==MessageBoxResult.OK)await Act("stop");});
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
    if(busy||!connected||workstationState!="Running"||evt.Effects!=DragDropEffects.Copy){evt.Effects=DragDropEffects.None;return;}
    if(Choose((string[])evt.Data.GetData(DataFormats.FileDrop)))await Act("send");
   };
   Button("Pair",async ()=>{
    if(busy)return;
    if(!Quick||projectHost==null||projectHost.HasExited){Notice("请从安装目录打开「接入工作台」，等项目文件服务就绪后再发送。",true);return;}
    if(picked.Count>0){Notice("请先完成列表中已有的传输，再发送接入向导。",true);return;}
    var file=Path.Combine(Directory.GetParent(Files.Root).FullName,"首次接入","connect.py");
    if(!Choose(new[]{file}))return;
    if(await Act("send"))Notice("已发送。请在工作机按 Alt + F2，运行 /usr/bin/python3 /mnt/CVMFILES/to-vm/connect.py",false);
   });
   Button("Send",async ()=>{if(picked.Count>0||ChooseFiles("选择要发送到虚拟机的文件"))await Act("send");});Button("Receive",async ()=>await Act("receive"));Button("Prepare",async ()=>await Act("prepare"));Button("Folder",()=>{try{string folder=Files.Box(Files.Root+@"\shared","from-vm");Process.Start(Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.Windows),"explorer.exe"),"\""+folder+"\"");}catch{Notice(Label("Path"),true);}});
   Button("SelectProfile",async ()=>{var item=Get<ComboBox>("Profiles").SelectedItem as ComboBoxItem;if(item==null)return;if((string)item.Tag==active){Notice("该出口已是当前配置。",false);return;}await Act("select",new{op="select",name=(string)item.Tag});});Button("NewProfile",async ()=>{
    var setup=NetworkForm.Show(win,workstationState=="Off"&&gatewayState=="Off");
    if(setup==null||!await Act("create",setup.Request)||!setup.Open)return;
    if(await Act("select",new{op="select",name=setup.Name})&&active==setup.Name)await Act("open");
   });
   Get<ComboBox>("Profiles").SelectionChanged+=delegate{Toggle();var selected=Get<ComboBox>("Profiles").SelectedItem as ComboBoxItem;if(!busy&&selected!=null&&(string)selected.Tag!=active)Notice("出口尚未切换。请先安全关机并应用选择，或重新选中当前配置。",false);};Toggle();win.ContentRendered+=Start;
  }
  async void Start(object sender,EventArgs args){win.ContentRendered-=Start;busy=true;try{
   Files.Box(Bridge.Home,"runtime");records.AddRange(Load("transfers.txt").Where(ValidRecord).Take(8));ShowRecords();await Task.Run(()=>link.Connect());connected=true;await Status();Notice("控制台已就绪。",false);Event("本地控制进程已连接。");
  }catch{connected=false;Notice("未连接管理进程。请关闭并重新双击软件，使用同一 Windows 账户确认 UAC。",true);}finally{busy=false;Toggle();}
   if(Quick&&connected&&NameOK(active)){WatchReopen();await Act("open");}}
  [STAThread]static int Main(string[] args){try{foreach(var key in new[]{"TMP","TEMP"})Environment.SetEnvironmentVariable(key,Files.Root+@"\tmp");Quick=args.Length==1&&args[0]=="--quick";if(!Quick&&args.Length!=0){if(args[0]=="--worker")Bridge.Broker(args);return 0;}new Application().Run(new Desktop().win);return 0;}catch{return 1;}}
 }
}
