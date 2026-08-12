using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;

namespace InboundReconcile
{
    public sealed class ExcelInputReader : IDisposable
    {
        private dynamic _excel;
        private bool _disposed;

        public ExcelInputReader()
        {
            Type excelType = Type.GetTypeFromProgID("Excel.Application");
            if (excelType == null)
                throw new InvalidOperationException("Microsoft Excel이 설치되어 있지 않습니다.");

            try
            {
                _excel = Activator.CreateInstance(excelType);
                _excel.Visible = false;
                _excel.DisplayAlerts = false;
                _excel.AskToUpdateLinks = false;
                try { _excel.AutomationSecurity = 3; } catch { }
            }
            catch (Exception ex)
            {
                if (_excel != null)
                {
                    try { _excel.Quit(); } catch { }
                    Release(_excel);
                    _excel = null;
                }
                throw new InvalidOperationException(
                    "Excel 자동화를 시작할 수 없습니다. 열려 있는 Excel을 모두 종료한 뒤 다시 시도하고, 계속 실패하면 Microsoft Office 복구를 실행해 주세요."
                    + " (원인: " + RootMessage(ex) + ")", ex);
            }
        }

        public AnalysisResult LoadAndAnalyze(AnalysisOptions options)
        {
            if (options == null) throw new ArgumentNullException("options");
            if (!Directory.Exists(options.FolderPath)) throw new DirectoryNotFoundException(options.FolderPath);

            var pmsRows = new List<PmsRow>();
            var ezRows = new List<EzAdminRow>();
            var log = new List<string>();
            var fatalErrors = new List<string>();
            int pmsFiles = 0;
            int ezFiles = 0;
            var contentHashes = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
            var ezDateFiles = new Dictionary<DateTime, string>();

            string[] files = Directory.GetFiles(options.FolderPath, "*.*", SearchOption.TopDirectoryOnly)
                .Where(x => IsExcelFile(x) && !Path.GetFileName(x).StartsWith("~$", StringComparison.OrdinalIgnoreCase))
                .OrderBy(x => x, StringComparer.OrdinalIgnoreCase)
                .ToArray();

            foreach (string file in files)
            {
                string name = Path.GetFileName(file);
                bool isEzAdmin = IsEzAdminName(name);
                bool isPms = !isEzAdmin && IsPmsName(name);
                if (!isEzAdmin && !isPms) continue;

                string fingerprint;
                try { fingerprint = ComputeSha256(file); }
                catch (Exception ex)
                {
                    fatalErrors.Add("원본 해시 계산 실패: " + name + " / " + RootMessage(ex));
                    continue;
                }
                string previousFile;
                if (contentHashes.TryGetValue(fingerprint, out previousFile))
                {
                    fatalErrors.Add("내용이 동일한 원본 파일 중복: " + previousFile + " / " + name);
                    continue;
                }
                contentHashes.Add(fingerprint, name);

                if (isEzAdmin)
                {
                    DateTime? referenceDate = InferEzDate(name, options.StartDate);
                    if (!referenceDate.HasValue)
                    {
                        fatalErrors.Add("EzAdmin 파일명에서 날짜를 계산할 수 없음: " + name);
                        continue;
                    }
                    if (referenceDate.Value.Date < options.StartDate.Date || referenceDate.Value.Date > options.EndDate.Date)
                        continue;
                    string previousDateFile;
                    if (ezDateFiles.TryGetValue(referenceDate.Value.Date, out previousDateFile))
                    {
                        fatalErrors.Add(string.Format(
                            "같은 날짜의 EzAdmin 원본이 두 개입니다: {0:yyyy-MM-dd} / {1} / {2}",
                            referenceDate.Value.Date, previousDateFile, name));
                        continue;
                    }
                    ezDateFiles.Add(referenceDate.Value.Date, name);

                    try
                    {
                        List<EzAdminRow> loaded = ReadEzAdmin(file, referenceDate.Value, log);
                        ezRows.AddRange(loaded);
                        ezFiles++;
                        log.Add(string.Format("EzAdmin 읽음: {0} ({1:yyyy-MM-dd}, {2}건)", name, referenceDate.Value, loaded.Count));
                    }
                    catch (Exception ex)
                    {
                        fatalErrors.Add("EzAdmin 읽기 실패: " + name + " / " + RootMessage(ex));
                    }
                }
                else if (isPms)
                {
                    DateTime? referenceDate = InferDateFromName(name);
                    if (referenceDate.HasValue && (referenceDate.Value.Date < options.StartDate.Date
                        || referenceDate.Value.Date > options.EndDate.Date)) continue;
                    try
                    {
                        List<PmsRow> loaded = ReadPms(file, referenceDate, log);
                        loaded = loaded.Where(x => x.ReferenceDate.Date >= options.StartDate.Date
                            && x.ReferenceDate.Date <= options.EndDate.Date).ToList();
                        pmsRows.AddRange(loaded);
                        pmsFiles++;
                        log.Add(string.Format("PMS 읽음: {0} ({1}건)", name, loaded.Count));
                    }
                    catch (Exception ex)
                    {
                        fatalErrors.Add("PMS 읽기 실패: " + name + " / " + RootMessage(ex));
                    }
                }
            }

            if (pmsFiles == 0) fatalErrors.Add("'로케이션배정' 또는 'PMS'가 포함된 정상 PMS 파일을 찾지 못했습니다.");
            if (ezFiles == 0) fatalErrors.Add("'ezlocation' 또는 '이지로케이션'이 포함된 정상 EzAdmin 파일을 찾지 못했습니다.");
            if (fatalErrors.Count > 0)
            {
                throw new InvalidDataException(
                    "원본 검증에 실패하여 결과 생성을 중단했습니다." + Environment.NewLine
                    + string.Join(Environment.NewLine, fatalErrors.Select(x => "- " + x)));
            }

            var engine = new ReconcileEngine();
            AnalysisResult result = engine.Run(pmsRows, ezRows, options.StartDate, options.EndDate,
                options.AllowedWorkers, log);
            result.PmsFileCount = pmsFiles;
            result.EzFileCount = ezFiles;
            result.PmsRowCount = pmsRows.Count;
            result.EzRowCount = ezRows.Count;
            return result;
        }

