using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Net;
using System.Net.Sockets;
using System.Linq;
using System.Runtime.InteropServices;
using System.Text.RegularExpressions;
using System.Threading;
using System.Threading.Tasks;
using System.Web.Script.Serialization;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using Microsoft.Win32.SafeHandles;

namespace ClaudeVM {
 // What a provider hands out as one piece of text. Nothing is guessed: text that does not fit is left alone, with a reason.
 internal sealed class ProxyText {
  internal string Host="",Port="",Account="",Secret="",Why="";internal bool Tls;
  internal static bool Place(string s){return Regex.IsMatch(s,@"\A(?=.{4,253}\z)([A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)+[A-Za-z0-9][A-Za-z0-9-]{0,62}\z");}
  internal static bool Number(string s){int n;return Regex.IsMatch(s,@"\A[0-9]{1,5}\z")&&int.TryParse(s,out n)&&n>0&&n<65536;}
  internal static ProxyText Endpoint(string text){
   var m=Regex.Match(text.Trim(),@"\A([^:：@\s/?#]+)\s*[:：]\s*([0-9]{1,5})\z");
   var row=new ProxyText();
   return m.Success&&row.Take(m.Groups[1].Value,m.Groups[2].Value,"","")?row:null;
  }
  static ProxyText No(string why){return new ProxyText{Why=why};}
  bool Take(string host,string port,string account,string secret){
   if(!Place(host)||!Number(port))return false;
   Host=host;Port=port;Account=account;Secret=secret;return true;
  }
  internal static ProxyText Read(string text){
   text=(text??"").Trim().Trim('"','\'','<','>','，','。').Trim();var r=new ProxyText();
   if(text.Length==0)return No("请先粘贴服务商给的那一串。");
   var endpoint=Endpoint(text);if(endpoint!=null)return endpoint;
   var kind=Regex.Match(text,@"\A([A-Za-z][A-Za-z0-9+.-]*)://");
   if(kind.Success){
    string name=kind.Groups[1].Value.ToLowerInvariant();text=text.Substring(kind.Length);
    if(Regex.IsMatch(name,@"\Ahttps?\z"))return No(text.Contains("@")||Regex.IsMatch(text,@"\A[^/?#]+:\d+/?\z")?"这是 HTTP 代理，这里需要 SOCKS5。请向服务商要 SOCKS5 的那一份。":"这像是网页或订阅链接。订阅请选下面的「导入订阅链接」。");
    if(Regex.IsMatch(name,@"\A(ss|ssr|vmess|vless|trojan|hysteria2?|hy2|tuic|wireguard)\z"))return No("这是连接节点，不是独立代理。这里要填服务商给的固定 IP，类型是 SOCKS5。");
    if(!Regex.IsMatch(name,@"\Asocks(5h?|5s|5\+tls)?\z"))return No("没有认出这种链接。这里支持 socks5:// 开头的一整串。");
    r.Tls=name=="socks5s"||name=="socks5+tls";
    var m=Regex.Match(text,@"\A(?:(.*)@)?([^@/?#:]+):([0-9]{1,5})(?:[/?#].*)?\z");
    if(!m.Success)return No(text.Contains("[")?"服务器需要是 IPv4 地址或域名，不支持 IPv6 地址。":"没有找到地址和端口。socks5:// 后面依次是账号、密码、地址和端口。");
    string user=m.Groups[1].Value,secret="";
    if(user.Length>0&&user.IndexOf(':')<0){string plain=Plain(user);if(plain.IndexOf(':')>0)user=plain;else user=Uri.UnescapeDataString(user);} // some programs write it as Base64
    else user=user.Length==0?"":Uri.UnescapeDataString(user.Substring(0,user.IndexOf(':')))+"\n"+Uri.UnescapeDataString(user.Substring(user.IndexOf(':')+1));
    int cut=user.IndexOf('\n');if(cut<0)cut=user.IndexOf(':');
    if(cut>=0){secret=user.Substring(cut+1);user=user.Substring(0,cut);}
    if(!r.Take(m.Groups[2].Value,m.Groups[3].Value,user,secret))return No("地址或端口的写法不对。地址是域名或 IPv4，端口是 1 至 65535。");
   }else if(!r.Loose(text))return No("没有认出来。支持 socks5:// 开头的一整串，也支持 地址:端口:账号:密码。或者在下面逐项填写。");
   if(r.Account.Length>255||r.Secret.Length>255||(r.Account+r.Secret).Any(Char.IsControl))return No("账号或密码里有不能用的字符，请在下面逐项填写。");
   return r;
  }
  static string Plain(string s){
   try{return Bridge.Utf.GetString(Convert.FromBase64String(s.Replace('-','+').Replace('_','/').PadRight((s.Length+3)/4*4,'=')));}catch(FormatException){return "";}catch(ArgumentException){return "";}
  }
  // Without "socks5://" the order differs between providers. The place with a dot and a number behind it tells which one it is.
  bool Loose(string text){
   var m=Regex.Match(text,@"\A([^:]+):(.+)@([^@:\s]+):([0-9]{1,5})\z");
   if(m.Success&&Take(m.Groups[3].Value,m.Groups[4].Value,m.Groups[1].Value,m.Groups[2].Value))return true;
   m=Regex.Match(text,@"\A([^@:\s]+):([0-9]{1,5})@([^:]+):(.+)\z");
   if(m.Success&&Take(m.Groups[1].Value,m.Groups[2].Value,m.Groups[3].Value,m.Groups[4].Value))return true;
   var p=text.Split(new[]{':'},4);
   if(p.Length<4&&Regex.IsMatch(text,@"[\s|,;]"))p=Regex.Split(text,@"[\s:|,;]+");
   if(p.Length==2)return Take(p[0],p[1],"","");
   if(p.Length==3)return Take(p[0],p[1],p[2],"");
   if(p.Length!=4)return false;
   if(Take(p[0],p[1],p[2],p[3]))return true;
   m=Regex.Match(String.Join(":",p),@"\A([^:]+):(.+):([^:]+):([0-9]{1,5})\z");
   return m.Success&&Take(m.Groups[3].Value,m.Groups[4].Value,m.Groups[1].Value,m.Groups[2].Value);
  }
 }

