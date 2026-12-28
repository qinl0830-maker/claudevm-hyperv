using System;
using System.Reflection;
using System.Linq;
using System.IO;
using System.Drawing;
using System.Threading.Tasks;
using System.Windows.Forms;
using ClaudeVM;
static class TestPanel {
  static void Require(bool x,string message){if(!x)throw new Exception(message);}
  static Control C(Control f,string name){return f.Controls.Find(name,true).Single();}
  [STAThread] static int Main(string[] args){
    Application.EnableVisualStyles();
    int submitted=0;
    using(var tab=new DropPanel(files=>{
        submitted++;
        Require(files.SequenceEqual(args),"selection changed");
        return Task.FromResult("paste-key");
    })){
        var submit=C(tab,"Attach");
        Require(!submit.Enabled,"must start disabled");
        var data=new DataObject(DataFormats.FileDrop,args);
        var ev=new DragEventArgs(data,0,2,3,DragDropEffects.Copy,DragDropEffects.Copy);
        typeof(Form).GetMethod("OnDragDrop",BindingFlags.Instance|BindingFlags.NonPublic).Invoke(tab,new object[]{ev});
        Require(submit.Enabled && submitted==0,"drop must not transmit");
        using(var image=new Bitmap(tab.ClientSize.Width,tab.ClientSize.Height)){
            using(var g=Graphics.FromImage(image))g.Clear(tab.BackColor);
            foreach(Control item in tab.Controls)item.DrawToBitmap(image,item.Bounds);
            image.Save(Path.Combine(Environment.CurrentDirectory,"panel.png"));
        }
        typeof(Button).GetMethod("OnClick",BindingFlags.Instance|BindingFlags.NonPublic).Invoke(submit,new object[]{EventArgs.Empty});
        Require(submitted==1 && !submit.Enabled,"only a single owner-confirmed request is possible");
        Require(C(tab,"Note").Text.Contains("聊天框"),"no upload guarantee");
    }
    Console.WriteLine("PASS explicit drop requires consent, one submission, no unverified upload claim");
    return 0;
  }
}
