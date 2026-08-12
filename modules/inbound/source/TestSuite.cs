using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Text;

namespace InboundReconcile
{
    internal static class ExtendedTestSuite
    {
        private static int _checks;

        public static int Run()
        {
            _checks = 0;
            try
            {
                TestTextNormalization();
                TestAdditionalNormalizationEdges();
                TestQuantityNormalization();
                TestDateNormalization();
                TestFileDateInference();
                TestAdditionalFileDateEdges();
                TestSourceFingerprintAndInternalDateValidation();
                TestHeaderDetection();
                TestHeaderEdges();
                TestMatchingAndCarry();
                TestMatchingBoundaries();
                TestAdditionalMatchingEdges();
                TestDuplicateRules();
                TestLongCarryAndDeterminism();
                TestEmptyPeriodsAndLogs();
                TestModelCountersAndLookup();
                TestCsvExport();
                TestAdditionalCsvEdges();
                TestPropertyBasedNormalization();
                TestPropertyBasedMatching();
                TestSortingProperties();
                TestBatchCarryProperties();
                TestRunHistoryContract();

                Console.WriteLine("SELF-TEST PASSED: " + _checks.ToString(CultureInfo.InvariantCulture) + " checks");
                return 0;
            }
            catch (Exception ex)
            {
                Console.Error.WriteLine("SELF-TEST FAILED after " + _checks.ToString(CultureInfo.InvariantCulture) + " checks: " + ex.Message);
                return 1;
            }
        }

        public static int RunExcelSmoke(string[] args)
        {
            try
            {
                int index = Array.FindIndex(args, delegate(string x)
                {
                    return string.Equals(x, "--excel-smoke", StringComparison.OrdinalIgnoreCase);
                });
                if (index < 0 || index + 1 >= args.Length)
                    throw new ArgumentException("Usage: --excel-smoke <folder> [yyyy-MM-dd] [yyyy-MM-dd]");

                string folder = args[index + 1];
                DateTime start = index + 2 < args.Length
                    ? DateTime.ParseExact(args[index + 2], "yyyy-MM-dd", CultureInfo.InvariantCulture)
                    : new DateTime(DateTime.Today.Year, DateTime.Today.Month, 1);
                DateTime end = index + 3 < args.Length
                    ? DateTime.ParseExact(args[index + 3], "yyyy-MM-dd", CultureInfo.InvariantCulture)
                    : DateTime.Today;

                var options = new AnalysisOptions
                {
                    FolderPath = folder,
                    StartDate = start,
                    EndDate = end
                };
                options.AllowedWorkers.Add("성복진");
                options.AllowedWorkers.Add("서효준");
                options.AllowedWorkers.Add("박다솜");

                string[] discovered = Directory.GetFiles(folder, "*.*", SearchOption.TopDirectoryOnly)
                    .Where(x => string.Equals(Path.GetExtension(x), ".xls", StringComparison.OrdinalIgnoreCase)
                        || string.Equals(Path.GetExtension(x), ".xlsx", StringComparison.OrdinalIgnoreCase)
                        || string.Equals(Path.GetExtension(x), ".xlsm", StringComparison.OrdinalIgnoreCase))
                    .ToArray();
                Console.WriteLine("EXCEL-SMOKE DISCOVERY: " + folder);
                Console.WriteLine("EXCEL-SMOKE DISCOVERY COUNT: " + discovered.Length.ToString(CultureInfo.InvariantCulture));
                foreach (string file in discovered) Console.WriteLine("  - " + Path.GetFileName(file));

                AnalysisResult result;
                using (var reader = new ExcelInputReader()) result = reader.LoadAndAnalyze(options);
                if (result.PmsFileCount == 0 || result.EzFileCount == 0)
                    throw new InvalidOperationException(string.Format(
                        "Relevant source recognition failed: discovered {0}, PMS {1}, EzAdmin {2}. Logs: {3}",
                        discovered.Length, result.PmsFileCount, result.EzFileCount, string.Join(" | ", result.LogLines)));
                DailyResult last = result.GetDay(end);
                Console.WriteLine(string.Format(
                    "EXCEL-SMOKE PASSED: PMS {0} files/{1} rows, EzAdmin {2} files/{3} rows, end-day {4} rows",
                    result.PmsFileCount, result.PmsRowCount, result.EzFileCount, result.EzRowCount,
                    last == null ? 0 : last.Rows.Count));
                return 0;
            }
            catch (Exception ex)
            {
                if (ex is InvalidOperationException || ex is InvalidDataException)
                {
                    Console.Error.WriteLine("EXCEL-SMOKE FAILED: " + ex.GetType().Name + " / " + ex.Message);
                    return 2;
                }
                Exception root = ex;
                while (root.InnerException != null) root = root.InnerException;
                Console.Error.WriteLine("EXCEL-SMOKE FAILED: " + root.GetType().Name + " / " + root.Message);
                return 2;
            }
        }

        public static int RunStress()
        {
            try
            {
                const int rowCount = 1500;
                DateTime day = new DateTime(2026, 8, 4);
                var pms = new List<PmsRow>(rowCount);
                var ez = new List<EzAdminRow>(rowCount);
                for (int i = 0; i < rowCount; i++)
                {
                    string code = "P" + i.ToString("D5", CultureInfo.InvariantCulture);
                    string location = "L" + i.ToString("D5", CultureInfo.InvariantCulture);
                    pms.Add(P(day, code, location, "2027-01-01", i + 1, i + 2));
                    ez.Add(E(day, code, location, "2027-01-01", i + 1, "성복진", i + 2));
                }

                var stopwatch = Stopwatch.StartNew();
                AnalysisResult result = Engine(pms, ez, day, day, null);
                stopwatch.Stop();
                DailyResult output = result.GetDay(day);
                if (output.MatchCount != rowCount || output.Rows.Count != rowCount)
                    throw new InvalidOperationException("stress result count mismatch");
                Console.WriteLine(string.Format(
                    "STRESS-TEST PASSED: {0} PMS x {1} EzAdmin, {2} matches, {3:N0} ms",
                    rowCount, rowCount, output.MatchCount, stopwatch.ElapsedMilliseconds));
                return 0;
            }
            catch (Exception ex)
            {
                Console.Error.WriteLine("STRESS-TEST FAILED: " + ex.Message);
                return 3;
            }
        }

