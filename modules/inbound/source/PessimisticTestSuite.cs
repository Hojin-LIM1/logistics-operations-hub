using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Text;

namespace InboundReconcile
{
    internal static class PessimisticTestSuite
    {
        private static int _safe;
        private static int _exposed;
        private static int _policy;

        public static int Run()
        {
            _safe = 0;
            _exposed = 0;
            _policy = 0;

            Console.WriteLine("PESSIMISTIC TEST: failures below are intentionally searched for.");
            CheckEzAdminRowReuse();
            CheckSplitQuantityAggregation();
            CheckMalformedQuantityValidation();
            CheckNonFiniteQuantityValidation();
            CheckPartialHeaderValidation();
            CheckLateHeaderDiscovery();
            CheckExtremeFileNumber();
            CheckNegativeQuantityPolicy();
            CheckCsvFormulaInjection();
            CheckFullWidthIdentifierNormalization();
            CheckWorkerSuffixPolicy();
            CheckDuplicateInputPolicy();
            CheckMismatchCarryPolicy();
            CheckEmptyWorkerSet();
            CheckZeroQuantityExclusion();

            Console.WriteLine(string.Format(
                "PESSIMISTIC SUMMARY: SAFE {0}, EXPOSED {1}, POLICY {2}", _safe, _exposed, _policy));
            return _exposed == 0 ? 0 : 4;
        }

        private static void CheckEzAdminRowReuse()
        {
            DateTime day = new DateTime(2026, 8, 1);
            var pms = new List<PmsRow>
            {
                P(day, "A", "L1", "2027-01-01", 10m, 1),
                P(day, "A", "L1", "2027-01-01", 10m, 2)
            };
            var ez = new List<EzAdminRow> { E(day, "A", "L1", "2027-01-01", 10m, "성복진", 1) };
            DailyResult result = Engine(pms, ez, day, day).GetDay(day);
            Exposed("NEG-MATCH-001", result.MatchCount == 1 && result.CarryCount == 1,
                "one EzAdmin row must not settle two PMS rows",
                "actual match=" + result.MatchCount + ", carry=" + result.CarryCount);
        }

        private static void CheckSplitQuantityAggregation()
        {
            DateTime day = new DateTime(2026, 8, 1);
            var pms = new List<PmsRow> { P(day, "S", "LS", "2027-01-01", 10m, 1) };
            var ez = new List<EzAdminRow>
            {
                E(day, "S", "LS", "2027-01-01", 4m, "성복진", 1),
                E(day, "S", "LS", "2027-01-01", 6m, "성복진", 2)
            };
            DailyResult result = Engine(pms, ez, day, day).GetDay(day);
            Policy("NEG-MATCH-002", result.MatchCount == 1,
                "split 4+6 may need to settle PMS 10 depending on business policy",
                "actual status=" + result.Rows[0].MatchStatus + ", selected=" + result.Rows[0].EzQuantity);
        }

        private static void CheckMalformedQuantityValidation()
        {
            decimal value;
            bool parsed = ValueNormalizer.TryQuantity("not-a-number", out value);
            Exposed("NEG-DATA-001", !parsed,
                "malformed quantity must be distinguishable from a real zero",
                "actual parsed=" + parsed + ", value=" + value);
        }

        private static void CheckNonFiniteQuantityValidation()
        {
            decimal value;
            bool nanSafe = !ValueNormalizer.TryQuantity(double.NaN, out value);
            bool infinitySafe = !ValueNormalizer.TryQuantity(double.PositiveInfinity, out value);
            Exposed("NEG-DATA-002", nanSafe, "NaN quantity must be rejected without crashing", "actual accepted=" + (!nanSafe));
            Exposed("NEG-DATA-003", infinitySafe, "Infinity quantity must be rejected without crashing", "actual accepted=" + (!infinitySafe));
        }

