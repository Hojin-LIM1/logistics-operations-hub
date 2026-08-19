using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Net.Http;
using System.Threading.Tasks;
using System.Web.Script.Serialization;
using System.Windows.Forms;

namespace PMSInventoryOperationsHub
{
    internal static class Program
    {
        [STAThread]
        private static void Main(string[] args)
        {
            if (args.Length > 0 && string.Equals(args[0], "--self-test", StringComparison.OrdinalIgnoreCase))
            {
                Environment.ExitCode = LauncherSelfTest.Run(AppDomain.CurrentDomain.BaseDirectory);
                return;
            }
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            Application.Run(new HubForm());
        }
    }

    internal static class LauncherSelfTest
    {
        public static int Run(string root)
        {
            string[] required =
            {
                "backend\\manage.py",
                "scripts\\start_hub.ps1",
                "scripts\\stop_hub.ps1",
                "scripts\\create_admin.ps1",
                "modules\\inbound\\PMS-EzAdmin_입고대조.exe"
            };
            foreach (string relative in required)
            {
                if (!File.Exists(Path.Combine(root, relative))) return 2;
            }
            return 0;
        }
    }

    internal sealed class HubForm : Form
    {
        private const string BaseUrl = "http://127.0.0.1:8765";
        private static readonly Color Navy = Color.FromArgb(16, 44, 61);
        private static readonly Color Teal = Color.FromArgb(8, 127, 121);
        private static readonly Color Mint = Color.FromArgb(66, 198, 183);
        private static readonly Color Paper = Color.FromArgb(244, 247, 246);
        private static readonly HttpClient Http = new HttpClient { Timeout = TimeSpan.FromSeconds(2) };

        private readonly string appRoot;
        private readonly Label statusLabel;
        private readonly Label statusDot;
        private readonly Timer healthTimer;
        private bool checkingHealth;

        public HubForm()
        {
            appRoot = AppDomain.CurrentDomain.BaseDirectory.TrimEnd(Path.DirectorySeparatorChar);
            Text = "PMS 재고 운영 허브 0.3.0";
            StartPosition = FormStartPosition.CenterScreen;
            MinimumSize = new Size(980, 650);
            ClientSize = new Size(1180, 720);
            BackColor = Paper;
            Font = new Font("Malgun Gothic", 10F);

            TableLayoutPanel root = new TableLayoutPanel
            {
                Dock = DockStyle.Fill,
                ColumnCount = 1,
                RowCount = 3,
                Padding = new Padding(0),
                BackColor = Paper
            };
            root.RowStyles.Add(new RowStyle(SizeType.Absolute, 104F));
            root.RowStyles.Add(new RowStyle(SizeType.Percent, 100F));
            root.RowStyles.Add(new RowStyle(SizeType.Absolute, 66F));
            Controls.Add(root);

            Panel header = new Panel { Dock = DockStyle.Fill, BackColor = Navy, Padding = new Padding(28, 20, 28, 16) };
            root.Controls.Add(header, 0, 0);
            Label mark = new Label
            {
                Text = "PMS",
                ForeColor = Navy,
                BackColor = Mint,
                Font = new Font("Malgun Gothic", 12F, FontStyle.Bold),
                TextAlign = ContentAlignment.MiddleCenter,
                Location = new Point(28, 24),
                Size = new Size(56, 54)
            };
            header.Controls.Add(mark);
            Label title = new Label
            {
                Text = "PMS 재고 운영 허브",
                ForeColor = Color.White,
                Font = new Font("Malgun Gothic", 20F, FontStyle.Bold),
                AutoSize = true,
                Location = new Point(100, 20)
            };
            header.Controls.Add(title);
            Label subtitle = new Label
            {
                Text = "PMS 기준 재고에서 입고 · 유통기한 · 반품 이력을 하나로 연결합니다.",
                ForeColor = Color.FromArgb(193, 214, 222),
                AutoSize = true,
                Location = new Point(103, 62)
            };
            header.Controls.Add(subtitle);

            statusDot = new Label
            {
                Text = "●",
                ForeColor = Color.FromArgb(244, 166, 64),
                AutoSize = true,
                Anchor = AnchorStyles.Top | AnchorStyles.Right,
                Location = new Point(ClientSize.Width - 185, 34)
            };
            statusLabel = new Label
            {
                Text = "서버 확인 중",
                ForeColor = Color.White,
                Font = new Font("Malgun Gothic", 10F, FontStyle.Bold),
                AutoSize = true,
                Anchor = AnchorStyles.Top | AnchorStyles.Right,
                Location = new Point(ClientSize.Width - 160, 33)
            };
            header.Controls.Add(statusDot);
            header.Controls.Add(statusLabel);
            header.Resize += delegate
            {
                statusDot.Location = new Point(header.ClientSize.Width - 185, 34);
                statusLabel.Location = new Point(header.ClientSize.Width - 160, 33);
            };

            TableLayoutPanel content = new TableLayoutPanel
            {
                Dock = DockStyle.Fill,
                ColumnCount = 3,
                RowCount = 3,
                Padding = new Padding(24, 22, 24, 18),
                BackColor = Paper
            };
            for (int i = 0; i < 3; i++) content.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 33.333F));
            content.RowStyles.Add(new RowStyle(SizeType.Percent, 50F));
            content.RowStyles.Add(new RowStyle(SizeType.Percent, 50F));
            content.RowStyles.Add(new RowStyle(SizeType.Absolute, 62F));
            root.Controls.Add(content, 0, 1);

