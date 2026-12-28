using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Security.Principal;
using System.Text;
using System.Text.RegularExpressions;
using System.Web.Script.Serialization;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Documents;
using System.Windows.Markup;
using System.Windows.Media;
using System.Windows.Media.Imaging;

namespace ClaudeVM {
    internal sealed class BatchWindow {
        public sealed class Change {
            public string position {get;set;} public int count {get;set;}
            public string before {get;set;} public string after {get;set;}
        }
        public sealed class Row {
            public Change[] changes {get;set;} public int occurrences {get;set;}
            public string match {get;set;} public string replacement {get;set;}
            public string path {get;set;} public string position {get;set;}
            public string state {get;set;} public string before {get;set;} public string after {get;set;}
            public string reason {get;set;} public bool whole {get;set;}
            public string missing {get;set;} public string note {get;set;}
            public string proposed {get;set;} public string blob {get;set;} public string file {get;set;}
        }
        public sealed class Batch {
            public string batch_id {get;set;} public int revision {get;set;}
            public string project {get;set;} public string created {get;set;}
            public string state {get;set;} public string notice {get;set;}
            public Row[] files {get;set;}
        }
        public sealed class View {
            public string challenge {get;set;} public Batch current {get;set;}
            public Batch[] history {get;set;} public bool demo {get;set;}
        }
        static readonly JavaScriptSerializer Json = new JavaScriptSerializer {MaxJsonLength=4194304};
        static readonly Regex Unprintable = new Regex(@"[\x00-\x08\x0B-\x1F\x7F\u061C\u200B-\u200F\u202A-\u202E\u2060-\u206F\uFEFF]");
        readonly Window win;
        readonly View view;
        readonly List<CheckBox> choices = new List<CheckBox>();
        readonly Parts groups = new Parts();
        readonly Button submit;
        readonly TextBlock count;
        string result;
        string action;

