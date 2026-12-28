// ClaudeVM 1.7 online bootstrapper. Uses the Windows .NET Framework, never self-elevates.
using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.IO.Compression;
using System.Net;
using System.Reflection;
using System.Security.AccessControl;
using System.Security.Cryptography;
using System.Security.Principal;
using System.Text;
using System.Threading;
using System.Windows.Forms;

[assembly: AssemblyTitle("ClaudeVM 联网安装器")]
[assembly: AssemblyProduct("ClaudeVM")]
[assembly: AssemblyVersion("1.7.0.0")]
[assembly: AssemblyFileVersion("1.7.0.0")]

namespace ClaudeVM.Online {
    internal sealed class Notice : Exception {
        internal Notice(string message) : base(message) {}
    }

    internal sealed class Bootstrap {
        const long GiB = 1024L * 1024 * 1024;
        static readonly UTF8Encoding Utf = new UTF8Encoding(false);
        readonly Action<int, string> update;
        volatile bool stopped;
        volatile string job;
        string resultHash, failure;
        internal string Setup, Warning;

        internal Bootstrap(Action<int, string> report) {
            update = report;
        }

        internal void Cancel() {
            stopped = true;
            string path = job;
            if (path != null && Directory.Exists(path)) {
                try { File.WriteAllText(Path.Combine(path, "cancel"), "", Utf); }
                catch (IOException) {}
                catch (UnauthorizedAccessException) {}
            }
        }

        void Check() {
            if (stopped) throw new OperationCanceledException();
        }

        static string Hash(Stream stream) {
            using (var s = SHA256.Create())
                return BitConverter.ToString(s.ComputeHash(stream)).Replace("-", "").ToLowerInvariant();
        }

        internal static byte[] Source() {
            using (var stream = typeof(Bootstrap).Assembly.GetManifestResourceStream("source"))
            using (var data = new MemoryStream()) {
                if (stream == null) throw new Notice("安装器缺少源文件。请从项目发行页重新下载。");
                stream.CopyTo(data);
                data.Position = 0;
                if (Hash(data) != Pins.SourceHash)
                    throw new Notice("安装器源文件校验失败。请从项目发行页重新下载。");
                return data.ToArray();
            }
        }

        static void Plain(string path) {
            if ((File.GetAttributes(path) & FileAttributes.ReparsePoint) != 0)
                throw new Notice("请把准备目录放在本机固定磁盘上，路径中不能有链接。");
        }

        static void PrivateFolder(string path) {
            if (!Directory.Exists(path)) {
                var acl = new DirectorySecurity();
                acl.SetAccessRuleProtection(true, false);
                var me = WindowsIdentity.GetCurrent().User;
                foreach (var sid in new [] {me,
                     new SecurityIdentifier(WellKnownSidType.LocalSystemSid, null),
                     new SecurityIdentifier(WellKnownSidType.BuiltinAdministratorsSid, null)})
                    acl.AddAccessRule(new FileSystemAccessRule(sid, FileSystemRights.FullControl,
                        InheritanceFlags.ContainerInherit | InheritanceFlags.ObjectInherit,
                        PropagationFlags.None, AccessControlType.Allow));
                Directory.CreateDirectory(path, acl);
            }
            Plain(path);
        }

        internal static string Folder(string input) {
            if (String.IsNullOrWhiteSpace(input) || input.Length < 3 || input[1] != ':' || input[2] != '\\'
                || input.IndexOf(':', 2) >= 0)
                throw new Notice("请选择本机固定磁盘上的准备目录。");
            string root = Path.GetFullPath(input.Trim()).TrimEnd('\\');
            if (root.Length < 4 || root.Length > 64)
                throw new Notice("请使用不超过 64 个字符的子目录，例如 D:\\ClaudeVM-Downloads。");
            for (var dir = new DirectoryInfo(root); dir != null; dir = dir.Parent)
                if (dir.Exists) Plain(dir.FullName);
            var disk = new DriveInfo(Path.GetPathRoot(root));
            if (disk.DriveType != DriveType.Fixed || !disk.IsReady || disk.DriveFormat != "NTFS")
                throw new Notice("请使用本机 NTFS 固定磁盘。");
            if (disk.AvailableFreeSpace < 16 * GiB)
                throw new Notice("准备安装文件至少需要 16 GiB 可用空间。请选择其他磁盘。");
            return root;
        }

