using System;
using System.Collections.Generic;
using System.Drawing;
using System.IO;
using System.Linq;
using System.Threading.Tasks;
using System.Windows.Forms;

namespace ClaudeVM {
 // Explains in plain words why a selection cannot be attached, before anything is read or sent.
 internal static class Attachments {
  internal const int Most=10;
  internal const long Limit=32L*1024*1024;
  // The same list as BLOCKED_EXT in paste_host.py. A test keeps them equal.
  internal static readonly HashSet<string> Blocked=new HashSet<string>((
   "exe com scr msi msp msix appx appxbundle msixbundle dll sys drv cpl ocx pif lnk url scf library-ms search-ms settingcontent-ms "+
   "bat cmd ps1 ps1xml psm1 psd1 vbs vbe wsf wsh hta jse reg chm desktop service command app sh bash zsh run bin deb rpm pkg dmg iso vhd vhdx avhdx "+
   "pem key p12 pfx jks keystore kdbx dpapi token env ovpn wireguard rdp ssh gpg pgp cer crt ppk der wallet sqlite sqlite3 db docm xlsm pptm").Split(' '),
   StringComparer.OrdinalIgnoreCase);
  // The same as TELLING and CODE_EXT in paste_host.py. A test keeps them equal, too.
  internal static readonly System.Text.RegularExpressions.Regex Telling=new System.Text.RegularExpressions.Regex("(password|credential|private.key|secret|access.token|id_rsa|id_ed25519|密钥|密码|凭据|私钥|助记词)",
   System.Text.RegularExpressions.RegexOptions.IgnoreCase|System.Text.RegularExpressions.RegexOptions.CultureInvariant);
  static readonly HashSet<string> Code=new HashSet<string>("py js mjs ts jsx tsx cs java cpp c h hpp rs go kt swift m lua php rb r vue html htm css scss sql xaml ipynb".Split(' '),StringComparer.OrdinalIgnoreCase);
  static string Quote(string name){return "「"+(name.Length>30?name.Substring(0,20)+"…"+name.Substring(name.Length-8):name)+"」";}
  internal static string Size(long bytes){return bytes<1048576?Math.Max(1,bytes/1024)+" KB":(bytes/1048576.0).ToString("0.0")+" MB";}
  // An empty answer means the selection can be attached.
  internal static string Problem(IList<string> paths,out long total){
   total=2;
   if(paths==null||paths.Count==0)return "没有读到文件，请从文件夹窗口里重新选择。";
   if(paths.Count>Most)return "一次最多添加 "+Most+" 个文件。请分几次添加，或放进已授权的项目文件夹，让 Claude 直接处理。";
   var names=new HashSet<string>(StringComparer.OrdinalIgnoreCase);
   foreach(string path in paths){
    string name="";
    try{
     name=Path.GetFileName(path);
     if(Directory.Exists(path))return Quote(name)+"是文件夹。标准模式下可直接告诉 Claude 文件路径。如需授权，请把文件夹单独拖到 Claude 窗口上。";
     if(!File.Exists(path))return "找不到"+Quote(name)+"，它可能已被移动。";
     if(name.Split('.').Skip(1).Any(Blocked.Contains))return Quote(name)+"是程序、脚本或密钥类文件，不能作为附件。";
     if(Telling.IsMatch(name)&&!Code.Contains(Path.GetExtension(name).TrimStart('.')))return "从名字看，"+Quote(name)+"里可能记着账号或密码。确实要交给 Claude 的话，请改个文件名再添加。";
     if(name.StartsWith(".")||name.Any(c=>Char.IsControl(c)||Char.GetUnicodeCategory(c)==System.Globalization.UnicodeCategory.Format))
      return Quote(name)+"的文件名不支持，请改名后再试。";
     if(!names.Add(name))return "有两个文件都叫"+Quote(name)+"，请先改名。";
     if(new DriveInfo(Path.GetPathRoot(path)).DriveType!=DriveType.Fixed)return "请先把"+Quote(name)+"复制到本机硬盘。";
     if((File.GetAttributes(path)&(FileAttributes.Offline|(FileAttributes)0x40000|(FileAttributes)0x400000))!=0)
      return Quote(name)+"还在云端，请先下载到本机。";
     Files.Local(path);
     long size=new FileInfo(path).Length;
     if(size<=0)return Quote(name)+"是空文件。";
     total+=size+6+System.Text.Encoding.UTF8.GetByteCount(name);
     if(total>Limit)return "合计超过 32 MB。大文件请放进已授权的项目文件夹，Claude 可以直接读取。";
    }catch(Exception e){
     if(!(e is IOException||e is UnauthorizedAccessException||e is ArgumentException||e is NotSupportedException||e is InvalidDataException))throw;
     return Quote(name)+"所在的位置不支持，请先复制到普通文件夹。";
    }
   }
   return "";
  }
 }

