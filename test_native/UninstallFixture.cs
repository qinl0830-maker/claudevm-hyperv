using System;
using System.Collections.Generic;
using System.ComponentModel;
using System.Diagnostics;
using System.Drawing;
using System.Drawing.Imaging;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Threading;
using System.Windows.Forms;

namespace ClaudeVM {
 // The window that removes ClaudeVM, with a made-up installation in a throw-away folder. The administrator's part, the desktop, the
 // start menu and the list of installed programs are stand-ins. Usage: UninstallFixture <new folder> [folder for pictures]
 static class UninstallFixture {
  const BindingFlags Any=BindingFlags.Instance|BindingFlags.Static|BindingFlags.NonPublic;
  static int bad;
  static void Check(string name,bool good,string more=""){Console.WriteLine((good?"ok    ":"FAIL  ")+name+(good||more.Length==0?"":"  ["+more+"]"));if(!good)bad++;}
  static T Get<T>(Form form,string name){return (T)typeof(Uninstall).GetField(name,Any).GetValue(form);}
  static string place,shots;
  static string Root{get{return Path.Combine(place,"我的 ClaudeVM");}}
  static void Put(string name,string text="x"){string file=Path.Combine(Root,name);Directory.CreateDirectory(Path.GetDirectoryName(file));File.WriteAllText(file,text);}
  static void Fresh(){
   if(Directory.Exists(Root))Directory.Delete(Root,true);
   foreach(string name in new[]{@"Claude-HyperV\host\Remove-ClaudeVM.ps1",@"Claude-HyperV\host\Common.ps1",@"Claude-HyperV\tools\setup-python\python.exe",@"Claude-HostFiles\view\ClaudeView.exe",@"Claude-HostFiles\dev\baseline\Desktop.cs",@"Projects\工作台源码\Desktop.cs",@"Projects\报告\一.txt",@"Projects\合同.docx"})Put(name);
   Put(@"Claude-HyperV\state\python.txt",Path.Combine(Root,@"Claude-HyperV\tools\setup-python\python.exe")+"\r\n");
  }
  static void Link(string file,string target,string arguments=""){
   Directory.CreateDirectory(Path.GetDirectoryName(file));dynamic shell=Activator.CreateInstance(Type.GetTypeFromProgID("WScript.Shell"));
   dynamic link=shell.CreateShortcut(file);link.TargetPath=target;link.Arguments=arguments;link.Save();
  }
  static void Go(Form form,Action what,Func<bool> until){
   // Without a running program loop the rest of a click would go on in another thread.
   SynchronizationContext.SetSynchronizationContext(new WindowsFormsSynchronizationContext());
   what();var clock=Stopwatch.StartNew();while(!until()&&clock.ElapsedMilliseconds<15000){Application.DoEvents();Thread.Sleep(10);}
  }
  static void Shoot(Form form,string name){
   if(shots==null)return;
   for(int i=0;i<20;i++){Application.DoEvents();Thread.Sleep(10);}
   using(var picture=new Bitmap(form.Width,form.Height)){form.DrawToBitmap(picture,new Rectangle(Point.Empty,form.Size));picture.Save(Path.Combine(shots,name+".png"),ImageFormat.Png);}
  }
  static bool Fits(Form form){
   bool all=true;
   foreach(var note in form.Controls.OfType<SoftNote>())if(note.Needs()>note.Height+2){Console.WriteLine("INFO cut: "+note.Text+" "+note.Needs()+" in "+note.Height);all=false;}
   foreach(var button in form.Controls.OfType<SoftButton>())if(TextRenderer.MeasureText(button.Text,button.Font).Width>button.Width-8){Console.WriteLine("INFO wide: "+button.Text);all=false;}
   foreach(var card in form.Controls.OfType<SoftCard>())foreach(var label in card.Controls.OfType<Label>()){
    var need=TextRenderer.MeasureText(label.Text,label.Font,new Size(label.Width,0),TextFormatFlags.WordBreak|TextFormatFlags.NoPrefix);
    if(need.Height>label.Height+2||label.Right>card.Width-8||label.Bottom>card.Height){Console.WriteLine("INFO cut: "+label.Text+" "+need+" in "+label.Size);all=false;}
   }
   foreach(var box in form.Controls.OfType<CheckBox>())if(TextRenderer.MeasureText(box.Text,box.Font).Width>box.Width-22){Console.WriteLine("INFO wide: "+box.Text);all=false;}
   return all;
  }
  static Uninstall Open(){var form=new Uninstall(Root){StartPosition=FormStartPosition.Manual,Location=new Point(-3000,-3000),ShowInTaskbar=false};form.Show();return form;}
  [STAThread]static int Main(string[] args){
   Console.OutputEncoding=new System.Text.UTF8Encoding(false);Application.EnableVisualStyles();
   place=Path.GetFullPath(args[0]);shots=args.Length>1?Path.GetFullPath(args[1]):null;Directory.CreateDirectory(place);if(shots!=null)Directory.CreateDirectory(shots);
   string desk=Path.Combine(place,"桌面"),menu=Path.Combine(place,"开始菜单"),test=@"Software\ClaudeVM-Fixture-"+Guid.NewGuid().ToString("N").Substring(0,8);
   var steps=new List<string>();var asked=new List<string>();bool sure=true;Func<string,bool,int> work=null;
   Uninstall.Listed=test;Uninstall.Entries=()=>new[]{desk,menu};Uninstall.Sure=(owner,text)=>{asked.Add(text);return sure;};
   Uninstall.Quit=root=>steps.Add("quit");Uninstall.Prepare=root=>steps.Add("prepare");Uninstall.Remove=(root,keep)=>{steps.Add(keep?"remove, keep":"remove all");return work(root,keep);};
   try{
    Fresh();
    // ---- which folder it accepts ----
    Check("it knows its installation",Uninstall.Installation(Root+"\\")==Root);
    Check("no other folder counts",Uninstall.Installation(place)==null&&Uninstall.Installation(Path.Combine(place,"nichts"))==null&&Uninstall.Installation(Path.GetPathRoot(place))==null&&Uninstall.Installation("")==null);
    string moved=Root+" 移动过";Directory.Move(Root,moved);Check("one that was moved does not count",Uninstall.Installation(moved)==null);Directory.Move(moved,Root);
    string link=Path.Combine(place,"链接");using(var p=Process.Start(new ProcessStartInfo("cmd.exe","/c mklink /J \""+link+"\" \""+Root+"\""){UseShellExecute=false,CreateNoWindow=true}))p.WaitForExit();
    Put(@"Claude-HyperV\state\python.txt",Path.Combine(link,@"Claude-HyperV\tools\setup-python\python.exe"));Check("and none behind a link",Directory.Exists(link)&&Uninstall.Installation(link)==null);Directory.Delete(link);
    Fresh();
    Check("projects are counted without the copy of the source",Uninstall.Projects(Root)==2);
    Put(@"Projects\工作台源码\Desktop.cs","y");
    Check("a source edit of the same length counts as a project",Uninstall.Projects(Root)==3);
    Fresh();Put(@"Projects\工作台源码\笔记\说明.txt");
    Check("a new subfolder in the source copy counts",Uninstall.Projects(Root)==3);
    Fresh();
    using(var held=File.Open(Path.Combine(Root,@"Projects\工作台源码\Desktop.cs"),FileMode.Open,FileAccess.ReadWrite,FileShare.None))
     Check("an unreadable source copy is never assumed to be empty",Uninstall.Projects(Root)!=2);
    Fresh();Directory.Delete(Path.Combine(Root,@"Projects\报告"),true);File.Delete(Path.Combine(Root,@"Projects\合同.docx"));
    var late=Open();Get<CheckBox>(late,"keep").Checked=false;
    sure=false;Put(@"Projects\工作台源码\Desktop.cs","changed while open");
    Get<SoftButton>(late,"go").PerformClick();Application.DoEvents();
    Check("a last-minute edit is confirmed before removing projects",asked.Count==1&&steps.Count==0);
    late.Close();late.Dispose();asked.Clear();Fresh();
    using(var held=File.Open(Path.Combine(Root,@"Projects\工作台源码\Desktop.cs"),FileMode.Open,FileAccess.ReadWrite,FileShare.None)){
     var unreadable=Open();Get<CheckBox>(unreadable,"keep").Checked=false;
     Get<SoftButton>(unreadable,"go").PerformClick();Application.DoEvents();
     Check("unknown contents still require confirmation",asked.Count==1&&asked[0].Contains("无法核对")&&steps.Count==0&&Fits(unreadable));
     unreadable.Close();unreadable.Dispose();
    }
    asked.Clear();sure=true;Fresh();

    // ---- its own programs, and nobody else's ----
    string ping=Path.Combine(Environment.SystemDirectory,"ping.exe"),mine=Path.Combine(Root,@"Claude-HostFiles\view\ClaudeView.exe"),relay=Path.Combine(Root,@"Claude-HyperV\tools\route-vpn\CVM-Route-vpn.exe"),beside=Path.Combine(place,"我的 ClaudeVM 2","ClaudeView.exe");
    foreach(string file in new[]{mine,relay,beside}){Directory.CreateDirectory(Path.GetDirectoryName(file));File.Copy(ping,file,true);}
    var running=new[]{mine,relay,beside}.Select(f=>Process.Start(new ProcessStartInfo(f,"-n 60 127.0.0.1"){UseShellExecute=false,CreateNoWindow=true})).ToArray();
    Thread.Sleep(300);Uninstall.StopPrograms(Root);
    Check("only programs out of this folder are closed, the relay waits for its turn",running[0].WaitForExit(3000)&&!running[1].HasExited&&!running[2].HasExited);
    foreach(var p in running.Where(p=>!p.HasExited)){p.Kill();p.WaitForExit();}

    // ---- the usual way ----
    Fresh();Link(Path.Combine(desk,"01 启动 Claude.lnk"),mine);Link(Path.Combine(desk,"ClaudeVM.lnk"),mine);Link(Path.Combine(desk,"别的.lnk"),Path.Combine(place,"我的 ClaudeVM 2","ClaudeView.exe"));Link(Path.Combine(desk,"计算器.lnk"),ping);
    Link(Path.Combine(menu,"我的","Claude.lnk"),mine,"--desktop");File.WriteAllText(Path.Combine(desk,"坏的.lnk"),"x");
    using(var key=Microsoft.Win32.Registry.CurrentUser.CreateSubKey(test+@"\ClaudeVM-AAAA1111"))key.SetValue("InstallLocation",Root);
    using(var key=Microsoft.Win32.Registry.CurrentUser.CreateSubKey(test+@"\ClaudeVM-BBBB2222"))key.SetValue("InstallLocation",Path.Combine(place,"我的 ClaudeVM 2"));
    using(var key=Microsoft.Win32.Registry.CurrentUser.CreateSubKey(test+@"\Other"))key.SetValue("InstallLocation",Root);
    var form=Open();var go=Get<SoftButton>(form,"go");var close=Get<SoftButton>(form,"close");var keep=Get<CheckBox>(form,"keep");var note=Get<SoftNote>(form,"note");
    Check("projects stay unless the owner says otherwise",keep.Checked&&keep.Text.Contains("2 项")&&Fits(form)&&form.CancelButton==close&&form.AcceptButton==close,keep.Text);Shoot(form,"卸载-1-打开");
    keep.Checked=false;Check("taking the tick away is said in red",note.State==SoftNote.Kind.Bad&&note.Text.Contains("不能恢复")&&Fits(form));Shoot(form,"卸载-2-不保留");
    sure=false;go.PerformClick();Application.DoEvents();Check("and asked once more, with the folder",asked.Count==1&&asked[0].Contains(Path.Combine(Root,"Projects"))&&steps.Count==0);
    keep.Checked=true;sure=true;bool shut=false;
    work=(root,kept)=>{
     File.WriteAllText(Path.Combine(root,@"Claude-HyperV\state\removal.txt"),"45\t正在移除虚拟机。",new System.Text.UTF8Encoding(false));
     for(int i=0;i<200&&!shut;i++)Thread.Sleep(10);
     foreach(string name in new[]{"Claude-HyperV","Claude-HostFiles",@"Projects\工作台源码"})Directory.Delete(Path.Combine(root,name),true);return 0;};
    Go(form,()=>go.PerformClick(),()=>note.Text.Contains("移除虚拟机"));Shoot(form,"卸载-3-进行中");
    form.Close();Check("it says how far it is and cannot be closed halfway",note.State==SoftNote.Kind.Busy&&Get<SoftBar>(form,"bar").Value==45&&form.Visible&&!go.Enabled&&!close.Enabled&&!keep.Enabled);
    bool checkingLinks=false,protectedUntilUnlisted=true;
    var originalEntries=Uninstall.Entries;
    Uninstall.Entries=()=>{
     checkingLinks=true;
     protectedUntilUnlisted&=Get<bool>(form,"busy")&&!close.Enabled&&!form.Finished;
     return originalEntries();
    };
    try{shut=true;Go(form,()=>{},()=>form.Finished&&!Get<bool>(form,"busy"));}
    finally{Uninstall.Entries=originalEntries;}
    Check("closing stays blocked through shortcut and registration cleanup",checkingLinks&&protectedUntilUnlisted&&close.Enabled);
    Check("first its programs, then the permissions, then the rest",String.Join("|",steps.ToArray())=="quit|prepare|remove, keep",String.Join("|",steps.ToArray()));
    Check("the summary never claims that unprovisioned VMs were deleted",Get<SoftCard>(form,"card").Controls.OfType<Label>().Any(l=>l.Text.Contains("如已部署")&&l.Text.Contains("如已配置")));
    Check("the projects are named at the end",note.State==SoftNote.Kind.Good&&note.Text.Contains(Path.Combine(Root,"Projects"))&&go.Text=="打开文件夹"&&close.Text=="完成"&&Get<Label>(form,"gone").Text=="卸载范围"&&Get<Label>(form,"stays").Text.StartsWith("没有动")&&File.Exists(Path.Combine(Root,@"Projects\报告\一.txt"))&&Fits(form),note.Text);Shoot(form,"卸载-4-完成");
    Check("icons into this folder go, whatever their name, others stay",String.Join("|",Directory.GetFiles(place,"*.lnk",SearchOption.AllDirectories).Select(Path.GetFileName).OrderBy(n=>n,StringComparer.Ordinal).ToArray())=="别的.lnk|坏的.lnk|计算器.lnk");
    using(var key=Microsoft.Win32.Registry.CurrentUser.OpenSubKey(test))Check("the list of Windows loses this one entry",String.Join("|",key.GetSubKeyNames().OrderBy(n=>n).ToArray())=="ClaudeVM-BBBB2222|Other");
    form.Close();form.Dispose();

    // ---- when it does not work ----
    Fresh();Link(Path.Combine(desk,"ClaudeVM.lnk"),mine);form=Open();go=Get<SoftButton>(form,"go");note=Get<SoftNote>(form,"note");
    work=(root,kept)=>{throw new Win32Exception(1223);};Go(form,()=>go.PerformClick(),()=>go.Enabled&&note.State==SoftNote.Kind.Bad);
    Check("no to the question of Windows",note.Text.Contains("什么都没有删除")&&go.Text=="再试一次"&&!form.Finished&&Fits(form)&&File.Exists(Path.Combine(desk,"ClaudeVM.lnk")),note.Text);Shoot(form,"卸载-5-没有同意");
    work=(root,kept)=>{File.WriteAllText(Path.Combine(root,@"Claude-HyperV\state\removal.txt"),"-1\t还有别的虚拟机连着 ClaudeVM 的专用网络：测试机。请先断开它。",new System.Text.UTF8Encoding(false));return 1;};
    note.Say(SoftNote.Kind.Quiet,"");Go(form,()=>go.PerformClick(),()=>go.Enabled&&note.State==SoftNote.Kind.Bad);
    Check("the reason of the other part is shown",note.Text.Contains("测试机")&&Fits(form)&&File.Exists(Path.Combine(desk,"ClaudeVM.lnk")),note.Text);
    const string heldMessage="无法核对「WatchHistory.cs」。请关闭占用文件的程序，检查读取权限后再试。";
    work=(root,kept)=>{File.WriteAllText(Path.Combine(root,@"Claude-HyperV\state\removal.txt"),"-1\t"+heldMessage,new System.Text.UTF8Encoding(false));return 1;};
    note.Say(SoftNote.Kind.Quiet,"");Go(form,()=>go.PerformClick(),()=>go.Enabled&&note.State==SoftNote.Kind.Bad);
    Check("source read failure names the file, explains recovery and keeps retry enabled",note.Text==heldMessage&&Fits(form)&&go.Enabled&&go.Text=="再试一次"&&!form.Finished,note.Text);
    Shoot(form,"卸载-6-源码占用");
    work=(root,kept)=>1;note.Say(SoftNote.Kind.Quiet,"");Go(form,()=>go.PerformClick(),()=>go.Enabled&&note.State==SoftNote.Kind.Bad);
    Check("an old reason is not shown again",note.Text.Contains("中途停止"),note.Text);
    work=(root,kept)=>{Directory.Delete(Path.Combine(root,"Claude-HostFiles"),true);return 0;};note.Say(SoftNote.Kind.Quiet,"");Go(form,()=>go.PerformClick(),()=>go.Enabled&&note.State==SoftNote.Kind.Bad);
    Check("files in use: try again after a restart",note.Text.Contains("重启电脑")&&go.Text=="再试一次"&&!form.Finished&&Fits(form),note.Text);
    work=(root,kept)=>{Directory.Delete(Path.Combine(root,"Projects"),true);File.Delete(Path.Combine(root,@"Claude-HyperV\state\python.txt"));return 0;};note.Say(SoftNote.Kind.Quiet,"");Go(form,()=>go.PerformClick(),()=>form.Finished);
    Check("only rests are left: it says so and is done",form.Finished&&note.Text.Contains("程序文件")&&!note.Text.Contains("直接删除这个文件夹")&&Fits(form),note.Text);form.Close();form.Dispose();
    Fresh();form=Open();go=Get<SoftButton>(form,"go");note=Get<SoftNote>(form,"note");
    work=(root,kept)=>{File.Delete(Path.Combine(root,@"Claude-HyperV\state\python.txt"));return 0;};Go(form,()=>go.PerformClick(),()=>form.Finished);
    Check("retained projects and program remnants never invite deleting the whole directory",note.Text.Contains("Projects")&&!note.Text.Contains("直接删除这个文件夹")&&Fits(form),note.Text);form.Close();form.Dispose();
    Fresh();form=Open();go=Get<SoftButton>(form,"go");note=Get<SoftNote>(form,"note");
    work=(root,kept)=>{Directory.Delete(root,true);return 0;};Go(form,()=>go.PerformClick(),()=>form.Finished);Check("nothing left at all",note.Text=="没有留下任何文件。"&&!go.Visible,note.Text);form.Close();form.Dispose();
    Fresh();Directory.Delete(Path.Combine(Root,"Projects"),true);form=Open();keep=Get<CheckBox>(form,"keep");keep.Checked=false;asked.Clear();
    work=(root,kept)=>{Directory.Delete(root,true);return 0;};go=Get<SoftButton>(form,"go");Go(form,()=>go.PerformClick(),()=>form.Finished);Check("no second question when there are no projects",asked.Count==0&&form.Finished);form.Close();form.Dispose();
   }finally{Microsoft.Win32.Registry.CurrentUser.DeleteSubKeyTree(test,false);}
   Console.WriteLine(bad==0?"PASS uninstall window":"FAILED "+bad);
   return bad==0?0:1;
  }
 }
}
