# 依赖与交付范围

原创代码的 [MIT 许可证](LICENSE) 署名为 qinl0830-maker。源码包和本机构建的安装程序分别管理。公开候选物只包含源码、文档、图标和测试。外部依赖的许可证、使用条款及署名要求单独适用。

## 选型记录

2026 年 12 月 12 日核查了 [Scoop Main](https://github.com/ScoopInstaller/Main) 与 [WinGet 清单库](https://github.com/microsoft/winget-pkgs)。两个清单库仍在维护，分别标明 Unlicense 和 MIT。项目采用固定版本、下载地址、SHA-256 和目标文件名的清单。无需在宿主机安装包管理器，也不会执行上游安装脚本。清单库许可证不代表清单中所有软件的授权。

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

## 本地介质

| 组件 | 当前交付决定 |
| --- | --- |
| [Claude 桌面端](https://www.anthropic.com/legal/consumer-terms) | 使用者按适用条款从有权使用的渠道获取。未确认可公开分发含客户端的镜像 |
| [Mihomo](https://github.com/MetaCubeX/mihomo/blob/v1.19.34/LICENSE) | 上游提供 GPL v3 许可文本。二进制发布前须核对适用许可、对应源码及分发材料 |
| [CPython 嵌入包](https://www.python.org/downloads/windows/) 和运行库 | 保留原始许可。运行库取自构建输入的 Python 目录，装在本地工具目录。发布前需单独复核 |
| Debian、Ubuntu、软件包、字体及其他资源 | 来源及签名核对方法见 [构建说明](BUILD.md)。逐包核对许可、商标与再分发条件后才能决定公开范围 |
| Python 依赖 | 版本见 [requirements.txt](requirements.txt) 和 [requirements-disk.txt](requirements-disk.txt)。不要分发个人 Python 环境或缓存 |

二进制签名、完整物料清单和再分发审核均未完成。安装包自校验用于核对内嵌文件。接收者还需要从可信渠道取得安装程序的摘要，单独核对来源。

