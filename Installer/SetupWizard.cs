using System;
using System.Collections.Generic;
using System.ComponentModel;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Windows.Forms;

namespace ComfyUILabCenterSetup
{
    public class SetupForm : Form
    {
        public const string APP_VERSION = "4.4.1";
        private static readonly Color BgCanvas = Color.FromArgb(12, 13, 16);
        private static readonly Color BgCard = Color.FromArgb(20, 22, 28);
        private static readonly Color BgInput = Color.FromArgb(11, 12, 15);
        private static readonly Color BorderSubtle = Color.FromArgb(46, 50, 66);
        private static readonly Color TextMain = Color.FromArgb(241, 243, 245);
        private static readonly Color TextMuted = Color.FromArgb(156, 163, 175);
        private static readonly Color Accent = Color.FromArgb(139, 92, 246);
        private static readonly Color Emerald = Color.FromArgb(16, 185, 129);

        private ComboBox _cboTargets;
        private TextBox _txtPath;
        private Label _lblDetectStatus;
        private CheckBox _chkNode;
        private CheckBox _chkShortcut;
        private CheckBox _chkLaunch;
        private ProgressBar _progress;
        private Label _lblProgress;
        private Button _btnInstall;
        private Button _btnBrowse;
        private Button _btnRescan;
        private bool _syncingSelection = false;

        public SetupForm()
        {
            Text = "ComfyUI Lab Center Setup — v" + APP_VERSION;
            ClientSize = new Size(640, 486);
            FormBorderStyle = FormBorderStyle.FixedDialog;
            MaximizeBox = false;
            StartPosition = FormStartPosition.CenterScreen;
            BackColor = BgCanvas;
            ForeColor = TextMain;
            Font = new Font("Segoe UI", 9.5f, FontStyle.Regular);
            try { Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath); } catch { }

            BuildUi();
            Shown += (_, __) => StartScanComfyFolders();
        }

