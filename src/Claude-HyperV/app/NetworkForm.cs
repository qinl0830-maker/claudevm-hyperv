using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Net;
using System.Net.Sockets;
using System.Threading.Tasks;
using System.Web.Script.Serialization;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;

namespace ClaudeVM {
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
  static Dictionary<string,string>[] Import(string url){
   var root=Files.Root;var python=File.ReadAllText(Path.Combine(root,@"state\python.txt")).Trim();
   var start=new ProcessStartInfo(python,"-B \""+Path.Combine(root,@"host\simple_route.py")+"\" catalog"){
    WorkingDirectory=root,UseShellExecute=false,CreateNoWindow=true,RedirectStandardInput=true,
    RedirectStandardOutput=true,RedirectStandardError=true,StandardOutputEncoding=Bridge.Utf};
   start.EnvironmentVariables["PYTHONPATH"]=Path.Combine(root,@"tools\py");
   start.EnvironmentVariables["PYTHONNOUSERSITE"]="1";
   foreach(var key in new[]{"TEMP","TMP"})start.EnvironmentVariables[key]=Path.Combine(root,"tmp");
   using(var p=Process.Start(start)){
    var output=p.StandardOutput.ReadToEndAsync();p.ErrorDataReceived+=delegate{};p.BeginErrorReadLine();
    var bytes=Bridge.Utf.GetBytes(Bridge.Json(url)+"\n");
    p.StandardInput.BaseStream.Write(bytes,0,bytes.Length);p.StandardInput.Close();
    if(!p.WaitForExit(45000)){p.Kill();throw new IOException("download");}
    if(p.ExitCode!=0)throw new IOException(p.ExitCode==3?"nodes":"download");
    return new JavaScriptSerializer().Deserialize<Dictionary<string,string>[]>(output.GetAwaiter().GetResult());
   }
  }

  internal static NetworkForm Show(Window owner,bool bothOff){return ShowForm(owner,bothOff,false);}

  internal static string SetupRequest(){
   var result=ShowForm(null,false,true);
   return result==null?null:Bridge.Json(result.Request);
  }

