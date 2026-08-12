using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.IO.Ports;
using System.Linq;
using System.Net;
using System.Net.Http;
using System.Reflection;
using System.Text;
using System.Windows.Forms;

[assembly: AssemblyTitle("Logistics Operations Hub")]
[assembly: AssemblyDescription("출퇴근, 반품, 입고 대조, X밴드 반납 단독 PC 통합 실행기")]
[assembly: AssemblyCompany("물류 사무업무 자동화")]
[assembly: AssemblyProduct("Logistics Operations Hub Portfolio Preview")]
[assembly: AssemblyVersion("0.2.0.0")]
[assembly: AssemblyFileVersion("0.2.0.0")]

namespace LogisticsUnifiedApp
{
    internal static class Program
    {
        [STAThread]
        private static int Main(string[] args)
        {
            if (args.Length > 0 && string.Equals(args[0], "--self-test", StringComparison.OrdinalIgnoreCase))
                return SelfTest.Run();

            if (args.Length > 1 && string.Equals(args[0], "--render-ui", StringComparison.OrdinalIgnoreCase))
                return UiRenderer.Render(args[1], args.Length > 2 ? args[2] : "dashboard");

            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            Application.Run(new MainForm());
            return 0;
        }
    }

    internal static class UiRenderer
    {
        public static int Render(string outputPath, string selectedPage)
        {
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            using (MainForm form = new MainForm())
            {
                form.Show();
                if (string.Equals(selectedPage, "xband", StringComparison.OrdinalIgnoreCase))
                    form.SelectXBandTab();
                else if (string.Equals(selectedPage, "history", StringComparison.OrdinalIgnoreCase))
                    form.SelectHistoryTab();
                Application.DoEvents();
                using (Bitmap bitmap = new Bitmap(form.ClientSize.Width, form.ClientSize.Height))
                {
                    form.DrawToBitmap(bitmap, new Rectangle(Point.Empty, form.ClientSize));
                    bitmap.Save(outputPath, System.Drawing.Imaging.ImageFormat.Png);
                }
                form.Close();
            }
            return 0;
        }
    }

    internal static class SelfTest
    {
        public static int Run()
        {
            string root = AppDomain.CurrentDomain.BaseDirectory;
            string[] required =
            {
                Path.Combine(root, "modules", "attendance", "src", "logistics_automation", "gui.py"),
                Path.Combine(root, "modules", "returns", "manage.py"),
                Path.Combine(root, "modules", "inbound", "PMS-EzAdmin_입고대조.exe"),
                Path.Combine(root, "modules", "xband-firmware", "src", "main.cpp"),
                Path.Combine(root, "scripts", "install.ps1"),
                Path.Combine(root, "scripts", "start_attendance.ps1"),
                Path.Combine(root, "scripts", "start_returns.ps1"),
                Path.Combine(root, "scripts", "create_return_admin.ps1"),
                Path.Combine(root, "scripts", "stop_returns.ps1"),
                Path.Combine(root, "scripts", "local_env.ps1"),
                Path.Combine(root, "modules", "returns", "config", "settings_local.py"),
            };

            int missing = 0;
            foreach (string path in required)
            {
                if (File.Exists(path))
                    Console.WriteLine("OK   " + path);
                else
                {
                    Console.Error.WriteLine("MISS " + path);
                    missing++;
                }
            }

            try
            {
                string[] ports = SerialPort.GetPortNames();
                Console.WriteLine("OK   serial API (ports: " + ports.Length + ")");
            }
            catch (Exception ex)
            {
                Console.Error.WriteLine("FAIL serial API: " + ex.Message);
                missing++;
            }

            try
            {
                string runId = RunHistoryStore.Append(
                    "launcher", "self-test", "SUCCEEDED", "실행 이력 쓰기 검사", null);
                bool found = RunHistoryStore.LoadRecent(50).Any(x => x.RunId == runId);
                if (!found) throw new InvalidOperationException("방금 기록한 실행 이력을 다시 읽지 못했습니다.");
                Console.WriteLine("OK   run history write/read");
            }
            catch (Exception ex)
            {
                Console.Error.WriteLine("FAIL run history: " + ex.Message);
                missing++;
            }

            Console.WriteLine(missing == 0 ? "SELF-TEST PASSED" : "SELF-TEST FAILED: " + missing);
            return missing == 0 ? 0 : 1;
        }
    }

    internal sealed class MainForm : Form
    {
        private const string ReturnUrl = "http://127.0.0.1:8765/operations/returns/";
        private static readonly HttpClient ReturnHealthClient = new HttpClient(
            new HttpClientHandler { UseProxy = false })
        {
            Timeout = TimeSpan.FromMilliseconds(650),
        };
        private readonly string _root;
        private readonly TabControl _tabs;
        private readonly ToolStripStatusLabel _statusText;
        private readonly Label _returnStatus;
        private readonly Timer _returnTimer;
        private bool _openReturnsWhenReady;
        private DateTime _returnOpenDeadline;