        private void BuildUi()
        {
            var hdr = new Panel { Left = 22, Top = 18, Width = 596, Height = 64, BackColor = BgCard };
            hdr.Paint += (s, e) => ControlPaint.DrawBorder(e.Graphics, hdr.ClientRectangle, BorderSubtle, ButtonBorderStyle.Solid);

            var pic = new PictureBox { Left = 14, Top = 10, Width = 44, Height = 44, SizeMode = PictureBoxSizeMode.Zoom, BackColor = Color.Transparent };
            try { pic.Image = Icon.ExtractAssociatedIcon(Application.ExecutablePath).ToBitmap(); } catch { }

            var lblTitle = new Label
            {
                Left = 68, Top = 11, Width = 510, Height = 24,
                Text = "Install ComfyUI Lab Center v" + APP_VERSION,
                Font = new Font("Segoe UI", 12.5f, FontStyle.Bold),
                ForeColor = TextMain
            };
            var lblSub = new Label
            {
                Left = 68, Top = 36, Width = 510, Height = 18,
                Text = "Works with App\\ComfyUI, ComfyUI_windows_portable, and flat ComfyUI installs.",
                Font = new Font("Segoe UI", 8.8f),
                ForeColor = TextMuted
            };
            hdr.Controls.AddRange(new Control[] { pic, lblTitle, lblSub });

            var card = new Panel { Left = 22, Top = 96, Width = 596, Height = 308, BackColor = BgCard };
            card.Paint += (s, e) => ControlPaint.DrawBorder(e.Graphics, card.ClientRectangle, BorderSubtle, ButtonBorderStyle.Solid);

            var lblFound = new Label { Left = 16, Top = 14, Width = 470, Height = 18, Text = "1. Quick-Pick Detected ComfyUI (or choose Browse below):", ForeColor = TextMuted, Font = new Font("Segoe UI", 8.8f, FontStyle.Bold) };
            _cboTargets = new ComboBox
            {
                Left = 16, Top = 36, Width = 474, DropDownStyle = ComboBoxStyle.DropDownList,
                BackColor = BgInput, ForeColor = TextMain, FlatStyle = FlatStyle.Flat
            };
            _cboTargets.Items.Add("Scanning drives for ComfyUI...");
            _cboTargets.SelectedIndex = 0;
            _cboTargets.SelectedIndexChanged += (_, __) =>
            {
                if (_syncingSelection) return;
                var item = _cboTargets.SelectedItem as ComfyCandidate;
                if (item != null)
                {
                    if (string.IsNullOrEmpty(item.RootPath))
                    {
                        OnBrowse(this, EventArgs.Empty);
                    }
                    else
                    {
                        _syncingSelection = true;
                        _txtPath.Text = item.RootPath;
                        _syncingSelection = false;
                        UpdatePathBadge();
                    }
                }
            };

            _btnRescan = new Button
            {
                Left = 496, Top = 35, Width = 84, Height = 25, Text = "Rescan",
                BackColor = Color.FromArgb(38, 42, 54), ForeColor = TextMain, FlatStyle = FlatStyle.Flat, Cursor = Cursors.Hand
            };
            _btnRescan.FlatAppearance.BorderColor = BorderSubtle;
            _btnRescan.Click += (_, __) => StartScanComfyFolders();

            var lblPath = new Label { Left = 16, Top = 74, Width = 564, Height = 18, Text = "2. Selected Install Location (Browse or paste any folder):", ForeColor = TextMuted, Font = new Font("Segoe UI", 8.8f, FontStyle.Bold) };
            _txtPath = new TextBox
            {
                Left = 16, Top = 96, Width = 450, Height = 26,
                BackColor = BgInput, ForeColor = TextMain, BorderStyle = BorderStyle.FixedSingle
            };
            _txtPath.TextChanged += (_, __) => UpdatePathBadge();

            _btnBrowse = new Button
            {
                Left = 472, Top = 95, Width = 108, Height = 27, Text = "Browse Folder...",
                BackColor = Color.FromArgb(49, 46, 82), ForeColor = TextMain, FlatStyle = FlatStyle.Flat, Cursor = Cursors.Hand,
                Font = new Font("Segoe UI", 8.6f, FontStyle.Bold)
            };
            _btnBrowse.FlatAppearance.BorderColor = Accent;
            _btnBrowse.Click += OnBrowse;

            _lblDetectStatus = new Label
            {
                Left = 16, Top = 128, Width = 564, Height = 18,
                Text = "Select a detected install or click Browse Folder... to choose any location.",
                ForeColor = TextMuted, Font = new Font("Segoe UI", 8.5f)
            };

            _chkNode = new CheckBox
            {
                Left = 16, Top = 158, Width = 564, Height = 22, Checked = true, UseMnemonic = false,
                Text = "Install SmartDownloader node hook (skip models already on your drives)",
                ForeColor = TextMain
            };
            _chkShortcut = new CheckBox
            {
                Left = 16, Top = 186, Width = 564, Height = 22, Checked = true, UseMnemonic = false,
                Text = "Create Desktop & Start Menu shortcuts (ComfyUI Lab Center)",
                ForeColor = TextMain
            };
            _chkLaunch = new CheckBox
            {
                Left = 16, Top = 214, Width = 564, Height = 22, Checked = true, UseMnemonic = false,
                Text = "Launch ComfyUI Lab Center after installation completes",
                ForeColor = TextMain
            };

            var lblSafe = new Label
            {
                Left = 16, Top = 248, Width = 564, Height = 44, UseMnemonic = false,
                Text = "Safe upgrade guarantee: existing LabCenter\\user_data configs, HF tokens, connected drives, and installed models are preserved untouched.",
                ForeColor = TextMuted, Font = new Font("Segoe UI", 8.4f)
            };

            card.Controls.AddRange(new Control[] { lblFound, _cboTargets, _btnRescan, lblPath, _txtPath, _btnBrowse, _lblDetectStatus, _chkNode, _chkShortcut, _chkLaunch, lblSafe });

            _progress = new ProgressBar { Left = 22, Top = 418, Width = 426, Height = 14, Style = ProgressBarStyle.Continuous };
            _lblProgress = new Label { Left = 22, Top = 438, Width = 426, Height = 24, Text = "Ready to install.", ForeColor = TextMuted, Font = new Font("Segoe UI", 8.8f) };

            _btnInstall = new Button
            {
                Left = 466, Top = 420, Width = 152, Height = 38, Text = "Install Lab Center",
                BackColor = Accent, ForeColor = Color.White, FlatStyle = FlatStyle.Flat,
                Font = new Font("Segoe UI", 9.5f, FontStyle.Bold), Cursor = Cursors.Hand
            };
            _btnInstall.FlatAppearance.BorderSize = 0;
            _btnInstall.Click += OnInstallClick;

            Controls.AddRange(new Control[] { hdr, card, _progress, _lblProgress, _btnInstall });
        }