            content.Controls.Add(ModuleButton("01  운영 현황\nPMS 대조와 오늘의 재고 흐름", Teal, async delegate { await OpenHubPageAsync("/inventory/"); }), 0, 0);
            content.Controls.Add(ModuleButton("02  PMS 기준 재고\n전체 스냅샷 업로드 · 차이 확인", Color.FromArgb(23, 107, 135), async delegate { await OpenHubPageAsync("/inventory/pms/import/"); }), 1, 0);
            content.Controls.Add(ModuleButton("03  재고 조회\n상품 · 창고 · 로케이션 · LOT", Color.FromArgb(35, 102, 87), async delegate { await OpenHubPageAsync("/inventory/lookup/"); }), 2, 0);
            content.Controls.Add(ModuleButton("04  재고 원장\n입고 · 반품 · 조정 · 취소 분개", Color.FromArgb(52, 85, 116), async delegate { await OpenHubPageAsync("/inventory/ledger/"); }), 0, 1);
            content.Controls.Add(ModuleButton("05  입고 대조\nPMS와 EzAdmin 파일 분석", Color.FromArgb(101, 83, 130), delegate { OpenExecutable("modules\\inbound\\PMS-EzAdmin_입고대조.exe"); }), 1, 1);
            content.Controls.Add(ModuleButton("06  유통기한 분석\n표본 통계 · 공식 기준 · 사람 검토", Color.FromArgb(139, 82, 62), async delegate { await OpenHubPageAsync("/expiry/"); }), 2, 1);

            FlowLayoutPanel tools = new FlowLayoutPanel { Dock = DockStyle.Fill, FlowDirection = FlowDirection.LeftToRight, Padding = new Padding(4, 8, 4, 0), WrapContents = false };
            tools.Controls.Add(ToolButton("입고 결과 반영", async delegate { await OpenHubPageAsync("/inventory/inbound/import/"); }));
            tools.Controls.Add(ToolButton("반품 운영", async delegate { await OpenHubPageAsync("/operations/returns/"); }));
            tools.Controls.Add(ToolButton("관리자 계정 만들기", delegate { OpenPowerShell("scripts\\create_admin.ps1", false); }));
            tools.Controls.Add(ToolButton("최초 설치 / 복구", delegate { OpenPowerShell("scripts\\install.ps1", false); }));
            tools.Controls.Add(ToolButton("서버 종료", async delegate { await StopHubAsync(); }));
            content.SetColumnSpan(tools, 3);
            content.Controls.Add(tools, 0, 2);

            Panel footer = new Panel { Dock = DockStyle.Fill, BackColor = Color.White, Padding = new Padding(28, 15, 28, 12) };
            footer.Controls.Add(new Label
            {
                Text = "단독 PC 운영 모드  ·  127.0.0.1 전용  ·  SQLite 단일 writer  ·  원장 이벤트 수정/삭제 금지",
                ForeColor = Color.FromArgb(83, 103, 113),
                AutoSize = true,
                Location = new Point(28, 23)
            });
            root.Controls.Add(footer, 0, 2);

