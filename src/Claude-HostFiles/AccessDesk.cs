using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Security.Principal;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading.Tasks;
using System.Web.Script.Serialization;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Documents;
using System.Windows.Markup;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using System.Windows.Threading;

namespace ClaudeVM {
 // Folders, records and tools in one place. The helper process next to it checks and does everything.
 internal sealed class AccessDesk {
  public sealed class Project {
   public string name {get;set;} public string folder {get;set;} public bool added {get;set;} public bool offline {get;set;}
   public bool downloads {get;set;} public bool host {get;set;} public bool review {get;set;} public bool work {get;set;} public bool run {get;set;} public string standing {get;set;}
  }
  public sealed class Opened {public string project {get;set;} public string path {get;set;} public string until {get;set;}}
  public sealed class Disk {public string name {get;set;} public string path {get;set;}}
  public sealed class Line {public string at {get;set;} public string what {get;set;} public string path {get;set;} public string outcome {get;set;} public string why {get;set;}}
  public sealed class Tool {
   public string name {get;set;} public string title {get;set;} public string state {get;set;} public int download_mb {get;set;}
   public Dictionary<string,string> versions {get;set;}
  }
  public sealed class Work {public string[] sets {get;set;} public string[] packages {get;set;} public int percent {get;set;} public string error {get;set;}}
  public sealed class Box {
   public string offline {get;set;} public string error {get;set;} public string folder {get;set;}
   public int used_mb {get;set;} public int older_mb {get;set;} public int free_mb {get;set;}
   public Tool[] sets {get;set;} public Work[] busy {get;set;} public Work[] failed {get;set;} public string[][] own {get;set;}
  }
  public sealed class Packet {
   public string state {get;set;} public string message {get;set;} public string error {get;set;}
   public bool video_set {get;set;}
   public bool strict {get;set;} public Disk[] disks {get;set;} public bool every {get;set;} public Project[] projects {get;set;} public Opened[] opened {get;set;} public Line[] lines {get;set;} public Box tools {get;set;}
  }
  static readonly JavaScriptSerializer Json=new JavaScriptSerializer{MaxJsonLength=8388608};
  static readonly StreamReader In=new StreamReader(Console.OpenStandardInput(),new UTF8Encoding(false,true));
  static readonly Stream Out=Console.OpenStandardOutput();
  static readonly Brush Ink=Color("#292824"),Accent=Color("#9A4125"),Muted=Color("#6B655D"),Rule=Color("#EEEAE2");
  static Brush Color(string s){return (Brush)new BrushConverter().ConvertFromString(s);}
  readonly Window window;
  readonly StackPanel body,actions;
  readonly DispatcherTimer again=new DispatcherTimer{Interval=TimeSpan.FromSeconds(2)};
  Packet now;Box box;
  string lastView,lastTools;
  bool busy,stopped,onlyRefused;
  T Find<T>(string name) where T:FrameworkElement{return (T)window.FindName(name);}
  static string Safe(string s){return Regex.Replace(s??"",@"[\x00-\x1F\u061C\u200B-\u200F\u202A-\u202E\u2060-\u206F\uFEFF]","□");}
  static TextBlock Text(string words,double size,Brush color,bool strong=false){
   return new TextBlock{Text=Safe(words),FontSize=size,Foreground=color,TextWrapping=TextWrapping.Wrap,FontWeight=strong?FontWeights.SemiBold:FontWeights.Normal,VerticalAlignment=VerticalAlignment.Center};
  }
  void Status(string words,bool wrong=false){var t=Find<TextBlock>("Status");t.Text=Safe(words);t.Foreground=wrong?Accent:Muted;}
  Button Press(string words,string name,object request,string note){
   var b=new Button{Content=words,Margin=new Thickness(8,0,0,0),VerticalAlignment=VerticalAlignment.Center};
   System.Windows.Automation.AutomationProperties.SetName(b,words+" "+Safe(name));
   b.Click+=async delegate{await Send(request,note);};
   return b;
  }
  void Row(UIElement left,params Button[] right){
   var row=new DockPanel{Margin=new Thickness(0,11,0,11)};
   var side=new StackPanel{Orientation=Orientation.Horizontal};DockPanel.SetDock(side,Dock.Right);
   foreach(var b in right)if(b!=null)side.Children.Add(b);
   row.Children.Add(side);row.Children.Add(left);
   body.Children.Add(new Border{BorderBrush=Rule,BorderThickness=new Thickness(0,0,0,1),Child=row});
  }
  static StackPanel Stack(params TextBlock[] lines){
   var s=new StackPanel{VerticalAlignment=VerticalAlignment.Center};
   foreach(var t in lines)if(t!=null){if(s.Children.Count>0)t.Margin=new Thickness(0,4,0,0);s.Children.Add(t);}
   return s;
  }
  void Heading(string words){var t=Text(words,13,Muted,true);t.Margin=new Thickness(0,14,0,2);body.Children.Add(t);}
  void Empty(string words){var t=Text(words,14,Muted);t.Margin=new Thickness(0,18,0,18);body.Children.Add(t);}
  bool On(string page){return Find<RadioButton>(page).IsChecked==true;}
  void Draw(){
   var focus=System.Windows.Input.Keyboard.FocusedElement as Button;
   string keep=focus==null?null:System.Windows.Automation.AutomationProperties.GetName(focus);
   body.Children.Clear();actions.Children.Clear();
   if(On("Folders"))Folders();else if(On("Records"))Records();else Tools();
   foreach(var b in actions.Children.OfType<Button>())b.IsEnabled=!busy&&!stopped;
   body.IsEnabled=!busy&&!stopped;
   if(!String.IsNullOrEmpty(keep)){
    var again=body.Children.OfType<Border>().Select(b=>b.Child).OfType<DockPanel>().SelectMany(d=>d.Children.OfType<StackPanel>()).SelectMany(s=>s.Children.OfType<Button>())
     .Concat(actions.Children.OfType<Button>()).FirstOrDefault(b=>System.Windows.Automation.AutomationProperties.GetName(b)==keep);
    if(again!=null)again.Focus();
   }
  }
  void Folders(){
   Find<TextBlock>("Lead").Text=now.strict?"严格隔离模式下，Claude 只能访问已授权的文件夹。":
    "标准模式下，Claude 可直接查找和读取本机普通文件。下方列出已授权的项目，首次修改其他文件夹时会请你确认。";
   foreach(var p in now.projects){
    var may=new List<string>();
    if(p.offline)may.Add(now.strict&&p.folder.Length<=3?"严格隔离模式不开放整个磁盘，关闭这个模式后恢复":"现在找不到这个文件夹，它可能已移动或磁盘没有接上");
    else{
     may.Add(p.review?"可以查看和提交建议，由你确认后才保存":"可以查看、搜索和修改，改动都能撤销");
     if(p.work&&!now.strict)may.Add(p.run?"可以自主编译、测试、启动预览、改名和删除，命令能用这台电脑上装好的工具":"改名和删除不再询问。第一次运行命令前还会问你一次，因为命令现在能用本机工具和其他文件夹");
     else if(p.work)may.Add("可以自主编译、测试、改名和删除，在 Windows 上这些命令没有网络，也打不开别的文件夹");
     else if(!p.review)may.Add("改名、删除和运行命令前会先问你");
     if(p.host)may.Add(String.IsNullOrEmpty(p.standing)?"可以申请运行本机命令，每次都会问你":"到 "+p.standing+" 为止，编译、测试等普通命令不逐条询问，其他命令仍会问你");
     if(p.downloads)may.Add("可以下载清单里的沙箱工具");
     if(!p.added)may.Add("它在 ClaudeVM 的项目文件夹里，移出去就停止共享");
    }
    Row(Stack(Text(p.name,15,Ink,true),Text(p.folder,12,Muted),Text(String.Join("。",may)+"。",13,p.offline?Accent:Ink)),
     p.host&&!String.IsNullOrEmpty(p.standing)?Press("恢复逐条询问",p.name,new{action="ask-again",name=p.name},"正在恢复…"):null,
     p.work?Press("收回自主开发",p.name,new{action="work-off",name=p.name},"正在收回…"):!p.offline&&!p.review?Press("允许自主开发",p.name,new{action="work-on",name=p.name},"正在允许…"):null,
     p.host?Press("收回本机命令",p.name,new{action="host-off",name=p.name},"正在收回…"):null,
     p.downloads?Press("收回下载",p.name,new{action="downloads-off",name=p.name},"正在收回…"):null,
     p.added?Press("停止共享",p.name,new{action="remove",name=p.name},"正在停止共享…"):null);
   }
   if(now.projects.Length==0)Empty(now.strict?"暂未授权文件夹。请拖入文件夹或点「授权文件夹」。":
    "暂无已授权的项目。需要在工作机的「我的电脑」里选择文件夹时，可在这里提前授权。");
   if(now.opened.Length>0){
    Heading("你单独允许打开的文件");
    foreach(var o in now.opened)Row(Stack(Text(o.project+" / "+o.path,14,Ink),Text("到 "+o.until+" 自动失效",12,Muted)),Press("收回",o.path,new{action="close",name=o.project,path=o.path},"正在收回…"));
   }
   if(now.disks!=null&&now.disks.Length>0){
    Heading("整个磁盘");
    foreach(var d in now.disks)Row(Stack(Text(d.name,15,Ink,true),Text("添加后，这个磁盘上的文件夹都不用再单独允许。存放密钥的文件和 ClaudeVM 自己的程序仍然打不开。",13,Muted)),Press("添加整个磁盘",d.name,new{action="add",path=d.path},"正在添加…"));
   }
   Heading("高级");
   if(!now.strict){
    var pick=new Button{Content=now.video_set?"重新选择":"选择 FFmpeg",Margin=new Thickness(8,0,0,0)};
    System.Windows.Automation.AutomationProperties.SetName(pick,"选择用于视频审阅的 FFmpeg");
    pick.Click+=async delegate{
     using(var dlg=new System.Windows.Forms.OpenFileDialog{Title="选择可信的 ffmpeg.exe，目录内还需包含 ffprobe.exe",Filter="FFmpeg|ffmpeg.exe",CheckFileExists=true,RestoreDirectory=true,Multiselect=false})
      if(dlg.ShowDialog()==System.Windows.Forms.DialogResult.OK)await Send(new{action="video-pick",path=dlg.FileName},"正在核对两个视频工具…");
    };
    Row(Stack(Text("本机视频审阅",15,Ink,true),
      Text(now.video_set?"已记住选择。更新 FFmpeg 后请重新选择。":"自动查找 FFmpeg 和 FFprobe。使用便携版时可自己选择可信程序。",13,Muted)),
      pick,now.video_set?Press("恢复自动查找","视频工具",new{action="video-reset"},"正在恢复…"):null);
   }
   Row(Stack(Text("严格隔离模式",15,Ink,true),Text(now.strict?"已打开。Claude 只能看到上面的文件夹，在 Windows 上运行的命令没有网络，也打不开别的文件夹。":
    "已关闭。打开后，Claude 只能看到上面的文件夹，在 Windows 上运行的命令没有网络，也打不开别的文件夹。预览服务和装在个人文件夹里的工具会用不了。",13,now.strict?Ink:Muted)),
    now.strict?Press("关闭","严格隔离模式",new{action="strict-off"},"正在关闭…"):Press("打开","严格隔离模式",new{action="strict-on"},"正在打开…"));
   if(now.every)actions.Children.Add(Press("新项目先问我","",new{action="every-off"},"正在保存…"));
   if(now.strict)actions.Children.Add(Press("更多权限设置","",new{action="settings"},"已打开。改完后回到这里会自动刷新。"));
   var add=new Button{Content="授权文件夹",Margin=new Thickness(8,0,0,0)};
   add.Click+=async delegate{
    using(var d=new System.Windows.Forms.FolderBrowserDialog{Description="选择要交给 Claude 的文件夹。它会留在原来的位置。",ShowNewFolderButton=true})
     if(d.ShowDialog()==System.Windows.Forms.DialogResult.OK)await Send(new{action="add",path=d.SelectedPath},"正在添加…");
   };
   actions.Children.Add(add);
  }
  void Records(){
   Find<TextBlock>("Lead").Text="Claude 在这台电脑上做过什么、哪些被拒绝、为什么。这里只记文件名，不记内容，也不会离开这台电脑。";
   var rows=now.lines.Where(l=>!onlyRefused||l.outcome=="拒绝").ToArray();
   foreach(var l in rows){
    var grid=new Grid{Margin=new Thickness(0,7,0,7)};
    foreach(var w in new[]{88.0,96,0,190})grid.ColumnDefinitions.Add(new ColumnDefinition{Width=w>0?new GridLength(w):new GridLength(1,GridUnitType.Star)});
    bool no=l.outcome=="拒绝";
    var cells=new[]{Text(l.at,12,Muted),Text(l.what,13,Ink),Text(l.path,13,Ink),Text(l.outcome+(String.IsNullOrEmpty(l.why)?"":" · "+l.why),12,no?Accent:Muted)};
    for(int i=0;i<4;i++){cells[i].Margin=new Thickness(0,0,10,0);Grid.SetColumn(cells[i],i);grid.Children.Add(cells[i]);}
    body.Children.Add(new Border{BorderBrush=Rule,BorderThickness=new Thickness(0,0,0,1),Child=grid});
   }
   if(rows.Length==0)Empty(onlyRefused?"没有被拒绝的操作。":"还没有记录。");
   var filter=new Button{Content=onlyRefused?"显示全部":"只看被拒绝的"};
   filter.Click+=delegate{onlyRefused=!onlyRefused;Draw();Find<ScrollViewer>("Scroll").ScrollToTop();};
   actions.Children.Add(filter);
   actions.Children.Add(Press("刷新","",new{action="view"},"正在刷新…"));
  }
  static object Ask(string action,string name=null){return new{action="tools",ask=new{action=action,name=name}};}
  void Tools(){
   var lead=Find<TextBlock>("Lead");
   lead.Text="Claude 需要时会自己准备这些工具，所有对话共用。它们只装在工作机里，不改动 Windows，也不改动 Ubuntu 自带的程序。";
   if(box==null){Empty("正在询问工作机…");return;}
   var refresh=Press("刷新","",Ask("status"),"正在询问工作机…");
   if(!String.IsNullOrEmpty(box.offline)){Empty(box.offline);actions.Children.Add(refresh);return;}
   lead.Text+="\n已用 "+Size(box.used_mb)+"，还有 "+Size(box.free_mb)+" 可用。位置  "+Safe(box.folder);
   var working=box.busy??new Work[0];
   foreach(var t in box.sets){
    var w=working.FirstOrDefault(x=>x.sets!=null&&x.sets.Contains(t.name));
    var f=(box.failed??new Work[0]).FirstOrDefault(x=>x.sets!=null&&x.sets.Contains(t.name));
    string state=w!=null?"正在准备，"+w.percent+"%":t.state=="ready"?"可以使用":t.state=="damaged"?"文件有损坏，需要修复":f!=null?"上次没有成功："+f.error:"还没有准备，需要下载 "+Size(t.download_mb);
    string versions=String.Join("，",t.versions.Select(v=>v.Key+" "+v.Value));
    Row(Stack(Text(t.title,15,Ink,true),Text(versions,12,Muted),Text(state,13,w==null&&(t.state=="damaged"||t.state!="ready"&&f!=null)?Accent:Ink)),
     w!=null?null:t.state=="ready"?Press("移除",t.title,Ask("remove",t.name),"正在移除…"):Press(t.state=="damaged"?"修复":f!=null?"再试一次":"现在准备",t.title,t.state=="damaged"?Ask("repair"):Ask("prepare",t.name),"已开始，可以关闭这个窗口。"));
   }
   if(box.own!=null&&box.own.Length>0){
    Heading("某个项目专用的版本");
    foreach(var o in box.own)Row(Stack(Text(String.Join("，",o),13,Ink)));
   }
   if(box.older_mb>0)actions.Children.Add(Press("清理旧版本（"+Size(box.older_mb)+"）","",Ask("tidy"),"正在清理…"));
   actions.Children.Add(Press("检查并修复","",Ask("repair"),"正在逐个核对文件，损坏的会重新下载…"));
   actions.Children.Add(refresh);
  }
  static string Size(int mb){return mb>=1000?(mb/1000.0).ToString("0.0")+" GB":mb+" MB";}
  static string Call(object request){
   byte[] bytes=Encoding.UTF8.GetBytes(Json.Serialize(request)+"\n");
   Out.Write(bytes,0,bytes.Length);Out.Flush();
   string line=In.ReadLine();if(line==null)throw new EndOfStreamException();
   return line;
  }
  void Take(Packet reply){
   if(reply.state=="tools"){
    box=reply.tools;
    if(!String.IsNullOrEmpty(box.error))Status(box.error,true);
    again.IsEnabled=box.busy!=null&&box.busy.Length>0;
   }else now=reply;
   if(!String.IsNullOrEmpty(reply.error))Status(reply.error,true);
   else if(!String.IsNullOrEmpty(reply.message))Status(reply.message);
  }
  // A quiet look (without a note) never takes a click away: nothing is greyed out, and nothing is drawn again unless something is new.
  async Task Send(object request,string note){
   if(note==null&&busy)return;
   while(busy)await Task.Delay(30);
   if(stopped)return;
   busy=true;bool draw=true;
   try{
    if(note!=null){Status(note);foreach(var b in actions.Children.OfType<Button>())b.IsEnabled=false;body.IsEnabled=false;}
    string line=await Task.Run(()=>Call(request));
    var reply=Json.Deserialize<Packet>(line);
    if(note!=null&&note.StartsWith("正在"))Status("");
    draw=note!=null||line!=(reply.state=="tools"?lastTools:lastView);
    if(reply.state=="tools")lastTools=line;else lastView=line;
    if(draw)Take(reply);
    while(draw&&note==null&&System.Windows.Input.Mouse.LeftButton==System.Windows.Input.MouseButtonState.Pressed)await Task.Delay(40);
   }catch{stopped=draw=true;Status("窗口和后台的连接断开了，请关闭后重新打开。",true);}
   finally{busy=false;if(draw)Draw();}
  }
  AccessDesk(Packet first){
   now=first;
   using(var input=Assembly.GetExecutingAssembly().GetManifestResourceStream("AccessDesk.xaml"))window=(Window)XamlReader.Load(input);
   window.MaxHeight=Math.Max(window.MinHeight,SystemParameters.WorkArea.Height-16);
   body=Find<StackPanel>("Body");actions=Find<StackPanel>("Actions");
   foreach(string page in new[]{"Folders","Records","Tools"})Find<RadioButton>(page).Checked+=async delegate{
    Status("");Draw();Find<ScrollViewer>("Scroll").ScrollToTop();
    if(On("Tools"))await Send(Ask("status"),null);
   };
   again.Tick+=async delegate{if(On("Tools"))await Send(Ask("status"),null);else again.Stop();};
   window.Activated+=async delegate{if(!busy&&!stopped&&!On("Tools"))await Send(new{action="view"},null);};
   DragEventHandler over=(s,e)=>{e.Effects=!busy&&e.Data.GetDataPresent(DataFormats.FileDrop,false)?e.AllowedEffects&DragDropEffects.Copy:DragDropEffects.None;e.Handled=true;};
   window.PreviewDragEnter+=over;window.PreviewDragOver+=over;
   window.PreviewDrop+=async (s,e)=>{
    e.Handled=true;string[] names=null;
    try{names=e.Data.GetData(DataFormats.FileDrop,false) as string[];}catch(Exception){}
    if(names==null||names.Length!=1||!Directory.Exists(names[0])){Status("请一次拖入一个文件夹。单个文件可以直接拖到 Claude 窗口上。",true);return;}
    Find<RadioButton>("Folders").IsChecked=true;await Send(new{action="add",path=names[0]},"正在添加…");
   };
   Draw();
  }
  void Render(){
   var root=(FrameworkElement)window.Content;window.Content=null;root.Resources=window.Resources;
   var frame=new Border{Child=root,Background=window.Background};
   TextElement.SetFontFamily(frame,window.FontFamily);TextElement.SetFontSize(frame,14);TextElement.SetForeground(frame,Ink);
   var size=new Size(884,641);frame.Measure(size);frame.Arrange(new Rect(size));frame.UpdateLayout();
   var bitmap=new RenderTargetBitmap(884,641,96,96,PixelFormats.Pbgra32);bitmap.Render(frame);
   var png=new PngBitmapEncoder();png.Frames.Add(BitmapFrame.Create(bitmap));
   using(var b=new MemoryStream()){png.Save(b);b.WriteTo(Out);}
  }
  [STAThread] static int Main(string[] args){
   try{
    if(new WindowsPrincipal(WindowsIdentity.GetCurrent()).IsInRole(WindowsBuiltInRole.Administrator))return 2;
    var first=Json.Deserialize<Packet>(In.ReadLine());
    if(first==null||first.state!="view")return 3;
    var app=new AccessDesk(first);
    if(args.Length==2&&args[0]=="--render"){
     app.busy=true;app.Find<RadioButton>(args[1]).IsChecked=true;app.busy=false;
     string more=In.ReadLine();if(!String.IsNullOrEmpty(more))app.Take(Json.Deserialize<Packet>(more));
     app.Draw();app.Render();return 0;
    }
    if(args.Length!=0)return 3;
    app.window.ShowDialog();return 0;
   }catch(Exception e){if(args.Length>0)Console.Error.WriteLine(e);return 2;}
  }
 }
}