        private void OnBrowse(object sender, EventArgs e)
        {
            using (var dlg = new FolderBrowserDialog { Description = "Choose where to install ComfyUI Lab Center (e.g. your ComfyUI root folder)" })
            {
                if (!string.IsNullOrWhiteSpace(_txtPath.Text) && Directory.Exists(_txtPath.Text))
                    dlg.SelectedPath = _txtPath.Text;
                if (dlg.ShowDialog(this) == DialogResult.OK)
                {
                    SetCustomSelectedPath(dlg.SelectedPath);
                }
            }
        }

        private void SetCustomSelectedPath(string chosenPath)
        {
            string clean = (chosenPath ?? "").Trim();
            _syncingSelection = true;
            try
            {
                _txtPath.Text = clean;
                int existingIdx = -1;
                for (int i = 0; i < _cboTargets.Items.Count; i++)
                {
                    var item = _cboTargets.Items[i] as ComfyCandidate;
                    if (item != null && string.Equals(item.RootPath, clean, StringComparison.OrdinalIgnoreCase))
                    {
                        existingIdx = i;
                        break;
                    }
                }
                if (existingIdx >= 0)
                {
                    _cboTargets.SelectedIndex = existingIdx;
                }
                else if (!string.IsNullOrEmpty(clean))
                {
                    string layout = DetectComfyLayout(clean) ?? "Custom Folder";
                    var customItem = new ComfyCandidate { RootPath = clean, Layout = layout };
                    int insertAt = Math.Max(0, _cboTargets.Items.Count - 1);
                    _cboTargets.Items.Insert(insertAt, customItem);
                    _cboTargets.SelectedIndex = insertAt;
                }
            }
            finally
            {
                _syncingSelection = false;
            }
            UpdatePathBadge();
        }

        private void UpdatePathBadge()
        {
            string p = (_txtPath.Text ?? "").Trim();
            if (string.IsNullOrEmpty(p))
            {
                _lblDetectStatus.Text = "Choose a destination ComfyUI folder.";
                _lblDetectStatus.ForeColor = TextMuted;
                return;
            }
            string layout = DetectComfyLayout(p);
            if (!string.IsNullOrEmpty(layout))
            {
                _lblDetectStatus.Text = "Verified: " + layout;
                _lblDetectStatus.ForeColor = Emerald;
            }
            else if (Directory.Exists(p))
            {
                _lblDetectStatus.Text = "Warning: ComfyUI (main.py) not found inside this folder yet — select the parent root if unsure.";
                _lblDetectStatus.ForeColor = Color.FromArgb(251, 191, 36);
            }
            else
            {
                _lblDetectStatus.Text = "Folder will be created on install.";
                _lblDetectStatus.ForeColor = TextMuted;
            }
        }