        private static void TestTextNormalization()
        {
            Equal(string.Empty, ValueNormalizer.CleanText(null), "null text");
            Equal("A B", ValueNormalizer.CleanText("  A\u00A0  B "), "non-breaking spaces");
            Equal("A B", ValueNormalizer.CleanText("A\t\r\nB"), "control and whitespace cleanup");
            Equal("123", ValueNormalizer.CleanText(123d), "integer double identifier");
            Equal("12.5", ValueNormalizer.CleanText(12.5m), "decimal identifier");
            Equal("이지상품코드", ValueNormalizer.NormalizeHeader(" 이지_상품-코드/ "), "header normalization");
        }

        private static void TestAdditionalNormalizationEdges()
        {
            Equal("A B", ValueNormalizer.CleanText("\u3000A\u3000B\u3000"), "full-width spaces");
            Equal("AB", ValueNormalizer.CleanText("A\0B"), "null control character");
            Equal("True", ValueNormalizer.CleanText(true), "boolean text");
            Equal("작업후수량", ValueNormalizer.NormalizeHeader(" 작업 후_수량 "), "spaced Korean header");
            Equal("productcode", ValueNormalizer.NormalizeHeader("Product-Code"), "English header case");
            Equal(-1234m, ValueNormalizer.Quantity("(1,234)"), "accounting negative quantity");
            Equal(12m, ValueNormalizer.Quantity("+12"), "positive sign quantity");
            decimal quantity;
            True(!ValueNormalizer.TryQuantity("1 234", out quantity), "embedded-space malformed quantity rejected");
            Equal("2024-02-29", ValueNormalizer.Date("2024-02-29"), "valid leap day");
            True(!ValueNormalizer.DateValue("2026-02-29").HasValue, "invalid leap day");
            Equal("2026-08-03", ValueNormalizer.Date(new DateTime(2026, 8, 3, 23, 59, 59).ToOADate()), "serial date with time");
            Equal("0", ValueNormalizer.QuantityText(0m), "zero quantity text");
        }

        private static void TestQuantityNormalization()
        {
            Equal(1234m, ValueNormalizer.Quantity("1,234"), "comma quantity");
            Equal(-3.5m, ValueNormalizer.Quantity("-3.5"), "negative decimal quantity");
            Equal(12m, ValueNormalizer.Quantity(12d), "numeric quantity");
            Equal(0m, ValueNormalizer.Quantity(string.Empty), "blank quantity");
            decimal invalid;
            True(!ValueNormalizer.TryQuantity("not-a-number", out invalid), "malformed quantity rejected");
            True(!ValueNormalizer.TryQuantity(double.NaN, out invalid), "NaN quantity rejected");
            True(!ValueNormalizer.TryQuantity(double.PositiveInfinity, out invalid), "infinite quantity rejected");
            Equal("1200.5", ValueNormalizer.QuantityText(1200.5m), "quantity invariant text");
        }

        private static void TestDateNormalization()
        {
            DateTime sample = new DateTime(2026, 8, 3, 10, 30, 0);
            Equal("2026-08-03", ValueNormalizer.Date(sample), "DateTime normalization");
            Equal("2026-08-03", ValueNormalizer.Date(sample.ToOADate()), "Excel serial date");
            Equal("2026-08-03", ValueNormalizer.Date("2026/8/3"), "slash date");
            Equal("2026-08-03", ValueNormalizer.Date("2026-08-03 10:30:00"), "timestamp date");
            Equal(string.Empty, ValueNormalizer.Date("미입력"), "missing expiration marker");
            Equal(string.Empty, ValueNormalizer.Date(0d), "zero date");
            True(!ValueNormalizer.DateValue("invalid").HasValue, "invalid DateValue");
        }

        private static void TestFileDateInference()
        {
            Equal(new DateTime(2026, 8, 3), ExcelInputReader.InferDateFromName("PMS_2026-08-03.xlsx").Value, "hyphen file date");
            Equal(new DateTime(2026, 8, 4), ExcelInputReader.InferDateFromName("PMS_2026.08.04.xlsx").Value, "dot file date");
            True(!ExcelInputReader.InferDateFromName("PMS_2026-99-99.xlsx").HasValue, "invalid file date");
            Equal(new DateTime(2026, 8, 1), ExcelInputReader.InferEzDate("ezlocation_log_list (1).xls", new DateTime(2026, 8, 1)).Value, "EzAdmin first file date");
            Equal(new DateTime(2026, 8, 4), ExcelInputReader.InferEzDate("ezlocation_log_list (4).xls", new DateTime(2026, 8, 1)).Value, "EzAdmin numbered date");
            Equal(new DateTime(2026, 8, 9), ExcelInputReader.InferEzDate("ezlocation_2026-08-09 (2).xls", new DateTime(2026, 8, 1)).Value, "explicit date priority");
            True(!ExcelInputReader.InferEzDate("ezlocation_log_list (0).xls", new DateTime(2026, 8, 1)).HasValue, "invalid EzAdmin number");
            True(!ExcelInputReader.InferEzDate("ezlocation_log_list.xls", new DateTime(2026, 8, 1)).HasValue, "missing EzAdmin number");
        }

