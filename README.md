<h1 align="center">ClaudeVM</h1>

<p align="center">双击 Windows 桌面上的 ClaudeVM，直接打开官方 Claude Desktop。</p>

<p align="center">
  <a href="BUILD.md">构建指南</a> ·
  <a href="docs/使用指南.md#从源码到第一次使用">首次设置</a> ·
  <a href="docs/使用指南.md#打开-windows-项目">本机项目</a> ·
  <a href="docs/使用指南.md#常见问题">常见问题</a>
</p>

![ClaudeVM 界面示意，左侧是 Windows 桌面快捷方式，右侧是 Claude 的新对话窗口和中文输入框](docs/images/claude-window.png)

## 日常使用

首次设置完成后，虚拟机会在后台自动启动。固定出口 IPv4 和 DNS 核验通过后，Claude 才能联网。

- **聊天**　用 Windows 输入法打中文，按 `Ctrl + V` 粘贴截图，或把文件拖进对话框。
- **写代码**　在[标准模式](docs/使用指南.md#标准模式和严格隔离模式)下，点「菜单 → 添加文件夹」授权 Windows 项目。在 Claude Code 的「我的电脑」里就能打开它。
- **回到对话**　窗口最小化后，再双击桌面图标就能回到原窗口。

## 使用前准备

**1.6 正式修订版**　此仓库仅提供源码，暂无安装包下载。

使用 Windows 10/11 专业版或企业版（x64），启用 Hyper-V。请自备 Claude 账号、具有固定公网 IPv4 出口的 SOCKS5 代理，以及支持 TUN 的 VPN 或兼容的 HTTPS 订阅。

ClaudeVM 是独立社区项目，与 Anthropic 无隶属关系。
