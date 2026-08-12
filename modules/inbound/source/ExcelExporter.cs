using System;
using System.Collections.Generic;
using System.Drawing;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Runtime.InteropServices;
using System.Text;

namespace InboundReconcile
{
    public static class ResultExporter
    {
        private static readonly string[] Headers = new string[]
        {
            "처리일", "입고날짜", "PMS 로케이션", "이지 상품코드", "상품명", "유통기한",
            "PMS 수량", "EzAdmin 수량", "중복수량수", "일치 여부", "이월 여부", "작업자",
            "PMS 원본", "PMS 행", "EzAdmin 원본", "EzAdmin 행", "확인 메모"
        };

        public static void Export(string path, AnalysisResult result, AnalysisOptions options)
        {
            string extension = Path.GetExtension(path);
            if (extension.Equals(".csv", StringComparison.OrdinalIgnoreCase))
            {
                ExportCsv(path, result.GetDay(options.EndDate));
                return;
            }
            ExportXlsx(path, result, options);
        }

        private static void ExportCsv(string path, DailyResult day)
        {
            if (day == null) throw new InvalidOperationException("내보낼 결과가 없습니다.");
            var lines = new List<string>();
            lines.Add(string.Join(",", Headers.Select(Csv)));
            foreach (ReconcileRow row in day.Rows)
                lines.Add(string.Join(",", RowValues(row).Select(Csv)));
            File.WriteAllLines(path, lines, new UTF8Encoding(true));
        }

        private static void ExportXlsx(string path, AnalysisResult result, AnalysisOptions options)
        {
            Type excelType = Type.GetTypeFromProgID("Excel.Application");
            if (excelType == null) throw new InvalidOperationException("Microsoft Excel이 설치되어 있지 않습니다.");

            dynamic excel = null;
            dynamic workbook = null;
            try
            {
                excel = Activator.CreateInstance(excelType);
                excel.Visible = false;
                excel.DisplayAlerts = false;
                workbook = excel.Workbooks.Add();

                while (Convert.ToInt32(workbook.Worksheets.Count) > 1)
                {
                    dynamic extra = workbook.Worksheets[Convert.ToInt32(workbook.Worksheets.Count)];
                    extra.Delete();
                    Release(extra);
                }

                dynamic summary = workbook.Worksheets[1];
                summary.Name = "요약";
                WriteSummary(summary, result, options);
                Release(summary);

                foreach (DailyResult day in result.DailyResults)
                {
                    dynamic sheet = workbook.Worksheets.Add(After: workbook.Worksheets[workbook.Worksheets.Count]);
                    sheet.Name = day.Date.ToString("yyMMdd") + "_검증";
                    WriteDay(sheet, day);
                    Release(sheet);
                }

                dynamic logSheet = workbook.Worksheets.Add(After: workbook.Worksheets[workbook.Worksheets.Count]);
                logSheet.Name = "처리로그";
                WriteLog(logSheet, result.LogLines);
                Release(logSheet);

                string fullPath = Path.GetFullPath(path);
                workbook.SaveAs(fullPath, 51);
            }
            catch (Exception ex)
            {
                throw new InvalidOperationException(
                    "Excel 결과 파일을 만들 수 없습니다. Excel을 모두 종료한 뒤 다시 시도하고, 계속 실패하면 CSV 형식으로 저장하거나 Microsoft Office 복구를 실행해 주세요."
                    + " (원인: " + RootMessage(ex) + ")", ex);
            }
            finally
            {
                if (workbook != null)
                {
                    try { workbook.Close(false); } catch { }
                    Release(workbook);
                }
                if (excel != null)
                {
                    try { excel.Quit(); } catch { }
                    Release(excel);
                }
                GC.Collect();
                GC.WaitForPendingFinalizers();
            }
        }

