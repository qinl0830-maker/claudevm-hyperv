using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Security.Principal;
using System.Text;
using System.Text.RegularExpressions;
using System.Windows.Forms;

namespace ClaudeVM {
    internal sealed class Review : Form {
        readonly Button approve = new Button();
        readonly Button reject = new Button();
        readonly Label countdown = new Label();
        readonly CheckBox standing = new CheckBox();
        readonly Label about = new Label();
        readonly Timer timer = new Timer { Interval = 200 };
        readonly Stopwatch elapsed = new Stopwatch();
        const int Deadline = 120;

        internal bool Standing {get{return standing.Checked;}}

        internal Review(string title, string detail, string diff, string offer) {
            Text = "ClaudeVM · 本机操作确认";
            Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath);
            StartPosition = FormStartPosition.CenterScreen;
            Font = new Font("Microsoft YaHei UI", 10);
            AutoScaleMode = AutoScaleMode.Dpi;
            BackColor = Color.FromArgb(250,249,246);
            ForeColor = Color.FromArgb(40,39,36);
            MinimumSize = new Size(590,430);
            ClientSize = new Size(860,610);

            var panel = new TableLayoutPanel {
                Dock=DockStyle.Fill, Padding=new Padding(18), ColumnCount=1, RowCount=6
            };
            panel.ColumnStyles.Add(new ColumnStyle(SizeType.Percent,100));
            for(int i=0;i<3;i++) panel.RowStyles.Add(new RowStyle(SizeType.AutoSize));
            panel.RowStyles.Add(new RowStyle(SizeType.Percent,100));
            panel.RowStyles.Add(new RowStyle(SizeType.AutoSize));
            panel.RowStyles.Add(new RowStyle(SizeType.Absolute,58));
            var heading = new Label { Text=title, Font=new Font(Font.FontFamily,15,FontStyle.Bold),
                                      AutoSize=true, UseMnemonic=false };
            var notice = new Label { Text=detail, AutoSize=true, Dock=DockStyle.Fill,
                                     Margin=new Padding(3,10,3,8), UseMnemonic=false };
            var caption = new Label { Text=title=="在 Windows 本机运行" ? "请检查工作目录和完整命令" : title.StartsWith("允许 Claude 打开") ? "内容预览" : title.StartsWith("允许 Claude 在这个项目")||title.StartsWith("允许 Claude 修改") ? "允许后会怎样" : "相对安装基线的变更", AutoSize=true, Margin=new Padding(3,4,3,6) };
            var body = new TextBox {
                ReadOnly=true, WordWrap=false, Multiline=true, Dock=DockStyle.Fill,
                ScrollBars=ScrollBars.Both, BackColor=Color.White, Font=title.StartsWith("允许 Claude 在这个项目")||title.StartsWith("允许 Claude 修改")?new Font("Microsoft YaHei UI",10):new Font("Consolas",10)
            };
            // Display code literally, including nonprinting direction and control characters.
            string text=Regex.Replace(diff.Replace("\r\n","\n"),@"[\x00-\x08\x0B-\x1F\x7F\u061C\u200E\u200F\u202A-\u202E\u2066-\u2069]",
                m=>"\\u"+((int)m.Value[0]).ToString("X4")).Replace("\n","\r\n");
            body.Text=text;
            if(body.Text!=text)throw new InvalidDataException();
            body.Select(0,0);
            var actions = new TableLayoutPanel { Dock=DockStyle.Fill, ColumnCount=3, RowCount=1, Margin=new Padding(0,10,0,0) };
            actions.ColumnStyles.Add(new ColumnStyle(SizeType.Percent,100));
            actions.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute,105));
            actions.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute,offer==null?155:200));
            countdown.Dock=DockStyle.Fill;
            countdown.TextAlign=ContentAlignment.MiddleLeft;
            reject.Text="拒绝"; reject.DialogResult=DialogResult.Cancel;
            bool file=title.StartsWith("允许 Claude 打开"),work=title.StartsWith("允许 Claude 在这个项目"),folder=title.StartsWith("允许 Claude 修改");
            string once=folder?"允许并记住":work?"允许这个项目":file?"只允许这一个文件":"仅批准本次操作",more=folder?"允许，也可以自主工作":work?"允许，新项目也一样":file?"允许，并记住这类文档":"批准，2 小时内不再问";
            approve.Text=once; approve.Enabled=false;
            approve.BackColor=Color.FromArgb(163,67,40); approve.ForeColor=Color.White;
            approve.FlatStyle=FlatStyle.Flat;
            reject.Dock=approve.Dock=DockStyle.Fill;
            approve.Click+=delegate{
                if(approve.Enabled && elapsed.IsRunning && elapsed.Elapsed.TotalSeconds<Deadline)
                    DialogResult=DialogResult.OK;
            };
            // The first line is the box, the rest explains it.
            string[] offered=(offer??"").Split(new[]{'\n'},2);
            standing.Text=offered[0];standing.UseMnemonic=false;standing.AutoSize=true;standing.Margin=new Padding(3,0,3,0);
            about.Text=offered.Length>1?offered[1]:"";about.UseMnemonic=false;about.AutoSize=true;about.Margin=new Padding(19,3,3,0);about.ForeColor=Color.FromArgb(105,102,95);
            var choice=new FlowLayoutPanel{AutoSize=true,AutoSizeMode=AutoSizeMode.GrowAndShrink,FlowDirection=FlowDirection.TopDown,WrapContents=false,Margin=new Padding(0,12,0,0),Visible=offer!=null};
            choice.Controls.Add(standing);choice.Controls.Add(about);
            standing.CheckedChanged+=delegate{approve.Text=standing.Checked?more:once;};
            Action wrap=delegate{about.MaximumSize=new Size(Math.Max(200,panel.ClientSize.Width-panel.Padding.Horizontal-26),0);};
            panel.SizeChanged+=delegate{wrap();};wrap();
            actions.Controls.Add(countdown,0,0); actions.Controls.Add(reject,1,0); actions.Controls.Add(approve,2,0);
            panel.Controls.Add(heading,0,0); panel.Controls.Add(notice,0,1);
            panel.Controls.Add(caption,0,2); panel.Controls.Add(body,0,3); panel.Controls.Add(choice,0,4); panel.Controls.Add(actions,0,5);
            Controls.Add(panel);
            CancelButton=reject; AcceptButton=reject;
            Shown+=delegate{reject.Focus(); elapsed.Start(); UpdateDeadline(0); timer.Start();};
            timer.Tick+=delegate{UpdateDeadline(elapsed.Elapsed.TotalSeconds);};
            FormClosed+=delegate{timer.Stop(); timer.Dispose(); elapsed.Stop();};
        }

        void UpdateDeadline(double seconds) {
            if(seconds>=Deadline){DialogResult=DialogResult.Cancel;return;}
            approve.Enabled=seconds>=1.8;
            countdown.Text="未确认将在 "+(Deadline-(int)seconds)+" 秒后自动取消";
        }

        static string ReadField(StreamReader input) {
            string encoded=input.ReadLine();
            if(String.IsNullOrEmpty(encoded)||encoded.Length>8*1024*1024)throw new InvalidDataException();
            return new UTF8Encoding(false,true).GetString(Convert.FromBase64String(encoded));
        }

        [STAThread] static int Main(string[] args) {
            try {
                if(args.Length!=0||!Environment.UserInteractive||
                    new WindowsPrincipal(WindowsIdentity.GetCurrent()).IsInRole(WindowsBuiltInRole.Administrator))return 2;
                using(var input=new StreamReader(Console.OpenStandardInput(),Encoding.ASCII)){
                    var challenge=input.ReadLine();
                    if(challenge==null||!Regex.IsMatch(challenge,@"\A[0-9a-f]{48}\z"))return 2;
                    string title=ReadField(input), detail=ReadField(input), diff=ReadField(input);
                    string offer=null, last=input.ReadLine();
                    if(last!=null){
                        if(last.Length==0||last.Length>4096)return 2;
                        offer=new UTF8Encoding(false,true).GetString(Convert.FromBase64String(last));
                    }
                    if(input.Read()!=-1)return 2;
                    Application.EnableVisualStyles();
                    Application.SetCompatibleTextRenderingDefault(false);
                    bool always;
                    using(var dialog=new Review(title,detail,diff,offer)){
                        if(dialog.ShowDialog()!=DialogResult.OK)return 1;
                        always=offer!=null&&dialog.Standing;
                    }
                    byte[] answer=Encoding.ASCII.GetBytes(challenge+(always?"+":""));
                    using(var output=Console.OpenStandardOutput())output.Write(answer,0,answer.Length);
                    return 0;
                }
            } catch {return 2;}
        }
    }
}