        static byte[] ReadPython(string file) {
            if (!File.Exists(file)) return null;
            Plain(file);
            using (var stream = File.OpenRead(file)) {
                if (stream.Length != Pins.PythonBytes || Hash(stream) != Pins.PythonHash)
                    return null;
                stream.Position = 0;
                var data = new byte[Pins.PythonBytes];
                int n = 0;
                while (n < data.Length) {
                    int part = stream.Read(data, n, data.Length - n);
                    if (part == 0) throw new EndOfStreamException();
                    n += part;
                }
                return data;
            }
        }

        byte[] Python(string cache) {
            string target = Path.Combine(cache, Pins.PythonHash + ".bin");
            byte[] found = ReadPython(target);
            if (found != null) return found;
            ServicePointManager.SecurityProtocol = SecurityProtocolType.Tls12;
            for (int attempt = 1; attempt <= 4; attempt++) {
                Check();
                string temp = Path.Combine(job, "runtime-" + attempt + ".zip");
                try {
                    var request = (HttpWebRequest)WebRequest.Create(Pins.PythonUrl);
                    request.UserAgent = "ClaudeVM-Setup/1.7";
                    request.Timeout = request.ReadWriteTimeout = 32000;
                    request.AllowAutoRedirect = false;
                    using (var response = (HttpWebResponse)request.GetResponse()) {
                        if (response.StatusCode != HttpStatusCode.OK || (response.ContentLength >= 0 &&
                            response.ContentLength != Pins.PythonBytes)) throw new InvalidDataException();
                        using (var src = response.GetResponseStream())
                        using (var dst = new FileStream(temp, FileMode.CreateNew, FileAccess.Write, FileShare.None)) {
                            var buf = new byte[131072];
                            int n;
                            while ((n = src.Read(buf, 0, buf.Length)) > 0) {
                                Check();
                                if (dst.Length + n > Pins.PythonBytes) throw new InvalidDataException();
                                dst.Write(buf, 0, n);
                            }
                        }
                    }
                    byte[] data = ReadPython(temp);
                    if (data == null) throw new InvalidDataException();
                    if (File.Exists(target)) {
                        Plain(target);
                        File.Replace(temp, target, null);
                    } else File.Move(temp, target);
                    return data;
                } catch (WebException e) {
                    if (e.Response != null) e.Response.Close();
                } catch (IOException) {
                } catch (InvalidDataException) {
                }
                if (attempt < 4) {
                    update(2, "正在重试 Python 官方下载（" + (attempt + 1) + "/4）");
                    Thread.Sleep(1000 * attempt);
                }
            }
            throw new Notice("无法从 www.python.org 获取已校验的运行环境。请检查连接和系统时间后重试。");
        }

        static void Expand(byte[] data, string folder) {
            if (Directory.Exists(folder)) throw new InvalidDataException();
            Directory.CreateDirectory(folder);
            using (var zip = new ZipArchive(new MemoryStream(data, false), ZipArchiveMode.Read)) {
                foreach (var e in zip.Entries) {
                    string path = Path.GetFullPath(Path.Combine(folder, e.FullName));
                    if (!path.StartsWith(folder + "\\", StringComparison.OrdinalIgnoreCase) ||
                        e.FullName.Contains(":") || e.FullName.Contains("\\") || String.IsNullOrEmpty(e.Name))
                        throw new InvalidDataException();
                    Directory.CreateDirectory(Path.GetDirectoryName(path));
                    e.ExtractToFile(path, false);
                }
            }
        }

