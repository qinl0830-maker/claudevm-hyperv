using System;
using System.IO;
using System.Text;
using System.Reflection;
using System.Web.Script.Serialization;
using System.Windows;
using System.Windows.Controls;
using System.Collections.Generic;
using System.Linq;
using System.Windows.Media;

class ReviewCheck {
  static IEnumerable<T> Desc<T>(DependencyObject d) where T:DependencyObject {
    if (d is T)yield return (T)d;
    for(int i=0;i<VisualTreeHelper.GetChildrenCount(d);i++)
      foreach(var child in Desc<T>(VisualTreeHelper.GetChild(d,i)))yield return child;
  }
  [STAThread] static int Main(string[] args){
    const BindingFlags Access=BindingFlags.Instance|BindingFlags.NonPublic;
    var type=Assembly.LoadFrom(args[0]).GetType("ClaudeVM.BatchWindow");
    var model=new JavaScriptSerializer().Deserialize(File.ReadAllText(args[1]),type.GetNestedType("View"));
    var controller=Activator.CreateInstance(type,Access,null,new object[]{model},null);
    var window=(Window)type.GetField("win",Access).GetValue(controller);
    var files=(StackPanel)window.FindName("Files");
    Action layout=()=>{files.Measure(new Size(915,1000));files.Arrange(new Rect(0,0,915,1000));files.UpdateLayout();};
    layout();
    var toggle=Desc<Button>(files).Single(b=>Object.Equals(b.Content,"查看差异"));
    var send=(Button)window.FindName("Submit");
    if(send.IsEnabled||files.DesiredSize.Height>118||((Button)window.FindName("SelectAll")).Visibility!=Visibility.Collapsed)return 9;
    var compact=files.DesiredSize.Height;
    Action expand=()=>{toggle.RaiseEvent(new RoutedEventArgs(Button.ClickEvent));layout();};
    expand();
    if(!Object.Equals(toggle.Content,"收起差异")||files.DesiredSize.Height<=compact||send.IsEnabled)return 10;
    var labels=String.Join(" | ",Desc<TextBlock>(files).Select(t=>new System.Windows.Documents.TextRange(t.ContentStart,t.ContentEnd).Text));
    if(!labels.Contains("14:00") || !labels.Contains("15:30") || !labels.Contains("第 4 段")){Console.WriteLine("FAIL missing changes");return 3;}
    var boxes=Desc<CheckBox>(files).ToArray();
    if(boxes.Length!=3||boxes.Any(b=>b.IsChecked!=false)||send.IsEnabled)return 4;
    boxes[1].IsChecked=true;
    if(boxes[0].IsChecked!=null||!send.IsEnabled)return 5;
    boxes[0].IsChecked=true;
    if(boxes.Any(b=>b.IsChecked!=true))return 6;
    boxes[0].IsChecked=false;
    if(boxes.Any(b=>b.IsChecked!=false)||send.IsEnabled)return 7;
    boxes[2].IsChecked=true;
    expand();
    if(files.DesiredSize.Height!=compact||boxes[0].IsChecked!=null||!send.IsEnabled)return 11;
    expand();
    if(boxes[1].IsChecked!=false||boxes[2].IsChecked!=true)return 12;
    if(args.Length==3 && args[2]=="--render-selection"){
        type.GetMethod("Render",Access).Invoke(controller,new object[]{900});
        return 0;
    }
    send.RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
    var request=(string)type.GetField("result",Access).GetValue(controller);
    if(request==null || !request.Contains("\"parts\":{\"0\":[1]}")||
        !request.Contains("\"selected\":[0]")||!request.Contains("\"action\":\"apply\""))return 8;
    Console.WriteLine("PASS per-paragraph selection, file toggles and local approval payload");return 0;
  }
}