        private void StartScanComfyFolders()
        {
            _btnRescan.Enabled = false;
            var bw = new BackgroundWorker();
            bw.DoWork += (_, e) => e.Result = InstallerEngine.ScanForComfyFolders();
            bw.RunWorkerCompleted += (_, e) =>
            {
                _btnRescan.Enabled = true;
                var found = e.Result as List<ComfyCandidate> ?? new List<ComfyCandidate>();
                string prevManual = (_txtPath.Text ?? "").Trim();
                _syncingSelection = true;
                try
                {
                    _cboTargets.Items.Clear();
                    foreach (var c in found) _cboTargets.Items.Add(c);
                    _cboTargets.Items.Add(new ComfyCandidate { RootPath = "", Layout = "Choose custom folder via Browse..." });

                    if (!string.IsNullOrEmpty(prevManual))
                    {
                        int matchIdx = found.FindIndex(c => string.Equals(c.RootPath, prevManual, StringComparison.OrdinalIgnoreCase));
                        if (matchIdx >= 0) _cboTargets.SelectedIndex = matchIdx;
                        else
                        {
                            var customItem = new ComfyCandidate { RootPath = prevManual, Layout = DetectComfyLayout(prevManual) ?? "Custom Folder" };
                            _cboTargets.Items.Insert(0, customItem);
                            _cboTargets.SelectedIndex = 0;
                        }
                    }
                    else if (found.Count > 0)
                    {
                        _cboTargets.SelectedIndex = 0;
                        _txtPath.Text = found[0].RootPath;
                    }
                    else
                    {
                        _cboTargets.SelectedIndex = 0;
                    }
                }
                finally
                {
                    _syncingSelection = false;
                }
                UpdatePathBadge();
            };
            bw.RunWorkerAsync();
        }

        private void OnInstallClick(object sender, EventArgs e)
        {
            string target = (_txtPath.Text ?? "").Trim().Trim('"');
            if (string.IsNullOrEmpty(target))
            {
                MessageBox.Show("Please select or browse to a destination folder.", "ComfyUI Lab Center Setup", MessageBoxButtons.OK, MessageBoxIcon.Warning);
                return;
            }

            if (string.IsNullOrEmpty(DetectComfyLayout(target)) && Directory.Exists(target))
            {
                var dr = MessageBox.Show(
                    "ComfyUI (main.py) was not detected inside:\n" + target + "\n\nInstall ComfyUI Lab Center here anyway?",
                    "Confirm Target Folder",
                    MessageBoxButtons.YesNo,
                    MessageBoxIcon.Question
                );
                if (dr != DialogResult.Yes) return;
            }

            _btnInstall.Enabled = false;
            _btnBrowse.Enabled = false;
            _cboTargets.Enabled = false;
            _txtPath.Enabled = false;
            _progress.Value = 10;
            _lblProgress.Text = "Extracting ComfyUI Lab Center...";
            _lblProgress.ForeColor = TextMuted;

            bool installNode = _chkNode.Checked;
            bool createShortcut = _chkShortcut.Checked;
            bool launchAfter = _chkLaunch.Checked;

            var bw = new BackgroundWorker { WorkerReportsProgress = true };
            bw.DoWork += (_, args) =>
            {
                args.Result = InstallerEngine.InstallPayload(target, installNode, createShortcut, pct => bw.ReportProgress(pct));
            };
            bw.ProgressChanged += (_, p) => _progress.Value = Math.Max(0, Math.Min(100, p.ProgressPercentage));
            bw.RunWorkerCompleted += (_, done) =>
            {
                if (done.Error != null)
                {
                    _lblProgress.Text = "Error: " + done.Error.Message;
                    _lblProgress.ForeColor = Color.FromArgb(251, 113, 133);
                    _btnInstall.Enabled = true;
                    _btnBrowse.Enabled = true;
                    _cboTargets.Enabled = true;
                    _txtPath.Enabled = true;
                    MessageBox.Show("Installation failed:\n" + done.Error.Message, "Setup Error", MessageBoxButtons.OK, MessageBoxIcon.Error);
                    return;
                }

                var res = (InstallResult)done.Result;
                _progress.Value = 100;
                _lblProgress.Text = string.Format("Installed {0} files cleanly!", res.FilesCopied);
                _lblProgress.ForeColor = Emerald;

                if (launchAfter && File.Exists(res.LauncherExe))
                {
                    try { Process.Start(new ProcessStartInfo(res.LauncherExe) { WorkingDirectory = res.TargetRoot, UseShellExecute = true }); } catch { }
                }

                MessageBox.Show(
                    "ComfyUI Lab Center v" + APP_VERSION + " is installed!\n\nTarget: " + res.TargetRoot +
                    (res.NodeInstalled ? "\nCustom node: z_ComfyUI_Lab_SmartDownloader synced" : "") +
                    (res.ShortcutsCreated ? "\nShortcuts: Desktop & Start Menu created" : ""),
                    "Installation Complete",
                    MessageBoxButtons.OK,
                    MessageBoxIcon.Information
                );
                Close();
            };
            bw.RunWorkerAsync();
        }

