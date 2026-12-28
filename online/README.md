# ClaudeVM 1.7 联网安装

[下载 Windows x64 安装器](https://github.com/qinl0830-maker/claudevm-hyperv/releases/download/v1.7.0/ClaudeVM-Setup.exe) · [查看发行页](https://github.com/qinl0830-maker/claudevm-hyperv/releases/tag/v1.7.0) · [部署要求](../docs/使用指南.md#部署前检查)

## 核对文件

把 `ClaudeVM-Setup.exe` 和 [SHA256.txt](https://github.com/qinl0830-maker/claudevm-hyperv/releases/download/v1.7.0/SHA256.txt) 放在同一目录，在该目录打开 PowerShell。

```powershell
Get-FileHash -Algorithm SHA256 -LiteralPath .\ClaudeVM-Setup.exe
Get-Content -LiteralPath .\SHA256.txt
```

比对同名文件的完整摘要，大小写可以不同。如有差异，停止运行。联网安装器未做 Windows 代码签名。摘要能帮助检查文件一致性，无法代替发布者身份验证。

## 全新安装

1. 用普通用户权限双击安装器。无需另装 Python 或手动准备镜像。
2. 为准备目录选择本机 NTFS 固定磁盘上的专用文件夹，至少留出 16 GiB。点击 **下载并准备**。此阶段使用 Windows 当前网络访问上游，无需填写 Claude 账号或线路。固定出口保护适用于随后部署的虚拟机环境。
3. 下载量约 1.67 GB。校验成功后点击 **打开安装向导**，为正式安装选择另一个空目录。虚拟磁盘增长和项目文件还需另留空间。
4. 按[首次设置](../docs/使用指南.md#安装与首次设置)配置自己的固定公网 IPv4 和线路，在工作机里登录。已有同名虚拟机的电脑请勿重复部署。

下载中断后，重新打开安装器，选择原准备目录。安装器会校验并复用已完整下载的文件和通过验证的大文件分段。部署完成后，准备目录中的缓存和本地安装包可按需保留。正式安装目录包含项目、线路和虚拟磁盘，请妥善保管。

## 依赖来源

| 来源 | 安装材料 | 核对方式 |
| --- | --- | --- |
| [Python](https://www.python.org/downloads/windows/) 和 [PyPI](https://pypi.org/) | CPython 3.13.15 x64 嵌入包、指定版本的 Python 库 | 文件大小、固定 SHA-256。只解包，不运行软件包安装脚本 |
| [Debian](https://cloud.debian.org/images/cloud/trixie/) | Debian 13 网关镜像、软件包和索引 | 固定 SHA-256、镜像 SHA-512 和软件包索引。Debian 系统内由 APT 验证签名 |
| [Ubuntu](https://cloud-images.ubuntu.com/releases/noble/) 和 [Mozilla](https://packages.mozilla.org/) | Ubuntu 24.04 工作机镜像、桌面组件、Firefox | 固定摘要、镜像清单签名、软件源签名及包摘要 |
| [Anthropic](https://support.claude.com/en/articles/10065433-install-claude-desktop) | Claude Desktop for Linux 20.3155.1 | 指定公钥及指纹、签名、索引有效期、架构、版本、大小和 SHA-256 |
| [Mihomo](https://github.com/MetaCubeX/mihomo/releases/tag/v1.19.34) | Windows 和 Linux 中继组件 | 指定版本、发行资产摘要和 Windows 可执行文件摘要 |

[downloads.json](downloads.json) 和 [ws-packages.txt](../ws-packages.txt) 共固定 577 个文件，另行读取 Anthropic 和 Mozilla 的当前签名索引。Debian 可能将下载请求转到其镜像节点。部分软件包有官方历史快照作为备用来源。

**签名、版本或摘要不匹配时会停止。** 请检查系统时间、可用空间和提示中的官方站点。上游若移除指定版本或更换签名密钥，需要维护者核对清单并发布新版本。请勿手动替换文件或关闭证书检查。

公开安装器包含项目代码、界面资源和依赖清单。完整介质由使用者在本机生成，不作为公开发行资产上传。各软件使用条件见[依赖说明](../DEPENDENCIES.md)。

## 从源码构建联网安装器

在 Windows x64 上使用 Python 3.13 和系统 .NET Framework 4.x 编译器。在仓库根目录执行下列命令，输出目录须尚未创建且位于仓库外。

```powershell
python -I -B -X utf8 .\online\build_online.py ..\online-build
python -B -X utf8 -m unittest -v test_online
```

编译引导程序和运行上述单元测试无需下载系统介质。联网安装器另有两个供维护者验证的参数。

| 参数 | 行为 |
| --- | --- |
| `--verify` | 检查内嵌项目文件，成功返回 0。不会下载依赖或创建虚拟机 |
| `--prepare-only <目录>` | 联网准备并校验本地完整安装包，成功返回 0。不会打开正式安装窗口或执行部署 |

清单格式参考 [WinGet](https://github.com/microsoft/winget-pkgs) 和 [Scoop Main](https://github.com/ScoopInstaller/Main) 的版本和文件摘要做法。引导程序使用系统 .NET Framework 和官方嵌入式 Python，无需额外安装包管理器。离线构建与检查见[构建指南](../BUILD.md)。