        private static void WriteSummary(dynamic sheet, AnalysisResult result, AnalysisOptions options)
        {
            sheet.Cells[1, 1].Value2 = "PMS–EzAdmin 입고 대조 결과";
            sheet.Range["A1", "G1"].Merge();
            sheet.Range["A1", "G1"].Interior.Color = ColorTranslator.ToOle(Color.FromArgb(31, 78, 121));
            sheet.Range["A1", "G1"].Font.Color = ColorTranslator.ToOle(Color.White);
            sheet.Range["A1", "G1"].Font.Bold = true;
            sheet.Range["A1", "G1"].Font.Size = 16;
            sheet.Range["A1", "G1"].RowHeight = 30;

            sheet.Cells[3, 1].Value2 = "대상 폴더";
            sheet.Cells[3, 2].Value2 = NeutralizeSpreadsheetFormula(options.FolderPath);
            sheet.Cells[4, 1].Value2 = "처리 기간";
            sheet.Cells[4, 2].Value2 = options.StartDate.ToString("yyyy-MM-dd") + " ~ " + options.EndDate.ToString("yyyy-MM-dd");
            sheet.Cells[5, 1].Value2 = "조회 작업자";
            sheet.Cells[5, 2].Value2 = NeutralizeSpreadsheetFormula(string.Join(", ", options.AllowedWorkers));
            sheet.Cells[6, 1].Value2 = "읽은 원본";
            sheet.Cells[6, 2].Value2 = string.Format("PMS {0}개/{1}건, EzAdmin {2}개/{3}건",
                result.PmsFileCount, result.PmsRowCount, result.EzFileCount, result.EzRowCount);

            string[] summaryHeaders = new string[] { "처리일", "전체", "일치", "불일치", "이월", "중복 그룹", "확인 우선순위" };
            for (int c = 0; c < summaryHeaders.Length; c++) sheet.Cells[8, c + 1].Value2 = summaryHeaders[c];
            int row = 9;
            foreach (DailyResult day in result.DailyResults)
            {
                sheet.Cells[row, 1].Value2 = day.Date;
                sheet.Cells[row, 1].NumberFormat = "yyyy-mm-dd";
                sheet.Cells[row, 2].Value2 = day.Rows.Count;
                sheet.Cells[row, 3].Value2 = day.MatchCount;
                sheet.Cells[row, 4].Value2 = day.MismatchCount;
                sheet.Cells[row, 5].Value2 = day.CarryCount;
                sheet.Cells[row, 6].Value2 = day.DuplicateGroupCount;
                sheet.Cells[row, 7].Value2 = day.MismatchCount > 0 ? "불일치 확인" : (day.CarryCount > 0 ? "이월 확인" : "정상");
                row++;
            }

            dynamic header = sheet.Range["A8", "G8"];
            header.Interior.Color = ColorTranslator.ToOle(Color.FromArgb(47, 117, 181));
            header.Font.Color = ColorTranslator.ToOle(Color.White);
            header.Font.Bold = true;
            header.HorizontalAlignment = -4108;
            Release(header);

            dynamic used = sheet.UsedRange;
            used.Font.Name = "맑은 고딕";
            used.VerticalAlignment = -4108;
            used.Borders.Color = ColorTranslator.ToOle(Color.FromArgb(217, 225, 242));
            used.Columns.AutoFit();
            Release(used);
            sheet.Columns[2].ColumnWidth = 50;
            sheet.Application.ActiveWindow.SplitRow = 8;
            sheet.Application.ActiveWindow.FreezePanes = true;
        }

