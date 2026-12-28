using System;
using System.IO;
using System.Linq;

namespace ClaudeVM.Setup {
 // The icon on the desktop, in a folder of the test. The real desktop is not touched.
 static class DesktopEntryFixture {
  static int bad;
  static void Check(string name,bool good){Console.WriteLine((good?"ok    ":"FAIL  ")+name);if(!good)bad++;}
  static string Make(string home,string name){string root=Path.Combine(home,name),view=Path.Combine(root,@"Claude-HostFiles\view");Directory.CreateDirectory(view);File.WriteAllText(Path.Combine(view,"ClaudeView.exe"),"stand-in");return root;}
  static void Point(string link,string target,string with=""){dynamic shell=Activator.CreateInstance(Type.GetTypeFromProgID("WScript.Shell"));dynamic s=shell.CreateShortcut(link);s.TargetPath=target;s.Arguments=with;s.Save();}
  static string Target(string link){dynamic shell=Activator.CreateInstance(Type.GetTypeFromProgID("WScript.Shell"));return (string)shell.CreateShortcut(link).TargetPath;}
  [STAThread] static int Main(string[] args){
   Console.OutputEncoding=new System.Text.UTF8Encoding(false);
   string home=args[0],desk=Path.Combine(home,"桌面 one");Directory.CreateDirectory(desk);
   string first=Make(home,"安装 甲"),second=Make(home,"安装 乙");
   Func<string[]> icons=()=>Directory.GetFiles(desk).Select(Path.GetFileName).OrderBy(x=>x).ToArray();
   string link=Launcher.DesktopEntry(first,desk);
   Check("one icon with the plain name",link==Path.Combine(desk,"ClaudeVM.lnk")&&icons().Length==1);
   Check("it opens Claude itself, not the management window",Target(link)==Path.Combine(first,@"Claude-HostFiles\view\ClaudeView.exe"));
   var made=File.ReadAllBytes(link);
   Check("a second time nothing is added or changed",Launcher.DesktopEntry(first,desk)==link&&icons().Length==1&&File.ReadAllBytes(link).SequenceEqual(made));
   string other=Launcher.DesktopEntry(second,desk);
   Check("another installation keeps its icon",other!=null&&other!=link&&icons().Length==2&&File.ReadAllBytes(link).SequenceEqual(made));
   Launcher.RemoveDesktopEntry(first,desk);
   Check("removing takes only the own icon",icons().SequenceEqual(new[]{Path.GetFileName(other)}));
   Check("without the program there is no icon",Launcher.DesktopEntry(Path.Combine(home,"nothing"),desk)==null&&icons().Length==1);
   // The owner comes from an earlier version and has an entry of another name.
   Func<string,string> fresh=n=>{string f=Path.Combine(home,n);Directory.CreateDirectory(f);return f;};
   string daily=Path.Combine(first,@"Claude-HostFiles\view\ClaudeView.exe"),old=fresh("旧桌面"),mine=Path.Combine(old,"01 启动 Claude.lnk");
   Point(mine,daily.ToUpperInvariant());File.WriteAllText(Path.Combine(old,"坏的.lnk"),"not a shortcut");var kept=File.ReadAllBytes(mine);
   Check("an entry with another name stays the only one",Launcher.DesktopEntry(first,old)==mine&&Directory.GetFiles(old).Length==2&&File.ReadAllBytes(mine).SequenceEqual(kept));
   Launcher.RemoveDesktopEntry(first,old);Check("and is never removed",File.Exists(mine)&&File.ReadAllBytes(mine).SequenceEqual(kept));
   string clean=fresh("空桌面"),pinned=Path.Combine(fresh(@"固定\TaskBar"),"启动 Claude.lnk");Point(pinned,daily);
   Check("a pinned entry counts as well",Launcher.DesktopEntry(first,clean,fresh("公共桌面"),fresh("固定"))==pinned&&Directory.GetFiles(clean).Length==0);
   Check("a missing place is no problem",Launcher.EntryOf(first,clean,Path.Combine(home,"没有"))==null);
   string whole=fresh("完整桌面");Point(Path.Combine(whole,"虚拟机桌面.lnk"),daily,"--desktop");Point(Path.Combine(whole,"01 启动 Claude.lnk"),Path.Combine(second,@"Claude-HostFiles\view\ClaudeView.exe"));
   Check("an entry for something else or for another installation does not count",Launcher.DesktopEntry(first,whole)==Path.Combine(whole,"ClaudeVM.lnk")&&Directory.GetFiles(whole).Length==3);
   Console.WriteLine(bad==0?"PASS desktop entry":"FAILED "+bad);return bad==0?0:1;
  }
 }
}
