using System;
using System.IO;
using System.Drawing;
using System.Diagnostics;
using System.Threading;
using System.Threading.Tasks;
using System.Windows.Forms;
using System.Runtime.InteropServices;
using Microsoft.Web.WebView2.WinForms;
using Microsoft.Web.WebView2.Core;

sealed class MonitorWindow : Form {
    const string Home = "http://127.0.0.1:18766/";
    readonly WebView2 web = new WebView2();
    readonly Label message = new Label();
    readonly string root = Application.StartupPath;
    Process server;
    bool saving, closing, ready;

    [DllImport("shell32.dll")]
    static extern int SetCurrentProcessExplicitAppUserModelID(string appId);

    [STAThread]
    static void Main() {
        bool first;
        using (var signal = new EventWaitHandle(false, EventResetMode.AutoReset,
                @"Local\KufarRadar2.Desktop.18766", out first)) {
            if (!first) { signal.Set(); return; }
            SetCurrentProcessExplicitAppUserModelID("KufarRadar2.Desktop");
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            using (var form = new MonitorWindow())
            using (var timer = new System.Windows.Forms.Timer {Interval=250}) {
                timer.Tick += delegate {
                    if (!signal.WaitOne(0)) return;
                    if (form.WindowState == FormWindowState.Minimized)
                        form.WindowState = FormWindowState.Normal;
                    form.Activate();
                };
                timer.Start();
                Application.Run(form);
            }
        }
    }

    MonitorWindow() {
        Text = "Kufar 2.0 — Загрузка";
        Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath);
        StartPosition = FormStartPosition.CenterScreen;
        Size = new Size(1320, 860);
        MinimumSize = new Size(640, 480);
        WindowState = FormWindowState.Maximized;
        BackColor = Color.FromArgb(16,21,34);
        message.Dock = DockStyle.Fill;
        message.TextAlign = ContentAlignment.MiddleCenter;
        message.Font = new Font("Segoe UI", 15);
        message.ForeColor = Color.Aquamarine;
        message.Text = "Kufar 2.0  ·  Загрузка…";
        web.Dock = DockStyle.Fill;
        web.DefaultBackgroundColor = BackColor;
        Controls.Add(web);
        Controls.Add(message);
        message.BringToFront();
        Shown += Start;
        FormClosing += ClosingWindow;
    }

    async void Start(object sender, EventArgs args) {
        try {
            var info = new ProcessStartInfo(Path.Combine(root, @".venv\Scripts\python.exe"),
                "-u -m desktop.server") {
                WorkingDirectory=root, UseShellExecute=false, CreateNoWindow=true,
                RedirectStandardInput=true, RedirectStandardOutput=true, RedirectStandardError=true
            };
            info.EnvironmentVariables["PYTHONUTF8"] = "1";
            server = Process.Start(info);
            server.BeginErrorReadLine();
            var line = server.StandardOutput.ReadLineAsync();
            if (await Task.WhenAny(line, Task.Delay(25000)) != line || await line != "READY")
                throw new Exception("Сервер не запустился. Проверьте порт 18766 и папку парсера.");
            if (closing) return;
            server.EnableRaisingEvents = true;
            server.Exited += delegate {
                if (!closing && IsHandleCreated)
                    BeginInvoke(new Action(() => Fail("Сервер завершил работу.")));
            };
            var data = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                                    "KufarRadar2", "WebView2");
            var env = await CoreWebView2Environment.CreateAsync(null, data,
                new CoreWebView2EnvironmentOptions("--autoplay-policy=no-user-gesture-required"));
            if (closing) return;
            await web.EnsureCoreWebView2Async(env);
            if (closing) return;
            var core = web.CoreWebView2;
            core.Settings.IsStatusBarEnabled = false;
            core.NewWindowRequested += (s,e) => { e.Handled = true; External(e.Uri); };
            core.NavigationStarting += (s,e) => {
                if (e.Uri == Home) return;
                e.Cancel = true;
                if (e.IsUserInitiated) External(e.Uri);
            };
            core.NavigationCompleted += Loaded;
            core.Navigate(Home);
        } catch (Exception ex) { Fail(ex.Message); }
    }

    static void External(string url) {
        Uri target;
        if (!Uri.TryCreate(url, UriKind.Absolute, out target) ||
            (target.Scheme != "https" && target.Scheme != "http")) return;
        try { Process.Start(new ProcessStartInfo(target.AbsoluteUri) { UseShellExecute=true }); }
        catch { MessageBox.Show("Не удалось открыть ссылку.", "Kufar Monitor"); }
    }

    async void Loaded(object sender, CoreWebView2NavigationCompletedEventArgs e) {
        if (closing || !e.IsSuccess && e.WebErrorStatus == CoreWebView2WebErrorStatus.OperationCanceled) return;
        try {
            if (!e.IsSuccess) throw new Exception("Ошибка загрузки интерфейса.");
            for (int i=0; i<100 && !closing; i++) {
                if (await web.ExecuteScriptAsync("!!(document.querySelector('#tabs button') && document.querySelector('#speech-toggle') && typeof flush==='function')") == "true") {
                    ready = true;
                    message.Hide();
                    web.Focus();
                    Text = "Kufar 2.0";
                    return;
                }
                await Task.Delay(100);
            }
            Fail("Проверьте доступность фильтров.");
        } catch (Exception ex) { Fail(ex.Message); }
    }

    void Fail(string reason) {
        if (closing) return;
        ready = false;
        MessageBox.Show(this, reason, "Kufar Monitor", MessageBoxButtons.OK, MessageBoxIcon.Error);
        Close();
    }

    async void ClosingWindow(object sender, FormClosingEventArgs e) {
        if (closing) return;
        e.Cancel = true;
        if (saving) return;
        saving = true;
        web.Enabled = false;
        if (ready && server != null && !server.HasExited) {
            bool ok = false;
            try {
                await web.ExecuteScriptAsync("window.desktopSave = 0; flush().then(ok => window.desktopSave=ok?1:-1).catch(()=>window.desktopSave=-1); void 0");
                for (int i=0; i<100; i++) {
                    await Task.Delay(60);
                    var result = await web.ExecuteScriptAsync("window.desktopSave");
                    if (result == "1") { ok = true; break; }
                    if (result == "-1") break;
                }
            } catch {}
            if (!ok && MessageBox.Show(this, "Не удалось сохранить фильтр. Закрыть без сохранения?",
                    "Kufar Monitor", MessageBoxButtons.YesNo, MessageBoxIcon.Warning,
                    MessageBoxDefaultButton.Button2) != DialogResult.Yes) {
                saving = false;
                web.Enabled = true;
                return;
            }
        }
        closing = true;
        Hide();
        web.Dispose();
        await Task.Yield();
        if (server != null) {
            await Task.Run(() => {
                try {
                    server.StandardInput.Close();
                    if (!server.WaitForExit(30000)) server.Kill();
                } catch (InvalidOperationException) {}
                finally { server.Dispose(); }
            });
        }
        Close();
    }
}