        private List<PmsRow> ReadPms(string path, DateTime? fileDate, IList<string> log)
        {
            object[,] cells = ReadFirstWorksheet(path);
            var found = HeaderDetector.Find(cells, HeaderDetector.PmsKnownHeaders);
            Dictionary<string, int> map = HeaderDetector.MapHeaders(cells, found.Row);
            string[] missingHeaders = HeaderDetector.MissingPmsRequiredHeaders(map);
            if (missingHeaders.Length > 0)
                throw new InvalidDataException("PMS 필수 헤더 누락: " + string.Join(", ", missingHeaders));
            int dataStart = found.Row + 1;

            var rows = new List<PmsRow>();
            int rowCount = cells.GetLength(0) - 1;
            for (int r = dataStart; r <= rowCount; r++)
            {
                string code = CellText(cells, r, Find(map, "이지상품코드", "상품코드"));
                string location = CellText(cells, r, Find(map, "로케이션"));
                decimal quantity = CellQuantity(cells, r, Find(map, "수량"), path, "수량");
                if (code.Length == 0 && location.Length == 0 && quantity == 0m) continue;

                string inboundDate = CellDate(cells, r, Find(map, "입고날짜", "기준일자"));
                DateTime? rowDate = ValueNormalizer.DateValue(inboundDate);
                DateTime referenceDate = fileDate ?? rowDate ?? DateTime.MinValue;
                if (referenceDate == DateTime.MinValue)
                {
                    log.Add(string.Format("PMS 날짜를 확인할 수 없어 제외: {0} {1}행", Path.GetFileName(path), r));
                    continue;
                }

                rows.Add(new PmsRow
                {
                    ReferenceDate = referenceDate.Date,
                    InboundNumber = CellText(cells, r, Find(map, "입고번호")),
                    InboundDateText = inboundDate.Length == 0 ? referenceDate.ToString("yyyy-MM-dd") : inboundDate,
                    PalletNumber = CellText(cells, r, Find(map, "파레트번호")),
                    Location = location,
                    ProductCode = code,
                    ProductName = CellText(cells, r, Find(map, "상품명")),
                    ExpirationDate = CellDate(cells, r, Find(map, "유통기한")),
                    Quantity = quantity,
                    SourceFile = Path.GetFileName(path),
                    SourceRow = r
                });
            }
            return rows;
        }

