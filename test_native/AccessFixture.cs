using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Text;
using System.Threading.Tasks;
using System.Web.Script.Serialization;
using System.Windows;
using System.Windows.Automation;
using System.Windows.Controls;
using System.Windows.Controls.Primitives;
using System.Windows.Media;

namespace ClaudeVM {
 // Presses the buttons of the window "授权与工具" off screen and writes down what it shows after each step.
 // Arguments: a new text file, then steps. "#Name" opens a page, "+text" starts a quiet refresh right before the click.
 static class AccessFixture {
  const BindingFlags All=BindingFlags.Instance|BindingFlags.Static|BindingFlags.NonPublic|BindingFlags.Public;
  static IEnumerable<DependencyObject> Inside(DependencyObject o){
   yield return o;
   for(int i=0;i<VisualTreeHelper.GetChildrenCount(o);i++)foreach(var x in Inside(VisualTreeHelper.GetChild(o,i)))yield return x;
  }
  [STAThread] static int Main(string[] args){
   var type=typeof(AccessDesk);
   var input=(StreamReader)type.GetField("In",All).GetValue(null);
   var first=new JavaScriptSerializer{MaxJsonLength=8388608}.Deserialize(input.ReadLine(),typeof(AccessDesk.Packet));
   var app=type.GetConstructors(All).Single(c=>!c.IsStatic).Invoke(new[]{first});
   var window=(Window)type.GetField("window",All).GetValue(app);
   var busy=type.GetField("busy",All);var send=type.GetMethod("Send",All);
   window.ShowActivated=false;window.ShowInTaskbar=false;window.WindowStartupLocation=WindowStartupLocation.Manual;window.Left=window.Top=-30000;
   window.Loaded+=async delegate{
    using(var log=new StreamWriter(args[0],false,new UTF8Encoding(false)))
    try{
     foreach(string step in args.Skip(1)){
      if(step[0]=='#')((RadioButton)window.FindName(step.Substring(1))).IsChecked=true;
      else{
       string name=step.TrimStart('+');
       var button=Inside(window).OfType<Button>().First(b=>AutomationProperties.GetName(b).Trim()==name||name==(string)b.Content);
       if(step[0]=='+'){var quiet=(Task)send.Invoke(app,new object[]{new{action="view"},null});}
       if(!button.IsEnabled)throw new InvalidOperationException("greyed out");
       button.RaiseEvent(new RoutedEventArgs(ButtonBase.ClickEvent));
      }
      int still=0;
      while(still<4){await Task.Delay(50);still=(bool)busy.GetValue(app)?0:still+1;}
      log.WriteLine("== "+step);
      foreach(var t in Inside(window).OfType<TextBlock>())log.WriteLine(t.Text);
     }
    }catch(Exception e){log.WriteLine("FAILED "+e);}
    window.Close();
   };
   window.ShowDialog();return 0;
  }
 }
}