        private ComboBox _portList;
        private Button _connectButton;
        private RichTextBox _serialLog;
        private TextBox _serialCommand;
        private SerialPort _serial;
        private readonly object _serialHistorySync = new object();
        private string _serialHistoryBuffer = string.Empty;
        private DataGridView _historyGrid;
        private Label _historyStatus;

        public MainForm()
        {
            _root = AppDomain.CurrentDomain.BaseDirectory.TrimEnd(Path.DirectorySeparatorChar);

            Text = "Logistics Operations Hub";
            StartPosition = FormStartPosition.CenterScreen;
            MinimumSize = new Size(920, 650);
            Size = new Size(1050, 730);
            BackColor = Color.FromArgb(244, 247, 251);
            Font = new Font("Malgun Gothic", 9F);

            Controls.Add(BuildHeader());

            _tabs = new TabControl();
            _tabs.Dock = DockStyle.Fill;
            _tabs.Font = new Font("Malgun Gothic", 10F);
            _tabs.Padding = new Point(18, 6);
            _tabs.TabPages.Add(BuildDashboard());
            _tabs.TabPages.Add(BuildXBandPage());
            _tabs.TabPages.Add(BuildHistoryPage());
            _tabs.SelectedIndexChanged += delegate
            {
                if (_tabs.SelectedIndex == 2) RefreshHistory();
            };
            Controls.Add(_tabs);
            _tabs.BringToFront();

            StatusStrip status = new StatusStrip();
            _statusText = new ToolStripStatusLabel("준비됨");
            _statusText.Spring = true;
            _statusText.TextAlign = ContentAlignment.MiddleLeft;
            status.Items.Add(_statusText);
            status.Items.Add(new ToolStripStatusLabel("단독 PC · 로컬 저장"));
            Controls.Add(status);

            _returnStatus = FindReturnStatusLabel(_tabs.TabPages[0]);
            _returnTimer = new Timer();
            _returnTimer.Interval = 3000;
            _returnTimer.Tick += ReturnTimerTick;
            _returnTimer.Start();

            Shown += delegate
            {
                RecordHistory("launcher", "application.open", "SUCCEEDED", "통합 앱 실행", null);
                RefreshReturnStatus();
                RefreshPorts();
            };
            FormClosing += MainFormClosing;
        }

        private Control BuildHeader()
        {
            Panel panel = new Panel();
            panel.Dock = DockStyle.Top;
            panel.Height = 78;
            panel.BackColor = Color.FromArgb(27, 67, 120);

            Label title = new Label();
            title.AutoSize = true;
            title.Location = new Point(24, 13);
            title.Font = new Font("Malgun Gothic", 19F, FontStyle.Bold);
            title.ForeColor = Color.White;
            title.Text = "Logistics Operations Hub";
            panel.Controls.Add(title);

            Label subtitle = new Label();
            subtitle.AutoSize = true;
            subtitle.Location = new Point(27, 49);
            subtitle.Font = new Font("Malgun Gothic", 9F);
            subtitle.ForeColor = Color.FromArgb(215, 228, 245);
            subtitle.Text = "출퇴근 · 반품 · 입고 대조 · X밴드 반납";
            panel.Controls.Add(subtitle);
            return panel;
        }