        private static void CheckPartialHeaderValidation()
        {
            object[,] cells = new object[3, 6];
            cells[1, 1] = "입고번호";
            cells[1, 2] = "입고날짜";
            cells[1, 3] = "상품명";
            cells[1, 4] = "수량";
            HeaderDetector.HeaderHit hit = HeaderDetector.Find(cells, HeaderDetector.PmsKnownHeaders);
            Dictionary<string, int> map = HeaderDetector.MapHeaders(cells, hit.Row);
            string[] missing = HeaderDetector.MissingPmsRequiredHeaders(map);
            Exposed("NEG-HDR-001", missing.Length == 3,
                "header without code/location/expiration must be rejected",
                "actual missing=" + string.Join(",", missing));
        }

        private static void CheckLateHeaderDiscovery()
        {
            object[,] cells = new object[33, 10];
            string[] headers = new string[] { "입고번호", "입고날짜", "파레트번호", "로케이션", "이지 상품코드", "상품명", "유통기한", "수량" };
            for (int i = 0; i < headers.Length; i++) cells[31, i + 1] = headers[i];
            HeaderDetector.HeaderHit hit = HeaderDetector.Find(cells, HeaderDetector.PmsKnownHeaders);
            Exposed("NEG-HDR-002", hit.Row == 31 && hit.Score == 8,
                "valid header after row 30 should still be discovered",
                "actual row=" + hit.Row + ", score=" + hit.Score);
        }

        private static void CheckExtremeFileNumber()
        {
            DateTime? inferred = null;
            bool safe = DoesNotThrow(delegate
            {
                inferred = ExcelInputReader.InferEzDate("ezlocation_log_list (2147483647).xls", new DateTime(2026, 8, 1));
            });
            Exposed("NEG-FILE-001", safe && !inferred.HasValue,
                "extreme EzAdmin file number must be rejected without aborting analysis",
                "actual throws=" + (!safe) + ", accepted=" + inferred.HasValue);
        }

        private static void CheckNegativeQuantityPolicy()
        {
            DateTime day = new DateTime(2026, 8, 1);
            DailyResult result = Engine(
                new List<PmsRow> { P(day, "N", "LN", "", -2m, 1) },
                new List<EzAdminRow> { E(day, "N", "LN", "", -2m, "성복진", 1) }, day, day).GetDay(day);
            Policy("NEG-DATA-004", result.MatchCount == 0,
                "negative inbound quantity should probably be rejected",
                "actual match=" + result.MatchCount);
        }

        private static void CheckCsvFormulaInjection()
        {
            DateTime day = new DateTime(2026, 8, 1);
            var result = new AnalysisResult();
            var daily = new DailyResult { Date = day };
            daily.Rows.Add(new ReconcileRow
            {
                ProcessDate = day,
                ProductCode = "=2+2",
                ProductName = "+SUM(1,1)",
                PmsQuantity = 1m,
                PmsSource = "@source.xlsx",
                Note = "-1+1",
                PmsSourceRow = 2
            });
            result.DailyResults.Add(daily);
            string path = Path.Combine(Path.GetTempPath(), "InboundReconcile_Negative_" + Guid.NewGuid().ToString("N") + ".csv");
            try
            {
                ResultExporter.Export(path, result, new AnalysisOptions { EndDate = day });
                string text = File.ReadAllText(path, Encoding.UTF8);
                bool neutralized = text.Contains("'=2+2") && text.Contains("'+SUM(1,1)")
                    && text.Contains("'@source.xlsx") && text.Contains("'-1+1");
                Exposed("NEG-SEC-001", neutralized,
                    "CSV cells beginning with =,+,-,@ must be neutralized for Excel",
                    "actual formula-like values remain in CSV=" + (!neutralized));
            }
            finally
            {
                if (File.Exists(path)) File.Delete(path);
            }
        }

        private static void CheckFullWidthIdentifierNormalization()
        {
            DateTime day = new DateTime(2026, 8, 1);
            DailyResult result = Engine(
                new List<PmsRow> { P(day, "Ａ１２３", "Ｌ１", "", 1m, 1) },
                new List<EzAdminRow> { E(day, "A123", "L1", "", 1m, "성복진", 1) }, day, day).GetDay(day);
            Policy("NEG-DATA-005", result.MatchCount == 1,
                "full-width identifiers may need Unicode width normalization",
                "actual carry=" + result.CarryCount);
        }

