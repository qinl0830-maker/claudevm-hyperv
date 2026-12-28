# 源码构建与验证

**直接安装 1.7**　下载[联网安装器](https://github.com/qinl0830-maker/claudevm-hyperv/releases/download/v1.7.0/ClaudeVM-Setup.exe)，按[安装说明](online/README.md)操作。下文用于开发和离线验证。只构建可公开分发的项目引导程序时，见[从源码构建联网安装器](online/README.md#从源码构建联网安装器)。

构建目标为 Windows x64。本地编译依赖 .NET Framework 4.x 的 x64 C# 编译器、WPF 和 Hyper-V 管理组件。使用普通用户权限，在本地固定磁盘上准备三个互相独立的目录，分别存放 Git 仓库、依赖输入和构建输出。输出目录必须尚未创建。

当前源码已包含[工作台审批组件](ACCEPTANCE.md#工作台审批)。请从零构建，旧安装包不会随源码更新。编译检查不代表双机部署或实际发布已验证。

## 安装前检查和离线体验

先决定要检查 Windows 条件，还是体验文件审阅。两种方式都不需要创建虚拟机。所有示例在源码目录中运行，输出目录要使用新的路径。

**只检查环境**　无需下载虚拟机镜像。在有 Python 3.13 和 .NET Framework 编译器的 Windows x64 上运行

```powershell
python -B build.py --preflight-only ..\check
& '..\check\ClaudeVM-Check.exe'
```

小程序检查本机虚拟化、内存、处理器、Hyper-V 组件、服务与磁盘，列出沙盒入口和静态出口要求。它不设置线路，不校验外部 IP 或 DNS。磁盘为估算值，完整安装器会从包内清单计算实际展开空间。

**只试文件审阅和项目概况**　先安装下节的样本生成依赖，按照第 2 节准备独立的 `inputs\tools\setup-python`，并将同架构的 lxml 和 Pillow 安装到 `inputs\tools\py`。无需 Debian、Ubuntu、Claude 软件包或中继程序。

```powershell
python -B build_trial.py ..\inputs ..\trial
& '..\trial\离线审阅\开始审阅.exe' --verify
& '..\trial\离线审阅\开始审阅.exe'
& '..\trial\离线审阅\文件工作台.exe' --project
```

保留完整「离线审阅」目录。「开始审阅」初次运行会创建三份独立样本。「文件工作台」可直接拖入自己的文件并导出副本。查看[操作范围及恢复方法](docs/review.md)。不要用个人项目替换样本目录。体验程序仅用于本地验证。

**离线窗口验收**　准备好轻量版构建依赖后，在有写入权限的源码父目录中预留约 100 MiB 临时空间。以普通用户在源码目录执行

```powershell
python -B verify_native.py ..\inputs
```

脚本重新构建临时轻量包，核对两个启动器，依次测试开始页、项目概况与目录边界、连接状态摘要、附件面板、文件工作台、勾选写回与撤销、同一文件多处预览。窗口在测试进程内运行，使用生成的文档和模拟附件接收端，不读取个人项目、Claude 会话或系统剪贴板。成功时最后一行以 `PASS built trial` 开头。

**生成开始页**　将下面的输出目录换成新的本地目录。把「离线审阅」复制为「文件工作台」。轻量版不需要安装介质。如要显示完整安装入口，先完成第 4 节，并将自己的完整安装包放在 `..\desktop\安装程序\ClaudeVM-Setup.exe`，再编译开始页。

```powershell
New-Item -ItemType Directory -Path ..\desktop
Copy-Item -LiteralPath '..\trial\离线审阅' -Destination '..\desktop\文件工作台' -Recurse
python -B build_home.py ..\desktop
$entry = Start-Process -FilePath '..\desktop\ClaudeVM.exe' -ArgumentList '--verify' -PassThru -Wait -WindowStyle Hidden
if ($entry.ExitCode -ne 0) { throw '开始页组件核对失败' }
```

开始页在本地核对所选程序的 SHA-256。补装或替换程序后，请在新目录重新生成开始页。此校验不能替代发布者签名。安装前检查工具和完整安装程序支持 `--report`，通过标准输出返回固定字段。可传入一个待选安装路径，返回值 0 表示已检查的必需项通过，3 表示条件不足。未传目录时不检查磁盘空间，公网和 DNS 始终列为未测。图形程序建议以等待进程结束并读取退出码的方式调用。

**复核审阅步骤**　以下命令在生成的临时副本上测试两种操作方式，无需启动虚拟机。`single` 使用逐处定位，`all` 使用多处选择。两条命令运行当前源码。历史计时使用了各自独立版本，见[对照记录](docs/compare.md)。

```powershell
python -B compare_review.py samples ..\review-samples
python -B compare_review.py single ..\review-samples
python -B compare_review.py all ..\review-samples
```

## 只构建更新包

本次更新包附带 Claude Desktop 20.3155.1 离线盘。构建使用离线工具的 Python、pycdlib、PGPy 和经过核验的 inputs/media/claude-apt 目录，无需两台虚拟机的基础镜像。运行工具套件的 run.py update 时自动使用同一套件的 inputs。单独运行时显式提供输入路径。

```powershell
python -I -B -X utf8 build.py --update-only ..\inputs ..\update
```

生成 ClaudeVM-Update.exe 和 SHA256.txt。两个构建入口都先核验发布签名、索引有效期、软件包版本和摘要。更新包的 Claude-HyperV/ClaudeDesktop.iso 仅含两份维护脚本和五份官方签名材料及安装文件，不含自动启动项。升级基准版本时，一并更新 client_media.py 中的固定版本和五个摘要，重新核查签名和包清单。旧签名索引过期后停止构建。

复用项目自带的 [pycdlib](https://github.com/clalancette/pycdlib)（LGPL-2.1）和 [PGPy](https://github.com/SecurityInnovation/PGPy)（BSD-3-Clause），没有新增运行时依赖。pycdlib 仍有[新版本发布](https://pypi.org/project/pycdlib/)，[PGPy 最近的稳定版](https://pypi.org/project/PGPy/)发布时间较早。工作机维护时还会用系统 gpgv 对原始签名重新核验。[官方 Linux 客户端说明](https://code.claude.com/docs/en/desktop-linux)列出支持的平台和安装方式。

使用以下命令在新目录演练升级和回退。

```powershell
python -B test_native\install_lab.py <1.1 源码目录> ..\update ..\update-lab
```

多会话排队和并行的测试是 `test_native/queue_lanes.py`，只能在 Linux 上运行，用法写在文件开头。

## 1. 运行离线单元测试

在仓库根目录使用 64 位 Python 3.13 运行以下命令。安装依赖需要联网，测试本身不建立网络连接。

```powershell
python -m pip install PyYAML cryptography psutil lxml Pillow python-docx python-pptx XlsxWriter
python -B -m unittest discover -v
python -B src/Claude-HostFiles/view/test_view.py
```

在 Windows PowerShell 5.1 和 PowerShell 7 中各执行一次以下命令。脚本提取待测代码并模拟外部依赖。如组织策略禁止执行脚本，请在允许执行这些测试的独立环境复核，保留本机策略。无需部署、登录或启用虚拟机。

```powershell
.\test_guard.ps1
.\test_watch_loop.ps1
.\test_guard_wire.ps1
.\test_update.ps1
```

测试使用模拟出口、模拟 DNS 和模拟防火墙结果。测试地址只用于本地比较，不能作为实际出口配置。GitHub Actions 安装测试依赖需要网络。工作流会在临时目录编译并校验引导程序，不执行双机部署或发布操作。

部分 Windows Server 镜像禁止 AppContainer 打开系统空设备 NUL。[Git for Windows 启动时会打开该设备](https://github.com/git-for-windows/git/blob/main/setup.c#L2162-L2173)。仅当服务器上的系统命令和受限 Git 都明确报告拒绝访问，且未切换成本机执行时，测试才将受限 Git 提交标记为跳过。Windows 10/11 桌面端仍需在隔离环境里完成真实的 Git 初始化、提交和历史查询。标准模式的跨项目测试另行验证 Git、Python 和 Node.js。

## 2. 准备运行环境

下文以仓库旁的 `inputs` 为依赖目录。请从空目录开始，只放入需要的依赖。构建程序会复制指定工具目录中的内容。不要指向正在使用的 Python 环境、用户主目录或已部署的虚拟机目录。

| 输入路径 | 来源与操作 |
| --- | --- |
| `tools/setup-python/` | 解压 [CPython 3.13 Windows embeddable package (64-bit)](https://www.python.org/downloads/windows/)，保留 python.exe、pythonw.exe、vcruntime140.dll、vcruntime140_1.dll 和许可证文件，使其直接位于此目录。构建时在副本中生成 python313._pth |
| `tools/py/` | 按下方命令安装宿主和介质依赖 |
| `tools/bootstrap-reader/` | 按下方命令安装磁盘读取依赖 |
| `tools/relay/mihomo.exe` | 从 [Mihomo v1.19.34](https://github.com/MetaCubeX/mihomo/releases/tag/v1.19.34) 下载 `mihomo-windows-amd64-compatible-v1.19.34.zip`，解压后将可执行文件重命名。程序核对解压后的 SHA-256 |

```powershell
python -m pip install --no-compile --target ..\inputs\tools\py -r requirements.txt
python -m pip install --no-compile --target ..\inputs\tools\bootstrap-reader -r requirements-disk.txt
python -B build.py ..\inputs ..\compile-check --compile-only
& '..\compile-check\stage\Claude-HyperV\tools\setup-python\python.exe' -I -B -X utf8 .\verify_stage.py '..\compile-check\stage'
```

这一步用 .NET Framework 编译工作台、独立窗口和本机审批程序，核对审批程序的 SHA-256，在一次性目录中生成配对材料，验证文件新建、读写、恢复和越界拒绝。请勿发布这个目录。可执行文件的编译测试不需要准备虚拟机镜像。

## 3. 准备介质

下表中的路径均相对于 `inputs/media/`。版本和哈希会随上游发布变化，优先保留经验证的原始文件。最新文件与固定摘要不符时停止构建，先核对来源、签名和兼容性。

| 输入 | 内容 |
| --- | --- |
| `debian.tar.xz` | [Debian 13 的 generic amd64 云镜像](https://cloud.debian.org/images/cloud/trixie/)，原始文件名 debian-13-generic-amd64.tar.xz。版本摘要见 [media.py](src/Claude-HyperV/host/media.py) |
| `mihomo.gz` | 同一上游版本的 `mihomo-linux-amd64-compatible-v1.19.34.gz`，保留 gzip 格式 |
| `repo/` | [Debian trixie](https://deb.debian.org/debian/dists/trixie/) 的签名索引及其对应依赖包，保留 dists 和 pool 层级，详见下文 |
| `ws-ubuntu-noble.img` | [Ubuntu 24.04 amd64 官方云镜像](https://cloud-images.ubuntu.com/releases/noble/release/)，原文件 ubuntu-24.04-server-cloudimg-amd64.img |
| `ubuntu-sums`、`ubuntu-sums.gpg`、`ubuntu-cloud-signing.asc` | 同一批次的 SHA256SUMS、SHA256SUMS.gpg 和 Ubuntu 云镜像签名公钥。指纹与签名检查见 [ws_media.py](src/Claude-HyperV/host/ws_media.py) |
| `mozilla-desktop-signing.asc` | [Mozilla APT 签名公钥](https://packages.mozilla.org/apt/repo-signing-key.gpg)，校验指纹后使用 |
| `ws-packages/` | 工作机桌面用的 Ubuntu 和 Mozilla 官方软件包，以及它们的签名目录和公钥，见[工作机软件包](#工作机软件包) |
| `ws-exfat-fuse.deb` | Ubuntu Noble amd64 的 exfat-fuse 包。固定摘要见 [session_media.py](src/Claude-HyperV/host/session_media.py) |
| `claude-apt/` | 通过有权使用的 [Claude 桌面软件源](https://downloads.claude.ai/claude-desktop/apt/stable/) 获取 key.asc、Release、Release.gpg、未压缩的 main/binary-amd64/Packages 和对应的 claude-desktop.deb。五个文件平铺在该目录。构建时校验公钥指纹、Release 签名、索引摘要及包摘要 |

### Debian 离线依赖

准备 `repo/dists/trixie/InRelease`、`repo/dists/trixie/main/binary-amd64/Packages.xz` 和 `repo/dists/trixie/main/binary-all/Packages.xz`。先用 Debian 官方密钥独立核验 InRelease 签名。包缓存仅包含 [repo.py](src/Claude-HyperV/host/repo.py) 选出的 nftables、unbound、tcpdump、curl、ca-certificates 及依赖。

已有完整缓存时可直接构建。需要下载依赖时，将经过核验的 InRelease 和 amd64 索引放入临时工作区，再运行下载脚本。此操作会联网。

```powershell
$cache = '..\inputs\media\repo\dists\trixie'
New-Item -ItemType Directory -Force ..\inputs\host, ..\inputs\tmp | Out-Null
Copy-Item .\src\Claude-HyperV\host\repo.py ..\inputs\host\repo.py
Copy-Item "$cache\InRelease" ..\inputs\tmp\InRelease
Copy-Item "$cache\main\binary-amd64\Packages.xz" ..\inputs\tmp\Packages.xz
python -B ..\inputs\host\repo.py
```

### 工作机软件包

首次安装光盘自带桌面要用的软件包，444 个，约 389 MB。文件不进 Git，[ws-packages.txt](ws-packages.txt) 固定每个包的版本、大小、SHA-256 和来源地址。

| 位置 | 内容 |
| --- | --- |
| `ws-packages/files/` | 软件包，文件名和 apt 缓存里的一样 |
| `ws-packages/lists/` | 下载当天 Ubuntu 和 Mozilla 的签名目录，只有 main 和 universe |
| `ws-packages/keys/` | 两把公钥。Ubuntu 软件源的 2018 年公钥取自已核验云镜像里的 `/usr/share/keyrings/ubuntu-archive-keyring.gpg`，去掉了 gpg 的信任记录。指纹固定在 [ws_packages.py](src/Claude-HyperV/host/ws_packages.py) |

构建时核对目录的签名和摘要，再逐个核对文件。多一个、少一个或内容不符都会停止。这一步不联网。工作机安装时还会用当天的签名目录再核对一遍，见 [first_packages.py](src/Claude-HyperV/workstation/first_packages.py)。

更新到当天的版本。此操作会联网，只下载有变化的包：

```powershell
python -B src/Claude-HyperV/host/ws_packages.py --refresh ws-packages.txt ..\inputs\media\ws-packages
```

更新后，用真正的 apt 核对名单有没有多余或缺少。先在 Windows 上取出云镜像里已经装好的软件清单：

```powershell
python -B ws_closure.py --image ..\inputs ..\image-status.txt
```

再在 Ubuntu 24.04 上模拟安装，不会真的安装。有差别时，按提示增减 ws-packages.txt 里的名字，然后重新更新一次：

```bash
python3 -B ws_closure.py image-status.txt inputs/media/ws-packages inputs/media/claude-apt/claude-desktop.deb
```

更新包不含这些软件包。

1.4.5 自带的 Claude 是官方稳定版 20.3155.1。换成更新的版本时，从官方 `stable` 目录取回 `Release`、`Release.gpg`、`Packages` 和对应的软件包，构建时会用固定指纹的公钥重新验签并核对 SHA-256。

## 4. 构建安装包

```powershell
python -B build.py ..\inputs ..\local-build
Get-FileHash ..\local-build\ClaudeVM-Setup.exe -Algorithm SHA256
```

构建脚本在新目录中重建两套系统介质，按 [sources.txt](sources.txt) 选取源文件，写入 SHA-256 清单并执行安装程序的 `--verify`。成功时输出 `Verified` 和 `SHA256.txt`。展开后的大小会和 [Wizard.cs](src/Wizard.cs) 里检查工具的估算值核对，不够或多报半个 GiB 以上时停止，改掉估算值再构建。安装包完整性校验不能替代开发者签名，也不能证明虚拟机已经部署成功。安装程序包含第三方依赖，仅供本地验证。公开仓库只提交原创源码、图标、测试与文档。

安装程序和独立检查工具都支持 `--preflight`，返回 0 表示通过本机条件检查，3 表示未通过。附加一个本机目标路径可同时检查空目录和磁盘空间。此检查不创建虚拟机，不验证具体网络。向导会分别显示命令行入口、经典兼容模式或缺少沙盒组件。

## 5. 在独立机器上验收

1. 以普通用户安装到包含空格的本地空目录。确认首次配置必须填写静态出口，并要求确认地址固定。
2. 使用合法有效的独立测试线路，先确认两个检测点均匹配，再检查工作机网络与 DNS。使用错误的预期地址时，工作机应无法通过校验。
3. 测试隧道中断、DNS 故障、出口变化和恢复。观察是否撤销转发权限，避免把模拟测试结果当作实网证据。
4. 手动配对后，在 Projects 内用样本验证创建、搜索、读写、编辑与恢复。检查安装目录外路径被拒绝。测试文本、截图、图片和 PDF 的粘贴预览。
5. 点「菜单 → 安全关机」，确认两台虚拟机停止。重启后复测独立窗口和线路校验。
6. 最后运行「卸载 ClaudeVM」，确认两台虚拟机、虚拟交换机和防火墙规则都已删除，Projects 按勾选保留。

## 提交前检查

请先确认要提交的是独立源码目录。安装目录和工作机文件含配对信息，即使做过加密，也请保留在本地。不要将安装后的文件复制回来。忽略规则不能保护已提交的内容，也不能拦住强制添加的文件。

每次修改 `src/` 的文件集合都需同步更新 `sources.txt`。使用 [Gitleaks](https://github.com/gitleaks/gitleaks) 扫描工作区和提交历史，同时人工核对地址、账号、日志、截图和第三方文件。构建目录、虚拟磁盘、配对文件及宿主配置一律留在仓库外。

建议使用单独安装的 Gitleaks 8.30.1 或兼容版本，在源码根目录运行以下命令。未建立 Git 仓库的源码压缩包仅运行第一条。在完整的本地仓库中另外检查全部可达提交，并在推送前复核暂存文件列表。

```powershell
gitleaks dir . --redact=100
gitleaks git . --redact=100 --log-opts="--all --full-history"
git diff --cached --name-status
```

发现真实凭据时先撤销或轮换，检查仓库历史、构建产物和已分享副本。问题反馈只提供文件名、版本与脱敏后的错误类别。
