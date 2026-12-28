using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Security.Principal;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading.Tasks;
using System.Web.Script.Serialization;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Documents;
using System.Windows.Input;
using System.Windows.Markup;
using System.Windows.Media;
using System.Windows.Media.Imaging;

namespace ClaudeVM {
 internal sealed class CopyDesk {
    public sealed class Packet {
        public string state {get;set;} public string message {get;set;}
        public string[] samples {get;set;} public string ticket {get;set;}
        public BatchWindow.Row[] files {get;set;} public string directory {get;set;}
        public int count {get;set;}
    }
    static readonly JavaScriptSerializer Json=new JavaScriptSerializer{MaxJsonLength=4194304};
    static readonly StreamReader In=new StreamReader(Console.OpenStandardInput(),new UTF8Encoding(false,true));
    static readonly Stream Out=Console.OpenStandardOutput();
    static readonly Brush Ink=Color("#382E28"),Accent=Color("#9A4125"),Muted=Color("#6C645D");
    static Brush Color(string s){return (Brush)new BrushConverter().ConvertFromString(s);}
    static readonly string[] Allowed={".docx",".xlsx",".pptx",".txt",".md"};
    readonly List<string> sources=new List<string>();
    readonly List<CheckBox> boxes=new List<CheckBox>();
    readonly BatchWindow.Parts groups=new BatchWindow.Parts();
    readonly Window window;
    readonly TextBox oldText,newText;
    readonly Button preview,export,sample;
    readonly string[] samples;
    bool busy,stopped;
    Packet current;
    T Find<T>(string name) where T:FrameworkElement{return (T)window.FindName(name);}
    static TextBlock Text(string caption,int size,Brush color){
        return new TextBlock{Text=caption,FontSize=size,Foreground=color,TextWrapping=TextWrapping.Wrap,
            VerticalAlignment=VerticalAlignment.Center};
    }
    void Status(string text,bool error=false){
        var note=Find<TextBlock>("Status");note.Text=text;note.Foreground=error?Accent:Muted;
    }
    static string Safe(string s){return Regex.Replace(s??"",@"[\x00-\x1F\u061C\u200B-\u200F\u202A-\u202E\u2060-\u206F\uFEFF]","□");}
    static Visibility Show(bool value){return value?Visibility.Visible:Visibility.Collapsed;}
    bool CanPreview(){return sources.Count>0 && !String.IsNullOrWhiteSpace(oldText.Text) &&
        !String.IsNullOrWhiteSpace(newText.Text) && oldText.Text!=newText.Text;}
    int[] Selected(){return boxes.Where(c=>c.IsChecked!=false).Select(c=>(int)c.Tag).ToArray();}
    void Controls(){
        bool enabled=!stopped && !busy;
        preview.IsEnabled=enabled && CanPreview();
        sample.IsEnabled=enabled;
        Find<Button>("Pick").IsEnabled=enabled && sources.Count<12;
        Find<Button>("Reset").IsEnabled=enabled;
        foreach(var name in new[]{"Queue","Results"})Find<FrameworkElement>(name).IsEnabled=enabled;
        oldText.IsReadOnly=newText.IsReadOnly=!enabled;
        bool done=current!=null && current.state=="exported";
        export.Content=done?"打开导出目录":"导出所选副本";
        export.IsEnabled=enabled && current!=null && (done || Selected().Length>0);
    }
    void ResetView(){
        current=null;boxes.Clear();groups.Clear();
        Find<StackPanel>("Cards").Children.Clear();
        Find<DockPanel>("Results").Visibility=Visibility.Collapsed;
        Find<StackPanel>("Start").Visibility=Visibility.Visible;
        sample.Visibility=Show(samples.Length>0 && sources.Count==0);
        Find<TextBlock>("Prompt").Text=sources.Count==0?"一次改好通知、日程和演示稿":"已添加 "+sources.Count+" 份文件";
        Find<TextBlock>("Hint").Text=sources.Count==0?"逐处核对修改，只导出你勾选的文件。":
            (CanPreview()?"点击「预览修改」，核对每一处差异。":"请填写两段不同的文字。查找区分大小写。");
        Status("先预览，再导出。副本保存在程序目录下的「导出文件」。");
        Controls();
    }
    void ListFiles(){
        var queue=Find<StackPanel>("Queue");queue.Children.Clear();
        Find<TextBlock>("Amount").Text=sources.Count+" / 12";
        Find<StackPanel>("Types").Visibility=Show(sources.Count==0);
        Find<Button>("Reset").Visibility=Show(sources.Count!=0);
        foreach(string path in sources){
            var row=new DockPanel{Margin=new Thickness(0,3,0,7),ToolTip=Safe(path)};
            string name=Safe(Path.GetFileName(path));
            var remove=new Button{Content="×",ToolTip="移除 "+name,Width=26,MinHeight=23,Padding=new Thickness(1),
                Background=Brushes.Transparent,BorderBrush=Brushes.Transparent,Foreground=Muted};
            System.Windows.Automation.AutomationProperties.SetName(remove,"移除 "+name);
            remove.Click+=delegate{if(!busy){sources.Remove(path);ListFiles();}};
            DockPanel.SetDock(remove,Dock.Right);row.Children.Add(remove);
            string ext=Path.GetExtension(name).ToLowerInvariant();
            var badge=Text(ext==".docx"?"W":ext==".xlsx"?"X":ext==".pptx"?"P":"T",13,Brushes.White);
            badge.FontWeight=FontWeights.Bold;badge.HorizontalAlignment=HorizontalAlignment.Center;
            var tile=new Border{CornerRadius=new CornerRadius(4),Width=24,Height=24,Child=badge,Margin=new Thickness(0,0,9,0),
                Background=Color(ext==".docx"?"#355993":ext==".pptx"?"#AC4D2C":ext==".xlsx"?"#796659":"#6A5C79")};
            row.Children.Add(tile);
            var label=Text(name,14,Ink);label.TextTrimming=TextTrimming.CharacterEllipsis;label.TextWrapping=TextWrapping.NoWrap;
            row.Children.Add(label);queue.Children.Add(row);
        }
        ResetView();
    }
    void AddFiles(string[] names){
        if(busy||stopped||names==null)return;
        int skipped=0;
        foreach(var path in names){
            try{
                if(sources.Count>=12 || !Regex.IsMatch(path,@"\A[A-Za-z]:[\\/]") ||
                   !Allowed.Contains(Path.GetExtension(path).ToLowerInvariant()) ||
                   sources.Contains(path,StringComparer.OrdinalIgnoreCase)){skipped++;continue;}
                sources.Add(path);
            }catch(ArgumentException){skipped++;}
        }
        ListFiles();
        if(skipped>0)Status("已跳过 "+skipped+" 项。仅接受本机支持的文件，最多 12 份，请勿重复添加。",true);
    }
    void Selection(){
        var picked=Selected();Controls();
        Find<Button>("All").Content=boxes.All(b=>b.IsChecked==true)?"取消全选":"全选";
        Status(picked.Length>0?"已选 "+picked.Length+" 份，共 "+picked.Sum(i=>groups.Hits(i,current.files[i]))+" 处。导出前将复查所选原件。":
            (boxes.Count==0?"没有可导出的内容。请查看各文件的原因。":"勾选整份文件，或单独选择段落、单元格和文本行。"));
    }
    void Results(Packet packet){
        current=packet;
        Find<StackPanel>("Start").Visibility=Visibility.Collapsed;
        Find<DockPanel>("Results").Visibility=Visibility.Visible;
        var panel=Find<StackPanel>("Cards");panel.Children.Clear();boxes.Clear();groups.Clear();
        for(int i=0;i<packet.files.Length;i++){
            var file=packet.files[i];
            var card=new StackPanel{Margin=new Thickness(0,0,0,8)};
            var title=Text(Safe(file.path),15,Ink);title.FontWeight=FontWeights.SemiBold;title.ToolTip=Safe(sources[i]);
            if(file.state=="ready"){
                var box=new CheckBox{Tag=i,IsChecked=false,Cursor=Cursors.Hand,
                    HorizontalContentAlignment=HorizontalAlignment.Stretch,HorizontalAlignment=HorizontalAlignment.Stretch,
                    VerticalContentAlignment=VerticalAlignment.Center,Padding=new Thickness(9,2,0,2)};
                System.Windows.Automation.AutomationProperties.SetName(box,"选择 "+Safe(file.path));
                boxes.Add(box);
                if(file.changes!=null && file.changes.Length==1){
                    var entry=file.changes[0];
                    var header=new DockPanel();
                    var where=Text(Safe(entry.position)+(entry.count>1?"   ·   "+entry.count+" 处":""),12,Muted);
                    where.MaxWidth=204;where.TextTrimming=TextTrimming.CharacterEllipsis;where.TextWrapping=TextWrapping.NoWrap;
                    where.ToolTip=where.Text;where.Margin=new Thickness(9,0,0,0);DockPanel.SetDock(where,Dock.Right);
                    header.Children.Add(where);header.Children.Add(title);box.Content=header;entry.position=null;
                }else box.Content=title;
                card.Children.Add(box);
                BatchWindow.Details(card,file,groups,box,Selection);
            }else{
                card.Children.Add(title);
                var reason=Text(file.reason??"此文件已跳过",13,Accent);reason.Margin=new Thickness(0,6,0,0);
                card.Children.Add(reason);
            }
            panel.Children.Add(new Border{BorderThickness=new Thickness(0,0,0,1),BorderBrush=Color("#E7E3DC"),
                Padding=new Thickness(2,8,0,1),Child=card});
        }
        Find<TextBlock>("Hits").Text="匹配 "+boxes.Count+" 份，"+packet.files.Sum(f=>f.occurrences)+" 处"+
            (boxes.Count==packet.files.Length?"":"    ·    跳过 "+(packet.files.Length-boxes.Count)+" 份");
        Find<Button>("All").Visibility=Show(boxes.Count>0);
        Find<ScrollViewer>("Scroll").ScrollToTop();Selection();
    }
    static Packet Call(object request) {
        byte[] bytes=Encoding.UTF8.GetBytes(Json.Serialize(request)+"\n");
        Out.Write(bytes,0,bytes.Length);Out.Flush();
        return Json.Deserialize<Packet>(In.ReadLine());
    }
    async Task Send(object request,string note){
        if(busy || stopped)return;
        busy=true;Controls();Status(note);
        try{
            var reply=await Task.Run(()=>Call(request));
            switch(reply.state){
                case "preview": Results(reply);break;
                case "exported":
                    current=reply;
                    Find<StackPanel>("Cards").Children.Clear();boxes.Clear();groups.Clear();
                    Find<DockPanel>("Results").Visibility=Visibility.Collapsed;
                    Find<StackPanel>("Start").Visibility=Visibility.Visible;
                    Find<TextBlock>("Prompt").Text="已导出 "+reply.count+" 份副本";
                    Find<TextBlock>("Hint").Text="源文件保持原样。修改内容后可以再次预览。";
                    Status("保存位置  "+Safe(reply.directory));break;
                case "cleared": case "opened":break;
                default:ResetView();Status(reply.message??"操作未完成，请重新预览。",true);break;
            }
        }catch{
            stopped=true;Status("文件进程连接中断。请先检查导出目录，再重新打开工作台。",true);
        }finally{busy=false;Controls();}
    }
    async Task Preview(){
        if(CanPreview())await Send(new{action="preview",paths=sources.ToArray(),old=oldText.Text,@new=newText.Text},"正在核对本地文件…");
    }
    CopyDesk(Packet config){
        samples=config.samples??new string[0];
        using(var input=Assembly.GetExecutingAssembly().GetManifestResourceStream("CopyDesk.xaml"))
            window=(Window)XamlReader.Load(input);
        window.MaxWidth=Math.Max(window.MinWidth,SystemParameters.WorkArea.Width-24);
        window.MaxHeight=Math.Max(window.MinHeight,SystemParameters.WorkArea.Height-16);
        oldText=Find<TextBox>("Old");newText=Find<TextBox>("New");
        preview=Find<Button>("Preview");export=Find<Button>("Export");sample=Find<Button>("Sample");
        oldText.TextChanged+=delegate{ResetView();};newText.TextChanged+=delegate{ResetView();};
        sample.Click+=async delegate{
            if(busy || sources.Count!=0)return;
            AddFiles(samples);oldText.Text="14:00";newText.Text="15:30";await Preview();
        };
        Find<Button>("Pick").Click+=delegate{
            var d=new Microsoft.Win32.OpenFileDialog{Multiselect=true,CheckFileExists=true,RestoreDirectory=true,
                DereferenceLinks=false,Title="添加原文件",Filter="文档和文本|*.docx;*.xlsx;*.pptx;*.txt;*.md"};
            if(d.ShowDialog(window)==true)AddFiles(d.FileNames);
        };
        DragEventHandler over=(s,e)=>{
            if(!e.Data.GetDataPresent(DataFormats.FileDrop,false))return;
            e.Effects=busy?DragDropEffects.None:(e.AllowedEffects&DragDropEffects.Copy);e.Handled=true;
        };
        window.PreviewDragEnter+=over;window.PreviewDragOver+=over;
        window.PreviewDrop+=(s,e)=>{
            if(!e.Data.GetDataPresent(DataFormats.FileDrop,false))return;
            e.Effects=busy?DragDropEffects.None:(e.AllowedEffects&DragDropEffects.Copy);e.Handled=true;
            if(e.Effects==DragDropEffects.Copy){
                try{AddFiles(e.Data.GetData(DataFormats.FileDrop,false) as string[]);}
                catch{Status("无法读取拖入的内容。请用「添加文件」选择本地文件。",true);}
            }
        };
        Find<Button>("Reset").Click+=async delegate{
            sources.Clear();oldText.Clear();newText.Clear();ListFiles();await Send(new{action="clear"},"列表已清空。");
        };
        Find<Button>("All").Click+=delegate{
            bool value=boxes.Any(b=>b.IsChecked!=true);
            foreach(var box in boxes)box.IsChecked=value;
        };
        preview.Click+=async delegate{await Preview();};
        export.Click+=async delegate{
            if(current==null || busy)return;
            if(current.state=="exported")await Send(new{action="open"},"已导出至  "+current.directory);
            else if(Selected().Length>0)await Send(new{action="export",ticket=current.ticket,selected=Selected(),parts=groups.Pick()},"正在核对原件并生成副本…");
        };
        window.Closing+=(s,e)=>{if(busy){e.Cancel=true;Status("处理完成后即可关闭窗口。");}};
        ListFiles();
    }
    void Render(bool compact){
        var root=(FrameworkElement)window.Content;window.Content=null;root.Resources=window.Resources;
        var container=new Border{Child=root,Background=window.Background};
        TextElement.SetFontFamily(container,window.FontFamily);TextElement.SetFontSize(container,14);
        var size=compact?new Size(804,548):new Size(1050,718);
        container.Measure(size);container.Arrange(new Rect(size));container.UpdateLayout();
        var bitmap=new RenderTargetBitmap((int)size.Width,(int)size.Height,96,96,PixelFormats.Pbgra32);
        bitmap.Render(container);var encoder=new PngBitmapEncoder();
        encoder.Frames.Add(BitmapFrame.Create(bitmap));using(var b=new MemoryStream()){encoder.Save(b);b.WriteTo(Out);}
    }
    [STAThread] static int Main(string[] args){
        try{
            if(new WindowsPrincipal(WindowsIdentity.GetCurrent()).IsInRole(WindowsBuiltInRole.Administrator))return 2;
            var config=Json.Deserialize<Packet>(In.ReadLine());
            if(config==null || config.state!="ready")return 3;
            var app=new CopyDesk(config);
            if(args.Length==1 && (args[0]=="--render" || args[0]=="--compact")){
                string line=In.ReadLine();
                if(!String.IsNullOrEmpty(line)){
                    app.AddFiles(app.samples);app.oldText.Text="14:00";app.newText.Text="15:30";
                    app.Results(Json.Deserialize<Packet>(line));
                }
                app.Render(args[0]=="--compact");return 0;
            }
            if(args.Length!=0)return 3;
            app.window.ShowDialog();return 0;
        }catch(Exception e){if(args.Length>0)Console.Error.WriteLine(e);return 2;}
    }
 }
}