        private static void TestAdditionalFileDateEdges()
        {
            Equal(new DateTime(2026, 8, 3), ExcelInputReader.InferDateFromName("PMS_2026_08_03.xlsx").Value, "underscore file date");
            Equal(new DateTime(2026, 8, 3), ExcelInputReader.InferDateFromName("2026-08-03~2026-08-04.xlsx").Value, "date range uses first date");
            True(!ExcelInputReader.InferDateFromName("PMS_26-08-03.xlsx").HasValue, "two-digit year rejected");
            Equal(new DateTime(2026, 9, 1), ExcelInputReader.InferEzDate("ezlocation_log_list (32).xls", new DateTime(2026, 8, 1)).Value, "file number crosses month");
            Equal(new DateTime(2026, 8, 2), ExcelInputReader.InferEzDate("ez_2026-99-99 (2).xls", new DateTime(2026, 8, 1)).Value, "invalid explicit date falls back to number");
            True(!ExcelInputReader.InferEzDate("ezlocation_log_list (2147483647).xls", new DateTime(2026, 8, 1)).HasValue,
                "extreme EzAdmin number rejected without overflow");
        }

        private static void TestSourceFingerprintAndInternalDateValidation()
        {
            string first = Path.Combine(Path.GetTempPath(), "InboundFingerprint_" + Guid.NewGuid().ToString("N") + ".bin");
            string second = Path.Combine(Path.GetTempPath(), "InboundFingerprint_" + Guid.NewGuid().ToString("N") + ".bin");
            try
            {
                File.WriteAllBytes(first, Encoding.UTF8.GetBytes("same inbound source"));
                File.WriteAllBytes(second, Encoding.UTF8.GetBytes("same inbound source"));
                Equal(ExcelInputReader.ComputeSha256(first), ExcelInputReader.ComputeSha256(second),
                    "identical source content has identical SHA-256");
                File.WriteAllBytes(second, Encoding.UTF8.GetBytes("changed inbound source"));
                True(!string.Equals(ExcelInputReader.ComputeSha256(first), ExcelInputReader.ComputeSha256(second),
                    StringComparison.OrdinalIgnoreCase), "changed source content changes SHA-256");

                ExcelInputReader.ValidateEzWorkDate("ez.xls", 2, "2026-08-04 09:10:00", new DateTime(2026, 8, 4));
                ExcelInputReader.ValidateEzWorkDate("ez.xls", 3, string.Empty, new DateTime(2026, 8, 4));
                _checks += 2;
                Throws<InvalidDataException>(delegate
                {
                    ExcelInputReader.ValidateEzWorkDate("ez.xls", 4, "2026-08-05 00:01:00", new DateTime(2026, 8, 4));
                }, "internal EzAdmin date mismatch rejected");
                Throws<InvalidDataException>(delegate
                {
                    ExcelInputReader.ValidateEzWorkDate("ez.xls", 5, "invalid-date", new DateTime(2026, 8, 4));
                }, "malformed internal EzAdmin date rejected");
            }
            finally
            {
                if (File.Exists(first)) File.Delete(first);
                if (File.Exists(second)) File.Delete(second);
            }
        }

        private static void TestHeaderDetection()
        {
            object[,] pms = new object[5, 10];
            string[] pmsHeaders = new string[] { "입고번호", "입고날짜", "파레트번호", "로케이션", "이지 상품코드", "상품명", "유통기한", "수량" };
            for (int i = 0; i < pmsHeaders.Length; i++) pms[3, i + 1] = pmsHeaders[i];
            HeaderDetector.HeaderHit pmsHit = HeaderDetector.Find(pms, HeaderDetector.PmsKnownHeaders);
            Equal(3, pmsHit.Row, "PMS header row location");
            Equal(8, pmsHit.Score, "PMS header score");
            Dictionary<string, int> pmsMap = HeaderDetector.MapHeaders(pms, 3);
            Equal(5, pmsMap[ValueNormalizer.NormalizeHeader("이지 상품코드")], "PMS product code column");

            object[,] ez = new object[4, 19];
            string[] ezHeaders = new string[]
            {
                "작업일자", "이지로케이션 관리번호", "공급처", "수령자명", "상품코드", "상품명", "입고일", "제조일",
                "유통기한", "로케이션", "작업후수량", "현재고", "창고", "작업", "작업수량", "작업자", "재고메모"
            };
            for (int i = 0; i < ezHeaders.Length; i++) ez[2, i + 1] = ezHeaders[i];
            HeaderDetector.HeaderHit ezHit = HeaderDetector.Find(ez, HeaderDetector.EzKnownHeaders);
            Equal(2, ezHit.Row, "EzAdmin header row location");
            Equal(17, ezHit.Score, "EzAdmin header score");

            Dictionary<string, int> pmsFallback = HeaderDetector.PmsFallbackMap();
            Equal(1, pmsFallback[ValueNormalizer.NormalizeHeader("입고번호")], "PMS fallback first column");
            Equal(8, pmsFallback[ValueNormalizer.NormalizeHeader("수량")], "PMS fallback quantity column");
            Dictionary<string, int> ezFallback = HeaderDetector.EzFallbackMap();
            Equal(15, ezFallback[ValueNormalizer.NormalizeHeader("작업수량")], "EzAdmin fallback work quantity column");
            Equal(17, ezFallback[ValueNormalizer.NormalizeHeader("재고메모")], "EzAdmin fallback memo column");

            object[,] noHeader = new object[5, 10];
            for (int c = 1; c <= 6; c++) noHeader[4, c] = "value" + c;
            Equal(4, HeaderDetector.FirstLikelyDataRow(noHeader, 6), "fallback first data row");
        }