 internal sealed class NetworkForm {
  internal object Request;
  internal string Name;
  internal bool Open;

  const string InviteUrl="https://m.novproxy.com/add/invite/kcbgkam8a";
  static void OfferInvite(Window owner){
   var identity=new System.Security.Principal.WindowsPrincipal(System.Security.Principal.WindowsIdentity.GetCurrent());
   if(identity.IsInRole(System.Security.Principal.WindowsBuiltInRole.Administrator)){
    MessageBox.Show(owner,"请从普通用户窗口打开第三方网站。","Novproxy 邀请链接");return;
   }
   const string details="将用本机默认浏览器访问第三方网站。\n\n"+InviteUrl+
     "\n\n浏览器使用本机网络，可能发起 DNS 查询并向网站显示本机出口 IP。不会附加表单内容。\n\n请确认所选套餐支持固定公网 IPv4 和 SOCKS5。\n\n继续打开吗？";
   if(MessageBox.Show(owner,details,"访问 Novproxy 邀请链接",MessageBoxButton.YesNo,MessageBoxImage.Question,MessageBoxResult.No)!=MessageBoxResult.Yes)return;
   try{Process.Start(new ProcessStartInfo(InviteUrl){UseShellExecute=true,Verb="open"});}
   catch{MessageBox.Show(owner,"无法打开默认浏览器。可以继续手动填写线路。","未打开链接");}
  }
  static TextBlock Caption(string text){
   return new TextBlock{Text=text,TextWrapping=TextWrapping.Wrap,Margin=new Thickness(0,8,0,3)};
  }
  static TextBox Field(Panel panel,string label,string value){
   panel.Children.Add(Caption(label));
   var box=new TextBox{Text=value,Padding=new Thickness(6,4,6,4),MaxLength=253};
   panel.Children.Add(box);return box;
  }
  static PasswordBox Secret(Panel panel,string label,int limit){
   panel.Children.Add(Caption(label));
   var box=new PasswordBox{Padding=new Thickness(6,4,6,4),MaxLength=limit};
   panel.Children.Add(box);return box;
  }
  static bool Address(string value){
   IPAddress ip;
   if(!IPAddress.TryParse(value,out ip)||ip.AddressFamily!=AddressFamily.InterNetwork||ip.ToString()!=value)return false;
   var b=ip.GetAddressBytes();
   return !(b[0]==0||b[0]==10||b[0]==127||b[0]>=224||
     (b[0]==100&&b[1]>=64&&b[1]<=127)||(b[0]==169&&b[1]==254)||
     (b[0]==172&&b[1]>=16&&b[1]<=31)||(b[0]==192&&b[1]==168)||
     (b[0]==192&&b[1]==0&&(b[2]==2||(b[2]==0&&b[3]!=9&&b[3]!=10)))||
     (b[0]==198&&(b[1]==18||b[1]==19||(b[1]==51&&b[2]==100)))||
     (b[0]==203&&b[1]==0&&b[2]==113));
  }
  // Only a fixed reason is shown. Do not display a URL, server response, process output or exception.
  internal static string SubscriptionHint(int code){
   switch(code){
    case 2:return "连不上订阅网站。请检查当前网络，或改用已连接的 VPN。";
    case 3:return "订阅中没有兼容的加密节点。请复制 Clash/Mihomo 订阅，或改用 VPN 模式。";
    case 4:return "订阅地址格式有误。请重新复制完整的 HTTPS 链接。";
    case 5:return "无法解析订阅网站的 IPv4 地址。请核对域名和当前网络。";
    case 6:return "订阅网站解析到了非公网地址，已停止连接。请核对服务商地址。";
    case 7:return "读取订阅超时。网络恢复后再试，或改用 VPN 模式。";
    case 8:return "订阅网站的证书校验失败。请核对系统日期和服务商网址。";
    case 9:return "未能与订阅网站建立加密连接。请核对网址和当前网络。";
    case 10:return "订阅连接中断。网络恢复后请重新读取。";
    case 11:return "订阅跳转到其他站点或跳转过多。请向服务商获取最终 HTTPS 链接。";
    case 12:return "订阅网站拒绝访问。请在服务商账户中确认订阅有效，再复制链接。";
    case 13:return "订阅地址已失效或不存在。请从服务商处重新复制。";
    case 14:return "订阅网站限制了读取频率。请稍后再试。";
    case 15:return "订阅网站返回异常状态。请稍后再试，或改用 VPN 模式。";
    case 16:return "订阅超过 1 MiB 限制。请向服务商获取精简订阅。";
    case 18:return "收到的是网页。请复制 Clash 订阅链接，别用登录页或教程页地址。";
    default:return "本机订阅组件未正常运行。请检查安装文件。";
   }
  }
  internal sealed class SubscriptionFailure:Exception {
   internal readonly int Code;
   internal SubscriptionFailure(int code){Code=code;}
  }
  internal static Func<string,Dictionary<string,string>[]> ReadCatalog=Import;
  static Dictionary<string,string>[] Import(string url){
   var root=Files.Root;var python=File.ReadAllText(Path.Combine(root,@"state\python.txt")).Trim();
   var start=new ProcessStartInfo(python,"-B \""+Path.Combine(root,@"host\simple_route.py")+"\" catalog");
   start.EnvironmentVariables["PYTHONPATH"]=Path.Combine(root,@"tools\py");
   start.EnvironmentVariables["PYTHONNOUSERSITE"]="1";
   int code;var said=Talk(start,Bridge.Json(url),45000,out code);
   if(code!=0)throw new SubscriptionFailure(code);
   return new JavaScriptSerializer().Deserialize<Dictionary<string,string>[]>(said);
  }
  // One line in, one answer out. What is typed never stands in a command line or in a file.
  static string Talk(ProcessStartInfo start,string line,int wait,out int code){
   start.WorkingDirectory=Files.Root;start.UseShellExecute=false;start.CreateNoWindow=true;start.StandardOutputEncoding=Bridge.Utf;
   start.RedirectStandardInput=start.RedirectStandardOutput=start.RedirectStandardError=true;
   foreach(var key in new[]{"TEMP","TMP"})start.EnvironmentVariables[key]=Path.Combine(Files.Root,"tmp");
   using(var p=Process.Start(start)){
    var output=p.StandardOutput.ReadToEndAsync();p.ErrorDataReceived+=delegate{};p.BeginErrorReadLine();
    var bytes=Bridge.Utf.GetBytes(line+"\n");
    p.StandardInput.BaseStream.Write(bytes,0,bytes.Length);p.StandardInput.Close();
    if(!p.WaitForExit(wait)){p.Kill();throw new TimeoutException();}
    code=p.ExitCode;return output.GetAwaiter().GetResult();
   }
  }

