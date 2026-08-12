using System;
using System.Collections.Generic;
using System.ComponentModel;
using System.Drawing;
using System.IO;
using System.Linq;
using System.Threading;
using System.Windows.Forms;

namespace InboundReconcile
{
    public sealed class MainForm : Form
    {
        private TextBox _folderText;
        private DateTimePicker _startDate;
        private DateTimePicker _endDate;
        private TextBox _workersText;
        private Button _analyzeButton;
        private Button _exportButton;
        private ComboBox _filterCombo;
        private TextBox _searchText;
        private DataGridView _grid;
        private TextBox _logText;
        private Label _statusLabel;
        private Label _totalValue;
        private Label _matchValue;
        private Label _mismatchValue;
        private Label _carryValue;
        private Label _duplicateValue;

        private AnalysisResult _result;
        private AnalysisOptions _options;

        public MainForm()
        {
            Text = "PMS–EzAdmin 입고 대조";
            StartPosition = FormStartPosition.CenterScreen;
            MinimumSize = new Size(1100, 720);
            Size = new Size(1450, 880);
            Font = new Font("맑은 고딕", 9F);
            BackColor = Color.FromArgb(245, 247, 250);

            var root = new TableLayoutPanel();
            root.Dock = DockStyle.Fill;
            root.Padding = new Padding(18);
            root.ColumnCount = 1;
            root.RowCount = 5;
            root.RowStyles.Add(new RowStyle(SizeType.AutoSize));
            root.RowStyles.Add(new RowStyle(SizeType.AutoSize));
            root.RowStyles.Add(new RowStyle(SizeType.AutoSize));
            root.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
            root.RowStyles.Add(new RowStyle(SizeType.AutoSize));
            Controls.Add(root);

            root.Controls.Add(BuildHeader(), 0, 0);

            var settings = new TableLayoutPanel();
            settings.Dock = DockStyle.Top;
            settings.AutoSize = true;
            settings.BackColor = Color.White;
            settings.Padding = new Padding(14);
            settings.ColumnCount = 6;
            settings.RowCount = 3;
            settings.ColumnStyles.Add(new ColumnStyle(SizeType.AutoSize));
            settings.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 58));
            settings.ColumnStyles.Add(new ColumnStyle(SizeType.AutoSize));
            settings.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 18));
            settings.ColumnStyles.Add(new ColumnStyle(SizeType.AutoSize));
            settings.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 24));

            settings.Controls.Add(LabelFor("원본 폴더"), 0, 0);
            _folderText = new TextBox { Dock = DockStyle.Fill, Margin = new Padding(8), Text = GuessInitialFolder() };
            settings.Controls.Add(_folderText, 1, 0);
            settings.SetColumnSpan(_folderText, 4);
            var browseButton = ActionButton("폴더 선택", Color.FromArgb(91, 104, 117));
            browseButton.Click += BrowseFolder;
            settings.Controls.Add(browseButton, 5, 0);

            settings.Controls.Add(LabelFor("시작일"), 0, 1);
            _startDate = new DateTimePicker { Format = DateTimePickerFormat.Custom, CustomFormat = "yyyy-MM-dd", Dock = DockStyle.Fill, Margin = new Padding(8) };
            DateTime now = DateTime.Today;
            _startDate.Value = new DateTime(now.Year, now.Month, 1);
            settings.Controls.Add(_startDate, 1, 1);
            settings.Controls.Add(LabelFor("분석일"), 2, 1);
            _endDate = new DateTimePicker { Format = DateTimePickerFormat.Custom, CustomFormat = "yyyy-MM-dd", Dock = DockStyle.Fill, Margin = new Padding(8) };
            _endDate.Value = now;
            settings.Controls.Add(_endDate, 3, 1);
            settings.Controls.Add(LabelFor("조회 작업자"), 4, 1);
            _workersText = new TextBox { Dock = DockStyle.Fill, Margin = new Padding(8), Text = "성복진, 서효준, 박다솜" };
            settings.Controls.Add(_workersText, 5, 1);

            var hint = new Label
            {
                AutoSize = true,
                ForeColor = Color.FromArgb(92, 103, 112),
                Text = "EzAdmin 파일번호 (1) = 시작일로 계산합니다. PMS·EzAdmin 원본을 같은 폴더에 두고 분석하세요.",
                Margin = new Padding(8, 7, 8, 4)
            };
            settings.Controls.Add(hint, 0, 2);
            settings.SetColumnSpan(hint, 5);
            _analyzeButton = ActionButton("입고 대조 실행", Color.FromArgb(0, 120, 108));
            _analyzeButton.Click += StartAnalysis;
            settings.Controls.Add(_analyzeButton, 5, 2);
            root.Controls.Add(settings, 0, 1);

            root.Controls.Add(BuildSummaryPanel(), 0, 2);
            root.Controls.Add(BuildTabs(), 0, 3);

            var status = new Panel { Dock = DockStyle.Fill, Height = 34, BackColor = Color.White, Padding = new Padding(10, 7, 10, 5) };
            _statusLabel = new Label { AutoSize = true, Text = "원본 폴더와 날짜를 확인한 뒤 실행하세요.", ForeColor = Color.FromArgb(70, 79, 86) };
            status.Controls.Add(_statusLabel);
            root.Controls.Add(status, 0, 4);
        }

        private Control BuildHeader()
        {
            var panel = new Panel { Height = 78, Dock = DockStyle.Fill, BackColor = Color.FromArgb(24, 55, 79), Padding = new Padding(18, 10, 18, 10) };
            var title = new Label { AutoSize = true, ForeColor = Color.White, Font = new Font("맑은 고딕", 18F, FontStyle.Bold), Text = "PMS–EzAdmin 입고 대조" };
            var subtitle = new Label { AutoSize = true, ForeColor = Color.FromArgb(202, 224, 238), Location = new Point(20, 46), Text = "상품코드 · 유통기한 · 로케이션 · 수량을 비교하고 미확인 건을 다음 날짜로 이월합니다." };
            panel.Controls.Add(title);
            panel.Controls.Add(subtitle);
            return panel;
        }

        private Control BuildSummaryPanel()
        {
            var cards = new TableLayoutPanel { Dock = DockStyle.Top, Height = 90, ColumnCount = 5, Padding = new Padding(0, 10, 0, 10) };
            for (int i = 0; i < 5; i++) cards.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 20));
            _totalValue = AddCard(cards, 0, "전체", Color.FromArgb(24, 55, 79));
            _matchValue = AddCard(cards, 1, "일치", Color.FromArgb(0, 120, 108));
            _mismatchValue = AddCard(cards, 2, "불일치", Color.FromArgb(209, 127, 0));
            _carryValue = AddCard(cards, 3, "이월", Color.FromArgb(192, 57, 43));
            _duplicateValue = AddCard(cards, 4, "중복 그룹", Color.FromArgb(72, 96, 165));
            return cards;
        }

        private Label AddCard(TableLayoutPanel parent, int column, string label, Color accent)
        {
            var card = new Panel { Dock = DockStyle.Fill, BackColor = Color.White, Margin = new Padding(column == 0 ? 0 : 6, 0, column == 4 ? 0 : 6, 0), Padding = new Padding(14, 8, 14, 8) };
            card.Paint += delegate(object sender, PaintEventArgs e) { using (var brush = new SolidBrush(accent)) e.Graphics.FillRectangle(brush, 0, 0, 5, card.Height); };
            var caption = new Label { Text = label, AutoSize = true, ForeColor = Color.FromArgb(92, 103, 112), Location = new Point(16, 10) };
            var value = new Label { Text = "-", AutoSize = true, ForeColor = accent, Font = new Font("맑은 고딕", 18F, FontStyle.Bold), Location = new Point(14, 32) };
            card.Controls.Add(caption);
            card.Controls.Add(value);
            parent.Controls.Add(card, column, 0);
            return value;
        }

        private Control BuildTabs()
        {
            var tabs = new TabControl { Dock = DockStyle.Fill };
            var resultTab = new TabPage("검증 결과") { BackColor = Color.White };
            var logTab = new TabPage("처리 로그") { BackColor = Color.White };

            var resultRoot = new TableLayoutPanel { Dock = DockStyle.Fill, ColumnCount = 1, RowCount = 2 };
            resultRoot.RowStyles.Add(new RowStyle(SizeType.AutoSize));
            resultRoot.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
            var toolbar = new FlowLayoutPanel { Dock = DockStyle.Fill, AutoSize = true, Padding = new Padding(8), BackColor = Color.FromArgb(249, 250, 252) };
            toolbar.Controls.Add(LabelFor("필터"));
            _filterCombo = new ComboBox { DropDownStyle = ComboBoxStyle.DropDownList, Width = 130, Margin = new Padding(6) };
            _filterCombo.Items.AddRange(new object[] { "전체", "일치", "불일치", "이월", "중복" });
            _filterCombo.SelectedIndex = 0;
            _filterCombo.SelectedIndexChanged += delegate { ApplyFilter(); };
            toolbar.Controls.Add(_filterCombo);
            toolbar.Controls.Add(LabelFor("검색"));
            _searchText = new TextBox { Width = 260, Margin = new Padding(6) };
            _searchText.TextChanged += delegate { ApplyFilter(); };
            toolbar.Controls.Add(_searchText);
            _exportButton = ActionButton("결과 내보내기", Color.FromArgb(47, 117, 181));
            _exportButton.Enabled = false;
            _exportButton.Margin = new Padding(20, 3, 3, 3);
            _exportButton.Click += StartExport;
            toolbar.Controls.Add(_exportButton);
            resultRoot.Controls.Add(toolbar, 0, 0);

            _grid = new DataGridView();
            ConfigureGrid(_grid);
            resultRoot.Controls.Add(_grid, 0, 1);
            resultTab.Controls.Add(resultRoot);

            _logText = new TextBox { Dock = DockStyle.Fill, Multiline = true, ReadOnly = true, ScrollBars = ScrollBars.Both, Font = new Font("Consolas", 9F), BackColor = Color.White };
            logTab.Controls.Add(_logText);
            tabs.TabPages.Add(resultTab);
            tabs.TabPages.Add(logTab);
            return tabs;
        }

        private static void ConfigureGrid(DataGridView grid)
        {
            grid.Dock = DockStyle.Fill;
            grid.ReadOnly = true;
            grid.AllowUserToAddRows = false;
            grid.AllowUserToDeleteRows = false;
            grid.AutoGenerateColumns = false;
            grid.SelectionMode = DataGridViewSelectionMode.FullRowSelect;
            grid.MultiSelect = false;
            grid.BackgroundColor = Color.White;
            grid.BorderStyle = BorderStyle.None;
            grid.RowHeadersVisible = false;
            grid.EnableHeadersVisualStyles = false;
            grid.ColumnHeadersDefaultCellStyle.BackColor = Color.FromArgb(31, 78, 121);
            grid.ColumnHeadersDefaultCellStyle.ForeColor = Color.White;
            grid.ColumnHeadersDefaultCellStyle.Font = new Font("맑은 고딕", 9F, FontStyle.Bold);
            grid.ColumnHeadersHeight = 34;
            grid.RowTemplate.Height = 28;

            AddColumn(grid, "InboundDate", "입고날짜", 92);
            AddColumn(grid, "Location", "PMS 로케이션", 125);
            AddColumn(grid, "ProductCode", "이지 상품코드", 105);
            AddColumn(grid, "ProductName", "상품명", 280);
            AddColumn(grid, "ExpirationDate", "유통기한", 92);
            AddColumn(grid, "PmsQuantity", "PMS 수량", 80, "#,##0.###");
            AddColumn(grid, "EzQuantity", "EzAdmin 수량", 95, "#,##0.###");
            AddColumn(grid, "DuplicateCount", "중복수량수", 84);
            AddColumn(grid, "MatchStatus", "일치 여부", 78);
            AddColumn(grid, "CarryStatus", "이월 여부", 78);
            AddColumn(grid, "Worker", "작업자", 80);
            AddColumn(grid, "Note", "확인 메모", 290);

            grid.CellFormatting += delegate(object sender, DataGridViewCellFormattingEventArgs e)
            {
                ReconcileRow row = grid.Rows[e.RowIndex].DataBoundItem as ReconcileRow;
                if (row == null) return;
                if (row.MatchStatus == "불일치") grid.Rows[e.RowIndex].DefaultCellStyle.BackColor = Color.FromArgb(255, 244, 204);
                else if (row.CarryStatus == "이월") grid.Rows[e.RowIndex].DefaultCellStyle.BackColor = Color.FromArgb(255, 224, 228);
                else if (row.DuplicateCount.HasValue) grid.Rows[e.RowIndex].DefaultCellStyle.BackColor = Color.FromArgb(232, 241, 250);
                else grid.Rows[e.RowIndex].DefaultCellStyle.BackColor = Color.White;
            };
        }

        private static void AddColumn(DataGridView grid, string property, string header, int width, string format)
        {
            var column = new DataGridViewTextBoxColumn { DataPropertyName = property, HeaderText = header, Width = width, SortMode = DataGridViewColumnSortMode.Automatic };
            if (!string.IsNullOrEmpty(format)) column.DefaultCellStyle.Format = format;
            grid.Columns.Add(column);
        }

        private static void AddColumn(DataGridView grid, string property, string header, int width)
        {
            AddColumn(grid, property, header, width, null);
        }

        private void BrowseFolder(object sender, EventArgs e)
        {
            using (var dialog = new FolderBrowserDialog())
            {
                dialog.Description = "PMS와 EzAdmin 원본 파일이 있는 폴더를 선택하세요.";
                if (Directory.Exists(_folderText.Text)) dialog.SelectedPath = _folderText.Text;
                if (dialog.ShowDialog(this) == DialogResult.OK) _folderText.Text = dialog.SelectedPath;
            }
        }

        private void StartAnalysis(object sender, EventArgs e)
        {
            string validation = ValidateOptions();
            if (validation != null)
            {
                MessageBox.Show(this, validation, "입력 확인", MessageBoxButtons.OK, MessageBoxIcon.Warning);
                return;
            }

            _options = BuildOptions();
            string runId = Guid.NewGuid().ToString("N");
            RunHistoryStore.TryAppend(
                "ANALYZE_INBOUND",
                "STARTED",
                string.Format("입고 대조를 시작했습니다. ({0:yyyy-MM-dd}~{1:yyyy-MM-dd})", _options.StartDate, _options.EndDate),
                runId);
            SetBusy(true, "Excel 원본을 읽고 대조하는 중입니다...");
            var thread = new Thread(delegate()
            {
                try
                {
                    AnalysisResult analysis;
                    using (var reader = new ExcelInputReader()) analysis = reader.LoadAndAnalyze(_options);
                    DailyResult finalDay = analysis.GetDay(_options.EndDate);
                    RunHistoryStore.TryAppend(
                        "ANALYZE_INBOUND",
                        "SUCCEEDED",
                        string.Format(
                            "PMS {0:N0}건, EzAdmin {1:N0}건, 결과 {2:N0}건",
                            analysis.PmsRowCount,
                            analysis.EzRowCount,
                            finalDay == null ? 0 : finalDay.Rows.Count),
                        runId);
                    BeginInvoke((MethodInvoker)delegate { ShowResult(analysis); });
                }
                catch (Exception ex)
                {
                    RunHistoryStore.TryAppend(
                        "ANALYZE_INBOUND",
                        "FAILED",
                        "입고 대조가 중단되었습니다. (" + ex.GetType().Name + ")",
                        runId);
                    BeginInvoke((MethodInvoker)delegate
                    {
                        SetBusy(false, "실행 중 오류가 발생했습니다.");
                        MessageBox.Show(this, RootMessage(ex), "입고 대조 오류", MessageBoxButtons.OK, MessageBoxIcon.Error);
                    });
                }
            });
            thread.IsBackground = true;
            thread.SetApartmentState(ApartmentState.STA);
            thread.Start();
        }

        private void ShowResult(AnalysisResult analysis)
        {
            _result = analysis;
            _logText.Text = string.Join(Environment.NewLine, analysis.LogLines);
            DailyResult day = analysis.GetDay(_options.EndDate);
            if (day == null) day = new DailyResult { Date = _options.EndDate };
            _totalValue.Text = day.Rows.Count.ToString("N0");
            _matchValue.Text = day.MatchCount.ToString("N0");
            _mismatchValue.Text = day.MismatchCount.ToString("N0");
            _carryValue.Text = day.CarryCount.ToString("N0");
            _duplicateValue.Text = day.DuplicateGroupCount.ToString("N0");
            ApplyFilter();
            _exportButton.Enabled = true;
            SetBusy(false, string.Format("완료: PMS {0}개/{1:N0}건, EzAdmin {2}개/{3:N0}건을 읽었습니다.",
                analysis.PmsFileCount, analysis.PmsRowCount, analysis.EzFileCount, analysis.EzRowCount));
        }

        private void ApplyFilter()
        {
            if (_result == null || _options == null) return;
            DailyResult day = _result.GetDay(_options.EndDate);
            IEnumerable<ReconcileRow> rows = day == null ? Enumerable.Empty<ReconcileRow>() : day.Rows;
            string filter = _filterCombo.SelectedItem == null ? "전체" : _filterCombo.SelectedItem.ToString();
            if (filter == "일치") rows = rows.Where(x => x.MatchStatus == "일치");
            else if (filter == "불일치") rows = rows.Where(x => x.MatchStatus == "불일치");
            else if (filter == "이월") rows = rows.Where(x => x.CarryStatus == "이월");
            else if (filter == "중복") rows = rows.Where(x => x.DuplicateCount.HasValue);

            string search = ValueNormalizer.CleanText(_searchText.Text);
            if (search.Length > 0)
            {
                rows = rows.Where(x => Contains(x.ProductCode, search) || Contains(x.ProductName, search)
                    || Contains(x.Location, search) || Contains(x.Worker, search));
            }
            _grid.DataSource = new BindingList<ReconcileRow>(rows.ToList());
        }

        private void StartExport(object sender, EventArgs e)
        {
            if (_result == null || _options == null) return;
            using (var dialog = new SaveFileDialog())
            {
                dialog.Filter = "Excel 통합문서 (*.xlsx)|*.xlsx|CSV UTF-8 (*.csv)|*.csv";
                dialog.FileName = "입고대조_" + _options.EndDate.ToString("yyyyMMdd") + ".xlsx";
                dialog.InitialDirectory = Directory.Exists(_options.FolderPath) ? _options.FolderPath : Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory);
                if (dialog.ShowDialog(this) != DialogResult.OK) return;
                string path = dialog.FileName;
                string runId = Guid.NewGuid().ToString("N");
                RunHistoryStore.TryAppend(
                    "EXPORT_INBOUND",
                    "STARTED",
                    "입고 대조 결과 내보내기를 시작했습니다. (" + Path.GetFileName(path) + ")",
                    runId);
                SetBusy(true, "결과 파일을 만드는 중입니다...");
                var thread = new Thread(delegate()
                {
                    try
                    {
                        ResultExporter.Export(path, _result, _options);
                        RunHistoryStore.TryAppend(
                            "EXPORT_INBOUND",
                            "SUCCEEDED",
                            "입고 대조 결과를 내보냈습니다. (" + Path.GetFileName(path) + ")",
                            runId);
                        BeginInvoke((MethodInvoker)delegate
                        {
                            SetBusy(false, "내보내기 완료: " + path);
                            if (MessageBox.Show(this, "결과 파일을 열까요?", "내보내기 완료", MessageBoxButtons.YesNo, MessageBoxIcon.Information) == DialogResult.Yes)
                                System.Diagnostics.Process.Start(path);
                        });
                    }
                    catch (Exception ex)
                    {
                        RunHistoryStore.TryAppend(
                            "EXPORT_INBOUND",
                            "FAILED",
                            "결과 내보내기가 중단되었습니다. (" + ex.GetType().Name + ")",
                            runId);
                        BeginInvoke((MethodInvoker)delegate
                        {
                            SetBusy(false, "내보내기 중 오류가 발생했습니다.");
                            MessageBox.Show(this, RootMessage(ex), "내보내기 오류", MessageBoxButtons.OK, MessageBoxIcon.Error);
                        });
                    }
                });
                thread.IsBackground = true;
                thread.SetApartmentState(ApartmentState.STA);
                thread.Start();
            }
        }

        private AnalysisOptions BuildOptions()
        {
            var options = new AnalysisOptions
            {
                FolderPath = _folderText.Text.Trim(),
                StartDate = _startDate.Value.Date,
                EndDate = _endDate.Value.Date
            };
            foreach (string worker in _workersText.Text.Split(new char[] { ',', ';', '\r', '\n' }, StringSplitOptions.RemoveEmptyEntries))
            {
                string clean = ValueNormalizer.CleanText(worker);
                if (clean.Length > 0) options.AllowedWorkers.Add(clean);
            }
            return options;
        }

        private string ValidateOptions()
        {
            if (!Directory.Exists(_folderText.Text.Trim())) return "원본 폴더를 선택해 주세요.";
            if (_startDate.Value.Date > _endDate.Value.Date) return "시작일은 분석일보다 늦을 수 없습니다.";
            if (BuildOptions().AllowedWorkers.Count == 0) return "조회 작업자를 한 명 이상 입력해 주세요.";
            return null;
        }

        private void SetBusy(bool busy, string message)
        {
            _analyzeButton.Enabled = !busy;
            _exportButton.Enabled = !busy && _result != null;
            UseWaitCursor = busy;
            _statusLabel.Text = message;
        }

        private static bool Contains(string value, string search)
        {
            return (value ?? string.Empty).IndexOf(search, StringComparison.OrdinalIgnoreCase) >= 0;
        }

        private static string RootMessage(Exception ex)
        {
            if (ex is InvalidOperationException || ex is InvalidDataException) return ex.Message;
            Exception current = ex;
            while (current.InnerException != null) current = current.InnerException;
            return current.Message;
        }

        private static Label LabelFor(string text)
        {
            return new Label { Text = text, AutoSize = true, Margin = new Padding(8, 10, 4, 4), ForeColor = Color.FromArgb(55, 65, 73) };
        }

        private static Button ActionButton(string text, Color color)
        {
            return new Button { Text = text, AutoSize = true, Height = 31, Padding = new Padding(13, 3, 13, 3), FlatStyle = FlatStyle.Flat, BackColor = color, ForeColor = Color.White, Margin = new Padding(6, 4, 6, 4), FlatAppearance = { BorderSize = 0 } };
        }

        private static string GuessInitialFolder()
        {
            string desktop = Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory);
            return desktop;
        }
    }
}
