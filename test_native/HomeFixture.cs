using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Text;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using System.Windows.Threading;

// The management window, without showing it and without any machine. Writes pictures of the main states.
namespace ClaudeVM {
 static class HomeFixture {
  static int bad;static string shots;
  static void Check(string name,bool good,object detail=null){Console.WriteLine((good?"ok    ":"FAIL  ")+name+(good||detail==null?"":"  | "+detail));if(!good)bad++;}
  static IEnumerable<T> All<T>(DependencyObject root) where T:DependencyObject {
   foreach(var child in LogicalTreeHelper.GetChildren(root).OfType<DependencyObject>()){
    if(child is T)yield return (T)child;
    foreach(var more in All<T>(child))yield return more;
   }
  }
  static void Settle(){
   var frame=new DispatcherFrame();
   Dispatcher.CurrentDispatcher.BeginInvoke(DispatcherPriority.Background,new Action(()=>frame.Continue=false));
   Dispatcher.PushFrame(frame);
  }
  // The content sits in a real window far off the screen. That window has none of the program's events, so nothing starts.
  static Window holder;
  static void Shot(Window window,double width,double height,string name){
   if(holder==null){
    var content=(FrameworkElement)window.Content;window.Content=null;
    holder=new Window{Left=-6000,Top=-6000,WindowStyle=WindowStyle.None,ResizeMode=ResizeMode.NoResize,ShowInTaskbar=false,ShowActivated=false,Resources=window.Resources,
     Background=window.Background,Foreground=window.Foreground,FontFamily=window.FontFamily,FontSize=window.FontSize,UseLayoutRounding=true,Content=content};
    holder.Show();
   }
   holder.Width=width;holder.Height=height;holder.UpdateLayout();Settle();holder.UpdateLayout();
   var body=(FrameworkElement)holder.Content;var size=new Size(body.ActualWidth,body.ActualHeight);
   var card=(FrameworkElement)((Border)window.FindName("Folders")).Child;
   Check(name+": the cards use the width",Math.Abs(size.Width-width)<2&&card.ActualWidth>=Math.Min(width,880)-60-46-20,size+" card "+card.ActualWidth);
   Save(window.Background,body,size,name);
  }
  static void Save(Brush ground,FrameworkElement body,Size size,string name){
   var draw=new DrawingVisual();
   using(var c=draw.RenderOpen()){c.DrawRectangle(ground,null,new Rect(size));c.DrawRectangle(new VisualBrush(body){Stretch=Stretch.None,ViewboxUnits=BrushMappingMode.Absolute,Viewbox=new Rect(size)},null,new Rect(size));}
   var image=new RenderTargetBitmap((int)size.Width,(int)size.Height,96,96,PixelFormats.Pbgra32);image.Render(draw);
   var png=new PngBitmapEncoder();png.Frames.Add(BitmapFrame.Create(image));
   using(var file=File.Create(Path.Combine(shots,name+".png")))png.Save(file);
  }

  static Dictionary<string,object> Folder(string name,string folder,bool offline=false){return new Dictionary<string,object>{{"name",name},{"folder",folder},{"offline",offline}};}
  static bool Until(Func<bool> done,int seconds){
   var end=DateTime.UtcNow.AddSeconds(seconds);
   while(!done()){if(DateTime.UtcNow>end)return false;Settle();System.Threading.Thread.Sleep(20);}
   return true;
  }