        private static void WriteDay(dynamic sheet, DailyResult day)
        {
            sheet.Cells[1, 1].Value2 = day.Date.ToString("yyyy-MM-dd") + " 입고 대조";
            sheet.Range["A1", "Q1"].Merge();
            sheet.Range["A1", "Q1"].Interior.Color = ColorTranslator.ToOle(Color.FromArgb(31, 78, 121));
            sheet.Range["A1", "Q1"].Font.Color = ColorTranslator.ToOle(Color.White);
            sheet.Range["A1", "Q1"].Font.Bold = true;
            sheet.Range["A1", "Q1"].Font.Size = 14;
            sheet.Cells[2, 1].Value2 = string.Format("전체 {0} / 일치 {1} / 불일치 {2} / 이월 {3} / 중복그룹 {4}",
                day.Rows.Count, day.MatchCount, day.MismatchCount, day.CarryCount, day.DuplicateGroupCount);
            sheet.Range["A2", "Q2"].Merge();

            for (int c = 0; c < Headers.Length; c++) sheet.Cells[4, c + 1].Value2 = Headers[c];
            int rowIndex = 5;
            foreach (ReconcileRow row in day.Rows)
            {
                string[] values = RowValues(row);
                for (int c = 0; c < values.Length; c++)
                    sheet.Cells[rowIndex, c + 1].Value2 = NeutralizeSpreadsheetFormula(values[c]);
                sheet.Cells[rowIndex, 7].Value2 = Convert.ToDouble(row.PmsQuantity);
                if (row.EzQuantity.HasValue) sheet.Cells[rowIndex, 8].Value2 = Convert.ToDouble(row.EzQuantity.Value);
                if (row.DuplicateCount.HasValue) sheet.Cells[rowIndex, 9].Value2 = row.DuplicateCount.Value;

                Color rowColor = Color.White;
                if (row.MatchStatus == "불일치") rowColor = Color.FromArgb(255, 235, 156);
                else if (row.CarryStatus == "이월") rowColor = Color.FromArgb(255, 199, 206);
                else if (row.DuplicateCount.HasValue) rowColor = Color.FromArgb(221, 235, 247);
                if (rowColor != Color.White) sheet.Range[sheet.Cells[rowIndex, 1], sheet.Cells[rowIndex, Headers.Length]].Interior.Color = ColorTranslator.ToOle(rowColor);
                rowIndex++;
            }

            dynamic header = sheet.Range["A4", "Q4"];
            header.Interior.Color = ColorTranslator.ToOle(Color.FromArgb(47, 117, 181));
            header.Font.Color = ColorTranslator.ToOle(Color.White);
            header.Font.Bold = true;
            header.HorizontalAlignment = -4108;
            header.AutoFilter();
            Release(header);

            dynamic used = sheet.UsedRange;
            used.Font.Name = "맑은 고딕";
            used.VerticalAlignment = -4108;
            used.Borders.Color = ColorTranslator.ToOle(Color.FromArgb(217, 225, 242));
            used.Columns.AutoFit();
            Release(used);

            sheet.Columns[3].ColumnWidth = 16;
            sheet.Columns[5].ColumnWidth = 42;
            sheet.Columns[13].ColumnWidth = 34;
            sheet.Columns[15].ColumnWidth = 34;
            sheet.Columns[17].ColumnWidth = 42;
            sheet.Columns[5].WrapText = true;
            sheet.Columns[17].WrapText = true;
            sheet.Application.ActiveWindow.SplitRow = 4;
            sheet.Application.ActiveWindow.FreezePanes = true;
        }

        private static void WriteLog(dynamic sheet, IList<string> lines)
        {
            sheet.Cells[1, 1].Value2 = "처리 로그";
            sheet.Cells[1, 1].Font.Bold = true;
            sheet.Cells[1, 1].Font.Size = 14;
            for (int i = 0; i < lines.Count; i++)
                sheet.Cells[i + 3, 1].Value2 = NeutralizeSpreadsheetFormula(lines[i]);
            sheet.Columns[1].ColumnWidth = 110;
            sheet.Columns[1].WrapText = true;
            sheet.UsedRange.Font.Name = "맑은 고딕";
        }

        private static string[] RowValues(ReconcileRow row)
        {
            return new string[]
            {
                row.ProcessDate.ToString("yyyy-MM-dd"), row.InboundDate, row.Location, row.ProductCode,
                row.ProductName, row.ExpirationDate, ValueNormalizer.QuantityText(row.PmsQuantity),
                row.EzQuantity.HasValue ? ValueNormalizer.QuantityText(row.EzQuantity.Value) : string.Empty,
                row.DuplicateCount.HasValue ? row.DuplicateCount.Value.ToString(CultureInfo.InvariantCulture) : string.Empty,
                row.MatchStatus, row.CarryStatus, row.Worker, row.PmsSource,
                row.PmsSourceRow.ToString(CultureInfo.InvariantCulture), row.EzSource,
                row.EzSourceRow.HasValue ? row.EzSourceRow.Value.ToString(CultureInfo.InvariantCulture) : string.Empty,
                row.Note
            };
        }

        private static string Csv(string value)
        {
            string text = NeutralizeSpreadsheetFormula(value);
            return "\"" + text.Replace("\"", "\"\"") + "\"";
        }

        internal static string NeutralizeSpreadsheetFormula(string value)
        {
            string text = value ?? string.Empty;
            int index = 0;
            while (index < text.Length && (char.IsWhiteSpace(text[index]) || char.IsControl(text[index])
                || CharUnicodeInfo.GetUnicodeCategory(text[index]) == UnicodeCategory.Format)) index++;
            if (index < text.Length)
            {
                char first = text[index];
                if (first == '=' || first == '+' || first == '-' || first == '@') return "'" + text;
            }
            return text;
        }

        private static void Release(object value)
        {
            if (value == null) return;
            try
            {
                if (Marshal.IsComObject(value)) Marshal.FinalReleaseComObject(value);
            }
            catch { }
        }

        private static string RootMessage(Exception ex)
        {
            Exception current = ex;
            while (current.InnerException != null) current = current.InnerException;
            return current.Message;
        }
    }
}