        private static void TestHeaderEdges()
        {
            object[,] duplicate = new object[3, 6];
            duplicate[1, 1] = "상품코드";
            duplicate[1, 2] = "상품코드";
            duplicate[1, 3] = "수량";
            Dictionary<string, int> map = HeaderDetector.MapHeaders(duplicate, 1);
            Equal(1, map[ValueNormalizer.NormalizeHeader("상품코드")], "duplicate header keeps first column");

            object[,] row31 = new object[33, 10];
            string[] headers = new string[] { "입고번호", "입고날짜", "파레트번호", "로케이션", "이지 상품코드", "상품명", "유통기한", "수량" };
            for (int i = 0; i < headers.Length; i++) row31[31, i + 1] = headers[i];
            HeaderDetector.HeaderHit late = HeaderDetector.Find(row31, HeaderDetector.PmsKnownHeaders);
            Equal(31, late.Row, "header after row 30 discovered");
            Equal(8, late.Score, "late header score");

            object[,] partial = new object[3, 6];
            partial[1, 1] = "입고번호";
            partial[1, 2] = "입고날짜";
            partial[1, 3] = "상품명";
            partial[1, 4] = "수량";
            HeaderDetector.HeaderHit partialHit = HeaderDetector.Find(partial, HeaderDetector.PmsKnownHeaders);
            Equal(4, partialHit.Score, "partial header reaches current threshold");
            Equal(3, HeaderDetector.MissingPmsRequiredHeaders(
                HeaderDetector.MapHeaders(partial, partialHit.Row)).Length, "partial header rejected by required fields");

            object[,] none = new object[3, 4];
            Equal(1, HeaderDetector.FirstLikelyDataRow(none, 2), "empty fallback defaults to row one");
            Equal("작업자", ValueNormalizer.NormalizeHeader("작업\t자"), "tabbed header normalization");
        }

        private static void TestMatchingAndCarry()
        {
            DateTime day1 = new DateTime(2026, 8, 1);
            DateTime day2 = day1.AddDays(1);
            var pms = new List<PmsRow>
            {
                P(day1, "A", "L1", "2027-01-01", 10m, 1),
                P(day1, "A", "L1", "2027-01-01", 10m, 2),
                P(day1, "B", "L2", "", 5m, 3),
                P(day1, "C", "L3", "2027-03-01", 2m, 4),
                P(day1, "D", "L4", "2027-04-01", 1m, 5),
                P(day1, "E", "L5", "", 3m, 6),
                P(day2, "H", "L8", "2027-08-01", 8m, 7)
            };
            var ez = new List<EzAdminRow>
            {
                E(day1, "A", "L1", "2027-01-01", 10m, "성복진", 1),
                E(day1, "B", "L2", "", 4m, "서효준", 2),
                E(day1, "C", "L3", "2027-03-01", 2m, "미등록", 3),
                E(day1, "D", "L4", "2027-04-01", 0m, "성복진", 4),
                E(day1, "E", "L5", "", 3m, " 박다솜 ", 5),
                E(day2, "C", "L3", "2027-03-01", 2m, "박다솜", 6)
            };
            AnalysisResult result = Engine(pms, ez, day1, day2, new List<string> { "seed log" });
            DailyResult first = result.GetDay(day1);
            DailyResult second = result.GetDay(day2);

            Equal(6, first.Rows.Count, "blank-free day1 row count");
            Equal(2, first.MatchCount, "day1 exact matches use each EzAdmin row once");
            Equal(1, first.MismatchCount, "day1 quantity mismatch");
            Equal(3, first.CarryCount, "day1 duplicate, worker and zero exclusions");
            Equal(1, first.DuplicateGroupCount, "day1 duplicate group");
            Equal(1, first.Rows.Count(x => x.DuplicateCount == 2), "duplicate count appears once");
            Equal(1, second.MatchCount, "carry matches on day2");
            Equal(3, second.CarryCount, "remaining carry plus new PMS");
            True(result.LogLines[0] == "seed log", "existing log preserved");
            True(first.Rows.Any(x => x.ProductCode == "B" && x.EzQuantity == 4m && x.MatchStatus == "불일치"), "mismatch returns Ez quantity");
            True(first.Rows.Any(x => x.ProductCode == "D" && x.CarryStatus == "이월"), "zero work quantity excluded");
            True(first.Rows.Any(x => x.ProductCode == "E" && x.MatchStatus == "일치"), "worker whitespace normalized");
        }