        private List<EzAdminRow> ReadEzAdmin(string path, DateTime referenceDate, IList<string> log)
        {
            object[,] cells = ReadFirstWorksheet(path);
            var found = HeaderDetector.Find(cells, HeaderDetector.EzKnownHeaders);
            Dictionary<string, int> map = HeaderDetector.MapHeaders(cells, found.Row);
            string[] missingHeaders = HeaderDetector.MissingEzRequiredHeaders(map);
            if (missingHeaders.Length > 0)
                throw new InvalidDataException("EzAdmin 필수 헤더 누락: " + string.Join(", ", missingHeaders));
            int dataStart = found.Row + 1;

            var rows = new List<EzAdminRow>();
            int rowCount = cells.GetLength(0) - 1;
            for (int r = dataStart; r <= rowCount; r++)
            {
                string code = CellText(cells, r, Find(map, "상품코드", "이지상품코드"));
                string location = CellText(cells, r, Find(map, "로케이션"));
                decimal workQuantity = CellQuantity(cells, r, Find(map, "작업수량"), path, "작업수량");
                string worker = CellText(cells, r, Find(map, "작업자"));
                if (code.Length == 0 && location.Length == 0 && worker.Length == 0 && workQuantity == 0m) continue;
                string workDateText = CellDateTimeText(cells, r, Find(map, "작업일자"));
                ValidateEzWorkDate(Path.GetFileName(path), r, workDateText, referenceDate);

                rows.Add(new EzAdminRow
                {
                    ReferenceDate = referenceDate.Date,
                    WorkDate = workDateText,
                    ManagementNumber = CellText(cells, r, Find(map, "이지로케이션관리번호", "관리번호")),
                    Supplier = CellText(cells, r, Find(map, "공급처")),
                    Receiver = CellText(cells, r, Find(map, "수령자명")),
                    ProductCode = code,
                    ProductName = CellText(cells, r, Find(map, "상품명")),
                    InboundDate = CellDate(cells, r, Find(map, "입고일")),
                    ManufactureDate = CellDate(cells, r, Find(map, "제조일")),
                    ExpirationDate = CellDate(cells, r, Find(map, "유통기한")),
                    Location = location,
                    QuantityAfter = CellQuantity(cells, r, Find(map, "작업후수량"), path, "작업후수량"),
                    CurrentStock = CellQuantity(cells, r, Find(map, "현재고"), path, "현재고"),
                    Warehouse = CellText(cells, r, Find(map, "창고")),
                    WorkType = CellText(cells, r, Find(map, "작업")),
                    WorkQuantity = workQuantity,
                    Worker = worker,
                    Memo = CellText(cells, r, Find(map, "재고메모")),
                    SourceFile = Path.GetFileName(path),
                    SourceRow = r
                });
            }
            return rows;
        }

