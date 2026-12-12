using System;
using System.Linq;
using System.Windows;
using System.Windows.Automation;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Media;
using System.Windows.Media.Imaging;

namespace ClaudeVM {
 internal sealed class UserGuide : Window {
  readonly TabControl pages=new TabControl();

  internal static void Bind(Button button, Window owner, bool showProxyExample){
   button.Click+=delegate{
    var guide=owner.OwnedWindows.OfType<UserGuide>().FirstOrDefault();
    if(guide!=null){guide.Activate();return;}
    guide=new UserGuide(owner);
    if(showProxyExample)guide.pages.SelectedIndex=1;
    guide.Show();
   };
  }

  UserGuide(Window owner){
   Owner=owner;Title="Claude VM · 使用教程";ShowInTaskbar=false;
   WindowStartupLocation=WindowStartupLocation.CenterOwner;
   Width=Math.Min(660,SystemParameters.WorkArea.Width);Height=Math.Min(560,SystemParameters.WorkArea.Height);
   Background=owner.Background;FontFamily=owner.FontFamily;FontSize=14;UseLayoutRounding=true;
   var panel=new DockPanel{Margin=new Thickness(18)};
   Content=panel;
   var buttons=new StackPanel{Orientation=Orientation.Horizontal,HorizontalAlignment=HorizontalAlignment.Right,Margin=new Thickness(0,12,0,0)};
   var back=new Button{Content="上一步",MinWidth=78,Padding=new Thickness(10,5,10,5),Margin=new Thickness(0,0,8,0)};
   var next=new Button{MinWidth=78,Padding=new Thickness(10,5,10,5)};
   buttons.Children.Add(back);buttons.Children.Add(next);DockPanel.SetDock(buttons,Dock.Bottom);panel.Children.Add(buttons);
   panel.Children.Add(pages);

   var connect=Page("连接方式");
   Section(connect,"首次打开工作台","在已经部署网关和工作机的 Windows 电脑上，双击 ClaudeVM.lnk，用同一 Windows 账户确认权限提示。在「静态出口」区域点「添加网络线路」。已有个人线路时，可直接查看「打开桌面」。");
   Section(connect,"使用本机 VPN","先在 Windows 的 VPN 客户端登录并连接，开启 TUN（虚拟网卡），让独立代理的服务器地址走这条线路。回到工作台，选「使用电脑已连接的 VPN」。如果客户端只支持系统代理，可使用下面的订阅方式。");
   Section(connect,"使用自己的订阅链接","在「添加网络线路」中选「导入订阅链接」，粘贴服务商提供的 HTTPS 订阅链接，点「读取节点」并选一个兼容节点。工作台会固定使用所选节点。");
   Section(connect,"独立代理资料","两种连接方式都需要一份带固定公网出口的 SOCKS5 代理资料。普通 VPN 订阅提供连接节点；固定出口由独立代理服务商提供。");

   var proxy=Page("填写独立代理");
   Section(proxy,"地址和端口","在「独立代理（SOCKS5）」下分别填服务商给的服务器地址和端口。例如，资料写成 203.0.113.8:1080 时，「服务器地址」填 203.0.113.8，「端口」填 1080。这组地址仅供示范。");
   Section(proxy,"账号和密码","两栏都填写独立代理服务商发给本人的认证资料。请勿在此处填写 Claude 账号或密码。");
   Section(proxy,"静态公网出口 IPv4（必填）","服务商须提供固定的公网出口 IPv4。即使服务器地址与出口相同，也须填写。动态或轮换地址不适用。单次校验仅确认当前出口。");
   Section(proxy,"保存线路","网关与工作机均已关机时，点「保存、校验并打开桌面」。两个检测站看到的出口都匹配，且网络隔离检查通过后，桌面才会打开。若按钮显示「保存备用线路」，可先保存，稍后按「打开桌面」页的步骤切换。");

   var desktop=Page("打开桌面");
   Section(desktop,"使用当前线路","使用电脑 VPN 的线路时，先连好该 VPN。打开工作台，确认「固定出口 IPv4」是自己的地址，点「校验 IP 并打开虚拟机」。");
   Section(desktop,"登录并打开 Claude","出现工作机登录框时，输入部署时设置的 Linux 用户名和密码，默认用户名为 claude。进入 Cinnamon 桌面后，从应用菜单搜索 Claude 并打开，用自己的 Claude 账号登录。");
   Section(desktop,"切换到备用线路","先保存桌面内的工作，在工作台点「安全关机」。等网关和工作机都显示「已关机」，再从「静态出口」选择新线路，点「应用选择」，然后点「校验 IP 并打开虚拟机」。");
   Section(desktop,"出口校验失败","展开主窗口底部的「运行日志」查看原因。找不到 VPN 网卡时，检查 TUN 和独立代理地址的路由。出口不匹配时，向独立代理服务商核对固定公网 IP；确认资料后再校验。");

   var setup=Page("首次接入");
   Section(setup,"发送配对文件","进入工作机后，手动打开一次 Claude。回到 Windows 的「接入工作台」，点击「发送首次接入向导」。connect.py 含本机配对材料，请勿对外分享。");
   Section(setup,"在工作机启用","在工作机按 Alt + F2，运行 /usr/bin/python3 /mnt/CVMFILES/to-vm/connect.py 。选择需要的助手，点击「验证并接入」。完成后完全退出再打开 Claude。");
   Section(setup,"项目工具","在安装目录的 Projects 下为每个项目建立独立文件夹。打开「项目工具授权」允许或撤销某个项目的清单下载。其他项目可复用已安装工具。项目命令需要 Windows Sandbox。");
   var files=Page("传文件");
   Section(files,"从电脑发到虚拟机","打开工作机后，在 Windows 工作台点「选择文件并发送…」，或将文件拖到「电脑 → 虚拟机」区域。发送完成后，到虚拟机桌面或应用菜单打开「电脑发来的文件」。");
   Section(files,"从虚拟机取回电脑","在虚拟机里把结果保存到「发回电脑的文件」并关闭文件。回到 Windows 工作台点「取回到电脑」，再点「打开接收文件夹」。接收目录为 @ESCAPED@\\Claude-HyperV\\shared\\from-vm。");
   Section(files,"一次完成两个方向","展开「双向同步和项目打包」，点「选择待同步文件…」，再点「立即双向同步」。工作台先发送所选文件，再取回「发回电脑的文件」中的内容。未选文件时只取回。同名且内容相同的文件会跳过；同名但内容不同会提示冲突，改名后可重试。");
   Section(files,"传输盘连接","打开桌面时会自动连接传输盘；若出现「连接传输盘」按钮，点它重试。工作机运行且传输盘已连接时，断网也能传文件。");

   Action update=delegate{back.IsEnabled=pages.SelectedIndex>0;next.Content=pages.SelectedIndex==pages.Items.Count-1?"完成":"下一步";};
   pages.SelectionChanged+=delegate{update();};pages.SelectedIndex=0;update();
   back.Click+=delegate{if(pages.SelectedIndex>0)pages.SelectedIndex--;};
   next.Click+=delegate{if(pages.SelectedIndex==pages.Items.Count-1)Close();else pages.SelectedIndex++;};
   PreviewKeyDown+=(sender,args)=>{if(args.Key==Key.Escape){Close();args.Handled=true;}};
  }

  StackPanel Page(string title){
   var content=new StackPanel{Margin=new Thickness(18,6,18,16)};
   var scroll=new ScrollViewer{Content=content,HorizontalScrollBarVisibility=ScrollBarVisibility.Disabled,VerticalScrollBarVisibility=ScrollBarVisibility.Auto};
   pages.Items.Add(new TabItem{Header=title,Padding=new Thickness(10,6,10,6),Content=scroll});return content;
  }

  static void Section(Panel page,string heading,string text){
   page.Children.Add(new TextBlock{Text=heading,FontSize=16,FontWeight=FontWeights.SemiBold,TextWrapping=TextWrapping.Wrap,Margin=new Thickness(0,12,0,4)});
   page.Children.Add(new TextBlock{Text=text,TextWrapping=TextWrapping.Wrap,LineHeight=23,Foreground=Brushes.Black});
  }
 }
}