        private static void TestMatchingBoundaries()
        {
            DateTime day = new DateTime(2026, 8, 3);
            var pms = new List<PmsRow>
            {
                P(day, "A", "L1", "2027-01-01", 10m, 1),
                P(day, "B", "L2", "2027-02-01", 5m, 2),
                P(day, "C", "L3", "2027-03-01", 7m, 3),
                P(day, "", "L4", "2027-04-01", 1m, 4),
                P(day, "D", "L5", "", 3m, 5)
            };
            var ez = new List<EzAdminRow>
            {
                E(day, "A", "WRONG", "2027-01-01", 10m, "성복진", 1),
                E(day, "B", "L2", "2028-02-01", 5m, "성복진", 2),
                E(day, "C", "L3", "2027-03-01", 6m, "성복진", 3),
                E(day, "C", "L3", "2027-03-01", 7m, "성복진", 4),
                E(day, "D", "L5", "", 3m, "성복진", 5)
            };
            DailyResult output = Engine(pms, ez, day, day, null).GetDay(day);
            Equal(4, output.Rows.Count, "blank product code filtered");
            True(output.Rows.Any(x => x.ProductCode == "A" && x.CarryStatus == "이월"), "location boundary");
            True(output.Rows.Any(x => x.ProductCode == "B" && x.CarryStatus == "이월"), "expiration boundary");
            True(output.Rows.Any(x => x.ProductCode == "C" && x.EzQuantity == 7m && x.MatchStatus == "일치"), "exact quantity preferred");
            True(output.Rows.Any(x => x.ProductCode == "D" && x.MatchStatus == "일치"), "blank expiration matches blank");

            var splitPms = new List<PmsRow> { P(day, "S", "LS", "2027-09-01", 10m, 1) };
            var splitEz = new List<EzAdminRow>
            {
                E(day, "S", "LS", "2027-09-01", 4m, "성복진", 1),
                E(day, "S", "LS", "2027-09-01", 6m, "성복진", 2)
            };
            ReconcileRow split = Engine(splitPms, splitEz, day, day, null).GetDay(day).Rows[0];
            Equal("불일치", split.MatchStatus, "split quantities current policy");
            Equal(4m, split.EzQuantity.Value, "first different quantity returned");
        }

        private static void TestAdditionalMatchingEdges()
        {
            DateTime day = new DateTime(2026, 8, 5);

            var mismatchPms = new List<PmsRow> { P(day, "M", "LM", "2027-01-01", 10m, 10) };
            var mismatchEz = new List<EzAdminRow> { E(day, "M", "LM", "2027-01-01", 9m, "성복진", 20) };
            AnalysisResult mismatchResult = Engine(mismatchPms, mismatchEz, day, day.AddDays(1), null);
            Equal(1, mismatchResult.GetDay(day).MismatchCount, "mismatch on first day");
            Equal(0, mismatchResult.GetDay(day.AddDays(1)).Rows.Count, "mismatch is not carried");

            var casePms = new List<PmsRow> { P(day, "abc", "loc-a", "2027-02-01", 2m, 11) };
            var caseEz = new List<EzAdminRow> { E(day, "ABC", "LOC-A", "2027-02-01", 2m, "성복진", 21) };
            Equal(1, Engine(casePms, caseEz, day, day, null).GetDay(day).MatchCount, "case-insensitive code and location");

            var spacePms = new List<PmsRow> { P(day, " X ", " L1 ", "2027-03-01", 3m, 12) };
            var spaceEz = new List<EzAdminRow> { E(day, "X", "L1", "2027-03-01", 3m, "성복진\u00A0", 22) };
            ReconcileRow normalized = Engine(spacePms, spaceEz, day, day, null).GetDay(day).Rows[0];
            Equal("일치", normalized.MatchStatus, "key and worker whitespace normalization");
            Equal(12, normalized.PmsSourceRow, "PMS source row preserved");
            Equal(22, normalized.EzSourceRow.Value, "EzAdmin source row preserved");
            Equal("pms.xlsx", normalized.PmsSource, "PMS source file preserved");
            Equal("ez.xls", normalized.EzSource, "EzAdmin source file preserved");

            var emptyWorkers = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
            DailyResult noWorker = new ReconcileEngine().Run(casePms, caseEz, day, day, emptyWorkers, null).GetDay(day);
            Equal(1, noWorker.CarryCount, "empty allowed-worker set");

            var negativePms = new List<PmsRow> { P(day, "NEG", "LN", "", -2m, 13) };
            var negativeEz = new List<EzAdminRow> { E(day, "NEG", "LN", "", -2m, "성복진", 23) };
            Equal(1, Engine(negativePms, negativeEz, day, day, null).GetDay(day).MatchCount, "negative nonzero quantity current behavior");

            var candidatesPms = new List<PmsRow> { P(day, "Q", "LQ", "2027-04-01", 7m, 14) };
            var candidatesEz = new List<EzAdminRow>
            {
                E(day, "Q", "LQ", "2027-04-01", 5m, "성복진", 24),
                E(day, "Q", "LQ", "2027-04-01", 6m, "성복진", 25)
            };
            ReconcileRow firstDifferent = Engine(candidatesPms, candidatesEz, day, day, null).GetDay(day).Rows[0];
            Equal(5m, firstDifferent.EzQuantity.Value, "first different candidate retained");
            Equal(24, firstDifferent.EzSourceRow.Value, "first different source row retained");

            PmsRow original = P(day, "IMM", "LI", "2027-05-01", 1m, 15);
            Engine(new List<PmsRow> { original }, new List<EzAdminRow>(), day, day, null);
            Equal(day, original.ReferenceDate, "input PMS date not mutated");
            Equal("IMM", original.ProductCode, "input PMS code not mutated");
        }

        private static void TestDuplicateRules()
        {
            DateTime day = new DateTime(2026, 8, 4);
            var pms = new List<PmsRow>
            {
                P(day, "X", "L1", "2027-01-01", 10m, 1),
                P(day, "X", "L2", "2028-01-01", 10m, 2),
                P(day, "X", "L3", "2029-01-01", 11m, 3)
            };
            DailyResult output = Engine(pms, new List<EzAdminRow>(), day, day, null).GetDay(day);
            Equal(1, output.DuplicateGroupCount, "duplicate key ignores location and expiration");
            Equal(2, output.Rows.Single(x => x.DuplicateCount.HasValue).DuplicateCount.Value, "duplicate count value");
            Equal("X", output.Rows[0].ProductCode, "product code sort");
            Equal(3, output.CarryCount, "unmatched duplicate rows carry");
        }