        private object[,] ReadFirstWorksheet(string path)
        {
            dynamic workbook = null;
            dynamic worksheet = null;
            dynamic usedRange = null;
            try
            {
                workbook = _excel.Workbooks.Open(path, 0, true);
                worksheet = workbook.Worksheets[1];
                usedRange = worksheet.UsedRange;
                int rows = Convert.ToInt32(usedRange.Rows.Count);
                int cols = Convert.ToInt32(usedRange.Columns.Count);
                object raw = usedRange.Value2;
                return ToOneBasedMatrix(raw, rows, cols);
            }
            finally
            {
                if (workbook != null)
                {
                    try { workbook.Close(false); } catch { }
                }
                Release(usedRange);
                Release(worksheet);
                Release(workbook);
            }
        }

        private static object[,] ToOneBasedMatrix(object raw, int rows, int cols)
        {
            object[,] matrix = new object[rows + 1, cols + 1];
            object[,] source = raw as object[,];
            if (source != null)
            {
                for (int r = 1; r <= rows; r++)
                    for (int c = 1; c <= cols; c++)
                        matrix[r, c] = source[r, c];
            }
            else if (rows >= 1 && cols >= 1)
            {
                matrix[1, 1] = raw;
            }
            return matrix;
        }

        private static int Find(Dictionary<string, int> map, params string[] aliases)
        {
            foreach (string alias in aliases)
            {
                int column;
                if (map.TryGetValue(ValueNormalizer.NormalizeHeader(alias), out column)) return column;
            }
            return 0;
        }

        private static object Cell(object[,] cells, int row, int column)
        {
            if (column <= 0 || row <= 0 || row >= cells.GetLength(0) || column >= cells.GetLength(1)) return null;
            return cells[row, column];
        }

        private static string CellText(object[,] cells, int row, int column)
        {
            return ValueNormalizer.CleanText(Cell(cells, row, column));
        }

        private static string CellDate(object[,] cells, int row, int column)
        {
            return ValueNormalizer.Date(Cell(cells, row, column));
        }

        private static string CellDateTimeText(object[,] cells, int row, int column)
        {
            object value = Cell(cells, row, column);
            if (value is double)
            {
                try { return DateTime.FromOADate((double)value).ToString("yyyy-MM-dd HH:mm:ss"); }
                catch { }
            }
            if (value is DateTime) return ((DateTime)value).ToString("yyyy-MM-dd HH:mm:ss");
            return ValueNormalizer.CleanText(value);
        }

        private static decimal CellQuantity(object[,] cells, int row, int column, string path, string fieldName)
        {
            object value = Cell(cells, row, column);
            decimal quantity;
            if (ValueNormalizer.TryQuantity(value, out quantity)) return quantity;
            throw new InvalidDataException(string.Format(
                "{0} {1}행의 {2} 값이 올바른 숫자가 아닙니다: {3}",
                Path.GetFileName(path), row, fieldName, ValueNormalizer.CleanText(value)));
        }

        private static bool IsExcelFile(string path)
        {
            string extension = Path.GetExtension(path);
            return extension.Equals(".xls", StringComparison.OrdinalIgnoreCase)
                || extension.Equals(".xlsx", StringComparison.OrdinalIgnoreCase)
                || extension.Equals(".xlsm", StringComparison.OrdinalIgnoreCase);
        }

        private static bool IsEzAdminName(string name)
        {
            return name.IndexOf("ezlocation", StringComparison.OrdinalIgnoreCase) >= 0
                || name.IndexOf("이지로케이션", StringComparison.OrdinalIgnoreCase) >= 0;
        }

        private static bool IsPmsName(string name)
        {
            return name.IndexOf("로케이션배정", StringComparison.OrdinalIgnoreCase) >= 0
                || name.IndexOf("PMS", StringComparison.OrdinalIgnoreCase) >= 0;
        }

        public static DateTime? InferDateFromName(string name)
        {
            Match match = Regex.Match(name, @"(?<y>20\d{2})[-_.](?<m>\d{1,2})[-_.](?<d>\d{1,2})");
            if (!match.Success) return null;
            try
            {
                return new DateTime(int.Parse(match.Groups["y"].Value),
                    int.Parse(match.Groups["m"].Value), int.Parse(match.Groups["d"].Value));
            }
            catch { return null; }
        }

