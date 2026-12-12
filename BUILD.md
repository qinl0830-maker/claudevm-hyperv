# 源码构建与验证

构建目标为 Windows x64。本地编译依赖 .NET Framework 4.x 的 x64 C# 编译器、WPF 和 Hyper-V 管理组件。使用普通用户权限，在本地固定磁盘上准备三个互相独立的目录，分别存放 Git 仓库、依赖输入和构建输出。输出目录必须尚未创建。

本候选源码已包含[工作台审批组件](ACCEPTANCE.md#工作台审批)。请从零构建，旧安装包不会随源码更新。编译检查不代表双机部署或实际发布已验证。

## 1. 运行离线单元测试

在仓库根目录使用 64 位 Python 3.13 运行以下命令。安装依赖需要联网，测试本身不建立网络连接。

```powershell
python -m pip install PyYAML cryptography psutil lxml Pillow
python -B -m unittest discover -v
python -B src/Claude-HostFiles/view/test_view.py
```

在 Windows PowerShell 5.1 和 PowerShell 7 中各执行一次以下命令。脚本提取待测代码并模拟外部依赖。如组织策略禁止执行脚本，请在允许执行这些测试的独立环境复核，保留本机策略。无需部署、登录或启用虚拟机。

```powershell
.\test_guard.ps1
.\test_watch_loop.ps1
.\test_guard_wire.ps1
```

测试使用模拟出口、模拟 DNS 和模拟防火墙结果。测试地址只用于本地比较，不能作为实际出口配置。GitHub Actions 下载工具与依赖需要网络，工作流只运行源码检查，不构建或发布安装包。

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

## 4. 构建安装包

```powershell
python -B build.py ..\inputs ..\local-build
Get-FileHash ..\local-build\ClaudeVM-Setup.exe -Algorithm SHA256
```

构建脚本在新目录中重建两套系统介质，按 [sources.txt](sources.txt) 选取源文件，写入 SHA-256 清单并执行安装程序的 `--verify`。成功时输出 `Verified` 和 `SHA256.txt`。安装包完整性校验不能替代开发者签名，也不能证明虚拟机已经部署成功。安装程序包含第三方依赖，仅供本地验证。公开仓库只提交原创源码、图标、测试与文档。

安装包还支持 `--preflight`，返回 0 表示主机通过 x64、.NET 编译器、Hyper-V 管理组件和 vmms 服务检查，3 表示未通过。此检查不创建虚拟机，不验证具体网络。向导会分别显示命令行入口、经典兼容模式或缺少沙盒组件。

## 5. 在独立机器上验收

1. 以普通用户安装到包含空格的本地空目录。确认首次配置必须填写静态出口，并要求确认地址固定。
2. 使用合法有效的独立测试线路，先确认两个检测点均匹配，再检查工作机网络与 DNS。使用错误的预期地址时，工作机应无法通过校验。
3. 测试隧道中断、DNS 故障、出口变化和恢复。观察是否撤销转发权限，避免把模拟测试结果当作实网证据。
4. 手动配对后，在 Projects 内用样本验证创建、搜索、读写、编辑与恢复。检查安装目录外路径被拒绝。测试文本、截图、图片和 PDF 的粘贴预览。
5. 在管理工作台安全关机，确认两台虚拟机停止。重启后复测独立窗口和线路校验。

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