        private static void TestLongCarryAndDeterminism()
        {
            DateTime start = new DateTime(2026, 8, 1);
            DateTime end = start.AddDays(30);
            PmsRow source = P(start, "LONG", "L31", "2027-12-31", 31m, 31);
            source.InboundDateText = "2026-08-01";
            var pms = new List<PmsRow> { source };
            var ez = new List<EzAdminRow> { E(end, "LONG", "L31", "2027-12-31", 31m, "성복진", 99) };
            AnalysisResult firstRun = Engine(pms, ez, start, end, null);
            Equal(31, firstRun.DailyResults.Count, "31-day result count");
            Equal(30, firstRun.DailyResults.Take(30).Count(x => x.CarryCount == 1), "carry persists for 30 days");
            Equal(1, firstRun.GetDay(end).MatchCount, "long carry matches on final day");
            ReconcileRow final = firstRun.GetDay(end).Rows[0];
            Equal(end, final.ProcessDate, "carry process date updates");
            Equal("2026-08-01", final.InboundDate, "original inbound date preserved");
            Equal(31, final.PmsSourceRow, "carry source row preserved");

            AnalysisResult secondRun = Engine(pms, ez, start, end, null);
            string firstSignature = string.Join("|", firstRun.DailyResults.SelectMany(x => x.Rows)
                .Select(x => x.ProcessDate.ToString("yyyyMMdd") + ":" + x.ProductCode + ":" + x.MatchStatus + ":" + x.CarryStatus));
            string secondSignature = string.Join("|", secondRun.DailyResults.SelectMany(x => x.Rows)
                .Select(x => x.ProcessDate.ToString("yyyyMMdd") + ":" + x.ProductCode + ":" + x.MatchStatus + ":" + x.CarryStatus));
            Equal(firstSignature, secondSignature, "deterministic repeated run");

            True(firstRun.GetDay(end.AddDays(1)) == null, "out-of-range day returns null");
        }

        private static void TestEmptyPeriodsAndLogs()
        {
            DateTime start = new DateTime(2026, 8, 1);
            DateTime end = start.AddDays(2);
            AnalysisResult result = Engine(new List<PmsRow>(), new List<EzAdminRow>(), start, end, null);
            Equal(3, result.DailyResults.Count, "empty period creates each day");
            Equal(0, result.DailyResults.Sum(x => x.Rows.Count), "empty period has no rows");
            Equal(3, result.LogLines.Count, "empty period daily logs");
        }

        private static void TestModelCountersAndLookup()
        {
            DateTime day = new DateTime(2026, 8, 6);
            var daily = new DailyResult { Date = day };
            daily.Rows.Add(new ReconcileRow { MatchStatus = "일치" });
            daily.Rows.Add(new ReconcileRow { MatchStatus = "불일치", DuplicateCount = 2 });
            daily.Rows.Add(new ReconcileRow { CarryStatus = "이월" });
            Equal(1, daily.MatchCount, "model match counter");
            Equal(1, daily.MismatchCount, "model mismatch counter");
            Equal(1, daily.CarryCount, "model carry counter");
            Equal(1, daily.DuplicateGroupCount, "model duplicate counter");

            var result = new AnalysisResult();
            result.DailyResults.Add(daily);
            Equal(daily, result.GetDay(day.AddHours(12)), "GetDay ignores time");
            True(result.GetDay(day.AddDays(1)) == null, "GetDay missing date");

            var options = new AnalysisOptions();
            True(options.AllowedWorkers.Comparer.Equals(StringComparer.OrdinalIgnoreCase), "worker set case-insensitive comparer");
        }

        private static void TestCsvExport()
        {
            DateTime day = new DateTime(2026, 8, 4);
            var result = new AnalysisResult();
            var daily = new DailyResult { Date = day };
            daily.Rows.Add(new ReconcileRow
            {
                ProcessDate = day,
                InboundDate = "2026-08-04",
                Location = "L,1",
                ProductCode = "A",
                ProductName = "상품 \"특가\"",
                ExpirationDate = "2027-01-01",
                PmsQuantity = 10m,
                MatchStatus = string.Empty,
                CarryStatus = "이월",
                PmsSource = "pms.xlsx",
                PmsSourceRow = 2,
                Note = "확인, 필요"
            });
            result.DailyResults.Add(daily);
            var options = new AnalysisOptions { EndDate = day };
            string path = Path.Combine(Path.GetTempPath(), "InboundReconcile_" + Guid.NewGuid().ToString("N") + ".csv");
            try
            {
                ResultExporter.Export(path, result, options);
                byte[] bytes = File.ReadAllBytes(path);
                True(bytes.Length > 3 && bytes[0] == 0xEF && bytes[1] == 0xBB && bytes[2] == 0xBF, "CSV UTF-8 BOM");
                string text = File.ReadAllText(path, Encoding.UTF8);
                True(text.Contains("\"L,1\""), "CSV comma escaping");
                True(text.Contains("\"상품 \"\"특가\"\"\""), "CSV quote escaping");
                Equal(2, File.ReadAllLines(path, Encoding.UTF8).Length, "CSV header plus one row");
            }
            finally
            {
                if (File.Exists(path)) File.Delete(path);
            }
        }

