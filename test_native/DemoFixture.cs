using System;
using System.Collections.Generic;
using System.IO;
using System.Reflection;
using System.Text;
using System.Web.Script.Serialization;
using System.Windows;
using System.Windows.Controls;

static class SelectSample {
    const BindingFlags Access=BindingFlags.Instance|BindingFlags.NonPublic;
    [STAThread] static int Main(string[] args) {
        var type=Assembly.LoadFrom(args[0]).GetType("ClaudeVM.BatchWindow");
        var js=new JavaScriptSerializer();
        string input=new StreamReader(Console.OpenStandardInput(), Encoding.UTF8).ReadToEnd();
        var view=js.Deserialize(input,type.GetNestedType("View"));
        object controller=Activator.CreateInstance(type,Access,null,new object[]{view},null);
        var check=(List<CheckBox>)type.GetField("choices",Access).GetValue(controller);
        var go=(Button)type.GetField("submit",Access).GetValue(controller);
        if(go.IsEnabled || check.Count!=3 || check.Exists(c=>c.IsChecked!=false))return 4;
        var win=(Window)type.GetField("win",Access).GetValue(controller);
        var all=(Button)win.FindName("SelectAll");
        if(all.Visibility!=Visibility.Visible)return 7;
        all.RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
        if(!go.IsEnabled || check.Exists(c=>c.IsChecked!=true) || type.GetField("result",Access).GetValue(controller)!=null)return 8;
        all.RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
        if(go.IsEnabled || check.Exists(c=>c.IsChecked!=false))return 9;
        var warning=js.Deserialize(input,type.GetNestedType("View"));
        var batch=warning.GetType().GetProperty("current").GetValue(warning,null);
        var first=((Array)batch.GetType().GetProperty("files").GetValue(batch,null)).GetValue(0);
        first.GetType().GetProperty("missing").SetValue(first,"表格 1 个",null);
        var flagged=Activator.CreateInstance(type,Access,null,new object[]{warning},null);
        var flaggedWindow=(Window)type.GetField("win",Access).GetValue(flagged);
        if(((Button)flaggedWindow.FindName("SelectAll")).Visibility!=Visibility.Collapsed)return 10;
        foreach(var box in check) {
            var top=box.Content as DockPanel;
            if(top==null || top.Children.Count!=3 || !(((TextBlock)top.Children[2]).Text.Contains(".")))return 6;
        }
        foreach(int i in new[]{2,0}){
            var peer=new System.Windows.Automation.Peers.CheckBoxAutomationPeer(check[i]);
            var toggle=peer.GetPattern(System.Windows.Automation.Peers.PatternInterface.Toggle);
            ((System.Windows.Automation.Provider.IToggleProvider)toggle).Toggle();
        }
        if(!go.IsEnabled || !go.Content.ToString().Contains("2"))return 5;
        go.RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
        byte[] result=Encoding.UTF8.GetBytes((string)type.GetField("result",Access).GetValue(controller));
        using(var stream=Console.OpenStandardOutput())stream.Write(result,0,result.Length);
        return 0;
    }
}