        public static DateTime? InferEzDate(string name, DateTime startDate)
        {
            DateTime? explicitDate = InferDateFromName(name);
            if (explicitDate.HasValue) return explicitDate;
            Match match = Regex.Match(name, @"\((?<n>\d+)\)");
            if (!match.Success) return null;
            long number;
            if (!long.TryParse(match.Groups["n"].Value, NumberStyles.None, CultureInfo.InvariantCulture, out number)
                || number < 1) return null;
            long offset = number - 1;
            long maximumOffset = (DateTime.MaxValue.Date - startDate.Date).Days;
            if (offset > maximumOffset) return null;
            return startDate.Date.AddDays(offset);
        }

        private static string RootMessage(Exception ex)
        {
            Exception current = ex;
            while (current.InnerException != null) current = current.InnerException;
            return current.Message;
        }

        internal static string ComputeSha256(string path)
        {
            using (FileStream stream = File.Open(path, FileMode.Open, FileAccess.Read, FileShare.Read))
            using (SHA256 algorithm = SHA256.Create())
            {
                byte[] hash = algorithm.ComputeHash(stream);
                var builder = new StringBuilder(hash.Length * 2);
                foreach (byte value in hash) builder.Append(value.ToString("x2", CultureInfo.InvariantCulture));
                return builder.ToString();
            }
        }

        internal static void ValidateEzWorkDate(
            string sourceFile, int sourceRow, string workDateText, DateTime referenceDate)
        {
            if (string.IsNullOrWhiteSpace(workDateText)) return;
            DateTime? internalWorkDate = ValueNormalizer.DateValue(workDateText);
            if (!internalWorkDate.HasValue)
                throw new InvalidDataException(string.Format(
                    "{0} {1}행의 작업일자를 해석할 수 없습니다: {2}",
                    sourceFile, sourceRow, workDateText));
            if (internalWorkDate.Value.Date != referenceDate.Date)
                throw new InvalidDataException(string.Format(
                    "{0} {1}행의 내부 작업일자({2:yyyy-MM-dd})와 파일 기준일({3:yyyy-MM-dd})이 다릅니다.",
                    sourceFile, sourceRow, internalWorkDate.Value, referenceDate));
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

        public void Dispose()
        {
            if (_disposed) return;
            _disposed = true;
            if (_excel != null)
            {
                try { _excel.Quit(); } catch { }
                Release(_excel);
                _excel = null;
            }
            GC.Collect();
            GC.WaitForPendingFinalizers();
        }
    }

    internal static class HeaderDetector
    {
        private const int MaximumHeaderSearchRows = 200;
        public static readonly HashSet<string> PmsKnownHeaders = NewSet(new string[]
        {
            "기준일자", "입고번호", "입고날짜", "파레트번호", "로케이션", "이지상품코드", "상품코드", "상품명", "유통기한", "수량"
        });

        public static readonly HashSet<string> EzKnownHeaders = NewSet(new string[]
        {
            "작업일자", "이지로케이션관리번호", "관리번호", "공급처", "수령자명", "상품코드", "상품명", "입고일", "제조일",
            "유통기한", "로케이션", "작업후수량", "현재고", "창고", "작업", "작업수량", "작업자", "재고메모"
        });

        public sealed class HeaderHit
        {
            public int Row { get; set; }
            public int Score { get; set; }
        }