  // It logs in once through the VPN of this PC and asks for the exit address. This only saves a wasted installation:
  // nothing is saved or allowed by it, and the gateway makes all of its own checks later.
  static Dictionary<string,object> Try(Dictionary<string,object> line){
   var system=Path.Combine(Environment.SystemDirectory,@"WindowsPowerShell\v1.0");int code;
   var start=new ProcessStartInfo(Path.Combine(system,"powershell.exe"),"-NoLogo -NoProfile -NonInteractive -ExecutionPolicy Bypass -File \""+Path.Combine(Files.Root,@"host\RouteCheck.ps1")+"\"");
   start.EnvironmentVariables["PSModulePath"]=Path.Combine(system,"Modules");
   return new JavaScriptSerializer().Deserialize<Dictionary<string,object>>(Talk(start,Bridge.Json(line),60000,out code));
  }
  internal static Func<Dictionary<string,object>,Dictionary<string,object>> Tester=Try;
  internal const string NoResult="这次没有测成。可以再试一次，也可以先保存，部署时网关会核对。";
  internal static readonly Dictionary<string,string> Reasons=new Dictionary<string,string>{
   {"name","找不到这个服务器。请检查域名有没有写错。"},
   {"vpn","没有检测到通往这个服务器的 VPN。请打开 VPN 的 TUN（虚拟网卡），并让这个地址走代理，再测一次。"},
   {"refused","服务器没有接受连接。请检查端口有没有写错。"},
   {"silent","服务器一直没有回应。请检查地址和端口，或者换一个 VPN 节点再试。"},
   {"closed","服务器马上断开了。请确认它是 SOCKS5 代理，端口也没有写错。"},
   {"other","这个端口上不是 SOCKS5 代理。请向服务商确认地址、端口和类型。"},
   {"way","服务器不接受账号密码登录。请确认服务商给的是带账号密码的 SOCKS5。"},
   {"login","账号或密码不对。请重新复制一次，注意前后不要带空格。"},
   {"exit","登录成功，但代理没有放行网络。可能是套餐到期、流量用完，或者不允许访问。"},
   {"station","代理能登录，但没有查到出口 IP。过一会儿再测一次。"},
   {"tls","安全连接没有建立。请检查 TLS 设置和证书域名。"}};

  // What was typed last. A line that was refused comes back filled in. This lives in the running program only.
  sealed class Draft {
   internal bool Sub,Tls,Fixed;internal string Address="",Port="",Account="",Password="",Expected="",Sni="",Link="";
   internal readonly List<object> Choices=new List<object>();internal int Choice=-1;
  }
  static Draft last;
  // Once a line is saved nobody needs the secrets here any more.
  internal static void Forget(bool all){
   if(all)last=null;
   if(last==null)return;
   last.Password=last.Link="";last.Choices.Clear();last.Choice=-1;last.Fixed=false;
  }
  internal static Action<Window> Present=w=>w.ShowDialog();

  internal static NetworkForm Show(Window owner,bool bothOff){return ShowForm(owner,bothOff,false,null);}

  // problem: why the line before was not saved. known: the saved line without account and password, for somebody who wants to change it.
  internal static string SetupRequest(string problem,string known){
   if(last==null&&!String.IsNullOrEmpty(known)){
    var row=new JavaScriptSerializer().Deserialize<Dictionary<string,string>>(known);
    last=new Draft{Sub=row["mode"]=="subscription",Address=row["address"],Port=row["port"],Expected=row["expected"]};
   }
   var result=ShowForm(null,false,true,problem);
   return result==null?null:Bridge.Json(result.Request);
  }