  static void Home(string given){
   Func<string,string,string,bool,string,string> say=(ws,gw,lease,route,denied)=>Desktop.Overview(true,ws,gw,lease,route,denied)[0];
   Check("no management program",Desktop.Overview(false,"","","",true,null)[0]=="没有连上管理程序");
   Check("no line yet",say("Off","Off","",false,null)=="还差一条网络线路");
   Check("off",say("Off","Off","",true,null)=="已关机，可以打开");
   Check("last start refused",say("Off","Off","",true,"x")=="上次没有打开");
   Check("cut off",say("Running","Running","closed",true,null)=="已自动断网"&&say("Running","Off","",true,null)=="已自动断网");
   Check("running",say("Running","Running","active",true,"x")=="已开机，可以使用"&&say("Running","Running","",true,null)=="已开机，可以使用");
   Check("not confirmed",say("Running","Running","unknown",true,null)=="联网状态还没确认"&&say("","","",true,null)=="状态还没确认");
   Check("starting and stopping",say("Starting","Running","",true,null)=="正在启动"&&say("Off","Stopping","",true,null)=="正在关机");
   var home=new Desktop();const BindingFlags inner=BindingFlags.Instance|BindingFlags.NonPublic;
   Func<string,FieldInfo> field=n=>typeof(Desktop).GetField(n,inner);
   Action<string,object[]> call=(n,a)=>typeof(Desktop).GetMethod(n,inner).Invoke(home,a);
   var window=(Window)field("win").GetValue(home);
   var claude=(Button)window.FindName("OpenClaude");var whole=(Button)window.FindName("Open");var byHand=(FrameworkElement)window.FindName("DropBox");
   var list=(StackPanel)window.FindName("FolderList");var said=(TextBlock)window.FindName("FolderSaid");
   Func<string> listed=()=>String.Join("|",All<System.Windows.Documents.Run>(list).Select(r=>r.Text.Trim()));
   var add=(Button)window.FindName("AddFolder");
   Func<string,string> text=n=>((TextBlock)window.FindName(n)).Text;
   Action<bool,object[]> show=(strict,rows)=>call("ShowFolders",new object[]{new Dictionary<string,object>{{"projects",rows},{"strict",strict}}});
   // The line in use, as the list of lines shows it.
   var lines=(ComboBox)window.FindName("Profiles");lines.Items.Add(new ComboBoxItem{Content="日常线路   ·   203.0.113.8",Tag="daily"});field("active").SetValue(home,"daily");lines.SelectedIndex=0;
   show(false,new object[0]);
   Check("ordinary files need no setup",text("FileMode")=="标准模式"&&text("FileAccess").Contains("直接查找和读取")&&text("FileAccess").Contains("首次修改")&&list.Visibility==Visibility.Collapsed&&add.Visibility==Visibility.Collapsed);
   show(true,new object[0]);
   Check("empty strict mode offers explicit grants",text("FileMode")=="严格隔离模式"&&text("FileAccess").Contains("只能访问已授权")&&add.Visibility==Visibility.Visible&&list.Children.Count==0);
   show(true,Enumerable.Range(1,9).Select(n=>(object)Folder("项目 "+n,@"D:\资料\"+n)).ToArray());
   Check("many folders stay short",list.Children.Count==5&&listed().Contains("还有 5 个"),listed());
   var examples=new object[]{Folder("客户合同",@"D:\资料\客户合同"),Folder("季度报告",@"D:\工作\2026\季度报告"),Folder("网站改版",@"F:\网站改版",true)};
   show(true,examples);
   Check("a folder on a missing drive says so",listed().Contains("季度报告|D:\\工作\\2026\\季度报告")&&listed().Contains("网站改版|现在找不到"),listed());
   Action<string,string,string> put=(ws,gw,lease)=>{
    field("connected").SetValue(home,true);field("workstationState").SetValue(home,ws);field("gatewayState").SetValue(home,gw);field("leaseSeen").SetValue(home,lease);
    ((TextBlock)window.FindName("IP")).Text="203.0.113.8";
    call("ShowTransferPaths",new object[0]);call("Toggle",new object[0]);call("ShowOverview",new object[0]);
   };
   ((TextBlock)window.FindName("GateInfo")).Text="上次校验：2026-12-24 08:00:00 · 固定出口一致，IPv6 已挡住，DNS 和断网保护正常";
   put("Off","Off","");call("Notice",new object[]{"已就绪。",false});
   Check("settings stay folded",!((Expander)window.FindName("Settings")).IsExpanded&&text("Headline")=="已关机，可以打开");
   Check("Claude can be opened",claude.IsEnabled&&claude.Visibility==Visibility.Visible&&whole.IsEnabled&&(string)whole.Content=="打开虚拟机桌面");
   Shot(window,800,760,"home-strict");
   Check("strict mode shows both grants and allowed folders",list.IsVisible&&add.IsVisible);
   show(false,examples);
   Shot(window,800,760,"home-off");
   Check("desktop is under advanced only",!whole.IsVisible&&whole.Parent==window.FindName("DesktopSlot")&&window.FindName("Refresh")==null&&text("GateBadge")=="已关机");
   Check("Claude is the first and the biggest button",claude.IsVisible&&All<Button>(holder).Where(x=>x!=claude&&x.IsVisible).All(x=>x.ActualHeight<claude.ActualHeight&&x.FontSize<claude.FontSize)&&((Panel)claude.Parent).Children[0]==claude);
   Check("standard mode hides the list and adding folders even with existing grants",!list.IsVisible&&!add.IsVisible&&list.Children.Count==0&&!byHand.IsVisible&&!((FrameworkElement)window.FindName("CopyDesk")).IsVisible);
   Check("undo and permissions remain available",((Button)window.FindName("ReviewFiles")).IsVisible&&((Button)window.FindName("ProjectTools")).IsVisible);
   call("ShowFolders",new object[]{new Dictionary<string,object>{{"error","failed"}}});
   Check("unreadable mode does not promise broad access",text("FileMode")==""&&text("FileAccess").Contains("未能读取")&&list.Visibility==Visibility.Collapsed&&add.Visibility==Visibility.Collapsed);
   show(false,new object[0]);
   put("Running","Running","active");call("Notice",new object[]{"状态已刷新，刚才检查时联网正常。",false});
   Check("the same while it is running",claude.IsEnabled&&claude.Visibility==Visibility.Visible&&text("Headline")=="已开机，可以使用");
   Check("active lease is protected",text("GateBadge")=="已保护");
   Shot(window,800,760,"home-on");
   put("Running","Running","unknown");call("Notice",new object[]{"没能确认联网状态。",true});
   Check("unconfirmed lease gives no assurance",text("GateBadge")=="状态未确认"&&whole.Parent==window.FindName("RecoverySlot"));
   Shot(window,800,760,"home-unknown");
   put("Running","Running","closed");call("Notice",new object[]{"工作机已自动断网。",true});
   Check("lost protection takes priority",text("GateBadge")=="已断网");
   Shot(window,800,760,"home-cut");
   Check("after a cut the new check leads",claude.Visibility==Visibility.Collapsed&&(string)whole.Content=="重新校验并恢复"&&(string)whole.Tag=="accent"&&whole.IsVisible&&whole.IsEnabled);
   foreach(var fold in All<Expander>(holder).ToArray())fold.IsExpanded=true;
   put("Running","Running","active");call("Notice",new object[]{"状态已刷新，刚才检查时联网正常。",false});
   Check("and steps back when the way out is confirmed",claude.Visibility==Visibility.Visible&&(string)whole.Content=="打开虚拟机桌面"&&whole.Tag==null);
   Shot(window,800,1760,"home-all");
   Check("carrying files by hand is still there in the settings",byHand.IsVisible&&((FrameworkElement)window.FindName("CopyDesk")).IsVisible);
   ((ScrollViewer)holder.Content).ScrollToEnd();Shot(window,800,1760,"home-settings");((ScrollViewer)holder.Content).ScrollToHome();
   Shot(window,620,760,"home-narrow");
   foreach(var fold in All<Expander>(holder).ToArray())fold.IsExpanded=false;
   // The last step of the first use, with a stand-in for the helper in the workstation.
   var hidden=BindingFlags.Static|BindingFlags.NonPublic;string mark=Path.Combine(shots,"mark.txt");int answer=11;
   typeof(Desktop).GetField("JoinMark",hidden).SetValue(null,mark);
   typeof(Desktop).GetField("AskHelper",hidden).SetValue(null,new Func<int>(()=>{if(answer<0)throw new IOException();return answer;}));
   Func<int> helper=()=>{System.Threading.Tasks.Task<int> asked=null;Dispatcher.CurrentDispatcher.BeginInvoke(new Action(()=>asked=(System.Threading.Tasks.Task<int>)typeof(Desktop).GetMethod("Helper",inner).Invoke(home,null)));return Until(()=>asked!=null&&asked.IsCompleted,20)?asked.Result:-99;};
   Check("nobody answers: not connected yet",helper()==11&&!File.Exists(mark));
   answer=-1;Check("a helper program that does not start changes nothing",helper()==-1&&!File.Exists(mark));
   field("joining").SetValue(home,true);put("Running","Running","active");
   Check("the last step leads",text("Headline")=="还差最后一步"&&(string)claude.Content=="连接 Claude"&&claude.IsEnabled&&(string)whole.Content=="打开虚拟机桌面");
   Shot(window,800,760,"home-last");
   put("Running","Running","closed");Check("but a cut connection comes first",text("Headline")=="已自动断网"&&claude.Visibility==Visibility.Collapsed);
   answer=13;Check("one answer is remembered",helper()==13&&File.Exists(mark)&&helper()==0);
   field("joining").SetValue(home,false);field("joined").SetValue(home,true);put("Running","Running","active");
   Check("then Claude can be opened",text("Headline")=="已经连上"&&(string)claude.Content=="打开 Claude"&&claude.IsEnabled);
   Shot(window,800,760,"home-joined");
   field("joined").SetValue(home,false);put("Running","Running","active");
   Check("and afterwards it is the ordinary window again",text("Headline")=="已开机，可以使用"&&(string)claude.Content=="打开 Claude");
   ((Expander)window.FindName("Settings")).IsExpanded=false;((TextBlock)window.FindName("IP")).Text="未配置";call("ShowOverview",new object[0]);
   Check("without a line the settings open by themselves",((Expander)window.FindName("Settings")).IsExpanded&&text("Headline")=="还差一条网络线路");
   call("Toggle",new object[0]);Check("and Claude waits for the line",!claude.IsEnabled);
   Check("reasons in plain words",Desktop.NotOpened(1223).Contains("权限提示")&&Desktop.NotOpened(3).Contains("正在打开")&&Desktop.NotOpened(1).Contains("没有打开")&&Desktop.NotOpened(4).Contains("取消"));
   Func<string,object[],bool> run=(method,given2)=>{
    System.Threading.Tasks.Task work=null;
    Dispatcher.CurrentDispatcher.BeginInvoke(new Action(()=>work=(System.Threading.Tasks.Task)typeof(Desktop).GetMethod(method,inner).Invoke(home,given2)));
    if(!Until(()=>work!=null&&work.IsCompleted,40)){Console.WriteLine("not finished in time");return false;}
    if(work.IsFaulted)Console.WriteLine(work.Exception);
    return !work.IsFaulted;
   };
   // The button starts exactly the program behind the entry. A copy of this fixture stands in for it and only answers with a number.
   ((TextBlock)window.FindName("IP")).Text="203.0.113.8";call("Toggle",new object[0]);
   string program=(string)typeof(Desktop).GetField("ClaudeProgram",BindingFlags.Static|BindingFlags.NonPublic).GetValue(null),kept=program+".kept";
   File.Move(program,kept);
   try{
    File.Copy(Assembly.GetExecutingAssembly().Location,program);
    foreach(int code in new[]{3,1223,1}){
     Environment.SetEnvironmentVariable("CVM_STAND_IN",code.ToString());
     Check("the button starts Claude and explains answer "+code,run("StartClaude",new object[0])&&text("Notice")==Desktop.NotOpened(code)&&claude.IsEnabled,text("Notice"));
    }
    File.Delete(program);
    Check("a missing program is explained",run("StartClaude",new object[0])&&text("Notice").Contains("启动 Claude")&&claude.IsEnabled,text("Notice"));
   }finally{File.Delete(program);File.Move(kept,program);}
   Password(home,window,run,text);
   // A real folder through the real list.
   Func<string[],bool> share=paths=>run("Share",new object[]{paths});
   Check("a single file goes into the Claude window",share(new[]{Path.Combine(shots,"home-off.png")})&&said.Text.Contains("拖进 Claude 窗口"),said.Text);
   Check("Windows itself is refused",share(new[]{Environment.GetFolderPath(Environment.SpecialFolder.Windows)})&&said.Text.Contains("系统和程序文件夹不能交给 Claude"),said.Text);
   if(given==null)Console.WriteLine("skip  a folder inside the profile cannot be handed over");
   else{
    string name=Path.GetFileName(given);
    Check("a dropped folder is handed over",share(new[]{given})&&said.Text.Contains("已把「"+name+"」交给 Claude"),said.Text);
    Check("the overview obeys the real mode after sharing",text("FileMode")=="标准模式"?list.Children.Count==0:text("FileMode")=="严格隔离模式"&&listed().Contains(name+"|"+given));
    var savedMode=Environment.GetEnvironmentVariable("CVM_STRICT");
    try{
     Environment.SetEnvironmentVariable("CVM_STRICT","1");
     Check("a real grant remains visible in strict mode",run("ReadFolders",new object[0])&&text("FileMode")=="严格隔离模式"&&listed().Contains(name+"|"+given),listed());
    }finally{Environment.SetEnvironmentVariable("CVM_STRICT",savedMode);}
    Check("twice is not needed",share(new[]{given})&&said.Text.Contains("已经添加过了"),said.Text);
   }
   holder.Close();window.Close();
  }

  // What the program with the rights for the machines answers. First runs at the moment it is asked.
  class Answers:MemoryStream {
   internal Action First;internal Answers(string rows):base(Encoding.UTF8.GetBytes(rows)){}
   public override int Read(byte[] buffer,int offset,int count){if(First!=null){var now=First;First=null;now();}return base.Read(buffer,offset,count);}
  }
  static string Plain(System.Security.SecureString secret){return secret==null?null:new System.Net.NetworkCredential("",secret).Password;}
  static void Password(Desktop home,Window window,Func<string,object[],bool> run,Func<string,string> text){
   const BindingFlags inner=BindingFlags.Instance|BindingFlags.NonPublic;
   var machine=new Guid("5d0c7c1e-0000-4000-8000-00000000c1a0");string state=Path.GetFullPath(shots)+@"\login";Directory.CreateDirectory(state);
   typeof(Desktop).GetField("Account",BindingFlags.Static|BindingFlags.NonPublic).SetValue(null,new Func<Login>(()=>new Login(state,machine)));
   var account=new Login(state,machine);account.Clear();
   Action<string> call=n=>typeof(Desktop).GetMethod(n,inner).Invoke(home,null);
   Action<string> power=on=>{typeof(Desktop).GetField("workstationState",inner).SetValue(home,on);call("Toggle");};
   var shown=(TextBox)window.FindName("LoginShown");var typed=(PasswordBox)window.FindName("LoginPassword");var settings=(Expander)window.FindName("Settings");
   Func<string,Button> button=n=>(Button)window.FindName(n);
   Func<string> saved=()=>{string value=null;account.Read((user,secret)=>value=user+" "+Plain(secret));return value;};
   string asked=null;bool yes=false;
   typeof(Desktop).GetField("Ask",BindingFlags.Static|BindingFlags.NonPublic).SetValue(null,new Func<Window,string,string,bool>((owner,title,words)=>{asked=words;return yes;}));
   var link=typeof(Desktop).GetField("link",inner).GetValue(home);
   Func<string,Action,MemoryStream> answer=(rows,first)=>{
    var sent=new MemoryStream();
    typeof(Bridge).GetField("reader",inner).SetValue(link,new StreamReader(new Answers(rows){First=first},Encoding.UTF8));
    typeof(Bridge).GetField("writer",inner).SetValue(link,new StreamWriter(sent,new UTF8Encoding(false)){AutoFlush=true});return sent;
   };
   const string status="{\"ok\":true,\"data\":{\"active\":\"daily\",\"profiles\":[{\"name\":\"daily\",\"ip\":\"203.0.113.8\"}],\"WS\":\"Running\",\"GW\":\"Running\"}}\n";
   const string good="{\"stage\":\"LoginSet\"}\n{\"ok\":true,\"data\":{}}\n"+status;
   call("LoginState");
   Check("no password saved: the settings say so",text("LoginStatus").Contains("没有保存")&&!button("ShowLogin").IsEnabled);
   power("Off");Check("a password can only be changed while the workstation runs",!button("ResetLogin").IsEnabled&&!button("UseLogin").IsEnabled&&button("SaveLogin").IsEnabled);
   power("Running");Check("then it can",button("ResetLogin").IsEnabled&&button("UseLogin").IsEnabled);
   var line=answer(good,null);
   Check("without a yes nothing happens",run("SetLogin",new object[]{false})&&asked.Contains("随机密码")&&line.Length==0&&!account.Staged()&&saved()==null);
   yes=true;string word=null;line=answer(good,()=>{word=Plain(account.Waiting());account.Adopt();});
   bool went=run("SetLogin",new object[]{false});string sent2=Encoding.UTF8.GetString(line.ToArray());
   Check("a new random password",went&&word!=null&&System.Text.RegularExpressions.Regex.IsMatch(word,@"\A[a-km-np-z2-9]{6}(-[a-km-np-z2-9]{6}){3}\z")&&saved()=="claude "+word,word);
   Check("the request holds no password",sent2.StartsWith("{\"op\":\"login\"}")&&!sent2.Contains(word),sent2);
   Check("and the window says it is done, without showing it",text("Notice").Contains("已换好")&&text("LoginStatus").Contains("自动登录")&&!text("Notice").Contains(word)&&!((TextBox)window.FindName("Log")).Text.Contains(word)&&shown.Text=="",text("Notice"));
   settings.IsExpanded=true;((Expander)window.FindName("OwnLogin")).IsExpanded=true;call("ShowLogin");
   Check("it can be shown",shown.IsVisible&&shown.Text==word&&(string)button("ShowLogin").Content=="隐藏密码");
   Shot(window,800,1500,"home-login");
   call("ShowLogin");Check("and hidden",shown.Visibility==Visibility.Collapsed&&shown.Text==""&&(string)button("ShowLogin").Content=="查看密码");
   call("ShowLogin");settings.IsExpanded=false;Check("it goes away with the settings",shown.Text==""&&shown.Visibility==Visibility.Collapsed);
   var timer=(DispatcherTimer)typeof(Desktop).GetField("loginTimer",inner).GetValue(home);
   Check("it stays for half a minute",timer.Interval==TimeSpan.FromSeconds(30)&&!timer.IsEnabled);
   timer.Interval=TimeSpan.FromMilliseconds(60);call("ShowLogin");Check("then it goes away by itself",shown.Text==word&&Until(()=>shown.Text=="",10));timer.Interval=TimeSpan.FromSeconds(30);
   answer("{\"ok\":false,\"code\":\"LoginRefused\"}\n"+status,null);
   Check("a refused one changes nothing",run("SetLogin",new object[]{false})&&text("Notice").Contains("没有接受")&&!account.Staged()&&saved()=="claude "+word,text("Notice"));
   answer("{\"ok\":false,\"code\":\"Busy\"}\n"+status,null);
   Check("a busy program changes nothing",run("SetLogin",new object[]{false})&&!account.Staged()&&saved()=="claude "+word);
   answer("{\"ok\":false,\"code\":\"LoginUnsure\"}\n"+status,null);
   Check("an unclear answer is said",run("SetLogin",new object[]{false})&&account.Staged()&&saved()=="claude "+word&&text("LoginStatus").Contains("没有收到工作机的确认"),text("LoginStatus"));
   answer("",null);
   Check("a lost answer too",run("SetLogin",new object[]{false})&&account.Staged()&&saved()=="claude "+word&&text("Notice").Contains("不能确定"),text("Notice"));
   foreach(var pair in new[]{new[]{"abc","8 个字符"},new[]{"有中文的密码一二三","不能有空格"},new[]{"good:bad99","冒号"}}){
    account.Drop();line=answer(good,null);typed.Password=pair[0];
    Check("own password "+pair[1],run("SetLogin",new object[]{true})&&text("Notice").Contains(pair[1])&&line.Length==0&&!account.Staged()&&typed.Password=="",text("Notice"));
   }
   typed.Password="My-Own#2026x";answer(good,()=>account.Adopt());
   Check("an own password",run("SetLogin",new object[]{true})&&saved()=="claude My-Own#2026x"&&typed.Password==""&&asked.Contains("刚才输入的"));
   yes=false;call("ForgetLogin");Check("forgetting it asks first",saved()!=null&&asked.Contains("记下来"));
   yes=true;call("ForgetLogin");Check("then it is gone",saved()==null&&!button("ShowLogin").IsEnabled);
   typed.Password="typed by hand";typeof(Desktop).GetMethod("ChangeLogin",inner).Invoke(home,new object[]{true});
   Check("one that is already set can just be remembered",saved()=="claude typed by hand"&&!account.Staged());
   account.Clear();call("LoginState");Directory.Delete(state);
  }

  static void Guide(){
   var owner=new Window{Left=-6000,Top=-6000,Width=200,Height=200,ShowInTaskbar=false,ShowActivated=false,Background=(Brush)new BrushConverter().ConvertFromString("#FAF9F5"),FontFamily=new FontFamily("Microsoft YaHei UI")};owner.Show();
   var guide=(Window)Activator.CreateInstance(typeof(UserGuide),BindingFlags.Instance|BindingFlags.NonPublic,null,new object[]{owner},null);
   guide.WindowStartupLocation=WindowStartupLocation.Manual;guide.Left=guide.Top=-6000;guide.ShowActivated=false;guide.Show();
   var pages=(TabControl)typeof(UserGuide).GetField("pages",BindingFlags.Instance|BindingFlags.NonPublic).GetValue(guide);
   var heads=pages.Items.Cast<TabItem>().ToArray();
   Check("the guide starts with Claude and folders, not with carrying files",(string)heads[0].Header=="打开 Claude"&&heads.Select(x=>(string)x.Header).Contains("文件夹和改动")&&!heads.Any(x=>((string)x.Header).Contains("传文件")));
   for(int i=0;i<heads.Length;i++){
    pages.SelectedIndex=i;guide.UpdateLayout();Settle();guide.UpdateLayout();
    var words=All<TextBlock>((DependencyObject)heads[i].Content).ToArray();
    if((string)heads[i].Header=="文件夹和改动")Check("guide distinguishes paths from mounted grants",words.Any(t=>t.Text.Contains("文件路径"))&&words.Any(t=>t.Text.Contains("我的电脑")&&t.Text.Contains("严格隔离模式")));
    Check("guide page "+(i+1)+" is complete",words.Length>=6&&words.All(x=>x.Text.Length>0&&x.ActualHeight>0),words.Length);
    if(i==0||i==2||i==4){var body=(FrameworkElement)guide.Content;Save(guide.Background,guide,new Size(body.ActualWidth+36,body.ActualHeight+36),"guide-"+(i+1));}
   }
   var row=heads.Select(x=>Math.Round(x.TransformToAncestor(guide).Transform(new Point(0,x.ActualHeight)).Y)).Distinct().Count();
   Check("the headings of the guide stand in one row",row==1,row);
   guide.Close();owner.Close();
  }

  // ---- the first setup ----
  static string Setup(string problem,string known,double height,Action<Window> act){
   Shown(height,act);return NetworkForm.SetupRequest(problem,known);
  }
  static void Shown(double height,Action<Window> act){
   NetworkForm.Present=w=>{
    w.WindowStartupLocation=WindowStartupLocation.Manual;w.Left=w.Top=-6000;w.ShowActivated=false;w.ShowInTaskbar=false;if(height>0)w.Height=height;
    w.ContentRendered+=delegate{try{act(w);}catch(Exception error){Check("the setup window works",false,error);}if(w.IsVisible)w.Close();};
    w.ShowDialog();
   };
  }
  static void Picture(Window w,string name){w.UpdateLayout();Settle();var body=(FrameworkElement)w.Content;Save(w.Background,body,new Size(body.ActualWidth+body.Margin.Left+body.Margin.Right,body.ActualHeight+body.Margin.Top+body.Margin.Bottom),name);}
  static void Press(Button b){b.RaiseEvent(new RoutedEventArgs(Button.ClickEvent));}
  static Button Named(Window w,string text){return All<Button>(w).Single(b=>b.Content as string==text);}
  static bool InSight(Window w,FrameworkElement part){
   var body=(FrameworkElement)w.Content;var box=part.TransformToAncestor(body).TransformBounds(new Rect(part.RenderSize));
   return part.IsVisible&&box.Height>10&&new Rect(body.RenderSize).Contains(box);
  }
  static IEnumerable<TextBox> Fields(Window w){return All<TextBox>(w).Where(x=>x.Tag==null);}
  static void FirstSetup(){
   EndpointAndCatalog();
   Func<Window,string> values=w=>String.Join("|",Fields(w).Select(x=>x.Text).Concat(All<PasswordBox>(w).Select(x=>x.Password)));
   Func<Window,string> says=w=>All<TextBlock>(w).Last(x=>x.Foreground==Brushes.Firebrick).Text;
   const string full="proxy.example.net|1080|user-1|1.1.1.1||not-a-real-secret";
   Action<Window> fill=w=>{
    var boxes=Fields(w).ToArray();boxes[0].Text="proxy.example.net";boxes[1].Text="1080";boxes[2].Text="user-1";All<PasswordBox>(w).Last().Password="not-a-real-secret";
    boxes[3].Text="1.1.1.1";All<CheckBox>(w).First().IsChecked=true;
   };
   foreach(double height in new[]{300.0,460,560,740})
    Setup(null,null,height,w=>{
     var save=Named(w,"保存并继续部署");var scroll=All<ScrollViewer>(w).First();bool before=InSight(w,save);
     Press(save);w.UpdateLayout();bool told=says(w).StartsWith("请填写服务器地址");
     bool sight=before&&InSight(w,save)&&InSight(w,All<TextBlock>(w).Last(x=>x.Foreground==Brushes.Firebrick));
     scroll.ScrollToEnd();w.UpdateLayout();var end=All<Expander>(w).Single();
     Check("height "+height+": button and reason stay in sight, the last field can be reached",told&&sight&&scroll.ScrollableHeight>0&&end.TransformToAncestor(scroll).Transform(new Point()).Y<scroll.ViewportHeight);
     if(height==460)Picture(w,"setup-form-small");
    });
   Check("nothing is kept from a form that was only closed",Setup(null,null,0,w=>Check("an empty form",values(w)=="|||||"+"|",values(w)))==null);
   string sent=Setup(null,null,0,w=>{fill(w);Press(Named(w,"保存并继续部署"));});
   Check("the line goes out",sent!=null&&sent.Contains("proxy.example.net")&&sent.Contains("1.1.1.1"));
   sent=Setup("线路未保存。",null,0,w=>{
    Check("a refused line comes back as it was typed",values(w)==full.Insert(full.LastIndexOf('|'),"|")&&All<CheckBox>(w).First().IsChecked==true&&says(w)=="线路未保存。",values(w));
    Picture(w,"setup-form-again");Press(Named(w,"保存并继续部署"));
   });
   Check("and can be sent again at once",sent!=null&&sent.Contains("not-a-real-secret"));
   Setup("x",null,0,w=>{Fields(w).First().Text="other.example.net";Check("a changed field needs a new confirmation",All<CheckBox>(w).First().IsChecked!=true);});
   NetworkForm.Forget(false);
   Setup(null,"{\"mode\":\"vpn\",\"address\":\"9.9.9.9\",\"port\":\"1\",\"expected\":\"9.9.9.9\"}",0,w=>Check("after saving the password is gone, the rest is still there",values(w)=="proxy.example.net|1080|user-1|1.1.1.1|||"&&All<CheckBox>(w).First().IsChecked!=true,values(w)));
   NetworkForm.Forget(true);
   sent=Setup(null,"{\"mode\":\"subscription\",\"address\":\"9.9.9.9\",\"port\":\"1080\",\"expected\":\"1.1.1.1\"}",0,w=>{
    var ways=All<RadioButton>(w).ToArray();
    Check("another start fills in the saved line, without account and password",values(w)=="9.9.9.9|1080||1.1.1.1|||"&&ways[1].IsChecked==true&&All<CheckBox>(w).First().IsChecked!=true,values(w));
    Press(Named(w,"保存并继续部署"));Check("and asks for them",says(w).Contains("账号和密码"),says(w));
   });
   Check("an incomplete line is never sent",sent==null);
   // A subscription with a chosen node, refused, comes back with the node.
   NetworkForm.Forget(true);
   Setup(null,null,0,w=>{
    fill(w);All<RadioButton>(w).ToArray()[1].IsChecked=true;All<PasswordBox>(w).First().Password="https://example.net/sub";
    var nodes=All<ComboBox>(w).Single();foreach(var n in new[]{"a","b"})nodes.Items.Add(new KeyValuePair<string,string>(n,"node "+n));nodes.SelectedIndex=1;
    All<CheckBox>(w).First().IsChecked=true;Press(Named(w,"保存并继续部署"));
   });
   Setup("x",null,0,w=>{var nodes=All<ComboBox>(w).Single();Check("a chosen node comes back as well",All<PasswordBox>(w).First().Password=="https://example.net/sub"&&nodes.Items.Count==2&&nodes.SelectedIndex==1);});
   NetworkForm.Forget(true);
   Pasting(values,says);Testing(values,says);
   foreach(string kind in new[]{"network","vpn","exit"}){
    string main=kind=="exit"?"change":"retry";
    foreach(string pick in new[]{"retry","change",""}){
     Shown(0,w=>{
      var buttons=All<Button>(w).ToArray();
      if(pick=="")Check(kind+": both ways are offered, the usual one is ready",String.Join(",",buttons.Select(b=>b.Tag).OrderBy(x=>x))==",change,retry"&&(string)buttons.Single(b=>b.IsDefault).Tag==main&&buttons.All(b=>InSight(w,b)));
      if(pick==""){Check(kind+" themed dialog",w.Background.ToString()=="#FFFAF9F5"&&buttons.Single(b=>b.IsDefault).Background.ToString()=="#FFB24F30");Picture(w,"setup-choice-"+kind);}
      Press(buttons.Single(b=>(string)b.Tag==pick));
     });
     Check(kind+": answer '"+pick+"'",NetworkForm.SetupChoice(kind)==pick);
    }
    Shown(0,w=>{});Check(kind+": a closed window means later",NetworkForm.SetupChoice(kind)=="");
   }
   uint first,now;
   Check("a click into the console no longer holds the setup",SetupConsole.Mode(m=>m|0xC0u,out first)&&SetupConsole.Mode(null,out now)&&(now&0x40)!=0&&SetupConsole.Calm()&&SetupConsole.Mode(null,out now)&&now==((first|0x80u)&~0x40u));
   var start=new System.Diagnostics.ProcessStartInfo("never-started.exe");var old=Console.Out;var said=new StringWriter();
   using(var me=System.Diagnostics.Process.GetCurrentProcess())using(var hold=new System.Threading.ManualResetEventSlim()){
    SetupConsole.Starter=s=>s==start?me:null;
    Check("a quick yes",SetupConsole.Ask(start,5,1,1)==me);
    SetupConsole.Starter=s=>{throw new System.ComponentModel.Win32Exception(1223);};int code=0;
    try{SetupConsole.Ask(start,5,1,1);}catch(System.ComponentModel.Win32Exception e){code=e.NativeErrorCode;}
    Check("a no is told apart from a fault",code==1223);
    SetupConsole.Starter=s=>{hold.Wait();return me;};
    Console.SetOut(said);Exception bad=null;System.Diagnostics.Process none=me;var clock=System.Diagnostics.Stopwatch.StartNew();
    try{none=SetupConsole.Ask(start,3,1,1);}catch(Exception e){bad=e;}finally{Console.SetOut(old);}
    Check("without an answer it reminds and ends",bad==null&&none==null&&clock.ElapsedMilliseconds>=3000&&clock.ElapsedMilliseconds<6000&&said.ToString().Split(new[]{"盾牌"},StringSplitOptions.None).Length==3,said);
    hold.Set();
   }
  }

  // One piece of text from the provider. Every account and secret here is made up.
  static void Pasting(Func<Window,string> values,Func<Window,string> says){
   const string all="1.1.1.1|1080|user-1|pa:ss@1";
   Func<string,string> read=x=>{var r=ProxyText.Read(x);return r.Why.Length>0?"no":String.Join("|",r.Host,r.Port,r.Account,r.Secret)+(r.Tls?"|tls":"");};
   foreach(string x in new[]{"socks5://user-1:pa%3Ass%401@1.1.1.1:1080","  socks5h://user-1:pa:ss@1@1.1.1.1:1080/ ","SOCKS5://user-1:pa%3Ass%401@1.1.1.1:1080#my@name","socks://"+Convert.ToBase64String(Encoding.UTF8.GetBytes("user-1:pa:ss@1"))+"@1.1.1.1:1080#x",
     "1.1.1.1:1080:user-1:pa:ss@1","user-1:pa:ss@1@1.1.1.1:1080","1.1.1.1:1080@user-1:pa:ss@1","user-1:pa:ss@1:1.1.1.1:1080","1.1.1.1 1080 user-1 pa:ss@1".Replace("pa:ss@1","pa")+":ss@1","\"1.1.1.1:1080:user-1:pa:ss@1\""})
    if(x.Contains(" 1080 "))Check("text without colons: "+x,read(x)=="no",read(x));else Check("the whole line out of "+x,read(x)==all,read(x));
   var more=new Dictionary<string,string>{{"1.1.1.1 1080 user-1 word","1.1.1.1|1080|user-1|word"},{"1.1.1.1\t1080\tuser-1\tword","1.1.1.1|1080|user-1|word"},{"1.1.1.1|1080|user-1|word","1.1.1.1|1080|user-1|word"},{"gate.example.net:7000:user-1:12345","gate.example.net|7000|user-1|12345"},
     {"user-1:12345@gate.example.net:7000","gate.example.net|7000|user-1|12345"},{"gate.example.net:7000@user-1:12345","gate.example.net|7000|user-1|12345"},{"socks5+tls://a:b@gate.example.net:443","gate.example.net|443|a|b|tls"},{"socks5://a:x+y%zz@1.1.1.1:1","1.1.1.1|1|a|x+y%zz"},
     {"1.1.1.1:1080","1.1.1.1|1080||"},{"socks5://1.1.1.1:1080","1.1.1.1|1080||"},{"socks5://user-1@1.1.1.1:1080","1.1.1.1|1080|user-1|"}};
   foreach(var x in more)Check("read "+x.Key,read(x.Key)==x.Value,read(x.Key));
   foreach(string x in new[]{"","hello","1.1.1.1","1.1.1.1:0:a:b","1.1.1.1:99999:a:b","a:b:c:d","a:b:c:d:e","socks5://a:b@[2606:4700::1]:1080","socks5://a:b@1.1.1.1","socks5://a:b@host:1080","ftp://a:b@1.1.1.1:21","socks5://a%0Ab:c@1.1.1.1:1080"})Check("not a line: "+x,read(x)=="no",read(x));
   Check("the reason names the mistake",ProxyText.Read("http://a:b@1.1.1.1:80").Why.Contains("HTTP 代理")&&ProxyText.Read("https://example.net/sub?x=1").Why.Contains("导入订阅链接")&&ProxyText.Read("vless://x@1.1.1.1:443").Why.Contains("节点"));

   Func<Window,TextBox> box=w=>All<TextBox>(w).Single(x=>(string)x.Tag=="paste");Func<Window,string> note=w=>All<TextBlock>(w).Last(x=>(string)x.Tag=="paste").Text;
   Action<Window,string> put=(w,x)=>{box(w).Text=x;Press(Named(w,"自动填写"));};
   string sent=Setup(null,null,0,w=>{
    Picture(w,"setup-form-paste");put(w,"socks5://user-1:pa%3Ass%401@1.1.1.1:1080");
    Check("one text fills in the form, the exit is proposed, the tick stays with the user",values(w)=="1.1.1.1|1080|user-1|1.1.1.1|||pa:ss@1"&&box(w).Text==""&&All<CheckBox>(w).First().IsChecked!=true&&note(w).Contains("固定出口先按服务器地址填写"),values(w)+" "+note(w));
    Picture(w,"setup-form-filled");
    Press(Named(w,"保存并继续部署"));Check("without the tick nothing is saved",says(w).Contains("确认出口固定"),says(w));
    put(w,"9.9.9.9:1081:user-2:word");Check("another text replaces the proposal",values(w)=="9.9.9.9|1081|user-2|9.9.9.9|||word",values(w));
    Fields(w).ToArray()[3].Text="8.8.8.8";put(w,"1.1.1.1:1080:user-1:word");Check("an exit typed by hand stays",values(w)=="1.1.1.1|1080|user-1|8.8.8.8|||word",values(w));
    put(w,"nothing useful");Check("text that does not fit changes nothing and says why",values(w)=="1.1.1.1|1080|user-1|8.8.8.8|||word"&&box(w).Text=="nothing useful"&&note(w).StartsWith("没有认出来"),note(w));
    All<CheckBox>(w).First().IsChecked=true;Press(Named(w,"保存并继续部署"));
   });
   Check("what was pasted goes out as a line, the text itself does not",sent!=null&&sent.Contains("\"address\":\"1.1.1.1\"")&&sent.Contains("\"expected\":\"8.8.8.8\"")&&!sent.Contains("nothing useful"));
   NetworkForm.Forget(true);
   Setup(null,null,0,w=>{
    put(w,"gate.example.net:7000");Check("what is missing is named",values(w)=="gate.example.net|7000|||||"&&note(w).Contains("还缺账号和密码")&&note(w).Contains("服务器是域名"),note(w));
    var f=Fields(w).ToArray();// Beside the reason, the note under the exit may be red as well.
    Action<string,string> bad=(name,word)=>{Press(Named(w,"保存并继续部署"));string red=String.Join(" / ",All<TextBlock>(w).Where(x=>x.Foreground==Brushes.Firebrick).Select(x=>x.Text));Check(name,red.Contains(word),red);};
    bad("the login is asked for","账号和密码");f[2].Text="user-1";var secret=All<PasswordBox>(w).Last();secret.Password="word ";bad("a space behind the secret is noticed","多了空格");
    secret.Password="word";bad("the exit is asked for","还没有填写固定出口");f[3].Text="10.0.0.1";bad("a private address is no exit","有效的静态公网出口");
    f[0].Text="socks5://1.1.1.1";bad("an address with more in it is named","服务器地址不对");f[0].Text="proxy.example.net";bad("a domain is a server","有效的静态公网出口");f[0].Text="192.168.1.2";bad("a private address is no server","服务器地址不对");
   });
   NetworkForm.Forget(true);
  }

  static void EndpointAndCatalog(){
   NetworkForm.Forget(true);
   Setup(null,null,620,w=>{
    var f=Fields(w).ToArray();var tick=All<CheckBox>(w).First();
    foreach(char c in "1.1.1.1:443")f[0].AppendText(c.ToString());
    Check("VMConnect keeps every typed digit and previews port and exit",f[0].Text=="1.1.1.1:443"&&f[1].Text=="443"&&f[3].Text=="1.1.1.1"&&tick.IsChecked!=true);
    f[0].RaiseEvent(new RoutedEventArgs(System.Windows.Input.FocusManager.LostFocusEvent));
    Check("leaving the address commits the endpoint",f[0].Text=="1.1.1.1"&&f[1].Text=="443"&&f[3].Text=="1.1.1.1"&&tick.IsChecked!=true);
    tick.BringIntoView();w.UpdateLayout();Picture(w,"setup-typed-endpoint");
    f[3].Text="8.8.8.8";tick.IsChecked=true;f[0].Text="9.9.9.9 ： 1443";
    Press(Named(w,"测试线路"));
    Check("Test splits the address, leaves manual exit and revokes previous confirmation",f[0].Text=="9.9.9.9"&&f[1].Text=="1443"&&f[3].Text=="8.8.8.8"&&tick.IsChecked!=true);
    f[3].Clear();f[0].Text="1.1.1.1:80";f[0].AppendText("000");
    Check("an unfinished or invalid long port cannot leave a stale preview",f[1].Text==""&&f[3].Text=="");
    f[0].Text="10.0.0.1:443";Press(Named(w,"保存并继续部署"));
    Check("a private server is never suggested as the public exit",f[3].Text==""&&tick.IsChecked!=true);
    f[0].Text="proxy.example.net:65535";Press(Named(w,"保存并继续部署"));
    Check("Save splits a domain without inventing a public exit",f[0].Text=="proxy.example.net"&&f[1].Text=="65535"&&f[3].Text=="");
   });
   NetworkForm.Forget(true);
   var reader=NetworkForm.ReadCatalog;
   try{
    foreach(double height in new[]{300.0,520.0})Setup(null,null,height,w=>{
     w.Width=w.MinWidth;All<RadioButton>(w).ToArray()[1].IsChecked=true;
     var link=All<PasswordBox>(w).First();link.Password="https://example.invalid/fixture";
     var read=Named(w,"读取节点");var save=Named(w,"保存并继续部署");
     var error=All<TextBlock>(w).Last(x=>x.Foreground==Brushes.Firebrick);
     foreach(int k in new[]{1,2,3,4,5,6,7,8,9,10,11,12,13,14,15,16,18}){
      int code=k; NetworkForm.ReadCatalog=url=>{throw new NetworkForm.SubscriptionFailure(code);};
      Press(read);bool ready=Until(()=>read.IsEnabled,5);w.UpdateLayout();
      Check("subscription reason "+code+" fits at "+height,ready&&error.Text==NetworkForm.SubscriptionHint(code)&&InSight(w,error)&&InSight(w,save)&&save.IsEnabled&&link.IsEnabled);
      if(code==11&&height==520){read.BringIntoView();Picture(w,"setup-subscription-redirect");}
     }
     NetworkForm.ReadCatalog=url=>{throw new IOException("do not display "+url);};
     Press(read);Check("a local error never shows the subscription",Until(()=>read.IsEnabled,5)&&error.Text==NetworkForm.SubscriptionHint(1));
     NetworkForm.ReadCatalog=url=>new[]{new Dictionary<string,string>{{"choice","protected-fixture"},{"label","fixture"}}};
     Press(read);Check("a later success clears the failure",Until(()=>read.IsEnabled,5)&&error.Text.Contains("唯一兼容节点"));
     link.Password="https://example.invalid/other";
     Check("changing the link invalidates the old node",All<ComboBox>(w).Single().Items.Count==0&&error.Text=="");
    });
   }finally{NetworkForm.ReadCatalog=reader;NetworkForm.Forget(true);}
  }

  // The button that tries a line, with a stand-in for the part that connects.
  static void Testing(Func<Window,string> values,Func<Window,string> says){
   Func<Window,TextBlock> told=w=>All<TextBlock>(w).Single(x=>x.Tag as string=="tested");
   Func<string,string,Dictionary<string,object>> say=(k,v)=>new Dictionary<string,object>{{k,v}};
   Dictionary<string,object> asked=null,reply=null;int times=0;var real=NetworkForm.Tester;var hold=new System.Threading.ManualResetEventSlim(true);
   NetworkForm.Tester=x=>{asked=x;times++;hold.Wait(5000);if(reply==null)throw new IOException("x");return reply;};
   Func<Window,Dictionary<string,object>,string> run=(w,x)=>{
    reply=x;var b=Named(w,"测试线路");Press(b);return Until(()=>b.IsEnabled,5)?told(w).Text:"still running";
   };
   NetworkForm.Forget(true);
   Setup(null,null,0,w=>{
    run(w,say("ipv4","1.1.1.1"));Check("an empty form is not tried",times==0&&says(w).Contains("请填写服务器地址")&&told(w).Visibility==Visibility.Collapsed,says(w));
    var f=Fields(w).ToArray();f[0].Text="proxy.example.net";f[1].Text="1080";f[2].Text="user-1";All<PasswordBox>(w).Last().Password="not-a-real-secret";
    string text=run(w,say("ipv4","1.1.1.1"));
    Check("a good line fills in the exit, the tick stays with the user",text.StartsWith("线路可用，出口 IP 是 1.1.1.1，已经填好")&&f[3].Text=="1.1.1.1"&&All<CheckBox>(w).First().IsChecked!=true&&says(w)=="",text+" "+says(w));
    Check("the whole line was tried",asked.Count==6&&(string)asked["address"]=="proxy.example.net"&&(int)asked["port"]==1080&&(string)asked["username"]=="user-1"&&(string)asked["password"]=="not-a-real-secret"&&!(bool)asked["tls"]&&(string)asked["sni"]=="");
    var strip=(Border)told(w).Parent;
    Check("inline success",strip.IsVisible&&strip.Background.ToString()=="#FFEDF8EF"&&strip.BorderThickness.Left==1);
    Check("orange save and separate paste card",All<Button>(w).Any(x=>x.Content.ToString().StartsWith("保存")&&x.Background.ToString()=="#FFB24F30")&&All<Border>(w).Any(x=>x.Child is StackPanel&&x.CornerRadius.TopLeft>0&&All<Button>(x).Any(y=>y.Content as string=="自动填写")));
    Picture(w,"setup-form-tested");
    Check("the same exit",run(w,say("ipv4","1.1.1.1")).Contains("和填写的一致"),told(w).Text);
    f[3].Text="8.8.8.8";Check("an answer is gone when a field changes",told(w).Visibility==Visibility.Collapsed&&told(w).Text=="");
    text=run(w,say("ipv4","1.1.1.1"));Check("another exit is named and what was typed stays",text.Contains("出口 IP 是 1.1.1.1，和填写的 8.8.8.8 不一致")&&f[3].Text=="8.8.8.8",text);
    Check("inline mismatch",strip.Background.ToString()=="#FFFFF1EE");Picture(w,"setup-mismatch");
    hold.Reset();reply=say("ipv4","1.1.1.1");var b=Named(w,"测试线路");Press(b);bool busy=!b.IsEnabled&&told(w).Text.StartsWith("正在测试");int now=times;Press(b);f[1].Text="1081";hold.Set();
    Check("an answer for fields that are no longer there is dropped",busy&&Until(()=>b.IsEnabled,5)&&told(w).Text==""&&f[3].Text=="8.8.8.8"&&times<=now+1,told(w).Text);
    Check("without an answer it says so",run(w,null)==NetworkForm.NoResult&&run(w,say("why","new"))==NetworkForm.NoResult&&run(w,say("ipv4","10.0.0.1"))==NetworkForm.NoResult&&run(w,new Dictionary<string,object>())==NetworkForm.NoResult);
    now=times;All<RadioButton>(w).ToArray()[1].IsChecked=true;Check("a subscription is left to the gateway",run(w,say("ipv4","1.1.1.1")).Contains("网关会在工作机联网前核对")&&times==now,told(w).Text);
    All<RadioButton>(w).ToArray()[0].IsChecked=true;Check("back at the VPN the note is gone",told(w).Text=="");
    f[0].Text="9.9.9.9";f[3].Text="";All<TextBox>(w).Single(x=>x.Tag as string=="paste").Text="9.9.9.9:1080:user-1:word";Press(Named(w,"自动填写"));
    Check("the proposal of the form gives way to what was seen",f[3].Text=="9.9.9.9"&&run(w,say("ipv4","1.1.1.1")).Contains("已经填好")&&f[3].Text=="1.1.1.1",f[3].Text);
   });
   foreach(double height in new[]{300.0,460})Setup(null,null,height,w=>{
    var f=Fields(w).ToArray();f[0].Text="proxy.example.net";f[1].Text="1080";f[2].Text="user-1";All<PasswordBox>(w).Last().Password="not-a-real-secret";f[3].Text="8.8.8.8";w.Width=w.MinWidth;
    var bad=new List<string>();
    foreach(var row in NetworkForm.Reasons){string text=run(w,say("why",row.Key));w.UpdateLayout();if(text!=row.Value||!InSight(w,told(w))||!InSight(w,Named(w,"测试线路"))||!InSight(w,Named(w,"保存并继续部署")))bad.Add(row.Key);}
    Check("height "+height+": every reason and both buttons stay in sight, also in a narrow window",bad.Count==0&&NetworkForm.Reasons.Count==11,String.Join(",",bad));
    if(height==460){
     var example=All<TextBlock>(w).Single(t=>t.Tag as string=="paste"&&t.Parent is Grid);
     Check("narrow: example fits",example.IsVisible&&example.ActualWidth>=example.DesiredSize.Width-example.Margin.Left);
     Picture(w,"setup-form-refused");
    }
   });
   NetworkForm.Tester=real;NetworkForm.Forget(true);
  }

  [STAThread]static int Main(string[] args){
   if(args.Length==0)return int.Parse(Environment.GetEnvironmentVariable("CVM_STAND_IN")??"2");
   Console.OutputEncoding=new UTF8Encoding(false);shots=args[0];
   try{Home(args.Length>1?args[1]:null);Guide();FirstSetup();}catch(Exception error){Check("finished",false,error);}
   Console.WriteLine(bad==0?"PASS home window":"FAILED "+bad);return bad==0?0:1;
  }
 }
}