        private static void TestAdditionalCsvEdges()
        {
            DateTime day = new DateTime(2026, 8, 6);
            var result = new AnalysisResult();
            var daily = new DailyResult { Date = day };
            daily.Rows.Add(new ReconcileRow
            {
                ProcessDate = day,
                InboundDate = "2026-08-06",
                Location = "한글 위치",
                ProductCode = "000123",
                ProductName = "줄1\n줄2",
                ExpirationDate = string.Empty,
                PmsQuantity = 1.25m,
                EzQuantity = null,
                CarryStatus = "이월",
                PmsSource = "=DANGEROUS.xlsx",
                PmsSourceRow = 7,
                Note = string.Empty
            });
            daily.Rows.Add(new ReconcileRow
            {
                ProcessDate = day,
                InboundDate = "2026-08-06",
                ProductCode = "B",
                ProductName = "일반",
                PmsQuantity = 2m,
                EzQuantity = 2m,
                MatchStatus = "일치",
                PmsSourceRow = 8,
                EzSourceRow = 9
            });
            result.DailyResults.Add(daily);
            var options = new AnalysisOptions { EndDate = day };
            string path = Path.Combine(Path.GetTempPath(), "InboundReconcile_" + Guid.NewGuid().ToString("N") + ".csv");
            try
            {
                ResultExporter.Export(path, result, options);
                string text = File.ReadAllText(path, Encoding.UTF8);
                True(text.Contains("한글 위치"), "CSV Korean preserved");
                True(text.Contains("000123"), "CSV leading-zero product code preserved");
                True(text.Contains("줄1\n줄2"), "CSV embedded newline preserved");
                True(text.Contains("1.25"), "CSV decimal invariant");
                True(text.Contains("'=DANGEROUS.xlsx"), "CSV formula-like source neutralized");
                Equal("'\t@danger", ResultExporter.NeutralizeSpreadsheetFormula("\t@danger"), "CSV leading-tab formula neutralized");
                Equal("'\uFEFF=danger", ResultExporter.NeutralizeSpreadsheetFormula("\uFEFF=danger"), "CSV format-character formula neutralized");
                Equal("safe", ResultExporter.NeutralizeSpreadsheetFormula("safe"), "CSV safe text unchanged");
                True(text.Contains("\"\""), "CSV empty values quoted");
            }
            finally
            {
                if (File.Exists(path)) File.Delete(path);
            }
        }

        private static void TestPropertyBasedNormalization()
        {
            var random = new Random(20260806);
            for (int i = 0; i < 40; i++)
            {
                string core = "CODE-" + random.Next(0, 100000).ToString("D5", CultureInfo.InvariantCulture);
                string raw = (i % 2 == 0 ? " \u00A0 " : "\t") + core + (i % 3 == 0 ? "  " : "\r\n");
                string once = ValueNormalizer.CleanText(raw);
                Equal(once, ValueNormalizer.CleanText(once), "property clean-text idempotence " + i);
            }

            for (int i = 0; i < 40; i++)
            {
                decimal value = random.Next(-100000, 100001) / 4m;
                string serialized = ValueNormalizer.QuantityText(value);
                Equal(value, ValueNormalizer.Quantity(serialized), "property quantity roundtrip " + i);
            }

            DateTime dateBase = new DateTime(2020, 1, 1);
            for (int i = 0; i < 48; i++)
            {
                DateTime value = dateBase.AddDays(random.Next(0, 3653));
                string serialized = ValueNormalizer.Date(value);
                Equal(value.Date, ValueNormalizer.DateValue(serialized).Value, "property date roundtrip " + i);
            }

            DateTime sequenceStart = new DateTime(2026, 8, 1);
            for (int number = 1; number <= 31; number++)
            {
                DateTime actual = ExcelInputReader.InferEzDate(
                    "ezlocation_log_list (" + number.ToString(CultureInfo.InvariantCulture) + ").xls",
                    sequenceStart).Value;
                Equal(sequenceStart.AddDays(number - 1), actual, "property EzAdmin sequence " + number);
            }
        }

        private static void TestPropertyBasedMatching()
        {
            DateTime day = new DateTime(2026, 8, 7);
            var pms = new List<PmsRow>();
            var ez = new List<EzAdminRow>();
            for (int i = 0; i < 100; i++)
            {
                string code = "R" + i.ToString("D3", CultureInfo.InvariantCulture);
                string location = "L" + i.ToString("D3", CultureInfo.InvariantCulture);
                string expiration = new DateTime(2027, 1, 1).AddDays(i).ToString("yyyy-MM-dd");
                decimal quantity = i + 1;
                pms.Add(P(day, code, location, expiration, quantity, i + 2));
                ez.Add(E(day, code, i % 2 == 0 ? location : location + "-WRONG", expiration,
                    quantity, "성복진", i + 2));
            }

            AnalysisResult first = Engine(pms, ez, day, day, null);
            DailyResult output = first.GetDay(day);
            Equal(100, output.Rows.Count, "property mixed matching row count");
            Equal(50, output.MatchCount, "property mixed matching exact count");
            Equal(50, output.CarryCount, "property mixed matching carry count");
            foreach (ReconcileRow row in output.Rows)
            {
                int number = int.Parse(row.ProductCode.Substring(1), CultureInfo.InvariantCulture);
                if (number % 2 == 0)
                    Equal("일치", row.MatchStatus, "property even code matches " + number);
                else
                    Equal("이월", row.CarryStatus, "property odd code carries " + number);
            }

            AnalysisResult second = Engine(pms, ez, day, day, null);
            string firstSignature = string.Join("|", first.GetDay(day).Rows.Select(
                x => x.ProductCode + ":" + x.MatchStatus + ":" + x.CarryStatus));
            string secondSignature = string.Join("|", second.GetDay(day).Rows.Select(
                x => x.ProductCode + ":" + x.MatchStatus + ":" + x.CarryStatus));
            Equal(firstSignature, secondSignature, "property mixed matching deterministic");
        }