  // After a failed check. "retry": the same line once more. "change": the form. "": later.
  internal static string SetupChoice(string kind){
   bool exit=kind=="exit";string answer="";
   var dialog=new Window{Title="首次部署 · 网络线路",WindowStartupLocation=WindowStartupLocation.CenterScreen,Width=540,SizeToContent=SizeToContent.Height,
    ResizeMode=ResizeMode.NoResize,Background=Brushes.White,FontFamily=new FontFamily("Microsoft YaHei UI"),FontSize=14,UseLayoutRounding=true};
   Theme.Dress(dialog);
   var body=new StackPanel{Margin=new Thickness(22)};
   dialog.Content=new Border{Style=(Style)dialog.FindResource("Card"),Padding=new Thickness(0),Margin=new Thickness(14),Child=body};
   body.Children.Add(new TextBlock{Text=exit?"出口和填写的固定 IP 不一致":kind=="vpn"?"没有检测到 VPN 连接":"线路暂时没有通过校验",FontSize=20,FontWeight=FontWeights.SemiBold,TextWrapping=TextWrapping.Wrap});
   var text=Caption(exit?"请核对服务商给你的固定公网 IPv4。填错了就修改线路。服务商刚刚换过节点时，可以重试一次。":
    kind=="vpn"?"请先连接 VPN，确认已开启 TUN（虚拟网卡），再重试。":
    "可能是网络或代理节点一时不稳定，过一会儿重试就好。一直不通过时，再检查账号、密码和服务器地址。");
   text.Margin=new Thickness(0,12,0,0);text.LineHeight=22;body.Children.Add(text);
   var kept=Caption("填写过的线路已经保存，重试不用重新填写。通过校验之前，工作机一直断网。");
   kept.Margin=new Thickness(0,8,0,0);kept.LineHeight=22;kept.Foreground=Brushes.DimGray;body.Children.Add(kept);
   var row=new StackPanel{Orientation=Orientation.Horizontal,HorizontalAlignment=HorizontalAlignment.Right,Margin=new Thickness(0,20,0,0)};body.Children.Add(row);
   Action<string,string> add=(label,value)=>{
    bool main=value==(exit?"change":"retry");
    var b=new Button{Content=label,Tag=value,Padding=new Thickness(14,7,14,7),Margin=new Thickness(10,0,0,0),IsDefault=main,IsCancel=value=="",FontWeight=main?FontWeights.SemiBold:FontWeights.Normal};
    if(main)b.Style=Theme.Main;
    b.Click+=delegate{answer=value;dialog.Close();};row.Children.Add(b);if(main)dialog.Loaded+=delegate{b.Focus();};
   };
   add("以后再说","");
   if(exit){add("重试当前线路","retry");add("修改线路","change");}else{add("修改线路","change");add("重试当前线路","retry");}
   Present(dialog);return answer;
  }