        private static void CheckWorkerSuffixPolicy()
        {
            DateTime day = new DateTime(2026, 8, 1);
            DailyResult result = Engine(
                new List<PmsRow> { P(day, "W", "LW", "", 1m, 1) },
                new List<EzAdminRow> { E(day, "W", "LW", "", 1m, "성복진님", 1) }, day, day).GetDay(day);
            Policy("NEG-WORKER-001", result.MatchCount == 1,
                "worker suffix variation may need alias mapping",
                "actual carry=" + result.CarryCount);
        }

        private static void CheckDuplicateInputPolicy()
        {
            DateTime day = new DateTime(2026, 8, 1);
            var pms = new List<PmsRow>
            {
                P(day, "DUP", "L1", "", 1m, 1),
                P(day, "DUP", "L1", "", 1m, 1)
            };
            DailyResult result = Engine(pms, new List<EzAdminRow>(), day, day).GetDay(day);
            Policy("NEG-FILE-002", result.Rows.Count == 1,
                "identical duplicated source rows may need deduplication",
                "actual rows=" + result.Rows.Count);
        }

        private static void CheckMismatchCarryPolicy()
        {
            DateTime day = new DateTime(2026, 8, 1);
            AnalysisResult result = Engine(
                new List<PmsRow> { P(day, "MM", "L1", "", 10m, 1) },
                new List<EzAdminRow> { E(day, "MM", "L1", "", 9m, "성복진", 1) }, day, day.AddDays(1));
            Policy("NEG-CARRY-001", result.GetDay(day.AddDays(1)).Rows.Count == 1,
                "quantity mismatch may require follow-up on the next day",
                "actual next-day rows=" + result.GetDay(day.AddDays(1)).Rows.Count);
        }

        private static void CheckEmptyWorkerSet()
        {
            DateTime day = new DateTime(2026, 8, 1);
            var workers = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
            AnalysisResult result = new ReconcileEngine().Run(
                new List<PmsRow> { P(day, "A", "L1", "", 1m, 1) },
                new List<EzAdminRow> { E(day, "A", "L1", "", 1m, "성복진", 1) },
                day, day, workers, null);
            Safe("NEG-WORKER-002", result.GetDay(day).CarryCount == 1,
                "empty worker set must not accidentally match records");
        }

        private static void CheckZeroQuantityExclusion()
        {
            DateTime day = new DateTime(2026, 8, 1);
            DailyResult result = Engine(
                new List<PmsRow> { P(day, "Z", "LZ", "", 0m, 1) },
                new List<EzAdminRow> { E(day, "Z", "LZ", "", 0m, "성복진", 1) }, day, day).GetDay(day);
            Safe("NEG-DATA-006", result.CarryCount == 1,
                "zero EzAdmin work quantity must remain excluded");
        }

        private static AnalysisResult Engine(IEnumerable<PmsRow> pms, IEnumerable<EzAdminRow> ez, DateTime start, DateTime end)
        {
            var workers = new HashSet<string>(new string[] { "성복진", "서효준", "박다솜" }, StringComparer.OrdinalIgnoreCase);
            return new ReconcileEngine().Run(pms, ez, start, end, workers, null);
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

        private static bool DoesNotThrow(Action action)
        {
            try
            {
                action();
                return true;
            }
            catch
            {
                return false;
            }
        }

        private static void Safe(string id, bool condition, string expectation)
        {
            if (condition)
            {
                _safe++;
                Console.WriteLine("SAFE    " + id + " / " + expectation);
            }
            else
            {
                _exposed++;
                Console.WriteLine("EXPOSED " + id + " / " + expectation);
            }
        }

        private static void Exposed(string id, bool safeCondition, string expectation, string observation)
        {
            if (safeCondition)
            {
                _safe++;
                Console.WriteLine("SAFE    " + id + " / " + expectation);
            }
            else
            {
                _exposed++;
                Console.WriteLine("EXPOSED " + id + " / " + expectation + " / " + observation);
            }
        }

        private static void Policy(string id, bool preferredCondition, string expectation, string observation)
        {
            _policy++;
            Console.WriteLine("POLICY  " + id + " / preferred=" + preferredCondition + " / " + expectation + " / " + observation);
        }
    }
}