        void RunPython(string scratch) {
            string exe = Path.Combine(job, "python", "python.exe");
            string entry = Path.Combine(job, "source", "online", "installer.py");
            var info = new ProcessStartInfo(exe, "-I -B -X utf8 -u \"" + entry + "\" \"" + job + "\"") {
                UseShellExecute = false, WorkingDirectory = job, CreateNoWindow = true,
                RedirectStandardOutput = true, StandardOutputEncoding = Utf, RedirectStandardError = true
            };
            foreach (var name in new [] {"TEMP", "TMP", "TMPDIR", "APPDATA", "LOCALAPPDATA"})
                info.EnvironmentVariables[name] = scratch;
            // No scripts, DLLs, interpreters or utilities from the caller's search path.
            string system = Environment.GetFolderPath(Environment.SpecialFolder.System);
            info.EnvironmentVariables["PATH"] = system + ";" + Path.GetDirectoryName(system);
            info.EnvironmentVariables["SystemRoot"] = Path.GetDirectoryName(system);
            info.EnvironmentVariables.Remove("SSLKEYLOGFILE");
            info.EnvironmentVariables.Remove("PYTHONPATH");
            info.EnvironmentVariables.Remove("PYTHONHOME");
            using (var p = Process.Start(info)) {
                p.ErrorDataReceived += delegate {};
                p.BeginErrorReadLine();
                string line;
                while ((line = p.StandardOutput.ReadLine()) != null) {
                    string[] part = line.Split(new [] {'\t'}, 3);
                    int value;
                    if (part.Length == 3 && part[0] == "CVM" && Int32.TryParse(part[1], out value)) {
                        if (value < 0) failure = part[2];
                        else if (!stopped && value <= 99) update(value, part[2]);
                    }
                    if (part.Length == 2 && part[0] == "READY" && part[1].Length == 64) resultHash = part[1];
                }
                p.WaitForExit();
                Check();
                if (p.ExitCode != 0 || resultHash == null)
                    throw new Notice(failure ?? "准备未完成。请检查系统组件、磁盘空间和网络后重试。");
            }
        }


        static void RemoveJob(string dir) {
            // Never follow a directory link, even inside our disposable working tree.
            Plain(dir);
            foreach (var child in Directory.EnumerateDirectories(dir)) RemoveJob(child);
            foreach (var file in Directory.EnumerateFiles(dir)) {
                Plain(file);
                File.Delete(file);
            }
            Directory.Delete(dir, false);
        }

        public int Prepare(string input) {
            string own = null;
            try {
                update(1, "正在核对安装器和可用空间");
                byte[] source = Source();
                string root = Folder(input);
                PrivateFolder(root);
                string cache = Path.Combine(root, "cache");
                PrivateFolder(cache);
                string id = Guid.NewGuid().ToString("N").Substring(0, 16);
                string work = Path.Combine(root, "job-" + id);
                if (Directory.Exists(work)) throw new IOException();
                PrivateFolder(work);
                own = work;
                job = work;
                string scratch = Path.Combine(work, "temp");
                Directory.CreateDirectory(scratch);
                Check();
                Expand(source, Path.Combine(work, "source"));
                update(2, "从 Python 官方网站获取本地运行环境");
                Expand(Python(cache), Path.Combine(work, "python"));
                Check();
                update(4, "正在检查依赖清单");
                RunPython(scratch);
                string output = Path.Combine(work, "output");
                string ready = Path.Combine(root, "ready-" + id);
                if (Directory.Exists(ready)) throw new IOException();
                PrivateFolder(ready);
                Check();
                string full = Path.Combine(ready, "ClaudeVM-Setup.exe");
                File.Move(Path.Combine(output, "ClaudeVM-Setup.exe"), full);
                File.Move(Path.Combine(output, "SHA256.txt"), Path.Combine(ready, "SHA256.txt"));
                Setup = full;
                return 0;
            } catch (OperationCanceledException) {
                update(-2, "已取消。再次准备时会复用已校验的下载文件。");
                return 2;
            } catch (Exception e) {
                update(-1, e is Notice ? e.Message : "无法完成准备。请检查目录权限和剩余空间。（" + e.GetType().Name + "）");
                return 1;
            } finally {
                job = null;
                if (own != null) {
                    try { RemoveJob(own); }
                    catch { Warning = "临时文件尚未清理，请在安装完成后查看准备目录。"; }
                }
                if (Setup != null) update(100, "所有文件已核验，可以打开安装向导。");
            }
        }

        internal void Launch() {
            Plain(Setup);
            using (var file = File.OpenRead(Setup)) {
                if (Hash(file) != resultHash) throw new Notice("本地安装向导发生变化，请重新准备。");
                Process.Start(new ProcessStartInfo(Setup) {
                    UseShellExecute = false, WorkingDirectory = Path.GetDirectoryName(Setup)
                });
            }
        }

        internal static string SuggestedFolder() {
            string best = null;
            long available = 0;
            foreach (var drive in DriveInfo.GetDrives()) {
                try {
                    if (drive.DriveType != DriveType.Fixed || !drive.IsReady || drive.DriveFormat != "NTFS") continue;
                    long free = drive.AvailableFreeSpace;
                    if (drive.Name.StartsWith("D:", StringComparison.OrdinalIgnoreCase) && free >= 16*GiB)
                        return Path.Combine(drive.Name, "ClaudeVM-Downloads");
                    if (free > available) { available = free; best = drive.Name; }
                } catch (IOException) {} catch (UnauthorizedAccessException) {}
            }
            return best == null ? "" : Path.Combine(best, "ClaudeVM-Downloads");
        }
    }