  static NetworkForm ShowForm(Window owner,bool bothOff,bool setup,string problem){
   var dialog=new Window{Title=setup?"首次部署 · 配置网络线路":"添加网络线路",Owner=owner,WindowStartupLocation=owner==null?WindowStartupLocation.CenterScreen:WindowStartupLocation.CenterOwner,
    Width=550,Height=Math.Min(780,SystemParameters.WorkArea.Height),MinWidth=390,MinHeight=300,Background=owner==null?Brushes.White:owner.Background,
    FontFamily=owner==null?new FontFamily("Microsoft YaHei UI"):owner.FontFamily,FontSize=14};
   var body=new StackPanel{Margin=new Thickness(22)};
   // The reason and the button stay in sight on every height. Only the fields scroll.
   var footer=new StackPanel{Margin=new Thickness(22,4,22,16)};
   var edge=new Border{BorderBrush=new SolidColorBrush(Color.FromRgb(222,217,208)),BorderThickness=new Thickness(0,1,0,0),Child=footer};
   var frame=new DockPanel();DockPanel.SetDock(edge,Dock.Bottom);frame.Children.Add(edge);
   frame.Children.Add(new ScrollViewer{Content=body,VerticalScrollBarVisibility=ScrollBarVisibility.Auto});dialog.Content=frame;
   // Tag: these two are helpers of the form. What they hold never leaves with the line.
   Theme.Dress(dialog);
   var intro=new StackPanel();
   body.Children.Add(new Border{Style=(Style)dialog.FindResource("Card"),Margin=new Thickness(0,0,0,18),Padding=new Thickness(16),Child=intro});
   intro.Children.Add(new TextBlock{Text="粘贴服务商给的代理",FontSize=20,FontWeight=FontWeights.SemiBold});
   var paste=new TextBox{Tag="paste",Padding=new Thickness(6,4,6,4),MaxLength=1024};
   var example=new TextBlock{Tag="paste",TextTrimming=TextTrimming.CharacterEllipsis,Text="地址:端口:账号:密码",Foreground=Brushes.Gray,Margin=new Thickness(9,5,0,0),IsHitTestVisible=false};
   var over=new Grid();over.Children.Add(paste);over.Children.Add(example);
   var fill=new Button{Content="自动填写",Padding=new Thickness(9,4,9,4),Margin=new Thickness(8,0,0,0)};
   var pasted=new DockPanel{Margin=new Thickness(0,8,0,0)};DockPanel.SetDock(fill,Dock.Right);pasted.Children.Add(fill);pasted.Children.Add(over);intro.Children.Add(pasted);
   var filled=Caption("粘贴一整串，下面的服务器、端口、账号和密码会自动填好。没有这样一串时，直接逐项填写。");filled.Tag="paste";filled.Margin=new Thickness(0,7,0,0);filled.Foreground=Brushes.DimGray;intro.Children.Add(filled);
   var heading=new DockPanel();
   var guide=new Button{Content="查看填写说明",Padding=new Thickness(9,4,9,4),VerticalAlignment=VerticalAlignment.Center};
   UserGuide.Bind(guide,dialog,true);DockPanel.SetDock(guide,Dock.Right);heading.Children.Add(guide);
   heading.Children.Add(new TextBlock{Text="连接方式",FontSize=20,FontWeight=FontWeights.SemiBold});body.Children.Add(heading);
   var vpn=new RadioButton{Content="使用电脑已连接的 VPN",IsChecked=true,Margin=new Thickness(0,10,0,4)};
   var sub=new RadioButton{Content="导入订阅链接",Margin=new Thickness(0,4,0,4)};
   var modes=new Grid{Margin=new Thickness(0,10,0,8)};
   modes.ColumnDefinitions.Add(new ColumnDefinition{Width=new GridLength(1.35,GridUnitType.Star)});
   modes.ColumnDefinitions.Add(new ColumnDefinition());
   vpn.Margin=new Thickness(0,0,5,0);sub.Margin=new Thickness(5,0,0,0);
   Grid.SetColumn(sub,1);modes.Children.Add(vpn);modes.Children.Add(sub);body.Children.Add(modes);
   modes.SizeChanged+=delegate{
    bool small=modes.ActualWidth<425;
    if(small&&modes.RowDefinitions.Count==0){
     modes.RowDefinitions.Add(new RowDefinition());modes.RowDefinitions.Add(new RowDefinition());
    }
    Grid.SetColumnSpan(vpn,small?2:1);Grid.SetColumnSpan(sub,small?2:1);Grid.SetColumn(sub,small?0:1);Grid.SetRow(sub,small?1:0);
    vpn.Margin=small?new Thickness(0,0,0,6):new Thickness(0,0,5,0);sub.Margin=small?new Thickness(0):new Thickness(5,0,0,0);
    if(!small&&modes.RowDefinitions.Count>0)modes.RowDefinitions.Clear();
   };
   var vpnHint=Caption("先在 VPN 客户端中开启 TUN（虚拟网卡），并将独立代理的服务器地址设为走代理。软件会检查通往该地址的网卡。");
   body.Children.Add(vpnHint);
   var source=new StackPanel{Visibility=Visibility.Collapsed};body.Children.Add(source);
   var link=Secret(source,"HTTPS 订阅链接",4096);
   source.Children.Add(Caption("通过 Windows 当前网络读取一次订阅。选择一个节点后，软件会固定使用该节点。"));
   var read=new Button{Content="读取节点",HorizontalAlignment=HorizontalAlignment.Left,Margin=new Thickness(0,6,0,4)};
   source.Children.Add(read);
   var choices=new ComboBox{DisplayMemberPath="Value",MinHeight=28};source.Children.Add(choices);
   body.Children.Add(new TextBlock{Text="独立代理（SOCKS5）",FontSize=20,FontWeight=FontWeights.SemiBold,Margin=new Thickness(0,16,0,0)});
   var address=Field(body,"服务器地址（可含端口）","");var port=Field(body,"端口","");
   address.MaxLength=1024;
   var account=Field(body,"账号","");var password=Secret(body,"密码",255);
   var expected=Field(body,"静态公网出口 IPv4（必填）","");
   var validity=Caption("请填写服务商确认的固定出口。动态或轮换出口不适用。");
   body.Children.Add(validity);

   var fixedExit=new CheckBox{Content="已向服务商确认此出口为静态公网 IPv4",Margin=new Thickness(0,6,0,4)};
   fixedExit.IsEnabled=false;
   expected.TextChanged+=delegate{
    fixedExit.IsChecked=false;
    bool valid=Address(expected.Text.Trim());fixedExit.IsEnabled=valid;
    validity.Foreground=valid?Brushes.DimGray:Brushes.Firebrick;
    validity.Text=valid?"格式通过。仍需确认出口固定，连接前将实际校验 IP 和 DNS。":"请输入完整的公网 IPv4。动态或轮换出口不适用。";
   };
   foreach(var field in new[]{address,port,account})field.TextChanged+=delegate{fixedExit.IsChecked=false;};
   password.PasswordChanged+=delegate{fixedExit.IsChecked=false;};
   body.Children.Add(fixedExit);
   var invite=new Button{Content="我推荐的高性价比静态 IP · Novproxy ↗",HorizontalAlignment=HorizontalAlignment.Left,
     Margin=new Thickness(0,6,0,0),Padding=new Thickness(9,4,9,4),ToolTip="可选，确认后在本机浏览器打开 m.novproxy.com"};
   invite.Click+=delegate{OfferInvite(dialog);};
   body.Children.Add(invite);
   body.Children.Add(Caption("也可以直接填写其他服务商的静态 IP。"));
   var extra=new StackPanel();
   var tls=new CheckBox{Content="服务商要求使用 SOCKS5 over TLS",Margin=new Thickness(0,8,0,4)};extra.Children.Add(tls);
   var sni=Field(extra,"TLS 证书域名（可选）","");sni.IsEnabled=false;
   tls.Checked+=delegate{sni.IsEnabled=true;};tls.Unchecked+=delegate{sni.IsEnabled=false;};
   var advanced=new Expander{Header="TLS 设置（可选）",Content=extra,Margin=new Thickness(0,9,0,4)};
   body.Children.Add(advanced);
   // Many providers use one address for the way in and the way out. It is only a proposal: the tick and the check of the gateway stay.
   string guess="",previewPort="";
   expected.TextChanged+=delegate{if(expected.Text!=guess)guess="";};
   Func<string,bool> propose=host=>{
    bool mine=expected.Text.Length==0||expected.Text==guess;
    if(!mine||!Address(host))return false;
    guess=host;if(expected.Text!=host)expected.Text=host;
    validity.Text="已按服务器地址预填。请核对服务商给出的固定出口，不同就改为实际出口。";
    return true;
   };
   // VMConnect types one character at a time. Preview without moving the caret or eating the next digit.
   bool splitting=false;
   address.TextChanged+=delegate{
    if(splitting)return;
    var pair=ProxyText.Endpoint(address.Text);
    if(previewPort.Length>0&&port.Text==previewPort&&pair==null)port.Clear();
    previewPort="";
    if(guess.Length>0&&expected.Text==guess&&address.Text.Trim()!=guess&&
       (pair==null||pair.Host!=guess))expected.Clear();
    if(pair==null)return;
    port.Text=previewPort=pair.Port;
    propose(pair.Host);
   };
   Action split=()=>{
    var pair=ProxyText.Endpoint(address.Text);
    if(pair!=null){
     splitting=true;
     try{address.Text=pair.Host;port.Text=pair.Port;previewPort="";}finally{splitting=false;}
    }
    if(expected.Text.Length==0)propose(address.Text.Trim());
   };
   address.LostFocus+=delegate{split();};
   address.KeyDown+=(o,e)=>{if(e.Key==System.Windows.Input.Key.Enter&&ProxyText.Endpoint(address.Text)!=null){e.Handled=true;split();port.Focus();port.SelectAll();}};
   Action<TextBox> take=box=>{
    var row=ProxyText.Read(box.Text);
    if(row.Why.Length>0){filled.Text=row.Why;filled.Foreground=Brushes.OrangeRed;return;}
    if(expected.Text==guess)expected.Text=""; // it belonged to the line before
    address.Text=row.Host;port.Text=row.Port;if(row.Account.Length>0)account.Text=row.Account;if(row.Secret.Length>0)password.Password=row.Secret;
    if(row.Tls)tls.IsChecked=advanced.IsExpanded=true;
    paste.Clear(); // the password does not stay in sight
    bool whole=account.Text.Length>0&&password.Password.Length>0,same=propose(address.Text.Trim());
    filled.Text=(whole?"已经填好服务器、端口、账号和密码。":"已经填好服务器和端口，还缺"+(account.Text.Length==0?"账号和密码。":"密码。"))+
     (same?"固定出口先按服务器地址填写，服务商给的不一样时请改掉。":expected.Text.Length==0?"服务器是域名，固定出口请照服务商给的填写。":"")+"确认出口固定以后，再打勾。";
    filled.Foreground=Brushes.DimGray;
   };
   // Somebody may as well paste the whole text into the field for the address.
   foreach(var box in new[]{paste,address}){
    var target=box;
    DataObject.AddPastingHandler(target,(o,e)=>dialog.Dispatcher.BeginInvoke(new Action(()=>{if(target.Text.Length>0&&(target==paste||target.Text.Contains(":")||target.Text.Contains("：")||target.Text.Contains("@")))take(target);})));
   }
   paste.TextChanged+=delegate{example.Visibility=paste.Text.Length==0?Visibility.Visible:Visibility.Hidden;};
   paste.KeyDown+=(o,e)=>{if(e.Key==System.Windows.Input.Key.Enter){e.Handled=true;take(paste);}};
   fill.Click+=delegate{if(paste.Text.Length!=0||address.Text.Length==0||port.Text.Length==0)take(paste);};
   var hint=Caption(setup?"保存后开始部署。网关会在工作机联网前校验这条线路的固定出口。":bothOff?"保存后将选用此线路。两个检测站均确认出口匹配、DNS 与网络隔离通过后才打开桌面。":
    "当前会话继续使用原线路。两台虚拟机关机后，可在主窗口选用新线路并校验出口。");body.Children.Add(hint);
   var tested=Caption("");tested.Tag="tested";tested.Visibility=Visibility.Collapsed;var strip=new Border{Child=tested,CornerRadius=new CornerRadius(8),BorderThickness=new Thickness(1),Padding=new Thickness(10,6,10,6),Visibility=Visibility.Collapsed};
   tested.Margin=new Thickness(0);footer.Children.Add(strip);
   var error=Caption("");error.Foreground=Brushes.Firebrick;footer.Children.Add(error);
   var save=new Button{Style=Theme.Main,Content=setup?"保存并继续部署":bothOff?"保存、校验并打开桌面":"保存备用线路",HorizontalAlignment=HorizontalAlignment.Right,Padding=new Thickness(12,6,12,6)};
   var test=new Button{Content="测试线路",Padding=new Thickness(12,6,12,6),ToolTip="经过电脑上的 VPN 登录一次代理，看看出口 IP。不保存，也不改动任何设置。"};
   var buttons=new DockPanel{LastChildFill=false};DockPanel.SetDock(save,Dock.Right);buttons.Children.Add(test);buttons.Children.Add(save);
   footer.Children.Add(buttons);NetworkForm result=null;bool loading=false;
   // What both buttons need. null: nothing is wrong with it.
   Func<string> typed=()=>{
    split();
    var host=address.Text.Trim();int number;IPAddress numeric;
    if(host.Length==0||!int.TryParse(port.Text.Trim(),out number)||number<1||number>65535)return "请填写服务器地址和 1 至 65535 的端口。";
    if(!ProxyText.Place(host)||((IPAddress.TryParse(host,out numeric)||Regex.IsMatch(host,@"\A[0-9.]+\z"))&&!Address(host))){address.Focus();return "服务器地址不对。请填公网 IPv4 或域名，可在冒号后输入 1 至 65535 的端口。";}
    if(account.Text.Length==0||password.Password.Length==0)return "请填写独立代理服务商提供的账号和密码。";
    if(account.Text!=account.Text.Trim()||password.Password!=password.Password.Trim())return "账号或密码的前后多了空格，请删掉再试。";
    return null;
   };
   int round=0;bool testing=false; // an answer counts only for the fields it was asked for
   Action<string,Brush> tell=(text,color)=>{bool bad=color==Brushes.Firebrick,neutral=color==Brushes.DimGray;
    strip.Background=new SolidColorBrush(bad?Color.FromRgb(255,241,238):neutral?Color.FromRgb(246,244,238):Color.FromRgb(237,248,239));
    strip.BorderBrush=new SolidColorBrush(bad?Color.FromRgb(233,184,174):neutral?Color.FromRgb(221,218,209):Color.FromRgb(177,215,187));
    tested.Text=text;tested.Foreground=color;strip.Visibility=tested.Visibility=text.Length==0?Visibility.Collapsed:Visibility.Visible;};
   Action stale=()=>{round++;tell("",Brushes.DimGray);};
   foreach(var field in new[]{address,port,account,expected,sni})field.TextChanged+=delegate{stale();};
   password.PasswordChanged+=delegate{stale();};
   tls.Checked+=delegate{stale();};tls.Unchecked+=delegate{stale();};vpn.Checked+=delegate{stale();};sub.Checked+=delegate{stale();};
   test.Click+=async delegate{
    if(testing)return;
    error.Text="";
    if(sub.IsChecked==true){tell("订阅线路要经过订阅里的节点，这里测不了。保存以后，网关会在工作机联网前核对。",Brushes.DimGray);return;}
    var wrong=typed();if(wrong!=null){stale();error.Text=wrong;return;}
    var line=new Dictionary<string,object>{{"address",address.Text.Trim()},{"port",int.Parse(port.Text.Trim())},{"username",account.Text},{"password",password.Password},{"tls",tls.IsChecked==true},{"sni",sni.Text.Trim()}};
    testing=true;test.IsEnabled=false;int mine=++round;tell("正在测试线路，最多一分钟…",Brushes.DimGray);
    Dictionary<string,object> said=null;
    try{said=await Task.Run(()=>Tester(line));}catch{}
    testing=false;test.IsEnabled=true;
    if(mine!=round)return;
    object value;string seen=said!=null&&said.TryGetValue("ipv4",out value)?value as string:null;
    if(seen==null||!Address(seen)){
     string why;if(said==null||!said.TryGetValue("why",out value)||!Reasons.TryGetValue(value as string??"",out why))why=NoResult;
     tell(why,Brushes.Firebrick);return;
    }
    var good=new SolidColorBrush(Color.FromRgb(47,107,79));string ip=expected.Text.Trim();
    if(ip==seen){tell("线路可用，出口 IP 是 "+seen+"，和填写的一致。",good);return;}
    // Empty, or only the address of the server that the form itself had proposed. What somebody typed is never replaced.
    if(ip.Length==0||ip==guess){expected.Text=guess=seen;tell("线路可用，出口 IP 是 "+seen+"，已经填好。请向服务商确认它是固定的，再打勾。",good);return;}
    tell("代理能用，但出口 IP 是 "+seen+"，和填写的 "+ip+" 不一致。请向服务商核对哪一个是固定出口。",Brushes.Firebrick);
   };
   vpn.Checked+=delegate{source.Visibility=Visibility.Collapsed;vpnHint.Visibility=Visibility.Visible;error.Text="";};
   sub.Checked+=delegate{source.Visibility=Visibility.Visible;vpnHint.Visibility=Visibility.Collapsed;error.Text="";};
   link.PasswordChanged+=delegate{choices.Items.Clear();error.Text="";};
   read.Click+=async delegate{
    if(loading)return;choices.Items.Clear();
    var url=link.Password.Trim();Uri parsed;
    if(!Uri.TryCreate(url,UriKind.Absolute,out parsed)||parsed.Scheme!="https"){error.Text="请输入服务商提供的 HTTPS 订阅链接。";return;}
    loading=true;read.IsEnabled=save.IsEnabled=link.IsEnabled=vpn.IsEnabled=false;error.Text="正在读取订阅…";
    try{
     var rows=await Task.Run(()=>ReadCatalog(url));
     foreach(var row in rows)choices.Items.Add(new KeyValuePair<string,string>(row["choice"],row["label"]));
     if(choices.Items.Count==1)choices.SelectedIndex=0;
     error.Text=choices.Items.Count==1?"已选中订阅中的唯一兼容节点。":"请选择一个节点。";
    }catch(SubscriptionFailure ex){error.Text=SubscriptionHint(ex.Code);}
    catch(TimeoutException){error.Text=SubscriptionHint(7);}
    catch{error.Text=SubscriptionHint(1);}
    finally{loading=false;read.IsEnabled=save.IsEnabled=link.IsEnabled=vpn.IsEnabled=true;}
   };
   save.Click+=delegate{
    var wrong=typed();if(wrong!=null){error.Text=wrong;return;}
    var host=address.Text.Trim();var ip=expected.Text.Trim();int number=int.Parse(port.Text.Trim());
    if(ip.Length==0){error.Text="还没有填写固定出口 IPv4。请照服务商给的填写，它常常就是服务器的 IP 地址。";expected.Focus();return;}
    if(!Address(ip)){error.Text="请填写有效的静态公网出口 IPv4，不能使用内网地址、域名或动态出口。";expected.Focus();return;}
    if(fixedExit.IsChecked!=true){error.Text="请先确认出口固定。单次检测无法证明 IP 长期不变。";fixedExit.Focus();return;}
    var data=new Dictionary<string,object>{{"mode",sub.IsChecked==true?"subscription":"vpn"},{"address",host},
      {"port",number},{"expected",ip},{"username",account.Text},{"password",password.Password},{"tls",tls.IsChecked==true},{"sni",sni.Text.Trim()}};
    if(sub.IsChecked==true){
     if(choices.SelectedIndex<0){error.Text="请先读取订阅并选择一个节点。";return;}
     data["choice"]=((KeyValuePair<string,string>)choices.SelectedItem).Key;
    }
    last=new Draft{Sub=sub.IsChecked==true,Tls=tls.IsChecked==true,Fixed=true,Address=host,Port=port.Text.Trim(),Account=account.Text,Password=password.Password,Expected=ip,Sni=sni.Text.Trim(),Link=link.Password,Choice=choices.SelectedIndex};
    foreach(var choice in choices.Items)last.Choices.Add(choice);
    var name="route-"+Guid.NewGuid().ToString("N").Substring(0,10);
    result=new NetworkForm{Request=new{op="create",name=name,profile=data},Name=name,Open=bothOff};
    dialog.DialogResult=true;
   };
   if(last!=null){
    address.Text=last.Address;port.Text=last.Port;account.Text=last.Account;password.Password=last.Password;
    tls.IsChecked=advanced.IsExpanded=last.Tls;sni.Text=last.Sni;
    link.Password=last.Link;foreach(var choice in last.Choices)choices.Items.Add(choice);choices.SelectedIndex=last.Choice;
    if(last.Sub)sub.IsChecked=true;
    // The tick belongs to exactly these values, and every change of a field takes it away again.
    expected.Text=last.Expected;fixedExit.IsChecked=last.Fixed&&fixedExit.IsEnabled;
   }
   if(!String.IsNullOrEmpty(problem))error.Text=problem;
   Present(dialog);return result;
  }
 }