            healthTimer = new Timer { Interval = 5000 };
            healthTimer.Tick += async delegate { await RefreshHealthAsync(); };
            Shown += async delegate { healthTimer.Start(); await RefreshHealthAsync(); };
            FormClosed += delegate { healthTimer.Stop(); };
        }

        private Button ModuleButton(string text, Color color, EventHandler click)
        {
            Button button = new Button
            {
                Text = text,
                Dock = DockStyle.Fill,
                Margin = new Padding(8),
                Padding = new Padding(18),
                FlatStyle = FlatStyle.Flat,
                FlatAppearance = { BorderSize = 0, MouseOverBackColor = ControlPaint.Light(color, 0.08F) },
                BackColor = color,
                ForeColor = Color.White,
                Font = new Font("Malgun Gothic", 13F, FontStyle.Bold),
                TextAlign = ContentAlignment.MiddleLeft,
                Cursor = Cursors.Hand
            };
            button.Click += click;
            return button;
        }

        private Button ToolButton(string text, EventHandler click)
        {
            Button button = new Button
            {
                Text = text,
                AutoSize = true,
                MinimumSize = new Size(150, 43),
                Margin = new Padding(4),
                FlatStyle = FlatStyle.Flat,
                BackColor = Color.White,
                ForeColor = Navy,
                Font = new Font("Malgun Gothic", 9.5F, FontStyle.Bold),
                Cursor = Cursors.Hand
            };
            button.FlatAppearance.BorderColor = Color.FromArgb(145, 167, 176);
            button.Click += click;
            return button;
        }

        private async Task OpenHubPageAsync(string path)
        {
            if (!await EnsureHubAsync()) return;
            Process.Start(new ProcessStartInfo(BaseUrl + path) { UseShellExecute = true });
        }

        private async Task<bool> EnsureHubAsync()
        {
            if (await IsHealthyAsync()) return true;
            SetStatus("서버 시작 중", Color.FromArgb(244, 166, 64));
            int exitCode = await RunPowerShellAsync("scripts\\start_hub.ps1", true);
            bool healthy = exitCode == 0 && await IsHealthyAsync();
            if (!healthy)
            {
                string hint = exitCode == 2 || exitCode == 5
                    ? "최초 설치 / 복구를 먼저 실행해 주세요."
                    : "서버를 시작하지 못했습니다. logs\\hub-error.log를 확인해 주세요.";
                MessageBox.Show(hint + "\n종료 코드: " + exitCode, "실행 실패", MessageBoxButtons.OK, MessageBoxIcon.Warning);
            }
            await RefreshHealthAsync();
            return healthy;
        }

        private async Task StopHubAsync()
        {
            int exitCode = await RunPowerShellAsync("scripts\\stop_hub.ps1", true);
            if (exitCode != 0) MessageBox.Show("서버 종료에 실패했습니다. 종료 코드: " + exitCode, "종료 실패", MessageBoxButtons.OK, MessageBoxIcon.Warning);
            await RefreshHealthAsync();
        }

        private void OpenExecutable(string relativePath)
        {
            string path = Path.Combine(appRoot, relativePath);
            if (!File.Exists(path))
            {
                MessageBox.Show("파일을 찾을 수 없습니다.\n" + path, "실행 실패", MessageBoxButtons.OK, MessageBoxIcon.Warning);
                return;
            }
            Process.Start(new ProcessStartInfo(path) { WorkingDirectory = Path.GetDirectoryName(path), UseShellExecute = true });
        }

        private void OpenPowerShell(string relativePath, bool hidden)
        {
            string script = Path.Combine(appRoot, relativePath);
            if (!File.Exists(script))
            {
                MessageBox.Show("스크립트를 찾을 수 없습니다.\n" + script, "실행 실패", MessageBoxButtons.OK, MessageBoxIcon.Warning);
                return;
            }
            Process.Start(new ProcessStartInfo
            {
                FileName = "powershell.exe",
                Arguments = "-NoProfile -ExecutionPolicy Bypass -File \"" + script + "\"",
                WorkingDirectory = appRoot,
                UseShellExecute = !hidden,
                CreateNoWindow = hidden,
                WindowStyle = hidden ? ProcessWindowStyle.Hidden : ProcessWindowStyle.Normal
            });
        }

        private Task<int> RunPowerShellAsync(string relativePath, bool hidden)
        {
            return Task.Run(delegate
            {
                string script = Path.Combine(appRoot, relativePath);
                if (!File.Exists(script)) return 127;
                using (Process process = Process.Start(new ProcessStartInfo
                {
                    FileName = "powershell.exe",
                    Arguments = "-NoProfile -ExecutionPolicy Bypass -File \"" + script + "\"",
                    WorkingDirectory = appRoot,
                    UseShellExecute = false,
                    CreateNoWindow = hidden,
                    WindowStyle = hidden ? ProcessWindowStyle.Hidden : ProcessWindowStyle.Normal
                }))
                {
                    process.WaitForExit();
                    return process.ExitCode;
                }
            });
        }

        private async Task RefreshHealthAsync()
        {
            if (checkingHealth) return;
            checkingHealth = true;
            try
            {
                bool healthy = await IsHealthyAsync();
                SetStatus(healthy ? "서버 정상" : "서버 중지", healthy ? Mint : Color.FromArgb(244, 166, 64));
            }
            finally { checkingHealth = false; }
        }

        private static async Task<bool> IsHealthyAsync()
        {
            try
            {
                using (HttpResponseMessage response = await Http.GetAsync(BaseUrl + "/health/"))
                {
                    if (!response.IsSuccessStatusCode) return false;
                    string json = await response.Content.ReadAsStringAsync();
                    Dictionary<string, object> payload = new JavaScriptSerializer().Deserialize<Dictionary<string, object>>(json);
                    object service;
                    object status;
                    object checksObject;
                    if (!payload.TryGetValue("service", out service) || !payload.TryGetValue("status", out status) || !payload.TryGetValue("checks", out checksObject)) return false;
                    Dictionary<string, object> checks = checksObject as Dictionary<string, object>;
                    object database;
                    return string.Equals(Convert.ToString(service), "pms-inventory-operations-hub", StringComparison.Ordinal)
                        && string.Equals(Convert.ToString(status), "ok", StringComparison.Ordinal)
                        && checks != null
                        && checks.TryGetValue("database", out database)
                        && string.Equals(Convert.ToString(database), "ok", StringComparison.Ordinal);
                }
            }
            catch { return false; }
        }

        private void SetStatus(string text, Color color)
        {
            if (InvokeRequired)
            {
                BeginInvoke(new Action<string, Color>(SetStatus), text, color);
                return;
            }
            statusLabel.Text = text;
            statusDot.ForeColor = color;
        }
    }
}
