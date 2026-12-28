using System;
using System.Reflection;
using System.Collections.Generic;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Documents;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using System.IO;

internal class RenderHome{
 const BindingFlags B=BindingFlags.Instance|BindingFlags.NonPublic;
 [STAThread] static int Main(string[] args){
  var assembly=Assembly.LoadFile(Path.GetFullPath(args[0]));
  var home=assembly.GetType("ClaudeVM.Home",true);
  var wizard=assembly.GetType("ClaudeVM.Setup.Launcher",true);
  var inspect=wizard.GetMethod("Inspect",BindingFlags.NonPublic|BindingFlags.Static);
  var r=(Dictionary<string,string>)inspect.Invoke(null,new object[]{null});
  foreach(var mode in new[]{"normal","compact","missing"}){
   object view=Activator.CreateInstance(home,true);
   var window=(Window)home.GetMethod("Load",B).Invoke(view,null);
   if(mode=="missing"){
    r["client"]=r["virtualization"]="missing";r["sandbox"]="absent";r["result"]="blocked";
   }
   home.GetMethod("Fill",B).Invoke(view,new object[]{r});
   var advice=((TextBlock)window.FindName("Advice")).Text;
   if(mode=="missing"&&!advice.Contains("补齐"))return 4;
   var primary=(Button)window.FindName("Desk");
   if(!primary.IsEnabled||!((Button)window.FindName("Project")).IsEnabled)return 5;
   var root=(FrameworkElement)window.Content;window.Content=null;root.Resources=window.Resources;
   var container=new Border{Child=root,Background=window.Background};
   TextElement.SetFontFamily(container,window.FontFamily);TextElement.SetFontSize(container,14);
   var size=mode=="compact"?new Size(682,445):new Size(862,595);
   container.Measure(size);container.Arrange(new Rect(size));container.UpdateLayout();
   var bitmap=new RenderTargetBitmap((int)size.Width,(int)size.Height,96,96,PixelFormats.Pbgra32);
   bitmap.Render(container);var encoder=new PngBitmapEncoder();
   encoder.Frames.Add(BitmapFrame.Create(bitmap));
   using(var b=File.Create(args[1]+"-"+mode+".png"))encoder.Save(b);
   Console.WriteLine("PASS "+mode+", scroll remaining: "+((ScrollViewer)root).ScrollableHeight);
  }
  return 0;
 }
}
