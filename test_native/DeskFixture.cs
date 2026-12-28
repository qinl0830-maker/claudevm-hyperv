using System;
using System.IO;
using System.Reflection;
using System.Text;
using System.Windows;
using System.Windows.Media;
using System.Windows.Controls;
using System.Windows.Threading;
using System.Web.Script.Serialization;
using System.Collections.Generic;
using System.Linq;
using System.Windows.Automation.Peers;
using System.Windows.Automation.Provider;

class TestDesk {
 static Window w;
 static T Find<T>(string s) where T:FrameworkElement {return (T)w.FindName(s);}
 static Button B(string s){return Find<Button>(s);}
 static void Click(string s){
    var b=B(s);
    if(!b.IsEnabled||b.Visibility!=Visibility.Visible)throw new Exception(s+" disabled");
    b.RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
 }
 static IEnumerable<T> Search<T>(DependencyObject obj) where T:DependencyObject {
    if(obj is T)yield return (T)obj;
    for(int i=0;i<VisualTreeHelper.GetChildrenCount(obj);i++){
        foreach(var kid in Search<T>(VisualTreeHelper.GetChild(obj,i)))yield return kid;
    }
 }
 static void Await(Func<bool> goal,string label){
    var timeout=DateTime.UtcNow.AddSeconds(15);
    while(!goal()){
      if(DateTime.UtcNow>timeout)throw new Exception("FAIL "+label+" "+Find<TextBlock>("Status").Text.Substring(0,Math.Min(14,Find<TextBlock>("Status").Text.Length)));
      var frame=new DispatcherFrame();
      Dispatcher.CurrentDispatcher.BeginInvoke(DispatcherPriority.Background,new Action(()=>frame.Continue=false));
      Dispatcher.PushFrame(frame);
      System.Threading.Thread.Sleep(5);
    }
 }
 static void Need(bool ok,string label){if(!ok)throw new Exception("FAIL "+label);}
 static void Choose(int i){
     var box=Search<CheckBox>(Find<StackPanel>("Cards")).ElementAt(i);
     var peer=new CheckBoxAutomationPeer(box);
     ((IToggleProvider)peer.GetPattern(PatternInterface.Toggle)).Toggle();
 }
 static void Drop(string[] files){
     var data=new DataObject(DataFormats.FileDrop,files);
     var args=(DragEventArgs)Activator.CreateInstance(typeof(DragEventArgs),BindingFlags.NonPublic|BindingFlags.Instance|BindingFlags.Public,null,new object[]{data,DragDropKeyStates.None,DragDropEffects.Copy,w,new Point(1,1)},null);
     args.RoutedEvent=DragDrop.PreviewDropEvent;w.RaiseEvent(args);
     Need(args.Handled && args.Effects==DragDropEffects.Copy,"drop");
 }
 [STAThread] static int Main(string[] args){
   try{
    System.Threading.SynchronizationContext.SetSynchronizationContext(new DispatcherSynchronizationContext(Dispatcher.CurrentDispatcher));
    Console.OutputEncoding=new UTF8Encoding(false);
    const BindingFlags priv=BindingFlags.Instance|BindingFlags.NonPublic;
    var type=Assembly.LoadFrom(args[0]).GetType("ClaudeVM.CopyDesk");
    var data=new StreamReader(Console.OpenStandardInput(),new UTF8Encoding(false,true)).ReadLine();
    var config=new JavaScriptSerializer().Deserialize(data,type.GetNestedType("Packet"));
    var controller=Activator.CreateInstance(type,priv,null,new object[]{config},null);
    w=(Window)type.GetField("window",priv).GetValue(controller);
    Need(!B("Preview").IsEnabled && !B("Export").IsEnabled,"fresh");
    Click("Sample");
    Await(()=>B("All").IsEnabled&&Find<DockPanel>("Results").Visibility==Visibility.Visible,"sample");
    Need(Search<CheckBox>(Find<StackPanel>("Cards")).Count()==3 && !B("Export").IsEnabled,"unchecked");
    Click("All");Need(B("Export").IsEnabled,"select all");
    Click("All");Need(!B("Export").IsEnabled,"deselect");
    Choose(0);Choose(2);Click("Export");
    Await(()=>B("Export").IsEnabled && B("Export").Content.ToString()=="打开导出目录","export");
    Click("Reset");Await(()=>B("Pick").IsEnabled,"clear");
    Need(Find<StackPanel>("Queue").Children.Count==0,"clear");
    if(args.Length>1){
      Drop(args.Skip(1).ToArray());
      var field=Find<TextBox>("Old");field.Text="原名";Find<TextBox>("New").Text="新名";
      Click("Preview");Await(()=>B("All").IsEnabled && Find<DockPanel>("Results").Visibility==Visibility.Visible,"preview");
      Choose(0);Need(B("Export").IsEnabled,"selected");field.Text="第一版";
      Need(!B("Export").IsEnabled,"obsolete");
      field.Text="原名";Click("Preview");Await(()=>B("All").IsEnabled && Find<DockPanel>("Results").Visibility==Visibility.Visible,"preview2");
      var checks=Search<CheckBox>(Find<StackPanel>("Cards")).ToArray();
      Need(checks.Length==3,"two text groups");
      Choose(1);Need(checks[0].IsChecked==null&&B("Export").IsEnabled,"partial selection");
      Click("All");Need(checks.All(x=>x.IsChecked==true),"select every line");
      Choose(2);Need(checks[0].IsChecked==null&&checks[1].IsChecked==true,"exclude last line");
      Click("Export");Await(()=>B("Export").IsEnabled && B("Export").Content.ToString()=="打开导出目录","copy");
    }
    Console.Error.WriteLine("PASS UI: sample, toggle, export, reset, drop, invalidate stale preview, export selected line");return 0;
   }catch(Exception e){Console.Error.WriteLine(e);return 1;}
 }
}
