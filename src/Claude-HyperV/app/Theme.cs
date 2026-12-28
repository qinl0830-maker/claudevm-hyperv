using System;
using System.Windows;
using System.Windows.Markup;
using System.Windows.Media;

namespace ClaudeVM {
 // The look of the management program stands once, in Desktop.xaml. Its smaller windows take it from there.
 internal static class Theme {
  [ThreadStatic] static ResourceDictionary look; // every thread with windows has its own
  internal static void Dress(Window window){
   if(look==null)using(var page=typeof(Theme).Assembly.GetManifestResourceStream("Desktop.xaml")){
    var home=(Window)XamlReader.Load(page);look=home.Resources;
    home.Resources=new ResourceDictionary();home.Close(); // never shown, and it must not count as an open window
   }
   window.Resources=look;window.Background=Paint(250,249,245);window.Foreground=Paint(40,39,36);
  }
  static Brush Paint(byte r,byte g,byte b){return new SolidColorBrush(Color.FromRgb(r,g,b));}
  internal static Style Main{get{return (Style)look["Main"];}}
 }
}