        public static string DetectComfyLayout(string root)
        {
            try
            {
                if (File.Exists(Path.Combine(root, "App", "ComfyUI", "main.py"))) return "App\\ComfyUI Portable Layout";
                if (File.Exists(Path.Combine(root, "ComfyUI", "main.py"))) return "ComfyUI Portable Layout";
                if (File.Exists(Path.Combine(root, "ComfyUI_windows_portable", "ComfyUI", "main.py"))) return "ComfyUI_windows_portable Root";
                if (File.Exists(Path.Combine(root, "main.py")) &&
                    (Directory.Exists(Path.Combine(root, "comfy")) || File.Exists(Path.Combine(root, "nodes.py")) || Directory.Exists(Path.Combine(root, "custom_nodes"))))
                    return "Flat ComfyUI Layout";
            }
            catch { }
            return null;
        }
    }

    public class ComfyCandidate
    {
        public string RootPath;
        public string Layout;
        public override string ToString()
        {
            if (string.IsNullOrEmpty(RootPath)) return "[ Browse... ] " + Layout;
            return RootPath + "  (" + Layout + ")";
        }
    }

    public class InstallResult
    {
        public string TargetRoot;
        public string LauncherExe;
        public int FilesCopied;
        public bool NodeInstalled;
        public bool ShortcutsCreated;
    }

    public static class InstallerEngine
    {
        private static readonly HashSet<string> SkipNames = new HashSet<string>(StringComparer.OrdinalIgnoreCase)
        {
            "windows", "program files", "program files (x86)", "programdata", "$recycle.bin",
            "system volume information", "appdata", "node_modules", ".git", "__pycache__",
            "python_embeded", "venv", ".venv", "models", "output", "input", "custom_nodes",
            "site-packages", "comfyui-lab-workflows", "dist", "build", "old data", "archive", "backups", "_backups"
        };

        public static List<ComfyCandidate> ScanForComfyFolders()
        {
            var results = new List<ComfyCandidate>();
            var seen = new HashSet<string>(StringComparer.OrdinalIgnoreCase);

            foreach (var drv in DriveInfo.GetDrives())
            {
                if (drv.DriveType != DriveType.Fixed || !drv.IsReady) continue;
                ScanDir(drv.RootDirectory.FullName, 0, 5, results, seen);
                if (results.Count >= 24) break;
            }
            results.Sort((a, b) => string.Compare(a.RootPath, b.RootPath, StringComparison.OrdinalIgnoreCase));
            return results;
        }

        private static void ScanDir(string dir, int depth, int maxDepth, List<ComfyCandidate> outList, HashSet<string> seen)
        {
            if (outList.Count >= 24) return;
            string layout = SetupForm.DetectComfyLayout(dir);
            if (!string.IsNullOrEmpty(layout))
            {
                string full = Path.GetFullPath(dir);
                if (seen.Add(full)) outList.Add(new ComfyCandidate { RootPath = full, Layout = layout });
                return;
            }
            if (depth >= maxDepth) return;
            try
            {
                foreach (string sub in Directory.EnumerateDirectories(dir))
                {
                    string name = Path.GetFileName(sub);
                    if (string.IsNullOrEmpty(name) || name.StartsWith(".") || SkipNames.Contains(name)) continue;
                    ScanDir(sub, depth + 1, maxDepth, outList, seen);
                }
            }
            catch { }
        }

        public static string FindComfyDir(string targetRoot)
        {
            string[] cands = new[]
            {
                Path.Combine(targetRoot, "App", "ComfyUI"),
                Path.Combine(targetRoot, "ComfyUI"),
                Path.Combine(targetRoot, "ComfyUI_windows_portable", "ComfyUI"),
                targetRoot,
            };
            foreach (string c in cands)
            {
                if (File.Exists(Path.Combine(c, "main.py"))) return c;
            }
            return null;
        }

        public static InstallResult InstallPayload(string targetRoot, bool installNode, bool createShortcuts, Action<int> onProgress)
        {
            string targetFull = Path.GetFullPath(targetRoot);
            Directory.CreateDirectory(targetFull);
            string targetWithSep = targetFull.EndsWith(Path.DirectorySeparatorChar.ToString()) ? targetFull : targetFull + Path.DirectorySeparatorChar;

            int copied = 0;
            using (Stream resStream = Assembly.GetExecutingAssembly().GetManifestResourceStream("ComfyUILabCenterPayload.zip"))
            {
                if (resStream == null) throw new InvalidOperationException("Embedded payload missing from installer.");
                using (var za = new ZipArchive(resStream, ZipArchiveMode.Read))
                {
                    int total = Math.Max(1, za.Entries.Count);
                    int idx = 0;
                    foreach (var entry in za.Entries)
                    {
                        idx++;
                        if (string.IsNullOrEmpty(entry.Name)) continue;
                        string rel = entry.FullName.Replace('/', Path.DirectorySeparatorChar).TrimStart(Path.DirectorySeparatorChar);
                        if (rel.StartsWith("LabCenter" + Path.DirectorySeparatorChar + "user_data" + Path.DirectorySeparatorChar, StringComparison.OrdinalIgnoreCase))
                            continue;

                        string dst = Path.GetFullPath(Path.Combine(targetFull, rel));
                        if (!dst.StartsWith(targetWithSep, StringComparison.OrdinalIgnoreCase))
                            throw new InvalidOperationException("Blocked unsafe path: " + entry.FullName);

                        Directory.CreateDirectory(Path.GetDirectoryName(dst));
                        using (var src = entry.Open())
                        using (var outFs = new FileStream(dst, FileMode.Create, FileAccess.Write, FileShare.None))
                        {
                            src.CopyTo(outFs);
                        }
                        copied++;
                        if (onProgress != null && idx % 2 == 0) onProgress(10 + (int)(75.0 * idx / total));
                    }
                }
            }

            // Ensure LabCenter\user_data\hf_token.txt template exists only if absent (never clobber user state)
            string userDataDir = Path.Combine(targetFull, "LabCenter", "user_data");
            string tokNew = Path.Combine(userDataDir, "hf_token.txt");
            string tokLegacy = Path.Combine(targetFull, "LabCenter", "hf_token.txt");
            if (!File.Exists(tokNew) && !File.Exists(tokLegacy))
            {
                Directory.CreateDirectory(userDataDir);
                File.WriteAllText(tokNew, "# Place your Hugging Face Access Token here (starts with hf_...)\n");
            }

            bool nodeOk = false;
            if (installNode)
            {
                string comfyDir = FindComfyDir(targetFull);
                string srcNode = Path.Combine(targetFull, "CustomNodes", "z_ComfyUI_Lab_SmartDownloader");
                if (!string.IsNullOrEmpty(comfyDir) && Directory.Exists(srcNode))
                {
                    string dstNode = Path.Combine(comfyDir, "custom_nodes", "z_ComfyUI_Lab_SmartDownloader");
                    CopyDirectory(srcNode, dstNode);
                    nodeOk = true;
                }
            }
            if (onProgress != null) onProgress(92);

            string launcherExe = Path.Combine(targetFull, "ComfyUI-Lab-Center.exe");
            bool scOk = false;
            if (createShortcuts && File.Exists(launcherExe))
            {
                string iconPath = Path.Combine(targetFull, "LabCenter", "static", "icon.ico");
                try
                {
                    string desktopLnk = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory), "ComfyUI Lab Center.lnk");
                    string startMenuDir = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.Programs), "Shubz World");
                    Directory.CreateDirectory(startMenuDir);
                    string startLnk = Path.Combine(startMenuDir, "ComfyUI Lab Center.lnk");
                    CreateShortcut(desktopLnk, launcherExe, targetFull, iconPath, "ComfyUI Lab Control Center");
                    CreateShortcut(startLnk, launcherExe, targetFull, iconPath, "ComfyUI Lab Control Center");
                    scOk = true;
                }
                catch { }
            }
            if (onProgress != null) onProgress(100);

            return new InstallResult
            {
                TargetRoot = targetFull,
                LauncherExe = launcherExe,
                FilesCopied = copied,
                NodeInstalled = nodeOk,
                ShortcutsCreated = scOk,
            };
        }

        private static void CopyDirectory(string src, string dst)
        {
            Directory.CreateDirectory(dst);
            foreach (string file in Directory.GetFiles(src))
            {
                string name = Path.GetFileName(file);
                File.Copy(file, Path.Combine(dst, name), true);
            }
            foreach (string dir in Directory.GetDirectories(src))
            {
                string name = Path.GetFileName(dir);
                if (string.Equals(name, "__pycache__", StringComparison.OrdinalIgnoreCase)) continue;
                CopyDirectory(dir, Path.Combine(dst, name));
            }
        }

        private static void CreateShortcut(string shortcutPath, string targetExe, string workingDir, string iconPath, string desc)
        {
            Type shellType = Type.GetTypeFromProgID("WScript.Shell");
            if (shellType == null) return;
            object shell = Activator.CreateInstance(shellType);
            try
            {
                object sc = shellType.InvokeMember("CreateShortcut", BindingFlags.InvokeMethod, null, shell, new object[] { shortcutPath });
                Type scType = sc.GetType();
                scType.InvokeMember("TargetPath", BindingFlags.SetProperty, null, sc, new object[] { targetExe });
                scType.InvokeMember("WorkingDirectory", BindingFlags.SetProperty, null, sc, new object[] { workingDir });
                scType.InvokeMember("Description", BindingFlags.SetProperty, null, sc, new object[] { desc });
                if (File.Exists(iconPath))
                    scType.InvokeMember("IconLocation", BindingFlags.SetProperty, null, sc, new object[] { iconPath + ",0" });
                scType.InvokeMember("Save", BindingFlags.InvokeMethod, null, sc, null);
            }
            finally
            {
                try { Marshal.FinalReleaseComObject(shell); } catch { }
            }
        }
    }

    static class Program
    {
        [STAThread]
        static int Main(string[] args)
        {
            bool silent = false;
            bool listScan = false;
            string silentDir = null;
            bool noShortcuts = false;

            foreach (string arg in args)
            {
                if (string.Equals(arg, "/S", StringComparison.OrdinalIgnoreCase) ||
                    string.Equals(arg, "--silent", StringComparison.OrdinalIgnoreCase))
                {
                    silent = true;
                }
                else if (string.Equals(arg, "--scan", StringComparison.OrdinalIgnoreCase))
                {
                    listScan = true;
                }
                else if (arg.StartsWith("/D=", StringComparison.OrdinalIgnoreCase))
                {
                    silentDir = arg.Substring(3).Trim('"');
                }
                else if (arg.StartsWith("--install-to=", StringComparison.OrdinalIgnoreCase))
                {
                    silentDir = arg.Substring("--install-to=".Length).Trim('"');
                }
                else if (string.Equals(arg, "--no-shortcuts", StringComparison.OrdinalIgnoreCase))
                {
                    noShortcuts = true;
                }
            }

            if (listScan)
            {
                foreach (var c in InstallerEngine.ScanForComfyFolders())
                    Console.WriteLine(c.RootPath + "|" + c.Layout);
                return 0;
            }

            if (silent)
            {
                if (string.IsNullOrWhiteSpace(silentDir))
                {
                    Console.Error.WriteLine("Missing /D=<target_path> for silent install.");
                    return 2;
                }
                try
                {
                    var res = InstallerEngine.InstallPayload(silentDir, true, !noShortcuts, null);
                    Console.WriteLine("OK|" + res.TargetRoot + "|" + res.FilesCopied);
                    return 0;
                }
                catch (Exception ex)
                {
                    Console.Error.WriteLine("ERROR: " + ex.Message);
                    return 1;
                }
            }

            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            Application.Run(new SetupForm());
            return 0;
        }
    }
}