 // The setup runs in an ordinary console window and has to ask Windows for the rights of an administrator.
 internal static class SetupConsole {
  [DllImport("kernel32.dll",SetLastError=true,CharSet=CharSet.Unicode)] static extern SafeFileHandle CreateFileW(string name,uint access,uint share,IntPtr security,uint open,uint flags,IntPtr template);
  [DllImport("kernel32.dll",SetLastError=true)] static extern bool GetConsoleMode(SafeFileHandle input,out uint mode);
  [DllImport("kernel32.dll",SetLastError=true)] static extern bool SetConsoleMode(SafeFileHandle input,uint mode);
  [DllImport("kernel32.dll")] static extern IntPtr GetConsoleWindow();
  [DllImport("user32.dll")] static extern bool IsIconic(IntPtr window);
  [DllImport("user32.dll")] static extern bool ShowWindow(IntPtr window,int how);
  [DllImport("user32.dll")] static extern bool SetForegroundWindow(IntPtr window);
  [DllImport("user32.dll")] static extern bool FlashWindow(IntPtr window,bool invert);
  internal static Func<ProcessStartInfo,Process> Starter=s=>Process.Start(s);
  internal static bool Mode(Func<uint,uint> change,out uint before){
   before=0;
   using(var input=CreateFileW("CONIN$",0xC0000000,3,IntPtr.Zero,3,0,IntPtr.Zero))
    return !input.IsInvalid&&GetConsoleMode(input,out before)&&(change==null||SetConsoleMode(input,change(before)));
  }
  // Otherwise one click into the window marks text, and everything that wants to write waits until a key is pressed.
  internal static bool Calm(){uint before;return Mode(m=>(m|0x80u)&~0x40u,out before);}
  // Windows shows its question in front only when the program that asks is in front.
  internal static void Front(){
   var window=GetConsoleWindow();if(window==IntPtr.Zero)return;
   if(IsIconic(window))ShowWindow(window,9);
   SetForegroundWindow(window);
  }
  // null: nobody has answered in time. Somebody who says no ends up in a Win32Exception 1223.
  internal static Process Ask(ProcessStartInfo start,int seconds,int first,int every){
   Process made=null;Exception refused=null;
   var asking=new Thread(()=>{try{made=Starter(start);}catch(Exception e){refused=e;}}){IsBackground=true};
   asking.SetApartmentState(ApartmentState.STA);asking.Start();
   var clock=Stopwatch.StartNew();double next=first;
   while(!asking.Join(100)){
    double now=clock.Elapsed.TotalSeconds;
    if(now>=seconds)return null;
    if(now<next)continue;
    next+=every;
    Console.WriteLine("还在等 Windows 的权限提示。请看屏幕，或点任务栏上闪烁的盾牌图标，然后点「是」。（最多再等 "+Math.Ceiling(seconds-now)+" 秒）");
    var window=GetConsoleWindow();if(window!=IntPtr.Zero)FlashWindow(window,true);
   }
   if(refused!=null)throw refused;
   return made;
  }
 }
}
