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
   if(showProxyExample)Theme.Dress(owner); // the form for a line. It offers this guide, and both look the same
   button.Click+=delegate{
    var guide=owner.OwnedWindows.OfType<UserGuide>().FirstOrDefault();
    if(guide!=null){guide.Activate();return;}
    guide=new UserGuide(owner);
    if(showProxyExample)guide.pages.SelectedIndex=2;
    guide.Show();
   };
  }

  UserGuide(Window owner){
   Owner=owner;Title="ClaudeVM · 使用教程";ShowInTaskbar=false;
   WindowStartupLocation=WindowStartupLocation.CenterOwner;
   Width=Math.Min(660,SystemParameters.WorkArea.Width);Height=Math.Min(560,SystemParameters.WorkArea.Height);
   FontFamily=owner.FontFamily;FontSize=14;UseLayoutRounding=true;Theme.Dress(this);
   var panel=new DockPanel{Margin=new Thickness(18)};
   Content=panel;
   var buttons=new StackPanel{Orientation=Orientation.Horizontal,HorizontalAlignment=HorizontalAlignment.Right,Margin=new Thickness(0,12,0,0)};
   var back=new Button{Content="上一步",MinWidth=88,Margin=new Thickness(0,0,8,0)};
   var next=new Button{MinWidth=88,Margin=new Thickness(0),Style=Theme.Main,Padding=new Thickness(16,8,16,8)};
   buttons.Children.Add(back);buttons.Children.Add(next);DockPanel.SetDock(buttons,Dock.Bottom);panel.Children.Add(buttons);
   panel.Children.Add(pages);

   var desktop=Page("打开 Claude");
   Section(desktop,"平时怎么打开","双击桌面上的 ClaudeVM，就直接进入 Claude。虚拟机会自己启动，不用先打开这个窗口。线路用的是电脑上的 VPN 时，先连好 VPN。每次都会先核对固定出口，通过后才联网。已经打开时再双击一次，会回到原来的窗口。");
   Section(desktop,"本机文件和附件","标准模式下，直接告诉 Claude 文件路径就能查找和读取普通文件。添加附件、查看改动和管理权限都在窗口右上角的「菜单」里。右键通知区域的 ClaudeVM 图标也能打开同一份菜单。");
   Section(desktop,"第一次登录","首次部署完成后，Claude 会自动打开。用自己的 Claude 账号登录一次，以后直接双击桌面图标。点登录时会打开虚拟机里的浏览器，登录完再回到 Claude。想看虚拟机的完整桌面时，在后台管理点「打开虚拟机桌面」，会自动进入，不用输入密码。从旧版升级、又没有保存过密码的，用户名填 claude，密码填当时自己设的那个。");
   Section(desktop,"虚拟机的登录密码","安装时已经随机生成，加密保存在你的 Windows 账户里，平时用不到。虚拟机里的程序要求输入密码时，在后台管理展开「高级设置」里的「工作机登录密码」，点「查看密码」。想换一个，点「重设密码」；想自己设，点「想自己设密码」。忘了也可以重设。");
   Section(desktop,"切换到备用线路","先保存桌面内的工作，在工作台点「安全关机」。等网关和工作机都显示「已关机」，再到「高级设置」的「网络线路」里选新线路，点「切换到这条」，然后点「打开 Claude」。");
   Section(desktop,"出口校验失败","窗口顶部会写明原因和下一步。更多细节在「高级设置」的「连接详情和诊断」里。找不到 VPN 网卡时，检查 TUN 和独立代理地址的路由。出口不匹配时，向独立代理服务商核对固定公网 IP；确认资料后再校验。");

   var connect=Page("连接方式");
   Section(connect,"添加第一条线路","在已经部署网关和工作机的 Windows 电脑上，在 Claude 窗口的「菜单 → 后台管理」里打开「虚拟机、网络和诊断」，用同一 Windows 账户确认权限提示。展开「高级设置」，点「添加网络线路」。已有个人线路时，可直接查看「打开 Claude」。");
   Section(connect,"使用本机 VPN","先在 Windows 的 VPN 客户端登录并连接，开启 TUN（虚拟网卡），让独立代理的服务器地址走这条线路。回到工作台，选「使用电脑已连接的 VPN」。如果客户端只支持系统代理，可使用下面的订阅方式。");
   Section(connect,"使用自己的订阅链接","在「添加网络线路」中选「导入订阅链接」，粘贴服务商提供的 HTTPS 订阅链接，点「读取节点」并选一个兼容节点。工作台会固定使用所选节点。");
   Section(connect,"独立代理资料","两种连接方式都需要一份带固定公网出口的 SOCKS5 代理资料。普通 VPN 订阅提供连接节点；固定出口由独立代理服务商提供。");

   var proxy=Page("填写独立代理");
   Section(proxy,"一次粘贴","服务商给的是一整串时，粘贴到表单最上面，软件会自动拆开填好。支持 socks5:// 开头的一整串，也支持 地址:端口:账号:密码。");
   Section(proxy,"地址和端口","在「独立代理（SOCKS5）」下分别填服务商给的服务器地址和端口。例如，资料写成 203.0.113.8:1080 时，「服务器地址」填 203.0.113.8，「端口」填 1080。这组地址仅供示范。");
   Section(proxy,"账号和密码","两栏都填写独立代理服务商发给本人的认证资料。请勿在此处填写 Claude 账号或密码。");
   Section(proxy,"静态公网出口 IPv4（必填）","服务商须提供固定的公网出口 IPv4。即使服务器地址与出口相同，也须填写。动态或轮换地址不适用。单次校验仅确认当前出口。");
   Section(proxy,"测试线路","保存之前可以点「测试线路」。软件会经过电脑上的 VPN 登录一次代理，告诉你出口 IP，或者哪一项填错了。测试不保存线路，也不代替部署时网关的核对。订阅线路要经过订阅里的节点，不能在这里测试。");
   Section(proxy,"保存线路","网关与工作机均已关机时，点「保存、校验并打开桌面」。两个检测站看到的出口都匹配，且网络隔离检查通过后，桌面才会打开。按钮显示「保存备用线路」时可以先保存，以后按「打开 Claude」页的步骤切换。");

   var setup=Page("首次接入");
   Section(setup,"自动接入","首次部署会自动把虚拟机里的 Claude 和这台电脑连起来。标准模式下可直接读取本机普通文件，首次修改未授权文件夹时，会请你确认。");
   Section(setup,"手动连一次","没有自动连上时，后台管理会显示「连接 Claude」，先在虚拟机里打开并登录 Claude，再点它。以后要重做一次时，点 Claude 窗口的「菜单 → 后台管理 → 重新接入这台电脑」，再到打开的窗口里展开「高级设置」的「Claude 和这台电脑的连接」，点「发送首次接入向导」。发送后命令已经复制好，在工作机按 Alt + F2，粘贴并按回车。命令是 /usr/bin/python3 /mnt/CVMFILES/to-vm/connect.py 。选择需要的助手，点击「验证并接入」。connect.py 含本机配对材料，请勿对外分享。");
   Section(setup,"项目工具","打开「授权与工具」允许或撤销某个项目的清单下载。其他项目可复用已安装工具。");
   Section(setup,"本机命令","Claude 可以在你交给它的文件夹里编译、测试和启动本机预览。第一次会问你一次，要用到别的文件夹时会另外问。这些程序在 Windows 上运行，不经过虚拟机的固定出口。想让它们完全断网，在「授权与工具」里打开「严格隔离模式」。");
   var files=Page("文件夹和改动");
   Section(files,"直接使用本机路径","标准模式下，在对话中告诉 Claude 文件路径即可查找和读取普通文件。首次修改未授权文件夹时会请你确认，同意后记住。系统目录、密钥和浏览器登录数据始终受保护。");
   Section(files,"文件夹授权","如需提前授权，可把文件夹拖进 Claude 窗口，或点「菜单 → 授权文件夹」。标准模式下，工作机的「我的电脑」会列出已授权的文件夹。点「菜单 → 文件夹权限和工具」可收回授权或开启严格隔离模式。严格隔离模式下只能访问已授权的文件夹，不挂载「我的电脑」。");
   Section(files,"看清改动并撤销","Claude 改完文件后，屏幕右下角会提醒。打开「项目与改动」能看到每个文件改了哪里，勾选后点「撤销」或「保留」。撤销错了还可以点「反悔」。也可以从「菜单 → 查看改动和撤销」打开。不想要提醒时，在「菜单 → 设置」里关掉「Claude 改完文件后提醒我」。");
   Section(files,"只给一两个文件","把文件直接拖到 Claude 窗口的输入框上松开。也可以点「菜单 → 添加附件」。一次最多 10 个，合计不超过 32 MB；更大的文件请放进已经交给 Claude 的文件夹。客户端可能立即上传，接受的格式以实际预览为准。");
   Section(files,"重要项目先审阅","在「授权与工具」选中项目并点「开启先审阅」。文件工具仍可读取和提出修改建议，暂停直接写入、创建目录、还原备份和本项目的本机命令申请。此选项不限制其他 Windows 程序。");
   Section(files,"手动传文件","平时用不到。临时想把几个文件搬到工作机桌面时，展开「高级设置」里的「手动传文件和批量改副本」，点「选择文件并发送…」，再到工作机桌面打开「电脑发来的文件」。要取回时，把文件放进工作机的「发回电脑的文件」，点「取回到电脑」。接收目录为 @ESCAPED@\\Claude-HyperV\\shared\\from-vm。同名但内容不同时会提示冲突，不会覆盖。出现「连接传输盘」按钮时，点它重试。");

   var review=Page("更多用法和维护");
   Section(review,"只改副本","在「菜单 → 设置」里点「只让 Claude 改副本」，拖入本机文档，不用登录 Claude。输入查找和替换文字，预览后勾选整份文件或单独位置，导出新副本。");
   Section(review,"审阅修改建议","已授权的普通项目可以直接修改。需要先看建议时，在「菜单 → 查看改动和撤销」里点「去确认」。点「查看差异」核对原文和建议，勾选要保留的文件或段落，再点「保存」。");
   Section(review,"保留其他人的版本","文件版本变更时整批暂停。可取消勾选有冲突的文件。已保存的批次可在历史记录中撤销，操作中断时先点「核对并恢复」。");
   Section(review,"中文输入和粘贴","默认使用工作机里的拼音输入法。想用电脑上的输入法时，在「菜单 → 设置」里勾选「用 Windows 输入法打字（试用）」，以后会记住。截图和文件可以直接按 Ctrl+V。没有反应时先核对聊天框，避免重复上传，再到后台管理的「高级设置」里点「复查粘贴」。");
   Section(review,"诊断连接","在「高级设置」的「连接详情和诊断」里展开「诊断摘要」。摘要不含 IP 和账号，可以放心复制给别人看。上次校验和历史事件不代表现在的出口。");
   Section(review,"更新 ClaudeVM","先关闭 Claude 窗口和后台管理，虚拟机可以继续开着。双击新版的 ClaudeVM-Update.exe，核对安装位置，点「更新」。更新前会自动备份，想换回去时再打开它，点「退回上一版」。虚拟机、固定 IP、项目、登录和配对都不会变。");
   Section(review,"检查 Claude 更新","点「菜单 → 更新虚拟机里的 Claude」。软件会先告诉你有没有新版，你同意以后才退出 Claude 并安装，对话和登录都会保留。也可以在后台管理的「高级设置」里检查和查询进度。");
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
   page.Children.Add(new TextBlock{Text=text,TextWrapping=TextWrapping.Wrap,LineHeight=23,Foreground=new SolidColorBrush(Color.FromRgb(72,69,61))});
  }
 }
}
