using System;
using System.Collections.Generic;
using System.Drawing;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Windows.Forms;

namespace ClaudeVM.Setup {
 // The first page of the installer with made-up reports about the computer. The window is never shown, nothing is installed,
 // no Windows component is switched on and only an isolated temporary test key is used.
 static class InstallerFixture {
  const BindingFlags Any=BindingFlags.Instance|BindingFlags.Static|BindingFlags.NonPublic;
  static int bad;
  static void Check(string name,bool good){Console.WriteLine((good?"ok    ":"FAIL  ")+name);if(!good)bad++;}
  static Form form;
  static T Get<T>(string name){return (T)form.GetType().GetField(name,Any).GetValue(form);}
  static void Call(string name,params object[] with){form.GetType().GetMethod(name,Any).Invoke(form,with);}
  // Visible itself is false for everything in a window that was never shown.
  static bool Stands(Control c){return (bool)typeof(Control).GetMethod("GetState",Any).Invoke(c,new object[]{2});}
  static string Message{get{return Get<Label>("message").Text;}}
  static Button Next{get{return Get<Button>("next");}}
  static Dictionary<string,string> Pc(params string[] missing){
   var keys=new[]{"architecture","windows","edition","permission","compiler","capacity","client","module","vmms","virtualization"};
   var r=keys.ToDictionary(k=>k,k=>missing.Contains(k)?"missing":"ok");r["sandbox"]="absent";return r;
  }
  static void See(params string[] missing){Launcher.Look=folder=>Pc(missing);Call("RefreshChecks");}
  static bool Fits(){
   bool all=true;var seen=form.Controls.Cast<Control>().Where(Stands).ToArray();
   foreach(var label in seen.OfType<Label>().Where(l=>l.Text.Length>1)){
    var need=TextRenderer.MeasureText(label.Text,label.Font,new Size(label.Width,0),TextFormatFlags.WordBreak|TextFormatFlags.NoPrefix);
    if(need.Height>label.Height+2){Console.WriteLine("INFO cut: "+label.Text+" "+need+" in "+label.Size);all=false;}
   }
   foreach(var button in seen.OfType<Button>())if(TextRenderer.MeasureText(button.Text,button.Font).Width>button.Width-6){Console.WriteLine("INFO wide: "+button.Text);all=false;}
   foreach(var box in seen.OfType<CheckBox>())if(TextRenderer.MeasureText(box.Text,box.Font).Width>box.Width-22){Console.WriteLine("INFO wide: "+box.Text);all=false;}
   foreach(var a in seen)foreach(var b in seen)if(a!=b&&a.Bounds.IntersectsWith(b.Bounds)){Console.WriteLine("INFO overlap: "+a.Text+" / "+b.Text);all=false;}
   return all;
  }
  [STAThread] static int Main(string[] args){
   Console.OutputEncoding=new System.Text.UTF8Encoding(false);
   form=(Form)Activator.CreateInstance(typeof(Launcher).GetNestedType("Wizard",BindingFlags.NonPublic),true);
   int later=0;bool can=true;Launcher.Later=()=>{later++;return can;};
   Launcher.Look=folder=>Pc();Get<TextBox>("path").Text=Path.Combine(args[0],"ClaudeVM");
   See();
   var picture=Environment.GetEnvironmentVariable("CVM_INSTALLER_SHOT");
   if(!String.IsNullOrEmpty(picture)){
    using(var image=new Bitmap(form.ClientSize.Width,form.ClientSize.Height)){
     var state=typeof(Control).GetMethod("SetState",Any);
     state.Invoke(form,new object[]{2,true});
     using(var g=Graphics.FromImage(image))g.Clear(form.BackColor);
     foreach(var control in form.Controls.Cast<Control>().Where(Stands).Reverse()){
      control.CreateControl();
      control.DrawToBitmap(image,control.Bounds);
     }
     state.Invoke(form,new object[]{2,false});
     using(var stream=File.Open(picture,FileMode.CreateNew))image.Save(stream,System.Drawing.Imaging.ImageFormat.Png);
    }
   }
   Check("everything is there: one button, and the setup follows by itself",Next.Enabled&&Next.Text=="安装"&&Stands(Get<CheckBox>("deploy"))&&Get<CheckBox>("deploy").Checked&&Message.Contains("已就绪")&&Fits());

   Check("which Windows it needs is said on the first page",form.Controls.OfType<Label>().Any(l=>Stands(l)&&l.Top<100&&l.Text.Contains("专业版或企业版")&&l.Text.Contains("家庭版暂不支持")));

   See("client","module","vmms","virtualization");
   Check("Hyper-V is missing: the same button switches it on",Next.Enabled&&Next.Text=="启用 Hyper-V"&&Message.Contains("重启一次")&&!Message.Contains("另外还有")&&Fits());
   Get<TextBox>("path").Text="";
   Check("for that no folder is needed",Next.Enabled&&Next.Text=="启用 Hyper-V");
   Get<TextBox>("path").Text=Path.Combine(args[0],"ClaudeVM");
   See("module");Check("only its tools are missing",Next.Enabled&&Next.Text=="启用 Hyper-V");

   foreach(string first in new[]{"architecture","windows","edition","permission","compiler","capacity"}){
    See(first,"client","module","vmms","virtualization");
    Check("no useless restart: "+first,!Next.Enabled&&Next.Text=="安装"&&!Message.Contains("点「启用")&&Fits());
   }
   foreach(string only in new[]{"vmms","virtualization"}){See(only);Check("explained: "+only,!Next.Enabled&&Message.Contains("重启一次 Windows")&&Fits());}
   var unsure=Pc();unsure["client"]="unknown";Launcher.Look=folder=>unsure;Call("RefreshChecks");
   Check("nothing is offered on a guess",!Next.Enabled&&Next.Text=="安装");

   See("client","module","vmms","virtualization");
   Call("WaitForRestart","Hyper-V 及管理工具");
   string said=Message;
   Check("then it says what comes next",later==1&&!Next.Enabled&&Next.Text=="重启后继续"&&said.Contains("自动打开")&&Fits());
   Call("RefreshChecks");Get<TextBox>("path").Text=args[0];
   Check("and keeps saying it",Message==said&&!Next.Enabled&&Next.Text=="重启后继续"&&later==1);
   can=false;Call("WaitForRestart","Hyper-V 及管理工具");
   Check("without the entry the owner is asked to open it",Message.Contains("请再打开这个安装程序")&&Fits());

   Check("the command of the entry",Launcher.AgainCommand(@"C:\下载 one\ClaudeVM-Setup.exe")=="\"C:\\下载 one\\ClaudeVM-Setup.exe\""&&Launcher.AgainCommand(@"C:\"+new string('a',250)+".exe")==null);

   // A forwarded shortcut, a moved folder and two genuine installations in the same lab.
   string firstHome=Path.Combine(args[0],"a"),secondHome=Path.Combine(args[0],"b"),moved=Path.Combine(args[0],"c");
   foreach(var folder in new[]{firstHome,secondHome,moved}){
    string engine=Path.Combine(folder,@"Claude-HyperV\tools\setup-python\python.exe");
    string state=Path.Combine(folder,@"Claude-HyperV\state\python.txt");
    foreach(var f in new[]{engine,state,Path.Combine(folder,@"Claude-HostFiles\pair.bin"),Path.Combine(folder,@"Claude-HostFiles\original\entry-check.txt"),Path.Combine(folder,"configure.py")}){
     Directory.CreateDirectory(Path.GetDirectoryName(f));File.WriteAllText(f,f==state?(folder==moved?"moved":engine):"fixture");
    }
   }
   var homes=Launcher.ValidHomes(new[]{firstHome,firstHome.ToUpperInvariant(),secondHome,firstHome+@"\",moved,null,"",args[0]});
   Check("do not pick the first installation or list duplicates and moved folders",homes.SequenceEqual(new[]{firstHome,secondHome}));
   Check("a single valid location remains unique",Launcher.ValidHomes(new[]{secondHome,moved}).SequenceEqual(new[]{secondHome}));

   // Exercise the same refresh that runs every 1.5 seconds, without showing a window or starting Claude.
   form.Dispose();
   form=(Form)Activator.CreateInstance(typeof(Launcher).GetNestedType("UpdateWindow",BindingFlags.NonPublic),
      Any,null,new object[]{firstHome},null);
   using(form){
    var handle=form.Handle;
    var started=System.Diagnostics.Stopwatch.StartNew();
    Call("Work",true); // no backup exists in this empty fixture
    while(Get<bool>("busy")&&started.ElapsedMilliseconds<10000){Application.DoEvents();System.Threading.Thread.Sleep(15);}
    Check("missing rollback has a useful error",!Get<bool>("busy")&&Message.Contains("没有可以退回"));
    Call("Look");Call("Look");
    Check("automatic refresh retains the failure for this installation",Message.Contains("没有可以退回")&&Message.Length>0);
    Get<TextBox>("place").Text=secondHome;
    Check("changing the target clears the previous result",Message==""&&!Stands(Get<Control>("bar")));
    Get<TextBox>("place").Text=moved;
    Check("live invalid location warning still takes precedence",!Get<Button>("go").Enabled&&Message.Contains("移动"));
    Get<TextBox>("place").Text=firstHome;
    Check("resolved warnings clear automatically",Message==""&&Get<Button>("go").Enabled);
    string versionFile=Path.Combine(firstHome,@"Claude-HyperV\app\version.txt");
    string clientTool=Path.Combine(firstHome,@"Claude-HyperV\workstation\desktop_offline.py");
    Directory.CreateDirectory(Path.GetDirectoryName(versionFile));Directory.CreateDirectory(Path.GetDirectoryName(clientTool));
    File.WriteAllText(versionFile,Launcher.Release);Call("Look");
    Check("previous build with the same version can take this revision",Get<Button>("go").Enabled&&Get<Label>("found").Text.Contains("修订版"));
    File.WriteAllText(clientTool,"fixture");Call("Look");
    Check("the revision is not offered twice",!Get<Button>("go").Enabled);
    File.Delete(clientTool);File.WriteAllText(versionFile,"9.9");Call("Look");
    Check("a missing helper cannot override the downgrade guard",!Get<Button>("go").Enabled);
   }

   // The list of installed programs, under a key of this test. The real list is not opened.
   Launcher.Listed=@"Software\ClaudeVM-Fixture-"+Guid.NewGuid().ToString("N").Substring(0,8);
   try{
    string root=Path.Combine(args[0],"已安装"),remover=Path.Combine(root,@"Claude-HyperV\app\Uninstall.exe");
    Directory.CreateDirectory(Path.GetDirectoryName(remover));File.WriteAllText(remover,"x");File.WriteAllText(Path.Combine(root,@"Claude-HyperV\app\version.txt"),"1.5\n");
    Launcher.List(root,true);
    using(var list=Microsoft.Win32.Registry.CurrentUser.OpenSubKey(Launcher.Listed))Check("silent maintenance does not invent an app registration",list==null||list.GetSubKeyNames().Length==0);
    Launcher.List(root);Launcher.List(root);
    using(var list=Microsoft.Win32.Registry.CurrentUser.OpenSubKey(Launcher.Listed)){
     var names=list.GetSubKeyNames();
     using(var key=list.OpenSubKey(names[0]))Check("one entry in the list of installed programs",names.Length==1&&names[0].StartsWith("ClaudeVM-")&&(string)key.GetValue("DisplayName")=="ClaudeVM"&&(string)key.GetValue("DisplayVersion")=="1.5"&&(string)key.GetValue("UninstallString")=="\""+remover+"\""&&(string)key.GetValue("InstallLocation")==root);
    }
    File.WriteAllText(Path.Combine(root,@"Claude-HyperV\app\version.txt"),"1.4.5\n");
    Launcher.List(root,true);
    using(var list=Microsoft.Win32.Registry.CurrentUser.OpenSubKey(Launcher.Listed))
     using(var key=list.OpenSubKey(list.GetSubKeyNames()[0]))Check("silent rollback updates an existing listing",(string)key.GetValue("DisplayVersion")=="1.4.5");
    File.Delete(remover);Launcher.List(root,true);
    using(var list=Microsoft.Win32.Registry.CurrentUser.OpenSubKey(Launcher.Listed))Check("and none once there is no uninstaller",list.GetSubKeyNames().Length==0);
   }finally{Microsoft.Win32.Registry.CurrentUser.DeleteSubKeyTree(Launcher.Listed,false);}
   Console.WriteLine(bad==0?"PASS installer page":"FAILED "+bad);
   return bad==0?0:1;
  }
 }
}