        public static HeaderHit Find(object[,] cells, HashSet<string> known)
        {
            int maxRows = Math.Min(MaximumHeaderSearchRows, cells.GetLength(0) - 1);
            int maxCols = cells.GetLength(1) - 1;
            var best = new HeaderHit { Row = 1, Score = 0 };
            for (int r = 1; r <= maxRows; r++)
            {
                int score = 0;
                var seen = new HashSet<string>();
                for (int c = 1; c <= maxCols; c++)
                {
                    string header = ValueNormalizer.NormalizeHeader(cells[r, c]);
                    if (known.Contains(header) && seen.Add(header)) score++;
                }
                if (score > best.Score)
                {
                    best.Row = r;
                    best.Score = score;
                }
            }
            return best;
        }

        public static Dictionary<string, int> MapHeaders(object[,] cells, int row)
        {
            var map = new Dictionary<string, int>(StringComparer.OrdinalIgnoreCase);
            int maxCols = cells.GetLength(1) - 1;
            for (int c = 1; c <= maxCols; c++)
            {
                string key = ValueNormalizer.NormalizeHeader(cells[row, c]);
                if (key.Length > 0 && !map.ContainsKey(key)) map.Add(key, c);
            }
            return map;
        }

        public static string[] MissingPmsRequiredHeaders(Dictionary<string, int> map)
        {
            var missing = new List<string>();
            if (!HasAny(map, "이지상품코드", "상품코드")) missing.Add("상품코드");
            if (!HasAny(map, "로케이션")) missing.Add("로케이션");
            if (!HasAny(map, "유통기한")) missing.Add("유통기한");
            if (!HasAny(map, "수량")) missing.Add("수량");
            return missing.ToArray();
        }

        public static string[] MissingEzRequiredHeaders(Dictionary<string, int> map)
        {
            var missing = new List<string>();
            if (!HasAny(map, "상품코드", "이지상품코드")) missing.Add("상품코드");
            if (!HasAny(map, "로케이션")) missing.Add("로케이션");
            if (!HasAny(map, "유통기한")) missing.Add("유통기한");
            if (!HasAny(map, "작업수량")) missing.Add("작업수량");
            if (!HasAny(map, "작업자")) missing.Add("작업자");
            return missing.ToArray();
        }

        public static int FirstLikelyDataRow(object[,] cells, int minimumFilled)
        {
            int maxRows = Math.Min(MaximumHeaderSearchRows, cells.GetLength(0) - 1);
            int maxCols = cells.GetLength(1) - 1;
            for (int r = 1; r <= maxRows; r++)
            {
                int count = 0;
                for (int c = 1; c <= maxCols; c++)
                    if (ValueNormalizer.CleanText(cells[r, c]).Length > 0) count++;
                if (count >= minimumFilled) return r;
            }
            return 1;
        }

        public static Dictionary<string, int> PmsFallbackMap()
        {
            return Map(new string[] { "입고번호", "입고날짜", "파레트번호", "로케이션", "이지상품코드", "상품명", "유통기한", "수량" });
        }

        public static Dictionary<string, int> EzFallbackMap()
        {
            return Map(new string[]
            {
                "작업일자", "이지로케이션관리번호", "공급처", "수령자명", "상품코드", "상품명", "입고일", "제조일",
                "유통기한", "로케이션", "작업후수량", "현재고", "창고", "작업", "작업수량", "작업자", "재고메모"
            });
        }

        private static Dictionary<string, int> Map(string[] headers)
        {
            var map = new Dictionary<string, int>(StringComparer.OrdinalIgnoreCase);
            for (int i = 0; i < headers.Length; i++) map[ValueNormalizer.NormalizeHeader(headers[i])] = i + 1;
            return map;
        }

        private static bool HasAny(Dictionary<string, int> map, params string[] aliases)
        {
            foreach (string alias in aliases)
            {
                if (map.ContainsKey(ValueNormalizer.NormalizeHeader(alias))) return true;
            }
            return false;
        }

        private static HashSet<string> NewSet(string[] values)
        {
            return new HashSet<string>(values.Select(ValueNormalizer.NormalizeHeader), StringComparer.OrdinalIgnoreCase);
        }
    }
}
