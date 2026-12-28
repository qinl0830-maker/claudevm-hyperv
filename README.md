# ClaudeVM

在 Windows 上双击 **ClaudeVM**，打开官方 Claude Desktop。首次设置完成后，虚拟机在后台启动，固定出口 IP 和 DNS 核验通过后，Claude 才能联网。

## 日常使用

- **聊天**　用 Windows 输入法打中文，按 `Ctrl + V` 粘贴截图，或把文件拖进对话框。
- **写代码**　在标准模式下，点「菜单 → 添加文件夹」授权 Windows 项目。在 Claude Code 的「我的电脑」里就能打开它。
- **回到对话**　窗口最小化后，再双击桌面图标就能回到原窗口。

## 第一次使用

使用 Windows 10/11 专业版或企业版（x64），启用 Hyper-V。请自备 Claude 账号、具有固定公网 IPv4 出口的 SOCKS5 代理，以及支持 TUN 的 VPN 或兼容的 HTTPS 订阅。

**1.6 正式修订版**　此仓库仅提供源码，暂无安装包下载。

[构建说明](BUILD.md) · [首次设置](docs/使用指南.md#从源码到第一次使用) · [文件与命令权限](docs/使用指南.md#标准模式和严格隔离模式) · [常见问题](docs/使用指南.md#常见问题)

ClaudeVM 是独立社区项目，与 Anthropic 无隶属关系。