    internal sealed class SetupWindow : Form {
        static readonly Color Paper = Color.FromArgb(250, 248, 244), Ink = Color.FromArgb(35, 32, 29),
            Subtle = Color.FromArgb(93, 87, 80), Terracotta = Color.FromArgb(171, 65, 35),
            Border = Color.FromArgb(222, 213, 201), Alert = Color.FromArgb(155, 41, 27);
        readonly TextBox folder;
        readonly Label heading, message, note, count;
        readonly Button main, browse, close;
        readonly Panel track, fill;
        Bootstrap engine;
        bool busy, waiting;
        int last;
        static Font Face(float points, bool bold) {
            return new Font("Microsoft YaHei UI", points, bold ? FontStyle.Bold : FontStyle.Regular, GraphicsUnit.Point);
        }

        Label TextAt(string text, int x, int y, int w, int h, float size, Color color, bool bold) {
            var c = new Label { Text = text, ForeColor = color, Font = Face(size, bold), AutoSize = false,
                UseMnemonic = false, TextAlign = ContentAlignment.MiddleLeft, Bounds = new Rectangle(x,y,w,h) };
            Controls.Add(c);
            return c;
        }

        Button ActionAt(string text, int x, int y, int w, int h, bool primary) {
            var a = new Button { Text=text, FlatStyle=FlatStyle.Flat, Font=Face(10,primary),
                ForeColor=primary ? Color.White : Ink, BackColor=primary ? Terracotta : Color.White,
                Cursor=Cursors.Hand, Bounds=new Rectangle(x,y,w,h), UseVisualStyleBackColor=false };
            a.FlatAppearance.BorderColor = primary ? Terracotta : Border;
            Controls.Add(a);
            return a;
        }

        internal SetupWindow() {
            AutoScaleDimensions = new SizeF(96,96);
            AutoScaleMode = AutoScaleMode.Dpi;
            SuspendLayout();
            BackColor = Paper;
            Text = "ClaudeVM 1.7  ·  联网安装";
            FormBorderStyle = FormBorderStyle.FixedSingle;
            StartPosition = FormStartPosition.CenterScreen;
            Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath);
            MaximizeBox = false;
            ClientSize = new Size(632, 438);
            TextAt("ClaudeVM    /    1.7", 30, 18, 565, 30, 11, Terracotta, true);
            heading = TextAt("准备 Windows 安装文件", 28, 49, 580, 48, 19, Ink, true);
            TextAt("从官方来源下载约 1.67 GB，核验后在本机生成安装向导。\n适用于支持 Hyper-V 的 Windows x64。准备阶段需 16 GiB 可用空间。", 31, 102, 578, 55, 10, Subtle, false);
            TextAt("准备目录", 31, 174, 560, 24, 10, Ink, true);
            folder = new TextBox { Font=Face(10.5f,false), Text=Bootstrap.SuggestedFolder(),
                BorderStyle=BorderStyle.FixedSingle, Bounds=new Rectangle(34,207,462,30), AccessibleName="准备目录" };
            Controls.Add(folder);
            browse = ActionAt("选择目录", 506, 202, 92, 35, false);
            track = new Panel { BackColor=Border, Bounds=new Rectangle(34,263,564,6) };
            fill = new Panel { BackColor=Terracotta, Dock=DockStyle.Left, Width=0 };
            track.Controls.Add(fill);
            Controls.Add(track);
            message = TextAt("准备阶段会使用 Windows 当前网络，无需填写账号或线路。", 31, 279, 518, 49, 9.5f, Ink, false);
            message.TextAlign = ContentAlignment.TopLeft;
            count = TextAt("", 542, 278, 57, 24, 9.5f, Terracotta, true);
            count.TextAlign = ContentAlignment.TopRight;
            note = TextAt("本程序用于全新安装。请遵守各软件的使用条款，完整安装包仅供本机使用。", 31, 329, 575, 36, 9, Subtle, false);
            close = ActionAt("关闭", 352, 375, 90, 40, false);
            main = ActionAt("下载并准备", 454, 375, 144, 40, true);
            main.Click += delegate { StartOrOpen(); };
            close.Click += delegate { if (busy) RequestStop(); else Close(); };
            browse.Click += delegate {
                using (var dialog = new FolderBrowserDialog { Description = "请选择用于准备安装文件的本机目录" }) {
                    if (dialog.ShowDialog(this) == DialogResult.OK)
                        folder.Text = Path.Combine(dialog.SelectedPath, "ClaudeVM-Downloads");
                }
            };
            FormClosing += delegate(object sender, FormClosingEventArgs args) {
                if (busy && args.CloseReason == CloseReason.UserClosing) { args.Cancel = true; RequestStop(); }
            };
            CancelButton = close;
            ActiveControl = main;
            ResumeLayout(true);
        }

