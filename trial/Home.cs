using System;
using System.IO;
using System.Diagnostics;
using System.Security.Cryptography;
using System.Security.Principal;
using System.Reflection;
using System.Text;
using System.Threading.Tasks;
using System.Collections.Generic;
using System.Windows;
using System.Windows.Markup;
using System.Windows.Controls;
using System.Windows.Media;

namespace ClaudeVM {
 internal sealed class Home {
  static readonly string Root=Path.GetFullPath(AppDomain.CurrentDomain.BaseDirectory);
  static readonly Assembly Binary=Assembly.GetExecutingAssembly();
  static readonly string[] Targets={@"文件工作台\文件工作台.exe",@"文件工作台\开始审阅.exe",@"安装程序\ClaudeVM-Setup.exe"};
  readonly string[] manifest=new string[3];
  Window win;
  bool launching,checking;
  T Get<T>(string key) where T:FrameworkElement {return (T)win.FindName(key);}
  void Label(string key,string value,bool warning){
   var box=Get<TextBlock>(key);box.Text=value;
   box.Foreground=new SolidColorBrush(warning?Color.FromRgb(156,60,31):Color.FromRgb(81,76,68));
  }
  static void Local(string name) {
   if(name.Length<4||name[1]!=':'||new DriveInfo(Path.GetPathRoot(name)).DriveType!=DriveType.Fixed)
    throw new IOException();
   for(string part=name;part!=null;part=Path.GetDirectoryName(part)){
    try {
     if((File.GetAttributes(part)&(FileAttributes.ReparsePoint|FileAttributes.Offline))!=0)throw new IOException();
    }catch(FileNotFoundException){}catch(DirectoryNotFoundException){}
   }
  }
  internal Home() {
   Local(Root);
   using(var input=Binary.GetManifestResourceStream("targets"))
   using(var reader=new StreamReader(input,Encoding.ASCII)){
    for(int i=0;i<manifest.Length;i++){
     manifest[i]=reader.ReadLine();
     if((i!=2||manifest[i]!="-")&&manifest[i].Length!=64)throw new IOException();
    }
    if(!reader.EndOfStream)throw new IOException();
   }
  }
  void Run(int index,bool start,bool preview=false){
   var target=Path.Combine(Root,Targets[index]);
   Local(target);
   if(manifest[index]=="-"){
    if(start||File.Exists(target)||Directory.Exists(target))throw new IOException();
    return;
   }
   using(var input=File.OpenRead(target))
   using(var sha=SHA256.Create()){
    if(BitConverter.ToString(sha.ComputeHash(input)).Replace("-","")!=manifest[index])throw new IOException();
    if(start){
     if(new WindowsPrincipal(WindowsIdentity.GetCurrent()).IsInRole(WindowsBuiltInRole.Administrator))throw new InvalidOperationException();
     var info=new ProcessStartInfo(target){UseShellExecute=false,WorkingDirectory=Path.GetDirectoryName(target)};
     if(preview&&index==0)info.Arguments="--project";
     using(Process child=Process.Start(info)){if(child==null)throw new IOException();}
    }
   }
  }
  void Controls(){
   Get<Button>("Project").IsEnabled=Get<Button>("Desk").IsEnabled=Get<Button>("Review").IsEnabled=!launching;
   Get<Button>("Setup").IsEnabled=!launching&&manifest[2]!="-";
   Get<Button>("Refresh").IsEnabled=!checking&&!launching;
  }
  async void Start(int index,bool preview=false){
   if(launching)return;
   launching=true;Controls();
   try {
    Label("State",index==2?"正在校验完整安装程序，请稍候…":"正在校验文件工作台…",false);
    await Task.Run(()=>Run(index,true,preview));
    Label("State",preview?"已打开项目概况。选择本地文件夹即可只读查看。":index==0?"已启动文件工作台。请在新窗口选择文件或使用样本。":
      index==1?"已启动审阅演练。项目目录中仅放置生成的样本。":"已打开安装向导。请另选空目录，保留现用安装。",false);
   }catch(InvalidOperationException){Label("State","请以普通用户打开 ClaudeVM。",true);}
   catch(Exception){Label("State","程序缺失、校验失败或无法启动。请从可信副本还原完整目录。",true);}
   finally{launching=false;Controls();}
  }
  internal void Fill(Dictionary<string,string> r){
   bool platform=r["architecture"]=="ok"&&r["compiler"]=="ok"&&r["capacity"]=="ok";
   bool hv=r["client"]=="ok"&&r["module"]=="ok"&&r["vmms"]=="ok";
   bool virt=r["virtualization"]=="ok";
   Label("Platform",platform?"系统与资源   ·   符合安装条件":r["architecture"]!="ok"?"系统   ·   需要 x64 Windows":
     r["compiler"]!="ok"?"系统   ·   请检查 .NET Framework":"系统   ·   请检查可用内存与处理器",!platform);
   Label("HyperV",hv?"Hyper-V   ·   组件齐全，服务运行中":r["client"]!="ok"?"Hyper-V   ·   请检查平台和管理工具":
     r["module"]!="ok"?"Hyper-V   ·   缺少 PowerShell 模块":"Hyper-V   ·   请检查管理服务",!hv);
   Label("Virtual",virt?"虚拟化   ·   已启用":"虚拟化   ·   未确认启用",!virt);
   string sb=r["sandbox"]=="cli"?"已找到命令行入口":r["sandbox"]=="classic"?"已找到经典入口":"未找到入口，项目命令不可用";
   Label("Sandbox","可选沙盒   ·   "+sb,false);
   bool ok=r["result"]=="ready"&&platform&&hv&&virt&&r["permission"]=="ok";
   Label("Advice",r["permission"]!="ok"?"请以普通用户打开 ClaudeVM。":!ok?
    "请先补齐上方条件。Windows 家庭版可直接使用文件工作台。":
    manifest[2]=="-"?"本机组件已就绪。这个轻量包不含虚拟机安装程序。":
    "本机组件已就绪。安装向导将检查目标磁盘。尚未检查公网出口和 DNS。",!ok);
  }
  async void Refresh(){
   if(checking||launching)return;
   checking=true;Controls();
   try{
    Label("Advice","正在读取本机安装条件…",false);
    Fill(await Task.Run(()=>Setup.Launcher.Inspect(null)));
   }catch{Label("Advice","未能检查全部条件。可以先使用文件工作台。",true);}
   finally{checking=false;Controls();}
  }
  internal Window Load(){
   using(var s=Binary.GetManifestResourceStream("Home.xaml"))win=(Window)XamlReader.Load(s);
   win.MaxHeight=SystemParameters.WorkArea.Height;
   win.MaxWidth=SystemParameters.WorkArea.Width;
   if(manifest[2]=="-")Get<Button>("Setup").Visibility=Visibility.Collapsed;
   Get<Button>("Refresh").Click+=delegate{Refresh();};
   Get<Button>("Desk").Click+=delegate{Start(0);};
   Get<Button>("Project").Click+=delegate{Start(0,true);};
   Get<Button>("Review").Click+=delegate{Start(1);};
   Get<Button>("Setup").Click+=delegate{Start(2);};
   win.ContentRendered+=delegate{Refresh();};
   win.Closing+=delegate(object sender,System.ComponentModel.CancelEventArgs evt){if(launching)evt.Cancel=true;};
   Controls();
   return win;
  }
  [STAThread] static int Main(string[] args) {
   try {
    var app=new Home();
    if(args.Length==1&&args[0]=="--verify"){for(int i=0;i<3;i++)app.Run(i,false);return 0;}
    if(args.Length>0)return 2;
    new Application().Run(app.Load());return 0;
   }catch{
    if(args.Length==0)MessageBox.Show("请在本机固定磁盘上打开完整的 ClaudeVM 目录。","ClaudeVM");
    return 3;
   }
  }
 }
}
