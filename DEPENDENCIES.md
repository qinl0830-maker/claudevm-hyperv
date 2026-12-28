# 依赖与交付范围

原创代码的 [MIT 许可证](LICENSE) 署名为 qinl0830-maker。公开发布源码和[联网安装器](online/README.md)。安装器内置项目代码、界面资源和依赖清单。运行后按用户选择从上游获取软件，在本地生成完整安装包。外部依赖的许可证、使用条款及署名要求单独适用。

## 选型记录

2026 年 12 月 12 日核查了 [Scoop Main](https://github.com/ScoopInstaller/Main) 与 [WinGet 清单库](https://github.com/microsoft/winget-pkgs)。两个清单库仍在维护，分别标明 Unlicense 和 MIT。项目采用固定版本、下载地址、SHA-256 和目标文件名的清单。无需在宿主机安装包管理器，也不会执行上游安装脚本。清单库许可证不代表清单中所有软件的授权。

## 1.0 的选型与适配

2026 年 12 月 22 日核对了以下项目及其上游记录。三者仍在维护。本轮未将第三方工具、代码或服务加入文件工作台。

- [PowerToys](https://github.com/microsoft/PowerToys) 采用 MIT 许可证。[版本记录](https://github.com/microsoft/PowerToys/releases)与[高级粘贴文档](https://learn.microsoft.com/en-us/windows/powertoys/advanced-paste)用于核对交互方式。ClaudeVM 沿用独立窗口的按键和前台检查，无需安装常驻的全局剪贴板管理器。
- [WinMerge](https://github.com/WinMerge/winmerge) 采用 GPL-2.0 许可证。[发布记录](https://github.com/WinMerge/winmerge/releases)用于核实版本。另装比较器仍需解决 Office 段落、单元格和幻灯片的定位与写回，因此直接复用现有文档读取器和审阅窗口。
- [.NET WPF](https://github.com/dotnet/wpf) 采用 MIT 许可证。[新版 WPF](https://github.com/dotnet/wpf/releases)面向现代 .NET。为保持现有安装依赖，开始页、文件工作台和审阅界面继续使用 Windows 自带的 .NET Framework 4.x 组件，文件输入遵循 [WPF 拖放事件](https://learn.microsoft.com/en-us/dotnet/desktop/wpf/advanced/drag-and-drop-overview)。

## 0.96 的本地开发依赖

- 离线样本使用 [python-docx](https://github.com/python-openxml/python-docx) 和 [python-pptx](https://github.com/scanny/python-pptx) 生成文档和演示稿，两者采用 MIT 许可证。工作表由 [XlsxWriter](https://github.com/jmcnamara/XlsxWriter) 生成，采用 BSD-2-Clause 许可证。它们只在构建体验样本及测试时使用，阅读和写回沿用现有 OOXML 模块。本轮版本分别为 1.2.0、1.0.2、3.3.3。
- 审阅界面参考 [VS Code 的逐项审阅流程](https://github.com/microsoft/vscode-docs/blob/main/docs/agents/run/review-code-edits.md)。采用现有 WPF 技术栈，未复制编辑器代码。剪贴板沿用现有 Windows 和工作机组件，无需安装其他剪贴板管理器。
- 客户端更新采用 [Claude 官方 Linux 安装方式](https://support.claude.com/en/articles/10065433-install-claude-desktop)对应的已配置软件源，调用 Ubuntu 工作机已有的 [APT 软件包工具](https://manpages.ubuntu.com/manpages/noble/en/man8/apt-get.8.html)及[签名验证](https://manpages.ubuntu.com/manpages/noble/en/man8/apt-secure.8.html)。密钥变更、依赖范围扩大或无法核对时停止，需要人工复核。
- 系统要求参考 [Microsoft Hyper-V 硬件要求](https://learn.microsoft.com/en-us/windows-server/virtualization/hyper-v/host-hardware-requirements)。安装前检查只适用于当前本机条件，无法判断公网线路和远端账号的可用性。

## 源码检查和审批窗口

- 工作台审批窗口沿用项目现有的 .NET Framework Windows Forms 和本机 C# 编译器。未复制上游源码、引入 Tk 或增加桌面运行时依赖。技术参考见 [Windows Forms](https://github.com/dotnet/winforms)。
- 源码工作流以完整提交号引用 [actions/checkout](https://github.com/actions/checkout/commit/3d3c42e5aac5ba805825da76410c181273ba90b1) 和 [actions/setup-python](https://github.com/actions/setup-python/commit/6d4fd22b20465ccc0f7354476588e8df7c9ca0e0)，更新时核对官方发布记录。参见 [GitHub Actions 安全使用说明](https://docs.github.com/en/actions/reference/security/secure-use)。
- [Gitleaks](https://github.com/gitleaks/gitleaks) 仅用于发布前本地检查，不随源码或安装包分发。

## 工具清单

| 工具 | 版本 | 沙箱用途 |
| --- | --- | --- |
| [fd](https://github.com/sharkdp/fd/releases/tag/v10.5.2) | 10.5.2 | 文件查找 |
| [dust](https://github.com/bootandy/dust/releases/tag/v1.2.8) | 1.2.8 | 统计可见文件大小 |
| [jq](https://github.com/jqlang/jq/releases/tag/jq-1.8.2) | 1.8.2 | JSON 查询 |
| [oxipng](https://github.com/oxipng/oxipng/releases/tag/v10.2.1) | 10.2.1 | PNG 优化 |
| [jpegoptim](https://github.com/tjko/jpegoptim/releases/tag/v1.5.6) | 1.5.6 | JPEG 优化 |
| [hyperfine](https://github.com/sharkdp/hyperfine/releases/tag/v2.0.0) | 2.0.0 | 计时测试 |

程序的[宿主机清单](src/Claude-HostFiles/verified_fetch.py)和[工作机清单](src/Claude-HostFiles/dev/client.in)须同时更新。测试检查两端的版本摘要与地址是否一致。六种程序不随源码分发。工作机只取核准的发布文件，Windows 端复核大小、摘要和目标条目后才允许放进共用工具目录。禁网沙箱仅获得只读工具映射。

## 工作机里的工具

1.4 起，工作机助手可以自己准备处理 Office、PDF、图片、数据、视频、文档转换、JavaScript 和压缩包的工具。安装包不附带这些文件，用到时才从 [PyPI](https://pypi.org) 下载，经过工作机原来的网络。

37 个包的版本、大小、SHA-256 和许可证固定在 `toolbox.py` 的清单里。大多数是 MIT、BSD、Apache 或 PSF 许可，py7zr、pybcj、pyppmd、inflate64 和 multivolumefile 是 LGPL。ffmpeg、pandoc 和 Node.js 的程序来自 imageio-ffmpeg、pypandoc-binary 和 nodejs-wheel-binaries 这三个包，程序本身另有许可：ffmpeg 和 pandoc 是 GPL，Node.js 是 MIT。因为由用户的工作机直接取得，ClaudeVM 不分发它们。

准备时只解开文件，不运行安装脚本，不使用管理员权限，不改动系统自带的 Python。更新清单时，要重新核对每个包的摘要和许可证。

## 本地介质

| 组件 | 当前交付决定 |
| --- | --- |
| [Claude 桌面端](https://www.anthropic.com/legal/consumer-terms) | 使用者按适用条款从有权使用的渠道获取。未确认可公开分发含客户端的镜像 |
| [Mihomo](https://github.com/MetaCubeX/mihomo/blob/v1.19.34/LICENSE) | 上游提供 GPL v3 许可文本。二进制发布前须核对适用许可、对应源码及分发材料 |
| [CPython 嵌入包](https://www.python.org/downloads/windows/) 和运行库 | 保留原始许可。运行库取自构建输入的 Python 目录，装在本地工具目录。发布前需单独复核 |
| Debian、Ubuntu、软件包、字体及其他资源 | 来源及签名核对方法见 [构建说明](BUILD.md)。逐包核对许可、商标与再分发条件后才能决定公开范围 |
| Python 依赖 | 版本见 [requirements.txt](requirements.txt) 和 [requirements-disk.txt](requirements-disk.txt)。不要分发个人 Python 环境或缓存 |

二进制签名、完整物料清单和再分发审核均未完成。安装包自校验用于核对内嵌文件。接收者还需要从可信渠道取得安装程序的摘要，单独核对来源。