  static NetworkForm ShowForm(Window owner,bool bothOff,bool setup){
   var dialog=new Window{Title=setup?"首次部署 · 配置网络线路":"添加网络线路",Owner=owner,WindowStartupLocation=owner==null?WindowStartupLocation.CenterScreen:WindowStartupLocation.CenterOwner,
    Width=550,Height=Math.Min(740,SystemParameters.WorkArea.Height),MinWidth=390,Background=owner==null?Brushes.White:owner.Background,
    FontFamily=owner==null?new FontFamily("Microsoft YaHei UI"):owner.FontFamily,FontSize=14};
   var body=new StackPanel{Margin=new Thickness(22)};
   dialog.Content=new ScrollViewer{Content=body,VerticalScrollBarVisibility=ScrollBarVisibility.Auto};
   var heading=new DockPanel();
   var guide=new Button{Content="查看填写说明",Padding=new Thickness(9,4,9,4),VerticalAlignment=VerticalAlignment.Center};
   UserGuide.Bind(guide,dialog,true);DockPanel.SetDock(guide,Dock.Right);heading.Children.Add(guide);
   heading.Children.Add(new TextBlock{Text="连接方式",FontSize=20,FontWeight=FontWeights.SemiBold});body.Children.Add(heading);
   var vpn=new RadioButton{Content="使用电脑已连接的 VPN",IsChecked=true,Margin=new Thickness(0,10,0,4)};
   var sub=new RadioButton{Content="导入订阅链接",Margin=new Thickness(0,4,0,4)};
   body.Children.Add(vpn);body.Children.Add(sub);
   var vpnHint=Caption("先在VPN 客户端中开启 TUN（虚拟网卡），并将独立代理的服务器地址设为走代理。软件会检查通往该地址的网卡。");
   body.Children.Add(vpnHint);
   var source=new StackPanel{Visibility=Visibility.Collapsed};body.Children.Add(source);
   var link=Secret(source,"HTTPS 订阅链接",4096);
   source.Children.Add(Caption("通过 Windows 当前网络读取一次订阅。选择一个节点后，软件会固定使用该节点。"));
   var read=new Button{Content="读取节点",HorizontalAlignment=HorizontalAlignment.Left,Margin=new Thickness(0,6,0,4)};
   source.Children.Add(read);
   var choices=new ComboBox{DisplayMemberPath="Value",MinHeight=28};source.Children.Add(choices);
   body.Children.Add(new TextBlock{Text="独立代理（SOCKS5）",FontSize=20,FontWeight=FontWeights.SemiBold,Margin=new Thickness(0,16,0,0)});
   var address=Field(body,"服务器地址","");var port=Field(body,"端口","");
   var account=Field(body,"账号","");var password=Secret(body,"密码",255);
   var expected=Field(body,"静态公网出口 IPv4（必填）","");
   var validity=Caption("请填写服务商确认的固定出口。动态或轮换出口不适用。");
   body.Children.Add(validity);

   var fixedExit=new CheckBox{Content="已向服务商确认此出口为静态公网 IPv4",Margin=new Thickness(0,6,0,4)};
   fixedExit.IsEnabled=false;
   expected.TextChanged+=delegate{
    fixedExit.IsChecked=false;
    bool valid=Address(expected.Text.Trim());fixedExit.IsEnabled=valid;
    validity.Foreground=valid?Brushes.DarkGreen:Brushes.Firebrick;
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
   var hint=Caption(setup?"保存后开始部署。网关会在工作机联网前校验这条线路的固定出口。":bothOff?"保存后将选用此线路。两个检测站均确认出口匹配、DNS 与网络隔离通过后才打开桌面。":
    "当前会话继续使用原线路。两台虚拟机关机后，可在主窗口选用新线路并校验出口。");body.Children.Add(hint);
   var error=Caption("");error.Foreground=Brushes.Firebrick;body.Children.Add(error);
   var save=new Button{Content=setup?"保存并继续部署":bothOff?"保存、校验并打开桌面":"保存备用线路",HorizontalAlignment=HorizontalAlignment.Right,Padding=new Thickness(12,6,12,6)};
   body.Children.Add(save);NetworkForm result=null;bool loading=false;
   vpn.Checked+=delegate{source.Visibility=Visibility.Collapsed;vpnHint.Visibility=Visibility.Visible;error.Text="";};
   sub.Checked+=delegate{source.Visibility=Visibility.Visible;vpnHint.Visibility=Visibility.Collapsed;error.Text="";};
   link.PasswordChanged+=delegate{choices.Items.Clear();error.Text="";};
   read.Click+=async delegate{
    if(loading)return;choices.Items.Clear();
    var url=link.Password.Trim();Uri parsed;
    if(!Uri.TryCreate(url,UriKind.Absolute,out parsed)||parsed.Scheme!="https"){error.Text="请输入服务商提供的 HTTPS 订阅链接。";return;}
    loading=true;read.IsEnabled=save.IsEnabled=link.IsEnabled=vpn.IsEnabled=false;error.Text="正在读取订阅…";
    try{
     var rows=await Task.Run(()=>Import(url));
     foreach(var row in rows)choices.Items.Add(new KeyValuePair<string,string>(row["choice"],row["label"]));
     if(choices.Items.Count==1)choices.SelectedIndex=0;
     error.Text=choices.Items.Count==1?"已选中订阅中的唯一兼容节点。":"请选择一个节点。";
    }catch(IOException ex){error.Text=ex.Message=="nodes"?"订阅中没有兼容的加密节点。可向服务商获取 Clash/Mihomo 订阅，或改用 VPN 模式。":"无法读取订阅。请检查网络、链接有效期与服务商提供的最终 HTTPS 地址。";}
    catch{error.Text="未能读取节点。请检查订阅格式。";}
    finally{loading=false;read.IsEnabled=save.IsEnabled=link.IsEnabled=vpn.IsEnabled=true;}
   };
   save.Click+=delegate{
    var host=address.Text.Trim();var ip=expected.Text.Trim();int number;
    if(host.Length==0||!int.TryParse(port.Text.Trim(),out number)||number<1||number>65535){error.Text="请填写服务器地址和 1 至 65535 的端口。";return;}
    if(account.Text.Length==0||password.Password.Length==0){error.Text="请填写独立代理服务商提供的账号和密码。";return;}
    if(!Address(ip)){error.Text="请填写有效的静态公网出口 IPv4，不能使用内网地址、域名或动态出口。";expected.Focus();return;}
    if(fixedExit.IsChecked!=true){error.Text="请先确认出口固定。单次检测无法证明 IP 长期不变。";fixedExit.Focus();return;}
    var data=new Dictionary<string,object>{{"mode",sub.IsChecked==true?"subscription":"vpn"},{"address",host},
      {"port",number},{"expected",ip},{"username",account.Text},{"password",password.Password},{"tls",tls.IsChecked==true},{"sni",sni.Text.Trim()}};
    if(sub.IsChecked==true){
     if(choices.SelectedIndex<0){error.Text="请先读取订阅并选择一个节点。";return;}
     data["choice"]=((KeyValuePair<string,string>)choices.SelectedItem).Key;
    }
    var name="route-"+Guid.NewGuid().ToString("N").Substring(0,10);
    result=new NetworkForm{Request=new{op="create",name=name,profile=data},Name=name,Open=bothOff};
    dialog.DialogResult=true;
   };
   dialog.ShowDialog();return result;
  }
 }
}
