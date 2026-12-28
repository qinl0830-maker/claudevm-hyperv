using System;
using System.Drawing;
using System.Drawing.Imaging;
using System.Linq;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Threading;
using System.Windows.Forms;

namespace ClaudeVM {
    // Runs the real question window with its real Main, on a desktop of its own that nobody sees, and presses its buttons.
    // Arguments: tick or leave, yes or no, and a picture file if one is wanted.
    static class AskFixture {
        [StructLayout(LayoutKind.Sequential,CharSet=CharSet.Unicode)]
        struct Start {public int cb;public string a,desktop,title;public int x,y,w,h,cx,cy,fill,flags;public short show,b;public IntPtr c,input,output,error;}
        [StructLayout(LayoutKind.Sequential)] struct Info {public IntPtr process,thread;public int pid,tid;}
        [DllImport("user32.dll",CharSet=CharSet.Unicode,SetLastError=true)]
        static extern IntPtr CreateDesktop(string name,IntPtr device,IntPtr mode,int flags,uint access,IntPtr security);
        [DllImport("kernel32.dll",CharSet=CharSet.Unicode,SetLastError=true)]
        static extern bool CreateProcess(string app,System.Text.StringBuilder line,IntPtr a,IntPtr b,bool inherit,int flags,IntPtr env,string folder,ref Start start,out Info info);
        [DllImport("kernel32.dll")] static extern IntPtr GetStdHandle(int which);
        [DllImport("kernel32.dll")] static extern int WaitForSingleObject(IntPtr handle,int time);
        [DllImport("kernel32.dll")] static extern bool GetExitCodeProcess(IntPtr handle,out int code);

        // The same program once more, on the new desktop. Input and output are passed on.
        static int Hidden(string[] args) {
            string name="cvm-test-"+Guid.NewGuid().ToString("N");
            if(CreateDesktop(name,IntPtr.Zero,IntPtr.Zero,0,0x10000000,IntPtr.Zero)==IntPtr.Zero){Console.Error.WriteLine("desktop "+Marshal.GetLastWin32Error());return 8;}
            var start=new Start{desktop=name,flags=0x100,input=GetStdHandle(-10),output=GetStdHandle(-11),error=GetStdHandle(-12)};
            start.cb=Marshal.SizeOf(start);
            Info info;int code;
            var line=new System.Text.StringBuilder("ask inside "+String.Join(" ",args.Select(a=>"\""+a+"\"")));
            if(!CreateProcess(Application.ExecutablePath,line,IntPtr.Zero,IntPtr.Zero,true,0,IntPtr.Zero,null,ref start,out info)){Console.Error.WriteLine("start "+Marshal.GetLastWin32Error());return 8;}
            WaitForSingleObject(info.process,25000);GetExitCodeProcess(info.process,out code);
            return code;
        }

        static int Main(string[] args) {
            if(args[0]!="inside")return Hidden(args);
            args=args.Skip(1).ToArray();
            int result=9;
            var thread=new Thread(()=>{
                bool pressed=false;
                Application.Idle+=delegate{
                    var window=Application.OpenForms.OfType<Review>().FirstOrDefault();
                    if(window==null||pressed)return;
                    var buttons=Inside(window).OfType<Button>().ToArray();
                    var box=Inside(window).OfType<CheckBox>().Single();
                    var yes=buttons.Single(b=>b!=window.CancelButton);
                    if(!yes.Enabled)return;
                    pressed=true;
                    foreach(var text in Inside(window).Where(c=>c.Visible&&c.Text!=""&&(c is Label||c is ButtonBase))){
                        int inner=text.Width-(text is CheckBox?18:text is Button?8:0);
                        var need=TextRenderer.MeasureText(text.Text,text.Font,new Size(inner,0),TextFormatFlags.WordBreak);
                        var at=window.RectangleToClient(text.RectangleToScreen(text.ClientRectangle));
                        if(need.Height>text.Height+2||need.Width>inner+4||!window.ClientRectangle.Contains(at)){Console.Error.WriteLine("cut off: "+text.Text+" "+need+" in "+text.Size+" at "+at);Environment.Exit(6);}
                    }
                    if(args[0]=="tick"){if(!box.Visible){Environment.Exit(7);}box.Checked=true;}
                    if(args.Length>2)using(var picture=new Bitmap(window.Width,window.Height)){
                        window.DrawToBitmap(picture,new Rectangle(Point.Empty,window.Size));picture.Save(args[2],ImageFormat.Png);
                    }
                    if(args[1]=="yes")yes.PerformClick();else ((Button)window.CancelButton).PerformClick();
                };
                result=(int)typeof(Review).GetMethod("Main",BindingFlags.Static|BindingFlags.NonPublic).Invoke(null,new object[]{new string[0]});
            });
            thread.SetApartmentState(ApartmentState.STA);thread.Start();thread.Join();
            return result;
        }
        static System.Collections.Generic.IEnumerable<Control> Inside(Control c) {
            yield return c;
            foreach(Control x in c.Controls)foreach(var y in Inside(x))yield return y;
        }
    }
}