        private TabPage BuildDashboard()
        {
            TabPage page = new TabPage("업무 대시보드");
            page.BackColor = Color.FromArgb(244, 247, 251);

            TableLayoutPanel grid = new TableLayoutPanel();
            grid.Dock = DockStyle.Fill;
            grid.Padding = new Padding(18);
            grid.ColumnCount = 2;
            grid.RowCount = 3;
            grid.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 50F));
            grid.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 50F));
            grid.RowStyles.Add(new RowStyle(SizeType.Percent, 45F));
            grid.RowStyles.Add(new RowStyle(SizeType.Percent, 45F));
            grid.RowStyles.Add(new RowStyle(SizeType.Absolute, 62F));

            grid.Controls.Add(BuildAttendanceCard(), 0, 0);
            grid.Controls.Add(BuildReturnsCard(), 1, 0);
            grid.Controls.Add(BuildInboundCard(), 0, 1);
            grid.Controls.Add(BuildXBandCard(), 1, 1);
            grid.Controls.Add(BuildBottomActions(), 0, 2);
            grid.SetColumnSpan(grid.GetControlFromPosition(0, 2), 2);
            page.Controls.Add(grid);
            return page;
        }

        private GroupBox NewCard(string title)
        {
            GroupBox card = new GroupBox();
            card.Text = title;
            card.Dock = DockStyle.Fill;
            card.Margin = new Padding(10);
            card.Padding = new Padding(16, 13, 16, 13);
            card.Font = new Font("Malgun Gothic", 11F, FontStyle.Bold);
            card.BackColor = Color.White;
            return card;
        }

        private GroupBox BuildAttendanceCard()
        {
            GroupBox card = NewCard("출퇴근 자동화");
            Label text = CardText("검수된 OCR JSON과 CAPS 자료를 반영해\r\n월별 출근부 및 검증 결과를 생성합니다.");
            Button start = PrimaryButton("출퇴근 자동화 열기");
            start.Click += delegate { RunScript("attendance", "start_attendance.ps1", false); };
            card.Controls.Add(text);
            card.Controls.Add(start);
            LayoutCard(card, text, start, null);
            return card;
        }

        private GroupBox BuildReturnsCard()
        {
            GroupBox card = NewCard("반품 프로세스");
            Label text = CardText("로컬 반품 서버와 관리자 화면을 실행합니다.\r\n최초 한 번 관리자 계정을 생성해야 합니다.");
            Label status = new Label();
            status.Name = "ReturnStatusLabel";
            status.AutoSize = true;
            status.Font = new Font("Malgun Gothic", 9F, FontStyle.Bold);
            status.ForeColor = Color.FromArgb(110, 110, 110);
            status.Text = "● 서버 확인 중";

            Button open = PrimaryButton("반품 화면 열기");
            open.Click += delegate { StartReturnsAndOpen(); };
            Button admin = SecondaryButton("관리자 설정");
            admin.Click += delegate { RunScript("returns", "create_return_admin.ps1", true); };
            Button stop = SecondaryButton("서버 종료");
            stop.Click += delegate { RunScript("returns", "stop_returns.ps1", false); };

            card.Controls.Add(text);
            card.Controls.Add(status);
            card.Controls.Add(open);
            card.Controls.Add(admin);
            card.Controls.Add(stop);

            text.Location = new Point(18, 33);
            text.Size = new Size(430, 47);
            status.Location = new Point(19, 84);
            open.Location = new Point(18, 112);
            open.Size = new Size(150, 36);
            admin.Location = new Point(176, 112);
            admin.Size = new Size(110, 36);
            stop.Location = new Point(294, 112);
            stop.Size = new Size(92, 36);
            return card;
        }

        private GroupBox BuildInboundCard()
        {
            GroupBox card = NewCard("PMS–EzAdmin 입고 대조");
            Label text = CardText("PMS와 EzAdmin 원본을 날짜별로 대조하고\r\n불일치·이월·중복 결과를 내보냅니다.");
            Button start = PrimaryButton("입고 대조 열기");
            start.Click += delegate { StartInbound(); };
            card.Controls.Add(text);
            card.Controls.Add(start);
            LayoutCard(card, text, start, null);
            return card;
        }

        private GroupBox BuildXBandCard()
        {
            GroupBox card = NewCard("X밴드 반납");
            Label text = CardText("ESP32를 USB로 연결해 작업자·태그·투입\r\n명령과 장치 응답을 확인합니다.");
            Button open = PrimaryButton("X밴드 연결 화면");
            open.Click += delegate { _tabs.SelectedIndex = 1; RefreshPorts(); };
            card.Controls.Add(text);
            card.Controls.Add(open);
            LayoutCard(card, text, open, null);
            return card;
        }

        private Panel BuildBottomActions()
        {
            Panel panel = new Panel();
            panel.Dock = DockStyle.Fill;
            Button install = SecondaryButton("최초 설치 / 복구");
            install.Location = new Point(8, 11);
            install.Size = new Size(145, 35);
            install.Click += delegate { RunScript("launcher", "install.ps1", true); };

            Button guide = SecondaryButton("사용 설명서");
            guide.Location = new Point(162, 11);
            guide.Size = new Size(120, 35);
            guide.Click += delegate { OpenPath(Path.Combine(_root, "사용설명서.md")); };

            Button folder = SecondaryButton("통합 앱 폴더");
            folder.Location = new Point(291, 11);
            folder.Size = new Size(125, 35);
            folder.Click += delegate { OpenPath(_root); };

            panel.Controls.Add(install);
            panel.Controls.Add(guide);
            panel.Controls.Add(folder);
            return panel;
        }

        private static void LayoutCard(GroupBox card, Label text, Button primary, Button secondary)
        {
            text.Location = new Point(18, 36);
            text.Size = new Size(430, 56);
            primary.Location = new Point(18, 111);
            primary.Size = new Size(170, 38);
            if (secondary != null)
            {
                secondary.Location = new Point(198, 111);
                secondary.Size = new Size(120, 38);
            }
        }

        private static Label CardText(string value)
        {
            Label label = new Label();
            label.Text = value;
            label.Font = new Font("Malgun Gothic", 9F);
            label.ForeColor = Color.FromArgb(68, 78, 91);
            return label;
        }

        private static Button PrimaryButton(string text)
        {
            Button button = new Button();
            button.Text = text;
            button.Font = new Font("Malgun Gothic", 9F, FontStyle.Bold);
            button.BackColor = Color.FromArgb(30, 111, 200);
            button.ForeColor = Color.White;
            button.FlatStyle = FlatStyle.Flat;
            button.FlatAppearance.BorderSize = 0;
            button.Cursor = Cursors.Hand;
            return button;
        }

        private static Button SecondaryButton(string text)
        {
            Button button = new Button();
            button.Text = text;
            button.Font = new Font("Malgun Gothic", 9F);
            button.BackColor = Color.White;
            button.ForeColor = Color.FromArgb(35, 66, 103);
            button.FlatStyle = FlatStyle.Flat;
            button.FlatAppearance.BorderColor = Color.FromArgb(160, 180, 203);
            button.Cursor = Cursors.Hand;
            return button;
        }

        private static Label FindReturnStatusLabel(Control parent)
        {
            Control[] found = parent.Controls.Find("ReturnStatusLabel", true);
            return found.Length == 0 ? null : found[0] as Label;
        }

        private TabPage BuildXBandPage()
        {
            TabPage page = new TabPage("X밴드 USB 연결");
            page.BackColor = Color.FromArgb(244, 247, 251);

            TableLayoutPanel layout = new TableLayoutPanel();
            layout.Dock = DockStyle.Fill;
            layout.ColumnCount = 1;
            layout.RowCount = 4;
            layout.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100F));
            layout.RowStyles.Add(new RowStyle(SizeType.Absolute, 58F));
            layout.RowStyles.Add(new RowStyle(SizeType.Absolute, 52F));
            layout.RowStyles.Add(new RowStyle(SizeType.Percent, 100F));
            layout.RowStyles.Add(new RowStyle(SizeType.Absolute, 58F));
            page.Controls.Add(layout);

            Panel top = new Panel();
            top.Dock = DockStyle.Fill;
            top.Padding = new Padding(16, 12, 16, 8);
            Label portLabel = new Label();
            portLabel.Text = "COM 포트";
            portLabel.AutoSize = true;
            portLabel.Location = new Point(18, 20);
            top.Controls.Add(portLabel);

            _portList = new ComboBox();
            _portList.DropDownStyle = ComboBoxStyle.DropDownList;
            _portList.Location = new Point(88, 16);
            _portList.Width = 120;
            top.Controls.Add(_portList);

            Button refresh = SecondaryButton("새로고침");
            refresh.Location = new Point(217, 14);
            refresh.Size = new Size(92, 31);
            refresh.Click += delegate { RefreshPorts(); };
            top.Controls.Add(refresh);

            _connectButton = PrimaryButton("연결");
            _connectButton.Location = new Point(318, 14);
            _connectButton.Size = new Size(86, 31);
            _connectButton.Click += delegate { ToggleSerial(); };
            top.Controls.Add(_connectButton);

            Label baud = new Label();
            baud.AutoSize = true;
            baud.Location = new Point(420, 20);
            baud.Text = "115200 baud";
            baud.ForeColor = Color.FromArgb(86, 96, 108);
            top.Controls.Add(baud);
            layout.Controls.Add(top, 0, 0);

            FlowLayoutPanel commands = new FlowLayoutPanel();
            commands.Dock = DockStyle.Fill;
            commands.Padding = new Padding(14, 7, 14, 5);
            commands.BackColor = Color.White;
            commands.Controls.Add(CommandButton("작업자 W001", "worker W001"));
            commands.Controls.Add(CommandButton("작업자 W002", "worker W002"));
            commands.Controls.Add(CommandButton("시뮬레이션 투입", "insert"));
            commands.Controls.Add(CommandButton("상태 확인", "status"));
            commands.Controls.Add(CommandButton("취소", "cancel"));
            commands.Controls.Add(CommandButton("시뮬레이션 초기화", "reset"));
            layout.Controls.Add(commands, 0, 1);

            Panel send = new Panel();
            send.Dock = DockStyle.Fill;
            send.Padding = new Padding(16, 10, 16, 10);
            _serialCommand = new TextBox();
            _serialCommand.Location = new Point(16, 15);
            _serialCommand.Width = 670;
            _serialCommand.KeyDown += SerialCommandKeyDown;
            send.Controls.Add(_serialCommand);

            Button sendButton = PrimaryButton("명령 전송");
            sendButton.Location = new Point(696, 12);
            sendButton.Size = new Size(105, 34);
            sendButton.Click += delegate { SendCustomCommand(); };
            send.Controls.Add(sendButton);

            Button clear = SecondaryButton("로그 지우기");
            clear.Location = new Point(811, 12);
            clear.Size = new Size(105, 34);
            clear.Click += delegate { _serialLog.Clear(); };
            send.Controls.Add(clear);
            layout.Controls.Add(send, 0, 3);

            _serialLog = new RichTextBox();
            _serialLog.Dock = DockStyle.Fill;
            _serialLog.ReadOnly = true;
            _serialLog.BackColor = Color.FromArgb(20, 27, 36);
            _serialLog.ForeColor = Color.FromArgb(203, 235, 210);
            _serialLog.Font = new Font("Consolas", 10F);
            _serialLog.BorderStyle = BorderStyle.None;
            _serialLog.AppendText("X밴드 ESP32를 연결하고 COM 포트를 선택하세요.\r\n");
            Panel consoleSurface = new Panel();
            consoleSurface.Dock = DockStyle.Fill;
            consoleSurface.Padding = new Padding(12);
            consoleSurface.BackColor = Color.FromArgb(20, 27, 36);
            consoleSurface.Controls.Add(_serialLog);
            layout.Controls.Add(consoleSurface, 0, 2);
            return page;
        }

        private TabPage BuildHistoryPage()
        {
            TabPage page = new TabPage("통합 실행 이력");
            page.BackColor = Color.FromArgb(244, 247, 251);

            Panel top = new Panel();
            top.Dock = DockStyle.Top;
            top.Height = 72;
            top.Padding = new Padding(18, 14, 18, 10);

            _historyStatus = new Label();
            _historyStatus.AutoSize = true;
            _historyStatus.Location = new Point(20, 24);
            _historyStatus.Text = "실행 이력을 불러오는 중입니다.";
            top.Controls.Add(_historyStatus);

            Button refresh = SecondaryButton("새로고침");
            refresh.Location = new Point(700, 17);
            refresh.Size = new Size(100, 34);
            refresh.Anchor = AnchorStyles.Top | AnchorStyles.Right;
            refresh.Click += delegate { RefreshHistory(); };
            top.Controls.Add(refresh);

            Button folder = SecondaryButton("이력 폴더");
            folder.Location = new Point(810, 17);
            folder.Size = new Size(100, 34);
            folder.Anchor = AnchorStyles.Top | AnchorStyles.Right;
            folder.Click += delegate
            {
                Directory.CreateDirectory(RunHistoryStore.HistoryDirectory);
                OpenPath(RunHistoryStore.HistoryDirectory);
            };
            top.Controls.Add(folder);
            page.Controls.Add(top);

            _historyGrid = new DataGridView();
            _historyGrid.Dock = DockStyle.Fill;
            _historyGrid.ReadOnly = true;
            _historyGrid.AllowUserToAddRows = false;
            _historyGrid.AllowUserToDeleteRows = false;
            _historyGrid.AllowUserToResizeRows = false;
            _historyGrid.AutoGenerateColumns = false;
            _historyGrid.BackgroundColor = Color.White;
            _historyGrid.BorderStyle = BorderStyle.None;
            _historyGrid.RowHeadersVisible = false;
            _historyGrid.SelectionMode = DataGridViewSelectionMode.FullRowSelect;
            _historyGrid.AutoSizeRowsMode = DataGridViewAutoSizeRowsMode.AllCells;
            _historyGrid.Columns.Add(new DataGridViewTextBoxColumn { HeaderText = "시각", Width = 145 });
            _historyGrid.Columns.Add(new DataGridViewTextBoxColumn { HeaderText = "모듈", Width = 105 });
            _historyGrid.Columns.Add(new DataGridViewTextBoxColumn { HeaderText = "작업", Width = 175 });
            _historyGrid.Columns.Add(new DataGridViewTextBoxColumn { HeaderText = "상태", Width = 95 });
            _historyGrid.Columns.Add(new DataGridViewTextBoxColumn { HeaderText = "내용", AutoSizeMode = DataGridViewAutoSizeColumnMode.Fill });
            _historyGrid.Columns.Add(new DataGridViewTextBoxColumn { HeaderText = "실행 ID", Width = 115 });
            page.Controls.Add(_historyGrid);
            _historyGrid.BringToFront();
            return page;
        }

        private void RefreshHistory()
        {
            if (_historyGrid == null) return;
            try
            {
                IList<RunHistoryRecord> records = RunHistoryStore.LoadRecent(500);
                _historyGrid.Rows.Clear();
                foreach (RunHistoryRecord record in records)
                {
                    DateTimeOffset timestamp;
                    string displayTime = DateTimeOffset.TryParse(record.Timestamp, out timestamp)
                        ? timestamp.LocalDateTime.ToString("yyyy-MM-dd HH:mm:ss")
                        : record.Timestamp;
                    string shortRunId = record.RunId != null && record.RunId.Length > 12
                        ? record.RunId.Substring(0, 12)
                        : record.RunId;
                    int index = _historyGrid.Rows.Add(
                        displayTime,
                        record.Module,
                        record.Action,
                        record.Status,
                        record.Summary,
                        shortRunId);
                    DataGridViewRow row = _historyGrid.Rows[index];
                    if (string.Equals(record.Status, "FAILED", StringComparison.OrdinalIgnoreCase))
                        row.DefaultCellStyle.BackColor = Color.FromArgb(255, 229, 229);
                    else if (string.Equals(record.Status, "SUCCEEDED", StringComparison.OrdinalIgnoreCase))
                        row.DefaultCellStyle.BackColor = Color.FromArgb(232, 247, 239);
                    else if (string.Equals(record.Status, "STARTED", StringComparison.OrdinalIgnoreCase))
                        row.DefaultCellStyle.BackColor = Color.FromArgb(235, 243, 252);
                }
                if (_historyStatus != null)
                    _historyStatus.Text = string.Format("최근 실행 이벤트 {0}건 · {1}", records.Count, RunHistoryStore.HistoryDirectory);
            }
            catch (Exception ex)
            {
                if (_historyStatus != null) _historyStatus.Text = "실행 이력을 읽을 수 없습니다: " + ex.Message;
            }
        }

        private Button CommandButton(string text, string command)
        {
            Button button = SecondaryButton(text);
            button.AutoSize = true;
            button.Height = 32;
            button.Margin = new Padding(4);
            button.Click += delegate { SendSerial(command); };
            return button;
        }

        private void RunScript(string module, string name, bool visible)
        {
            string path = Path.Combine(_root, "scripts", name);
            if (!File.Exists(path))
            {
                RecordHistory(module, name, "FAILED", "스크립트 파일 누락", null);
                MessageBox.Show("스크립트를 찾을 수 없습니다.\r\n" + path, "파일 누락", MessageBoxButtons.OK, MessageBoxIcon.Error);
                return;
            }

            string runId = RecordHistory(module, name, "STARTED", "스크립트 실행 시작", null);
            try
            {
                ProcessStartInfo info = new ProcessStartInfo();
                info.FileName = "powershell.exe";
                info.Arguments = "-NoProfile -ExecutionPolicy Bypass -File \"" + path + "\"";
                info.WorkingDirectory = _root;
                info.UseShellExecute = visible;
                info.CreateNoWindow = !visible;
                info.WindowStyle = visible ? ProcessWindowStyle.Normal : ProcessWindowStyle.Hidden;
                Process process = Process.Start(info);
                if (process == null) throw new InvalidOperationException("프로세스를 시작하지 못했습니다.");
                process.EnableRaisingEvents = true;
                process.Exited += delegate
                {
                    int exitCode = -1;
                    try { exitCode = process.ExitCode; } catch { }
                    string status = exitCode == 0 ? "SUCCEEDED" : "FAILED";
                    RecordHistory(module, name, status, "종료 코드 " + exitCode, runId);
                    try { process.Dispose(); } catch { }
                    if (!IsDisposed && IsHandleCreated)
                    {
                        try
                        {
                            BeginInvoke((MethodInvoker)delegate
                            {
                                if (_tabs.SelectedIndex == 2) RefreshHistory();
                            });
                        }
                        catch { }
                    }
                };
                SetStatus(name + " 실행 요청 완료");
            }
            catch (Exception ex)
            {
                RecordHistory(module, name, "FAILED", ex.Message, runId);
                MessageBox.Show(ex.Message, "실행 실패", MessageBoxButtons.OK, MessageBoxIcon.Error);
            }
        }

        private void StartInbound()
        {
            string path = Path.Combine(_root, "modules", "inbound", "PMS-EzAdmin_입고대조.exe");
            if (!File.Exists(path))
            {
                RecordHistory("inbound", "application.open", "FAILED", "입고대조 실행파일 누락", null);
                MessageBox.Show("입고대조 실행파일을 찾을 수 없습니다.", "파일 누락", MessageBoxButtons.OK, MessageBoxIcon.Error);
                return;
            }
            string runId = RecordHistory("inbound", "application.open", "STARTED", "입고 대조 화면 실행", null);
            try
            {
                ProcessStartInfo info = new ProcessStartInfo(path) { UseShellExecute = true };
                Process process = Process.Start(info);
                if (process == null) throw new InvalidOperationException("입고 대조 프로세스를 시작하지 못했습니다.");
                RecordHistory("inbound", "application.open", "SUCCEEDED", "입고 대조 화면 열림", runId);
                SetStatus("입고 대조 실행");
            }
            catch (Exception ex)
            {
                RecordHistory("inbound", "application.open", "FAILED", ex.Message, runId);
                MessageBox.Show(ex.Message, "입고 대조 실행 실패", MessageBoxButtons.OK, MessageBoxIcon.Error);
            }
        }

        private void StartReturnsAndOpen()
        {
            _openReturnsWhenReady = true;
            _returnOpenDeadline = DateTime.Now.AddSeconds(35);
            RunScript("returns", "start_returns.ps1", false);
            RefreshReturnStatus();
        }

        private void ReturnTimerTick(object sender, EventArgs e)
        {
            RefreshReturnStatus();
        }

        private void RefreshReturnStatus()
        {
            bool running = IsReturnsRunning();
            if (_returnStatus != null)
            {
                _returnStatus.Text = running ? "● 로컬 서버 실행 중" : "● 로컬 서버 중지";
                _returnStatus.ForeColor = running ? Color.FromArgb(25, 135, 84) : Color.FromArgb(120, 120, 120);
            }

            if (_openReturnsWhenReady && running)
            {
                _openReturnsWhenReady = false;
                OpenPath(ReturnUrl);
                RecordHistory("returns", "operations.open", "SUCCEEDED", "반품 운영 화면 열림", null);
                SetStatus("반품 관리자 화면 열기");
            }
            else if (_openReturnsWhenReady && DateTime.Now > _returnOpenDeadline)
            {
                _openReturnsWhenReady = false;
                RecordHistory("returns", "server.start", "FAILED", "35초 안에 health check 실패", null);
                MessageBox.Show("반품 서버가 시작되지 않았습니다. 최초 설치/복구를 먼저 실행하고 logs 폴더를 확인하세요.",
                    "서버 시작 실패", MessageBoxButtons.OK, MessageBoxIcon.Warning);
            }
        }

        private static string RecordHistory(
            string module, string action, string status, string summary, string runId)
        {
            try { return RunHistoryStore.Append(module, action, status, summary, runId); }
            catch { return string.IsNullOrWhiteSpace(runId) ? Guid.NewGuid().ToString("N") : runId; }
        }

        private static bool IsReturnsRunning()
        {
            try
            {
                using (HttpResponseMessage response = ReturnHealthClient
                    .GetAsync("http://127.0.0.1:8765/health/")
                    .GetAwaiter()
                    .GetResult())
                    return response.StatusCode == HttpStatusCode.OK;
            }
            catch
            {
                return false;
            }
        }

        private void OpenPath(string path)
        {
            try
            {
                ProcessStartInfo info = new ProcessStartInfo(path);
                info.UseShellExecute = true;
                Process.Start(info);
            }
            catch (Exception ex)
            {
                MessageBox.Show(ex.Message, "열기 실패", MessageBoxButtons.OK, MessageBoxIcon.Error);
            }
        }

        private void RefreshPorts()
        {
            if (_portList == null || (_serial != null && _serial.IsOpen)) return;
            string current = _portList.SelectedItem == null ? string.Empty : _portList.SelectedItem.ToString();
            _portList.Items.Clear();
            string[] ports = SerialPort.GetPortNames();
            Array.Sort(ports, StringComparer.OrdinalIgnoreCase);
            foreach (string port in ports) _portList.Items.Add(port);
            if (_portList.Items.Count > 0)
            {
                int index = _portList.Items.IndexOf(current);
                _portList.SelectedIndex = index >= 0 ? index : 0;
            }
            SetStatus(ports.Length == 0 ? "연결 가능한 COM 포트 없음" : "COM 포트 " + ports.Length + "개 발견");
        }

        private void ToggleSerial()
        {
            if (_serial != null && _serial.IsOpen)
            {
                CloseSerial();
                return;
            }
            if (_portList.SelectedItem == null)
            {
                MessageBox.Show("COM 포트를 선택하세요.", "X밴드 연결", MessageBoxButtons.OK, MessageBoxIcon.Information);
                return;
            }

            try
            {
                _serial = new SerialPort(_portList.SelectedItem.ToString(), 115200, Parity.None, 8, StopBits.One);
                _serial.Encoding = Encoding.UTF8;
                _serial.NewLine = "\n";
                _serial.ReadTimeout = 500;
                _serial.WriteTimeout = 1000;
                _serial.DataReceived += SerialDataReceived;
                _serial.Open();
                _connectButton.Text = "연결 해제";
                _portList.Enabled = false;
                AppendSerial("[PC] " + _serial.PortName + " 연결됨 (115200 baud)\r\n");
                RecordHistory("xband", "serial.connect", "SUCCEEDED", _serial.PortName + " 연결", null);
                SetStatus("X밴드 " + _serial.PortName + " 연결됨");
            }
            catch (Exception ex)
            {
                if (_serial != null) _serial.Dispose();
                _serial = null;
                RecordHistory("xband", "serial.connect", "FAILED", ex.Message, null);
                MessageBox.Show(ex.Message, "시리얼 연결 실패", MessageBoxButtons.OK, MessageBoxIcon.Error);
            }
        }

        private void CloseSerial()
        {
            if (_serial != null)
            {
                try { _serial.DataReceived -= SerialDataReceived; } catch { }
                try { if (_serial.IsOpen) _serial.Close(); } catch { }
                _serial.Dispose();
                _serial = null;
            }
            if (_connectButton != null) _connectButton.Text = "연결";
            if (_portList != null) _portList.Enabled = true;
            AppendSerial("[PC] 연결 해제\r\n");
            RecordHistory("xband", "serial.disconnect", "SUCCEEDED", "COM 포트 연결 해제", null);
            SetStatus("X밴드 연결 해제");
        }

        private void SerialDataReceived(object sender, SerialDataReceivedEventArgs e)
        {
            try
            {
                string value = _serial.ReadExisting();
                if (value.Length > 0)
                {
                    CaptureSerialHistory(value);
                    AppendSerial(value.Replace("\n", "\r\n"));
                }
            }
            catch (Exception ex)
            {
                AppendSerial("\r\n[PC ERROR] " + ex.Message + "\r\n");
                RecordHistory("xband", "serial.receive", "FAILED", ex.Message, null);
            }
        }

        private void SendSerial(string command)
        {
            if (_serial == null || !_serial.IsOpen)
            {
                MessageBox.Show("먼저 X밴드 COM 포트에 연결하세요.", "연결 필요", MessageBoxButtons.OK, MessageBoxIcon.Information);
                return;
            }
            try
            {
                _serial.WriteLine(command);
                AppendSerial("[PC >] " + command + "\r\n");
                string verb = command.Split(new char[] { ' ' }, 2)[0];
                RecordHistory("xband", "command." + verb.ToLowerInvariant(), "SUCCEEDED", "장치 명령 전송", null);
            }
            catch (Exception ex)
            {
                RecordHistory("xband", "serial.send", "FAILED", ex.Message, null);
                MessageBox.Show(ex.Message, "명령 전송 실패", MessageBoxButtons.OK, MessageBoxIcon.Error);
            }
        }

        private void CaptureSerialHistory(string value)
        {
            lock (_serialHistorySync)
            {
                _serialHistoryBuffer += value;
                if (_serialHistoryBuffer.IndexOf("RETURN_SUCCESS", StringComparison.OrdinalIgnoreCase) >= 0)
                {
                    RecordHistory("xband", "band.return", "SUCCEEDED", "X밴드 반납 완료", null);
                    _serialHistoryBuffer = string.Empty;
                }
                else if (_serialHistoryBuffer.IndexOf("INSERTION_TIMEOUT", StringComparison.OrdinalIgnoreCase) >= 0)
                {
                    RecordHistory("xband", "band.return", "FAILED", "투입 시간 초과", null);
                    _serialHistoryBuffer = string.Empty;
                }
                else if (_serialHistoryBuffer.Length > 4096)
                {
                    _serialHistoryBuffer = _serialHistoryBuffer.Substring(_serialHistoryBuffer.Length - 512);
                }
            }
        }

        private void SendCustomCommand()
        {
            string command = _serialCommand.Text.Trim();
            if (command.Length == 0) return;
            SendSerial(command);
            _serialCommand.Clear();
        }

        private void SerialCommandKeyDown(object sender, KeyEventArgs e)
        {
            if (e.KeyCode == Keys.Enter)
            {
                e.SuppressKeyPress = true;
                SendCustomCommand();
            }
        }

        private void AppendSerial(string value)
        {
            if (_serialLog == null || _serialLog.IsDisposed) return;
            if (_serialLog.InvokeRequired)
            {
                _serialLog.BeginInvoke(new Action<string>(AppendSerial), value);
                return;
            }
            _serialLog.AppendText(value);
            _serialLog.SelectionStart = _serialLog.TextLength;
            _serialLog.ScrollToCaret();
        }

        private void SetStatus(string value)
        {
            if (_statusText != null) _statusText.Text = value;
        }

        internal void SelectXBandTab()
        {
            _tabs.SelectedIndex = 1;
        }

        internal void SelectHistoryTab()
        {
            _tabs.SelectedIndex = 2;
            RefreshHistory();
        }

        private void MainFormClosing(object sender, FormClosingEventArgs e)
        {
            _returnTimer.Stop();
            if (_serial != null && _serial.IsOpen) CloseSerial();
            RecordHistory("launcher", "application.close", "SUCCEEDED", "통합 앱 종료", null);
        }
    }
}
