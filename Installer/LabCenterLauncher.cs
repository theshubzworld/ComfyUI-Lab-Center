using System;
using System.Diagnostics;
using System.IO;
using System.Net;
using System.Text;
using System.Windows.Forms;

namespace ComfyUILabCenterLauncher
{
    static class Program
    {
        [STAThread]
        static int Main(string[] args)
        {
            string exeDir = AppDomain.CurrentDomain.BaseDirectory.TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar);
            string serverPy = FindServerPy(exeDir);
            if (string.IsNullOrEmpty(serverPy))
            {
                MessageBox.Show(
                    "Could not find LabCenter\\server.py next to ComfyUI-Lab-Center.exe.\n\nRe-run ComfyUI-Lab-Center Setup into your ComfyUI folder.",
                    "ComfyUI Lab Center",
                    MessageBoxButtons.OK,
                    MessageBoxIcon.Error
                );
                return 1;
            }

            string labCenterDir = Path.GetDirectoryName(serverPy);
            string kitRoot = Path.GetDirectoryName(labCenterDir);
            string pyExe = FindPythonExe(exeDir, kitRoot);
            if (string.IsNullOrEmpty(pyExe))
            {
                MessageBox.Show(
                    "Could not locate Python for ComfyUI (checked python_embeded, App\\python_embeded, .venv, venv, and PATH).\n\nPlace ComfyUI-Lab-Center inside your portable ComfyUI folder or install Python 3.10+.",
                    "ComfyUI Lab Center",
                    MessageBoxButtons.OK,
                    MessageBoxIcon.Error
                );
                return 1;
            }

            foreach (string a in args)
            {
                if (string.Equals(a, "--check-only", StringComparison.OrdinalIgnoreCase))
                {
                    Console.WriteLine("OK|" + pyExe + "|" + serverPy);
                    return 0;
                }
            }

            string runningUrl = FindRunningInstance(kitRoot);
            if (!string.IsNullOrEmpty(runningUrl))
            {
                try { Process.Start(new ProcessStartInfo(runningUrl) { UseShellExecute = true }); } catch { }
                return 0;
            }

            try
            {
                string logPath = Path.Combine(Path.GetTempPath(), "comfyui_labcenter_launcher.log");
                var psi = new ProcessStartInfo
                {
                    FileName = pyExe,
                    Arguments = "\"" + serverPy + "\"",
                    WorkingDirectory = kitRoot,
                    UseShellExecute = false,
                    CreateNoWindow = true,
                    RedirectStandardError = true,
                    RedirectStandardOutput = true,
                };

                var proc = Process.Start(psi);
                if (proc == null)
                {
                    MessageBox.Show("Failed to launch " + pyExe, "ComfyUI Lab Center", MessageBoxButtons.OK, MessageBoxIcon.Error);
                    return 1;
                }

                // Wait briefly to surface immediate Python startup crashes cleanly
                if (proc.WaitForExit(1400))
                {
                    string errText = "";
                    try { errText = proc.StandardError.ReadToEnd(); } catch { }
                    if (proc.ExitCode != 0)
                    {
                        try { File.WriteAllText(logPath, errText, Encoding.UTF8); } catch { }
                        string snippet = errText.Length > 600 ? errText.Substring(errText.Length - 600) : errText;
                        MessageBox.Show(
                            "ComfyUI Lab Center exited unexpectedly (code " + proc.ExitCode + ").\n\n" + snippet,
                            "ComfyUI Lab Center",
                            MessageBoxButtons.OK,
                            MessageBoxIcon.Error
                        );
                        return proc.ExitCode;
                    }
                }
            }
            catch (Exception ex)
            {
                MessageBox.Show("Launch failed: " + ex.Message, "ComfyUI Lab Center", MessageBoxButtons.OK, MessageBoxIcon.Error);
                return 1;
            }
            return 0;
        }

        static string FindServerPy(string exeDir)
        {
            string[] candidates = new[]
            {
                Path.Combine(exeDir, "LabCenter", "server.py"),
                Path.Combine(exeDir, "ComfyUI-Lab-Center", "LabCenter", "server.py"),
                Path.Combine(exeDir, "server.py"),
            };
            foreach (string c in candidates)
            {
                if (File.Exists(c)) return Path.GetFullPath(c);
            }
            return null;
        }

        static string FindPythonExe(string exeDir, string kitRoot)
        {
            string parentDir = Directory.GetParent(exeDir) != null ? Directory.GetParent(exeDir).FullName : exeDir;
            string[] roots = new[] { exeDir, kitRoot, parentDir };
            string[] relPaths = new[]
            {
                Path.Combine("App", "python_embeded", "python.exe"),
                Path.Combine("python_embeded", "python.exe"),
                Path.Combine("ComfyUI_windows_portable", "python_embeded", "python.exe"),
                Path.Combine("ComfyUI", ".venv", "Scripts", "python.exe"),
                Path.Combine(".venv", "Scripts", "python.exe"),
                Path.Combine("venv", "Scripts", "python.exe"),
            };
            foreach (string r in roots)
            {
                if (string.IsNullOrEmpty(r)) continue;
                foreach (string rel in relPaths)
                {
                    string cand = Path.Combine(r, rel);
                    if (File.Exists(cand)) return Path.GetFullPath(cand);
                }
            }

            string pathEnv = Environment.GetEnvironmentVariable("PATH") ?? "";
            foreach (string dir in pathEnv.Split(Path.PathSeparator))
            {
                if (string.IsNullOrWhiteSpace(dir)) continue;
                try
                {
                    string cand = Path.Combine(dir.Trim(), "python.exe");
                    if (File.Exists(cand)) return cand;
                }
                catch { }
            }
            return null;
        }

        static string FindRunningInstance(string kitRoot)
        {
            string parentRoot = Directory.GetParent(kitRoot) != null ? Directory.GetParent(kitRoot).FullName : kitRoot;
            for (int port = 7860; port <= 7872; port++)
            {
                string url = "http://127.0.0.1:" + port;
                try
                {
                    var req = (HttpWebRequest)WebRequest.Create(url + "/api/health");
                    req.Timeout = 180;
                    req.ReadWriteTimeout = 180;
                    using (var resp = (HttpWebResponse)req.GetResponse())
                    {
                        if (resp.StatusCode == HttpStatusCode.OK)
                        {
                            using (var sr = new StreamReader(resp.GetResponseStream()))
                            {
                                string body = sr.ReadToEnd();
                                if (body.IndexOf("ComfyUI Lab Control Center", StringComparison.OrdinalIgnoreCase) >= 0)
                                {
                                    if (body.IndexOf(kitRoot.Replace("\\", "\\\\"), StringComparison.OrdinalIgnoreCase) >= 0 ||
                                        body.IndexOf(parentRoot.Replace("\\", "\\\\"), StringComparison.OrdinalIgnoreCase) >= 0)
                                    {
                                        return url;
                                    }
                                }
                            }
                        }
                    }
                }
                catch { }
            }
            return null;
        }
    }
}
