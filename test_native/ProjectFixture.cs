using System;
using System.IO;
using System.Reflection;
using System.Windows;
using System.Windows.Controls;

// Instantiate the real compiled component off-screen. No file picker, clipboard or active session.
internal class ProjectFixture {
 const BindingFlags Access = BindingFlags.NonPublic | BindingFlags.Instance;
 [STAThread] static int Main(string[] args) {
  var exe=Path.GetFullPath(args[0]);
  var root=Path.GetDirectoryName(exe);
  Directory.CreateDirectory(Path.Combine(root,@"runtime\tmp"));
  var cls=Assembly.LoadFrom(exe).GetType("ClaudeVM.ProjectView",true);
  object view=Activator.CreateInstance(cls,Access,null,new object[]{root},null);
  var win=(Window)cls.GetMethod("Load",Access).Invoke(view,null);
  object data=cls.GetMethod("Query",Access).Invoke(view,new object[]{"",""});
  cls.GetMethod("Paint",Access).Invoke(view,new object[]{"",data});
  var rows=(StackPanel)win.FindName("Types");
  var count=((TextBlock)win.FindName("Totals")).Text;
  if(rows.Children.Count!=3||!count.StartsWith("3 ")||((Button)win.FindName("Up")).IsEnabled)return 1;
  if(!((Button)win.FindName("Refresh")).IsEnabled||!win.AllowDrop)return 2;
  long bytes=0;
  foreach(Grid row in rows.Children)
   bytes+=Int64.Parse(((TextBlock)row.Children[3]).Text.Replace(",",""));
  long expected=0;
  foreach(string path in Directory.GetFiles(Path.Combine(root,@"审阅程序\samples")))
   expected+=new FileInfo(path).Length;
  if(expected!=bytes)return 3;
  try{
   cls.GetMethod("Query",Access).Invoke(view,new object[]{"","../"});
   return 4;
  }catch(TargetInvocationException e){if(!(e.InnerException is IOException))throw;}
  Console.WriteLine("PASS compiled project view, local samples, exact sizes, blocked traversal");
  return 0;
 }
}
