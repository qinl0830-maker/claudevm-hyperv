<h1 align="center">ClaudeVM · 固定 IP 保护</h1>

<p align="center"><strong>检测到出口 IP 不符，自动切断 Claude 的网络。核验通过后再恢复。</strong><br>
自备固定公网 IPv4。ClaudeVM 在联网前核对 IP 和 DNS，运行中定期复查。</p>

<p align="center">
  <strong><a href="https://github.com/qinl0830-maker/claudevm-hyperv/releases/download/v1.7.0/ClaudeVM-Setup.exe">下载 Windows x64 安装包 · 1.7</a></strong> ·
  <a href="docs/使用指南.md#安装与首次设置">首次设置</a> ·
  <a href="ACCEPTANCE.md#出口变化与断连测试">断网测试</a> ·
  <a href="docs/使用指南.md#打开-windows-项目">本机项目</a> ·
  <a href="docs/使用指南.md#常见问题">常见问题</a>
</p>

![ClaudeVM 界面示意，左侧是 Windows 桌面快捷方式，右侧是 Claude 的新对话窗口和中文输入框](docs/images/claude-window.png)

## 为什么用 ClaudeVM

从 Wi-Fi 切到手机热点，或合盖后重新打开电脑，VPN 可能已经连上，**Claude 的公网出口却变了**。ClaudeVM 会向两个检测点查询实际出口，与预设 IP 比对。触发保护时断开的是虚拟机网关的外网连接，Windows 上的其他应用仍可使用原网络。

首次设置后，**双击 Windows 桌面图标就能打开官方 Claude Desktop**。两台 Hyper-V 虚拟机在后台运行，一台运行 Claude，另一台负责网络校验和断网保护。Claude Code 可以直接修改已授权的本机项目，文件留在原目录。

## 主要功能

| ClaudeVM | 日常使用 |
| --- | --- |
| 网络保护 | 网关检查固定 IPv4、DNS 和防火墙，阻断 IPv6。个别探测超时会先重试一次。 |
| 桌面操作 | 用 Windows 输入法打中文，粘贴截图，拖入附件。最小化后双击图标回到原窗口。 |
| 本机项目 | 标准模式下，在支持的「添加文件夹」入口用 Windows 选框授权项目，或从「我的电脑」打开已授权文件夹。 |
| 运行命令 | 另行授权后，可跨子目录调用本机 Python、Node.js 和 Git，跑测试、开预览。 |
| 改动撤销 | 修改前自动备份。在「查看改动和撤销」中按项目整批撤销[已备份的改动](docs/1.6-工作目录.md#改动记录)。 |
| 严格隔离 | 文件工具只能访问已添加的目录，关闭「我的电脑」挂载和本机预览。 |

> **网络保护范围**　定期检查无法排除两次检查之间的短暂变化。固定出口保护适用于虚拟机里的 Claude。标准模式下，在 Windows 上运行的程序可能使用电脑自己的网络。详见[线路检查](docs/使用指南.md#切换线路与唤醒)和[命令权限](docs/使用指南.md#标准模式和严格隔离模式)。

### 用 Claude Code 修改本机网站

在「菜单 → 添加文件夹」中授权网站项目，从 Claude Code 的「我的电脑」打开它。允许本机命令后，试试下面这条指令。

> 修复首页在手机上横向滚动的问题。跑一遍现有测试，启动本地预览，把预览地址和改动的文件列给我。

用 Windows 浏览器打开预览地址检查效果。不满意时，在 ClaudeVM 菜单里查看改动，选择要撤销的那一批。

## 开始使用

ClaudeVM **1.7 正式版**　[联网安装包](https://github.com/qinl0830-maker/claudevm-hyperv/releases/download/v1.7.0/ClaudeVM-Setup.exe) · [完整源码](https://github.com/qinl0830-maker/claudevm-hyperv/releases/download/v1.7.0/ClaudeVM-1.7-source.zip) · [SHA-256](https://github.com/qinl0830-maker/claudevm-hyperv/releases/download/v1.7.0/SHA256.txt) · [发行说明](https://github.com/qinl0830-maker/claudevm-hyperv/releases/tag/v1.7.0)

1. [检查电脑配置](docs/使用指南.md#部署前检查)。需要 Windows 10/11 专业版或企业版（x64），并启用 Hyper-V。
2. 准备 Claude 账号、具有固定公网 IPv4 出口的 SOCKS5 代理，以及支持 TUN 的 VPN 或兼容的 HTTPS 订阅。
3. 双击 `ClaudeVM-Setup.exe`，点击 **下载并准备**。安装器会通过 Windows 当前网络从官方来源下载约 1.67 GB，校验后点击 **打开安装向导**，按[首次设置](docs/使用指南.md#安装与首次设置)完成部署和登录。

**仅用于全新安装。** 准备目录至少留出 16 GiB，安装和虚拟机数据另需空间。已有 ClaudeVM 的电脑请勿重复部署。安装器未做 Windows 代码签名，运行前请[核对 SHA-256](online/README.md#核对文件)。

[Windows 文件选择](docs/1.7-Windows选框.md) · [视频抽帧](docs/1.6-离线视频审阅.md) · [更新 Claude](docs/使用指南.md#检查-claude-桌面端更新) · [验收与维护](ACCEPTANCE.md) · [MIT 许可证](LICENSE)

ClaudeVM 是独立社区项目，与 Anthropic 无隶属关系。