        private static void TestSortingProperties()
        {
            DateTime day = new DateTime(2026, 8, 8);
            var pms = new List<PmsRow>
            {
                P(day, "B", "L4", "2027-01-01", 1m, 4),
                P(day, "A", "L3", "2027-01-01", 1m, 3),
                P(day, "A", "L2", "2028-01-01", 2m, 2),
                P(day, "A", "L1", "2028-01-01", 3m, 1)
            };
            List<ReconcileRow> rows = Engine(pms, new List<EzAdminRow>(), day, day, null).GetDay(day).Rows;
            Equal(4, rows.Count, "sorting row count");
            Equal("A", rows[0].ProductCode, "sorting code ascending first");
            Equal("2028-01-01", rows[0].ExpirationDate, "sorting expiration descending first");
            Equal(3m, rows[0].PmsQuantity, "sorting quantity descending first");
            Equal(2m, rows[1].PmsQuantity, "sorting quantity descending second");
            Equal("2027-01-01", rows[2].ExpirationDate, "sorting earlier expiration later");
            Equal("B", rows[3].ProductCode, "sorting code ascending last");
        }

        private static void TestBatchCarryProperties()
        {
            DateTime start = new DateTime(2026, 8, 1);
            DateTime end = start.AddDays(9);
            var pms = new List<PmsRow>();
            var ez = new List<EzAdminRow>();
            for (int i = 0; i < 20; i++)
            {
                string code = "C" + i.ToString("D2", CultureInfo.InvariantCulture);
                string location = "LC" + i.ToString("D2", CultureInfo.InvariantCulture);
                decimal quantity = i + 1;
                pms.Add(P(start, code, location, "2027-10-01", quantity, i + 2));
                if (i % 2 == 0)
                    ez.Add(E(end, code, location, "2027-10-01", quantity, "박다솜", i + 2));
            }

            AnalysisResult result = Engine(pms, ez, start, end, null);
            Equal(10, result.DailyResults.Count, "batch carry day count");
            for (int i = 0; i < 9; i++)
                Equal(20, result.DailyResults[i].CarryCount, "batch carry before final day " + i);

            DailyResult final = result.GetDay(end);
            Equal(20, final.Rows.Count, "batch carry final rows");
            Equal(10, final.MatchCount, "batch carry final matches");
            Equal(10, final.CarryCount, "batch carry final unresolved");
            foreach (ReconcileRow row in final.Rows)
            {
                int number = int.Parse(row.ProductCode.Substring(1), CultureInfo.InvariantCulture);
                if (number % 2 == 0)
                    Equal("일치", row.MatchStatus, "batch carry even final match " + number);
                else
                    Equal("이월", row.CarryStatus, "batch carry odd final carry " + number);
            }
            True(final.Rows.All(x => x.InboundDate == "2026-08-01"), "batch carry inbound date preserved");
            True(final.Rows.All(x => x.ProcessDate == end), "batch carry process date final day");
        }

        private static void TestRunHistoryContract()
        {
            string previous = Environment.GetEnvironmentVariable("LOGISTICS_HISTORY_DIR");
            string root = Path.Combine(Path.GetTempPath(), "inbound-history-" + Guid.NewGuid().ToString("N"));
            try
            {
                Environment.SetEnvironmentVariable("LOGISTICS_HISTORY_DIR", root);
                string runId = Guid.NewGuid().ToString("N");
                RunHistoryStore.Append("TEST_HISTORY", "SUCCEEDED", "민감정보 없는 테스트", runId);
                string path = Path.Combine(root, "inbound.jsonl");
                True(File.Exists(path), "run history file exists");
                string text = File.ReadAllText(path, Encoding.UTF8);
                True(text.Contains("\"schema_version\":1"), "run history schema");
                True(text.Contains("\"module\":\"inbound\""), "run history module");
                True(text.Contains(runId), "run history correlation id");
            }
            finally
            {
                Environment.SetEnvironmentVariable("LOGISTICS_HISTORY_DIR", previous);
                if (Directory.Exists(root)) Directory.Delete(root, true);
            }
        }

        private static AnalysisResult Engine(IEnumerable<PmsRow> pms, IEnumerable<EzAdminRow> ez, DateTime start, DateTime end, IList<string> log)
        {
            var workers = new HashSet<string>(new string[] { "성복진", "서효준", "박다솜" }, StringComparer.OrdinalIgnoreCase);
            return new ReconcileEngine().Run(pms, ez, start, end, workers, log);
        }

        private static PmsRow P(DateTime date, string code, string location, string expiration, decimal quantity, int row)
        {
            return new PmsRow
            {
                ReferenceDate = date,
                InboundDateText = date.ToString("yyyy-MM-dd"),
                ProductCode = code,
                Location = location,
                ExpirationDate = expiration,
                Quantity = quantity,
                ProductName = code + " 상품",
                SourceFile = "pms.xlsx",
                SourceRow = row
            };
        }

        private static EzAdminRow E(DateTime date, string code, string location, string expiration, decimal quantity, string worker, int row)
        {
            return new EzAdminRow
            {
                ReferenceDate = date,
                ProductCode = code,
                Location = location,
                ExpirationDate = expiration,
                WorkQuantity = quantity,
                Worker = worker,
                SourceFile = "ez.xls",
                SourceRow = row
            };
        }

        private static void True(bool condition, string name)
        {
            _checks++;
            if (!condition) throw new InvalidOperationException(name + " failed");
        }

        private static void Equal<T>(T expected, T actual, string name)
        {
            _checks++;
            if (!EqualityComparer<T>.Default.Equals(expected, actual))
                throw new InvalidOperationException(name + " failed: expected <" + expected + "> actual <" + actual + ">");
        }

        private static void Throws<TException>(Action action, string name)
            where TException : Exception
        {
            _checks++;
            try { action(); }
            catch (TException) { return; }
            throw new InvalidOperationException(name + " failed: expected " + typeof(TException).Name);
        }
    }
}