        T Find<T>(string name) where T:FrameworkElement { return (T)win.FindName(name); }
        static Brush Paint(string hex) {return (Brush)new BrushConverter().ConvertFromString(hex);}
        static string Literal(string s) {
            return Unprintable.Replace((s??"").Replace("\r\n","\n"),m=>"\\u"+((int)m.Value[0]).ToString("X4"));
        }
        static string Label(string state) {
            switch(state) {
                case "ready": return "待确认";
                case "applied": case "written": return "已保存";
                case "restored": return "已还原";
                case "cancelled": return "已放弃";
                case "excluded": return "未选择";
                case "skipped": return "已跳过";
                case "manual": return "需核对";
                case "failed": return "保存失败";
                default: return "操作中断";
            }
        }
        static TextBlock Text(string caption,int size,string ink) {
            return new TextBlock{ Text=Literal(caption), FontSize=size, Foreground=Paint(ink),
                VerticalAlignment=VerticalAlignment.Center, TextWrapping=TextWrapping.Wrap };
        }
        static Border Pane(string original, string proposal, bool after, string find=null, string replacement=null) {
            string old=Literal(original), next=Literal(proposal), s=after?next:old;
            int i=0,j=0;
            while(i<old.Length && i<next.Length && old[i]==next[i])i++;
            while(j<old.Length-i && j<next.Length-i && old[old.Length-j-1]==next[next.Length-j-1])j++;
            // Do not highlight just "4:0" in "14:00". Keep changed numeric runs together.
            while(i>0 && Char.IsDigit(s[i-1]))i--;
            while(j>0 && Char.IsDigit(s[s.Length-j]))j--;
            if(i>0 && Char.IsHighSurrogate(s[i-1]))i--;
            if(j>0 && Char.IsLowSurrogate(s[s.Length-j]))j--;
            var line=Text("",15,"#312F2B");
            Action<string> emphasize=segment=>line.Inlines.Add(new Run(segment.Length==0&&s.Length==0?"（空）":segment){
                Foreground=Paint(after?"#963C21":"#514C47"),Background=Paint(after?"#F4DCCB":"#E6E3DD"),
                FontWeight=FontWeights.SemiBold});
            if(!String.IsNullOrEmpty(find) && original.Replace(find,replacement)==proposal) {
                int start=0,where;
                while((where=original.IndexOf(find,start,StringComparison.Ordinal))>=0) {
                    line.Inlines.Add(new Run(Literal(original.Substring(start,where-start))));
                    emphasize(Literal(after?replacement:find));start=where+find.Length;
                }
                line.Inlines.Add(new Run(Literal(original.Substring(start))));
            } else {
                line.Inlines.Add(new Run(s.Substring(0,i)));
                emphasize(s.Substring(i,s.Length-i-j));
                line.Inlines.Add(new Run(s.Substring(s.Length-j)));
            }
            var contents=new StackPanel();
            var label=Text(after?"建议内容":"原始内容",12,after?"#905038":"#746E67");
            label.Margin=new Thickness(0,0,0,5);
            contents.Children.Add(label);
            contents.Children.Add(line);
            return new Border{Child=contents,Padding=new Thickness(13,9,13,11),CornerRadius=new CornerRadius(6),
                Margin=after?new Thickness(4,0,0,0):new Thickness(0,0,4,0),
                Background=Paint(after?"#FBF5EE":"#F6F5F3")};
        }
        // Per-fragment choices never reach the project bridge. The owner process verifies
        // the selected positions against the reviewed source version before writing.
        internal sealed class Parts {
            readonly Dictionary<int,CheckBox[]> boxes=new Dictionary<int,CheckBox[]>();
            public void Clear(){boxes.Clear();}
            public Dictionary<string,int[]> Pick(){
                var output=new Dictionary<string,int[]>();
                foreach(var item in boxes){
                    var pick=item.Value.Select((b,i)=>new{b,i}).Where(z=>z.b.IsChecked==true).Select(z=>z.i).ToArray();
                    if(pick.Length>0 && pick.Length<item.Value.Length)output[item.Key.ToString(System.Globalization.CultureInfo.InvariantCulture)]=pick;
                }
                return output;
            }
            public int Hits(int index,Row row){
                CheckBox[] list;
                if(!boxes.TryGetValue(index,out list))return Math.Max(1,row.occurrences);
                return list.Select((b,i)=>b.IsChecked==true?row.changes[i].count:0).Sum();
            }
            public void Bind(CheckBox file,List<CheckBox> children,Action changed){
                bool syncing=false;
                if(children.Count>0)boxes[(int)file.Tag]=children.ToArray();
                RoutedEventHandler all=delegate{
                    if(syncing)return;
                    syncing=true;
                    try{foreach(var part in children)part.IsChecked=file.IsChecked==true;}
                    finally{syncing=false;}
                    changed();
                };
                file.Checked+=all;file.Unchecked+=all;
                RoutedEventHandler some=delegate{
                    if(syncing)return;
                    int n=children.Count(x=>x.IsChecked==true);
                    syncing=true;
                    try{file.IsChecked=n==0?false:n==children.Count?true:(bool?)null;}
                    finally{syncing=false;}
                    changed();
                };
                foreach(var part in children){part.Checked+=some;part.Unchecked+=some;}
            }
        }
        public static void Details(StackPanel card, Row row,Parts groups=null,CheckBox file=null,Action changed=null) {
            var children=new List<CheckBox>();
            var changes=row.changes;
            if(changes==null && row.before!=null)changes=new[]{new Change{before=row.before,after=row.after}};
            if(changes==null)changes=new Change[0];
            foreach(var part in changes){
                if(!String.IsNullOrEmpty(part.position)){
                    var refLine=Text(part.position+(part.count>1?"    ·    "+part.count+" 处":""),13,"#665F55");
                    if(file!=null && changes.Length>1 && !row.whole){
                        var partBox=new CheckBox{Content=refLine,VerticalContentAlignment=VerticalAlignment.Center,
                            Padding=new Thickness(9,1,0,1),IsChecked=false,Cursor=System.Windows.Input.Cursors.Hand,
                            Margin=new Thickness(16,10,0,0)};
                        System.Windows.Automation.AutomationProperties.SetName(partBox,"选择 "+refLine.Text);
                        children.Add(partBox);card.Children.Add(partBox);
                    }else{refLine.Margin=new Thickness(0,12,0,0);card.Children.Add(refLine);}
                }
                var diff=new Grid{Margin=new Thickness(0,8,0,0)};
                diff.ColumnDefinitions.Add(new ColumnDefinition());diff.ColumnDefinitions.Add(new ColumnDefinition());
                diff.Children.Add(Pane(part.before,part.after,false,row.match,row.replacement));
                var right=Pane(part.before,part.after,true,row.match,row.replacement);Grid.SetColumn(right,1);
                diff.Children.Add(right);card.Children.Add(diff);
            }
            if(file!=null)groups.Bind(file,children,changed);
        }
        void AddFile(Row row,int index) {
            var card=new StackPanel();
            var top=new DockPanel {LastChildFill=true};
            bool eligible=row.state=="ready" && view.current.state=="ready";
            var edge=Paint(String.IsNullOrEmpty(row.reason)?"#E1DFD9":"#D19479");
            var frame=new Border{Child=card,Padding=new Thickness(16,12,16,14),
                Margin=new Thickness(0,0,0,10),BorderBrush=edge,
                Background=Brushes.White,BorderThickness=new Thickness(1),CornerRadius=new CornerRadius(10)};
            string ext=Path.GetExtension(row.path).ToLowerInvariant();
            string ink=ext==".docx"?"#2C5BA4":ext==".xlsx"?"#78665A":ext==".pptx"?"#AF4A27":"#60566B";
            var mark=new Border {CornerRadius=new CornerRadius(4), Background=Paint(ink), Width=26,Height=26,
                Margin=new Thickness(0,0,12,0),
                Child=new TextBlock{Text=ext==".docx"?"W":ext==".xlsx"?"X":ext==".pptx"?"P":"T",
                FontSize=15,FontWeight=FontWeights.Bold,Foreground=Brushes.White,
                VerticalAlignment=VerticalAlignment.Center,HorizontalAlignment=HorizontalAlignment.Center}};
            top.Children.Add(mark);
            var info=Text((row.position??"")+(eligible?"":"     "+Label(row.state)),13,"#665F55");
            info.Margin=new Thickness(12,0,0,0); DockPanel.SetDock(info,Dock.Right);top.Children.Add(info);
            var prefix=view.current.project+"/";
            var name=Text(row.path.StartsWith(prefix,StringComparison.Ordinal)?row.path.Substring(prefix.Length):row.path,15,"#272722");
            name.ToolTip=Literal(row.path); name.FontWeight=FontWeights.SemiBold;
            top.Children.Add(name);
            var header=new DockPanel();
            card.Children.Add(header);
            var detail=new StackPanel{Visibility=Visibility.Collapsed};
            var toggle=new Button{Content="查看差异",MinHeight=30,FontSize=13,Padding=new Thickness(11,4,11,4),
                Margin=new Thickness(14,0,0,0),Foreground=Paint("#89402B")};
            DockPanel.SetDock(toggle,Dock.Right);
            header.Children.Add(toggle);
            CheckBox check=null;
            if(eligible) {
                // One native checkbox owns the whole header, including its keyboard and focus behavior.
                top.Background=Brushes.Transparent;
                check=new CheckBox{Tag=index,Content=top,IsChecked=false,
                    HorizontalAlignment=HorizontalAlignment.Stretch,HorizontalContentAlignment=HorizontalAlignment.Stretch,
                    VerticalContentAlignment=VerticalAlignment.Center,Padding=new Thickness(13,0,0,0),
                    Margin=new Thickness(1,0,0,0),Cursor=System.Windows.Input.Cursors.Hand};
                System.Windows.Automation.AutomationProperties.SetName(check,"选择 "+Literal(row.path));
                choices.Add(check);header.Children.Add(check);
            } else header.Children.Add(top);
            // Warnings stay visible even when the individual edits are folded.
            if(!String.IsNullOrEmpty(row.reason) && row.state!="excluded"){
                var error=Text(view.current.state=="applied"?row.reason.Replace("请重新预览或取消勾选。","不能覆盖后续修改。"):row.reason,13,"#AB3826");error.Margin=new Thickness(0,8,0,0);
                card.Children.Add(error);
            }
            if(!String.IsNullOrEmpty(row.missing)){
                var lost=Text("新版本比原件少了："+row.missing+"。如果不是你要删的，请不要保存。",13,"#AB3826");lost.Margin=new Thickness(0,8,0,0);
                card.Children.Add(lost);
            }
            if(!String.IsNullOrEmpty(row.note)){
                var note=Text(row.note,13,"#665F55");note.Margin=new Thickness(0,8,0,0);card.Children.Add(note);
            }
            if(row.blob!=null&&row.file!=null){
                var look=new WrapPanel{Margin=new Thickness(0,8,0,0)};
                look.Children.Add(Link("打开原件",delegate{Preview.Open(row.file,row,false);}));
                look.Children.Add(Link("打开新版本",delegate{Preview.Open(row.blob,row,true);}));
                detail.Children.Add(look);
            }
            Details(detail,row,groups,check,delegate{
                frame.BorderBrush=check.IsChecked!=false?Paint("#BA7357"):edge;
                info.Text=check.IsChecked==null?"已选 "+groups.Hits(index,row)+" 处":Literal(row.position);
                UpdateCount();
            });
            if(detail.Children.Count==0)toggle.Visibility=Visibility.Collapsed;
            else {
                card.Children.Add(detail);
                toggle.Click+=delegate{
                    bool open=detail.Visibility!=Visibility.Visible;
                    detail.Visibility=open?Visibility.Visible:Visibility.Collapsed;
                    toggle.Content=open?"收起差异":"查看差异";
                };
            }
            Find<StackPanel>("Files").Children.Add(frame);
        }
        Button Link(string caption,Action open) {
            var link=new Button{Content=caption,FontSize=13,MinHeight=30,Padding=new Thickness(12,4,12,4),Margin=new Thickness(0,0,8,0)};
            link.Click+=delegate{
                try{open();}
                catch(Exception error){MessageBox.Show(win,error is InvalidDataException?error.Message:"没有能打开它的程序，或文件暂时读不到。","ClaudeVM",MessageBoxButton.OK,MessageBoxImage.Information);}
            };
            return link;
        }
        // Looking never touches the project: both versions open as read-only copies in the temporary folder.
        static class Preview {
            static readonly string Root=Path.Combine(Path.GetTempPath(),"ClaudeVM-预览");
            internal static void Clean() {
                try{
                    foreach(string old in Directory.Exists(Root)?Directory.GetDirectories(Root):new string[0]) {
                        if(Directory.GetCreationTimeUtc(old)>DateTime.UtcNow.AddDays(-1))continue;
                        foreach(string file in Directory.GetFiles(old)){File.SetAttributes(file,FileAttributes.Normal);File.Delete(file);}
                        Directory.Delete(old);
                    }
                }catch(IOException){}catch(UnauthorizedAccessException){}
            }
            internal static string Copy(string source,Row row,bool proposed) {
                // Never hand a script to Windows, whatever the record says.
                if(Array.IndexOf(new[]{".docx",".xlsx",".pptx",".pdf",".png",".jpg",".jpeg",".webp",".bmp",".tif",".tiff",".txt",".md"},Path.GetExtension(row.path).ToLowerInvariant())<0)
                    throw new InvalidDataException("这种文件不能从这里打开。");
                byte[] data=File.ReadAllBytes(source);
                if(proposed)using(var sha=System.Security.Cryptography.SHA256.Create())
                    if(BitConverter.ToString(sha.ComputeHash(data)).Replace("-","").ToLowerInvariant()!=row.proposed)throw new InvalidDataException("新版本和记录不一致，请刷新后再看。");
                string folder=Path.Combine(Root,Guid.NewGuid().ToString("N").Substring(0,8));Directory.CreateDirectory(folder);
                string target=Path.Combine(folder,Path.GetFileNameWithoutExtension(row.path)+(proposed?"（新版本）":"（原件）")+Path.GetExtension(row.path));
                File.WriteAllBytes(target,data);File.SetAttributes(target,FileAttributes.ReadOnly);
                return target;
            }
            internal static void Open(string source,Row row,bool proposed) {
                using(System.Diagnostics.Process.Start(new System.Diagnostics.ProcessStartInfo(Copy(source,row,proposed)){UseShellExecute=true})){}
            }
        }
        int[] Selected() {return choices.Where(c=>c.IsChecked!=false).Select(c=>(int)c.Tag).ToArray();}
        void UpdateCount() {
            int n=Selected().Length;
            int hits=Selected().Sum(i=>groups.Hits(i,view.current.files[i]));
            count.Text=n==0?choices.Count+" 份可选":"已选 "+n+" 份 · "+hits+" 处";
            Find<Button>("SelectAll").Content=choices.All(c=>c.IsChecked==true)?"取消全选":"全选";
            submit.Content=n==0?"保存所选":"保存 "+n+" 份"; submit.IsEnabled=n>0;
        }
        void Finish(string verb,string id=null) {
            if(verb!="close")result=Json.Serialize(new{action=verb,batch_id=id,challenge=view.challenge,selected=Selected(),parts=groups.Pick()});
            win.Close();
        }
        BatchWindow(View model) {
            view=model;
            using(var stream=Assembly.GetExecutingAssembly().GetManifestResourceStream("BatchWindow.xaml"))
                win=(Window)XamlReader.Load(stream);
            win.MaxWidth=Math.Max(win.MinWidth,SystemParameters.WorkArea.Width-30);
            win.MaxHeight=Math.Max(win.MinHeight,SystemParameters.WorkArea.Height-24);
            submit=Find<Button>("Submit");count=Find<TextBlock>("Count");
            var chooser=Find<ComboBox>("History");
            var batch=view.current;
            foreach(var entry in view.history) {
                chooser.Items.Add(Literal(entry.project)+"   ·   "+Label(entry.state)+"   "+entry.created.Substring(5,11));
                if(batch!=null && entry.batch_id==batch.batch_id)chooser.SelectedIndex=chooser.Items.Count-1;
            }
            chooser.SelectionChanged+=delegate{if(chooser.SelectedIndex>=0)Finish("select",view.history[chooser.SelectedIndex].batch_id);};
            Find<Button>("Refresh").Click+=delegate{Finish("refresh");};
            var sample=Find<Button>("Sample");
            if(view.demo) {
                sample.Visibility=Visibility.Visible;sample.Click+=delegate{Finish("new_demo");};
                win.Title="ClaudeVM  ·  离线样本审阅";
            }
            Find<Button>("Folder").Click+=delegate{Finish("project");};
            Find<Button>("Backup").Click+=delegate{Finish("backup");};
            var discard=Find<Button>("Discard");
            discard.Click+=delegate{
                if(MessageBox.Show(win,"放弃本批建议并解除文件占用？原件将保持不变。","放弃本批",MessageBoxButton.YesNo,
                    MessageBoxImage.Question,MessageBoxResult.No)==MessageBoxResult.Yes)Finish("cancel");
            };
            submit.Click+=delegate{
                if(action=="apply" && Selected().Length==0)return;
                if((action=="undo"||action=="recover"||action=="redo")&&MessageBox.Show(win,
                   action=="undo"?"把本批成功保存的文件还原到修改前？发现新版本将全部暂停。":
                   action=="redo"?"重新保存刚才撤销的这一批？文件在撤销后又改过时将全部暂停。":"核对每份文件并尝试回到中断前的状态？将跳过不明版本。",
                   "核对原件",MessageBoxButton.YesNo,MessageBoxImage.Question,MessageBoxResult.No)!=MessageBoxResult.Yes)return;
                Finish(action);
            };
            action="close";submit.Content="关闭";
            if(batch==null) {
                chooser.Visibility=discard.Visibility=Find<Button>("Folder").Visibility=Visibility.Collapsed;
                Find<TextBlock>("State").Text="尚无审阅";
                Find<TextBlock>("Notice").Text="Claude 提交待确认的修改建议后，会在这里列出。";
                count.Text="只有你能在本机确认写回。";
                return;
            }
            Find<TextBlock>("State").Text=Label(batch.state);
            Find<TextBlock>("Notice").Text=Literal(batch.notice);
            if(batch.state=="ready" && batch.files.All(r=>String.IsNullOrEmpty(r.reason)) && batch.notice.StartsWith("原件尚未改动"))
                Find<TextBlock>("Notice").Text="原件尚未改动。只保存勾选的内容，遇到新版本会暂停。";
            if(batch.state=="applied"||batch.state=="restored"){
                Find<Border>("Banner").Background=Paint("#EEEAE2");Find<TextBlock>("State").Foreground=Paint("#784D36");
            }
            for(int i=0;i<batch.files.Length;i++)AddFile(batch.files[i],i);
            discard.Visibility=Visibility.Collapsed;
            count.Text="批次 "+batch.batch_id.Substring(0,8)+"    ·    "+batch.created;
            switch(batch.state) {
                case "ready":
                    if(choices.Count>1 && choices.Count==batch.files.Length &&
                       batch.files.All(r=>String.IsNullOrEmpty(r.reason)&&String.IsNullOrEmpty(r.missing))){
                        var all=Find<Button>("SelectAll");
                        all.Visibility=Visibility.Visible;
                        all.Click+=delegate{
                            bool pick=!choices.All(c=>c.IsChecked==true);
                            foreach(var item in choices)item.IsChecked=pick;
                        };
                    }
                    action="apply";UpdateCount();discard.Visibility=Visibility.Visible;break;
                case "applied":
                    action="undo";submit.Content="撤销本批修改";break;
                case "restored":
                    action="redo";submit.Content="重新保存这一批";break;
                case "applying":case "undoing":case "recovering":case "manual":
                    action="recover";submit.Content="核对并恢复";Find<Button>("Backup").Visibility=Visibility.Visible;break;
            }
        }
        void Render(int width) {
            // Dry rendering has no approval channel. Used only with synthetic models in local tests.
            var surface=(FrameworkElement)win.Content;
            win.Content=null;
            surface.Resources=win.Resources;
            surface.DataContext=null;
            surface.Width=width;
            var container=new Border{Child=surface,Background=win.Background};
            TextElement.SetFontFamily(container,win.FontFamily);TextElement.SetFontSize(container,14);
            container.Measure(new Size(width,double.PositiveInfinity));
            var size=new Size(width,Math.Min(width<850?615:720,Math.Max(win.MinHeight,Math.Ceiling(container.DesiredSize.Height))));
            container.Measure(size);container.Arrange(new Rect(size));container.UpdateLayout();
            var bitmap=new RenderTargetBitmap((int)size.Width,(int)size.Height,96,96,PixelFormats.Pbgra32);
            bitmap.Render(container);
            var png=new PngBitmapEncoder();png.Frames.Add(BitmapFrame.Create(bitmap));
            using(var data=new MemoryStream())using(var output=Console.OpenStandardOutput()){png.Save(data);data.WriteTo(output);}
        }
        [STAThread] static int Main(string[] args) {
            try {
                if(new WindowsPrincipal(WindowsIdentity.GetCurrent()).IsInRole(WindowsBuiltInRole.Administrator))return 2;
                View model;
                using(var input=new StreamReader(Console.OpenStandardInput(),new UTF8Encoding(false,true)))
                    model=Json.Deserialize<View>(input.ReadToEnd());
                if(!Regex.IsMatch(model.challenge,@"\A[0-9a-f]{48}\z"))return 2;
                var dialog=new BatchWindow(model);
                if(args.Length==1 && (args[0]=="--small"||args[0]=="--render")) {
                    dialog.Render(args[0]=="--small"?738:984);return 0;
                }
                if(args.Length!=0)return 2;
                Preview.Clean();dialog.win.ShowDialog();
                if(dialog.result!=null) {
                    byte[] bytes=Encoding.UTF8.GetBytes(dialog.result);
                    using(var output=Console.OpenStandardOutput())output.Write(bytes,0,bytes.Length);
                }
                return 0;
            } catch(Exception e) { if(args.Length>0)Console.Error.WriteLine(e);return 2; }
        }
    }
}