 // A non-elevated, user-opened drop target. Never start a transfer from DragDrop.
 internal sealed class DropPanel : Form {
  readonly ListBox list=new ListBox();
  readonly Label note=new Label();
  readonly Button add=new Button(),clear=new Button(),send=new Button();
  readonly List<string> paths=new List<string>();
  readonly Func<string[],Task<string>> submit;
  bool sending;
  readonly Color accent=Color.FromArgb(166,71,42);
  internal DropPanel(Func<string[],Task<string>> submit){
   this.submit=submit;
   Text="ClaudeVM  ·  添加附件";AutoScaleMode=AutoScaleMode.Dpi;AutoScaleDimensions=new SizeF(96,96);
   Icon=Icon.ExtractAssociatedIcon(Application.ExecutablePath);
   Font=new Font("Microsoft YaHei UI",10);BackColor=Color.FromArgb(248,247,243);
   StartPosition=FormStartPosition.CenterScreen;FormBorderStyle=FormBorderStyle.FixedSingle;
   MaximizeBox=false;MinimizeBox=true;ClientSize=new Size(524,408);
   var title=new Label{Text="添加到当前对话",AutoSize=true,Location=new Point(20,18),Font=new Font(Font.FontFamily,15,FontStyle.Bold)};
   var sub=new Label{Text="先点选 Claude 输入框，再把文件拖到这里。",AutoSize=true,Location=new Point(22,55),ForeColor=Color.FromArgb(87,81,74)};
   list.SetBounds(24,90,476,153);
   list.Font=new Font(Font.FontFamily,10);list.IntegralHeight=false;list.BorderStyle=BorderStyle.FixedSingle;
   list.BackColor=Color.White;list.ForeColor=Color.FromArgb(48,45,42);list.HorizontalScrollbar=true;
   list.AccessibleName="待添加的附件";list.Name="Queue";
   note.SetBounds(22,256,480,73);note.Name="Note";
   SetButton(add,"选择文件",24,110);SetButton(clear,"清空",144,82);SetButton(send,"添加到 Claude",320,180);send.Name="Attach";
   add.Click+=delegate{
    using(var chooser=new OpenFileDialog{Multiselect=true,DereferenceLinks=false,RestoreDirectory=true,Title="选择附件"}){
     if(chooser.ShowDialog(this)==DialogResult.OK)SelectFiles(chooser.FileNames);
    }
   };
   clear.Click+=delegate{paths.Clear();RefreshList("已清空。");};
   send.Click+=async delegate{
    if(sending||paths.Count==0)return;
    sending=true;RefreshList("正在核对窗口和接收端…");
    string state="unknown";
    try{state=await this.submit(paths.ToArray());}catch{}
    if(IsDisposed)return;
    sending=false;paths.Clear();
    string message;
    switch(state){
      case "paste-key":message="已交给 Claude 并触发粘贴。请核对聊天框里的附件预览，未自动发送消息。";break;
      case "guest-unfocused":case "focus-lost":case "changed":message="窗口未就绪或焦点改变。请先核对聊天框，再点进正确的输入框。";break;
      case "failed":case "unknown":message="没有收到完整回执。请先核对聊天框，避免重复添加。";break;
      default:message=PasteNotice.Say(state);break;
    }
    RefreshList(message);
   };
   Controls.AddRange(new Control[]{title,sub,list,note,add,clear,send});
   FormClosing+=(s,e)=>{if(sending&&e.CloseReason==CloseReason.UserClosing)e.Cancel=true;};
   AllowDrop=true;list.AllowDrop=true;
   foreach(Control surface in new Control[]{this,list}){
    surface.DragEnter+=(s,e)=>{e.Effect=!sending&&e.Data.GetDataPresent(DataFormats.FileDrop,false)?e.AllowedEffect&DragDropEffects.Copy:DragDropEffects.None;};
    surface.DragDrop+=(s,e)=>{
      if(sending || (e.AllowedEffect&DragDropEffects.Copy)==0)return;
      e.Effect=DragDropEffects.Copy;
      try{SelectFiles(e.Data.GetData(DataFormats.FileDrop,false) as string[]);}
      catch{RefreshList("读取拖放内容失败。请选择本地普通文件。");}
    };
   }
   RefreshList("");
  }
  void SetButton(Button button,string text,int x,int width){
   button.SetBounds(x,344,width,41);
   button.Text=text;button.FlatStyle=FlatStyle.Flat;button.Cursor=Cursors.Hand;
   button.FlatAppearance.BorderColor=Color.FromArgb(222,216,207);button.BackColor=Color.White;
  }
  void SelectFiles(string[] values){
   if(sending||values==null)return;
   var merged=paths.Concat(values).Distinct(StringComparer.OrdinalIgnoreCase).ToList();
   long total;string problem=Attachments.Problem(merged,out total);
   // Files chosen earlier stay in the list. Only the new selection is declined.
   if(problem.Length!=0){RefreshList("未添加。"+problem);return;}
   paths.Clear();paths.AddRange(merged);RefreshList("");
  }
  void RefreshList(string message){
   list.Items.Clear();
   foreach(string p in paths)list.Items.Add("  "+Path.GetFileName(p));
   if(paths.Count==0)list.Items.Add("  最多 10 份文件，合计不超过 32 MiB");
   add.Enabled=!sending;send.Enabled=clear.Enabled=!sending&&paths.Count!=0;
   send.BackColor=send.Enabled?accent:Color.FromArgb(239,236,230);
   send.ForeColor=send.Enabled?Color.White:Color.DimGray;
   send.FlatAppearance.BorderColor=send.Enabled?accent:Color.FromArgb(222,216,207);
   note.ForeColor=Color.FromArgb(93,72,61);
   note.Text=message.Length!=0?message:paths.Count==0?
    "仅在确认后传输。客户端可能在粘贴时上传附件，请核对当前对话和文件内容。":
    "已选 "+paths.Count+" 份。点「添加到 Claude」后会尝试粘贴到当前输入框，客户端可能立即上传。不会替你发送消息。";
  }
 }
}