        void RequestStop() {
            if (waiting) return;
            waiting = true;
            close.Enabled = false;
            message.Text = "正在安全结束当前步骤，保留已下载的文件…";
            engine.Cancel();
        }

        internal void Report(int value, string text) {
            if (waiting && value >= 0 && value != 100) return;
            if (value < 0) {
                heading.Text = value == -2 ? "准备已取消" : "暂时无法完成准备";
                message.ForeColor = value == -2 ? Ink : Alert;
                note.Text = "再次准备时会校验缓存，已经完整下载的文件无需重新下载。";
            } else {
                heading.Text = value < 70 ? "下载与校验" : value < 100 ? "正在本机生成安装向导" : "安装文件已就绪";
                last = Math.Max(last, value);
                fill.Width = track.Width * last / 100;
                count.Text = last + "%";
            }
            message.Text = text;
            close.AccessibleDescription = busy ? "取消准备，已校验的文件可供下次使用" : "关闭联网安装器";
            if (value < 0) message.AccessibleDescription = text;
        }

        void Done(int code) {
            busy = false;
            main.Enabled = close.Enabled = true;
            close.Text = "关闭";
            bool ready = code == 0;
            folder.ReadOnly = ready;
            browse.Enabled = !ready;
            if (ready) {
                folder.Text = Path.GetDirectoryName(engine.Setup);
                folder.SelectionStart = folder.TextLength;
                main.Text = "打开安装向导";
                note.Text = "下一步选择安装位置。已有 ClaudeVM 的电脑请使用匹配的更新包。";
            } else main.Text = "重新准备";
            if (engine.Warning != null) note.Text = engine.Warning;
        }

        void StartOrOpen() {
            if (busy) return;
            if (engine != null && engine.Setup != null) {
                try { engine.Launch(); Close(); }
                catch (Exception e) {
                    Report(-1, e is Notice ? e.Message : "Windows 没有打开安装向导。请检查安装文件和系统提示。");
                    main.Text = "重新准备";
                    folder.Text = Directory.GetParent(folder.Text).FullName;
                    engine = null; folder.ReadOnly = false; browse.Enabled = true;
                }
                return;
            }
            string input = folder.Text;
            busy = true; waiting = false; last = 0;
            main.Enabled = browse.Enabled = false;
            folder.ReadOnly = true;
            close.Text = "取消";
            note.Text = "准备过程中可以取消。生成系统盘时，请等待当前步骤结束。";
            message.ForeColor = Ink;
            engine = new Bootstrap(delegate(int value, string text) {
                BeginInvoke((Action)delegate { Report(value, text); });
            });
            var worker = new Thread(new ThreadStart(delegate {
                int rc = engine.Prepare(input);
                BeginInvoke((Action)delegate { Done(rc); });
            }));
            worker.Start();
        }
    }

    internal static class Program {
        [STAThread] internal static int Main(string[] args) {
            if (args.Length == 1 && args[0] == "--verify") {
                try { Bootstrap.Source(); return 0; }
                catch { return 1; }
            }
            if (args.Length == 2 && args[0] == "--prepare-only") {
                using (var log = new StreamWriter(Console.OpenStandardOutput(), new UTF8Encoding(false))) {
                    log.AutoFlush = true;
                    var engine = new Bootstrap(delegate(int value, string text) { log.WriteLine(value + "\t" + text); });
                    int code = engine.Prepare(args[1]);
                    if (engine.Warning != null) log.WriteLine(engine.Warning);
                    if (code == 0) log.WriteLine(engine.Setup);
                    return code;
                }
            }
            if (args.Length != 0) return 2;
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            Application.Run(new SetupWindow());
            return 0;
        }
    }
}
