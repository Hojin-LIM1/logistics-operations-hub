using System;
using System.Collections.Generic;
using System.Globalization;
using System.Linq;
using System.Text;
using System.Text.RegularExpressions;

namespace InboundReconcile
{
    public static class ValueNormalizer
    {
        private static readonly string[] DateFormats = new string[]
        {
            "yyyy-MM-dd", "yyyy/M/d", "yyyy-MM-dd HH:mm:ss", "yyyy/M/d H:mm:ss",
            "M/d/yyyy", "M/d/yy", "yy-MM-dd", "yy/M/d"
        };

        public static string CleanText(object value)
        {
            if (value == null) return string.Empty;

            string text;
            if (value is double)
            {
                double number = (double)value;
                text = Math.Abs(number - Math.Round(number)) < 0.0000001
                    ? Math.Round(number).ToString("0", CultureInfo.InvariantCulture)
                    : number.ToString("0.################", CultureInfo.InvariantCulture);
            }
            else if (value is decimal)
            {
                text = ((decimal)value).ToString("0.################", CultureInfo.InvariantCulture);
            }
            else
            {
                text = Convert.ToString(value, CultureInfo.CurrentCulture) ?? string.Empty;
            }

            text = text.Replace('\u00A0', ' ');
            var builder = new StringBuilder(text.Length);
            foreach (char c in text)
            {
                if (!char.IsControl(c) || c == '\t') builder.Append(c);
            }
            return Regex.Replace(builder.ToString().Trim(), @"\s+", " ");
        }

        public static string NormalizeHeader(object value)
        {
            return CleanText(value)
                .Replace(" ", string.Empty)
                .Replace("_", string.Empty)
                .Replace("-", string.Empty)
                .Replace("/", string.Empty)
                .ToLowerInvariant();
        }

        public static decimal Quantity(object value)
        {
            decimal result;
            if (TryQuantity(value, out result)) return result;
            throw new FormatException("유효한 수량이 아닙니다: " + CleanText(value));
        }

        public static bool TryQuantity(object value, out decimal result)
        {
            result = 0m;
            if (value == null) return true;
            if (value is decimal)
            {
                result = (decimal)value;
                return true;
            }
            if (value is double)
            {
                double number = (double)value;
                if (double.IsNaN(number) || double.IsInfinity(number)) return false;
                try
                {
                    result = Convert.ToDecimal(number);
                    return true;
                }
                catch (OverflowException) { return false; }
            }
            if (value is float)
            {
                float number = (float)value;
                if (float.IsNaN(number) || float.IsInfinity(number)) return false;
                try
                {
                    result = Convert.ToDecimal(number);
                    return true;
                }
                catch (OverflowException) { return false; }
            }
            if (value is byte || value is sbyte || value is short || value is ushort
                || value is int || value is uint || value is long || value is ulong)
            {
                try
                {
                    result = Convert.ToDecimal(value, CultureInfo.InvariantCulture);
                    return true;
                }
                catch (OverflowException) { return false; }
            }

            string text = CleanText(value);
            if (text.Length == 0) return true;
            text = text.Replace(",", string.Empty);
            if (decimal.TryParse(text, NumberStyles.Any, CultureInfo.InvariantCulture, out result)) return true;
            if (decimal.TryParse(text, NumberStyles.Any, CultureInfo.CurrentCulture, out result)) return true;
            result = 0m;
            return false;
        }

        public static string Date(object value)
        {
            if (value == null) return string.Empty;
            if (value is DateTime) return ((DateTime)value).ToString("yyyy-MM-dd");

            if (value is double)
            {
                double serial = (double)value;
                if (serial > 1 && serial < 2958466)
                {
                    try { return DateTime.FromOADate(serial).ToString("yyyy-MM-dd"); }
                    catch { }
                }
            }

            string text = CleanText(value);
            if (text.Length == 0 || text == "0" || text == "미입력") return string.Empty;

            DateTime parsed;
            if (DateTime.TryParseExact(text, DateFormats, CultureInfo.InvariantCulture,
                DateTimeStyles.AllowWhiteSpaces, out parsed)) return parsed.ToString("yyyy-MM-dd");
            if (DateTime.TryParse(text, CultureInfo.CurrentCulture, DateTimeStyles.AllowWhiteSpaces, out parsed))
                return parsed.ToString("yyyy-MM-dd");
            if (DateTime.TryParse(text, CultureInfo.InvariantCulture, DateTimeStyles.AllowWhiteSpaces, out parsed))
                return parsed.ToString("yyyy-MM-dd");

            Match match = Regex.Match(text, @"(?<y>20\d{2})[-./](?<m>\d{1,2})[-./](?<d>\d{1,2})");
            if (match.Success)
            {
                int y = int.Parse(match.Groups["y"].Value);
                int m = int.Parse(match.Groups["m"].Value);
                int d = int.Parse(match.Groups["d"].Value);
                try { return new DateTime(y, m, d).ToString("yyyy-MM-dd"); }
                catch { }
            }
            return text.Length > 10 ? text.Substring(0, 10) : text;
        }

        public static DateTime? DateValue(object value)
        {
            string normalized = Date(value);
            DateTime parsed;
            if (DateTime.TryParseExact(normalized, "yyyy-MM-dd", CultureInfo.InvariantCulture,
                DateTimeStyles.None, out parsed)) return parsed.Date;
            return null;
        }

        public static string QuantityText(decimal value)
        {
            return value.ToString("0.################", CultureInfo.InvariantCulture);
        }
    }

    public sealed class ReconcileEngine
    {
        public AnalysisResult Run(
            IEnumerable<PmsRow> pmsRows,
            IEnumerable<EzAdminRow> ezRows,
            DateTime startDate,
            DateTime endDate,
            HashSet<string> allowedWorkers,
            IList<string> existingLog)
        {
            var result = new AnalysisResult();
            if (existingLog != null) result.LogLines.AddRange(existingLog);

            var pmsByDate = pmsRows.GroupBy(x => x.ReferenceDate.Date)
                .ToDictionary(x => x.Key, x => x.ToList());
            var ezByDate = ezRows.GroupBy(x => x.ReferenceDate.Date)
                .ToDictionary(x => x.Key, x => x.ToList());

            var carry = new List<PmsRow>();
            for (DateTime day = startDate.Date; day <= endDate.Date; day = day.AddDays(1))
            {
                List<PmsRow> todayPms;
                if (!pmsByDate.TryGetValue(day, out todayPms)) todayPms = new List<PmsRow>();
                List<EzAdminRow> todayEz;
                if (!ezByDate.TryGetValue(day, out todayEz)) todayEz = new List<EzAdminRow>();

                var combined = new List<PmsRow>();
                combined.AddRange(carry.Select(x => x.Clone()));
                combined.AddRange(todayPms.Select(x => x.Clone()));
                combined = combined
                    .Where(x => !string.IsNullOrWhiteSpace(x.ProductCode))
                    .OrderBy(x => x.ProductCode, StringComparer.OrdinalIgnoreCase)
                    .ThenByDescending(x => x.ExpirationDate, StringComparer.OrdinalIgnoreCase)
                    .ThenByDescending(x => x.Quantity)
                    .ToList();

                var duplicateTotals = combined.GroupBy(x => DuplicateKey(x))
                    .ToDictionary(x => x.Key, x => x.Count());
                var duplicateSeen = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
                var usedEzRows = new HashSet<EzAdminRow>();
                var ezCandidatesByKey = todayEz
                    .Where(x => x.WorkQuantity != 0m
                        && allowedWorkers.Contains(ValueNormalizer.CleanText(x.Worker)))
                    .GroupBy(x => MatchKey(x.ProductCode, x.ExpirationDate, x.Location),
                        StringComparer.OrdinalIgnoreCase)
                    .ToDictionary(x => x.Key, x => x.ToList(), StringComparer.OrdinalIgnoreCase);
                var daily = new DailyResult { Date = day };
                var nextCarry = new List<PmsRow>();

                foreach (PmsRow pms in combined)
                {
                    List<EzAdminRow> indexedCandidates;
                    if (!ezCandidatesByKey.TryGetValue(
                        MatchKey(pms.ProductCode, pms.ExpirationDate, pms.Location),
                        out indexedCandidates)) indexedCandidates = new List<EzAdminRow>();
                    List<EzAdminRow> candidates = indexedCandidates
                        .Where(x => !usedEzRows.Contains(x))
                        .ToList();

                    EzAdminRow match = candidates.FirstOrDefault(x => x.WorkQuantity == pms.Quantity)
                        ?? candidates.FirstOrDefault();
                    if (match != null) usedEzRows.Add(match);

                    string duplicateKey = DuplicateKey(pms);
                    int duplicateTotal = duplicateTotals[duplicateKey];
                    int? duplicateCount = null;
                    if (duplicateTotal > 1 && !duplicateSeen.Contains(duplicateKey))
                    {
                        duplicateCount = duplicateTotal;
                        duplicateSeen.Add(duplicateKey);
                    }

                    var output = new ReconcileRow
                    {
                        ProcessDate = day,
                        InboundDate = pms.InboundDateText,
                        Location = pms.Location,
                        ProductCode = pms.ProductCode,
                        ProductName = pms.ProductName,
                        ExpirationDate = pms.ExpirationDate,
                        PmsQuantity = pms.Quantity,
                        EzQuantity = match == null ? (decimal?)null : match.WorkQuantity,
                        DuplicateCount = duplicateCount,
                        MatchStatus = match == null ? string.Empty : (match.WorkQuantity == pms.Quantity ? "일치" : "불일치"),
                        CarryStatus = match == null ? "이월" : string.Empty,
                        Worker = match == null ? string.Empty : match.Worker,
                        PmsSource = pms.SourceFile,
                        EzSource = match == null ? string.Empty : match.SourceFile,
                        PmsSourceRow = pms.SourceRow,
                        EzSourceRow = match == null ? (int?)null : match.SourceRow,
                        SourcePms = pms
                    };

                    if (match == null)
                    {
                        output.Note = "조건에 맞는 EzAdmin 작업로그 없음";
                        nextCarry.Add(pms.Clone());
                    }
                    else if (match.WorkQuantity != pms.Quantity)
                    {
                        output.Note = "상품코드·유통기한·로케이션은 일치하나 수량이 다름";
                    }
                    else
                    {
                        output.Note = "정상 일치";
                    }

                    daily.Rows.Add(output);
                }

                carry = nextCarry;
                result.DailyResults.Add(daily);
                result.LogLines.Add(string.Format(
                    "{0:yyyy-MM-dd}: PMS {1}건 + 전일 이월 {2}건 / EzAdmin {3}건 / 일치 {4}건 / 불일치 {5}건 / 이월 {6}건",
                    day, todayPms.Count, combined.Count - todayPms.Count, todayEz.Count,
                    daily.MatchCount, daily.MismatchCount, daily.CarryCount));
            }
            return result;
        }

        private static string DuplicateKey(PmsRow row)
        {
            return ValueNormalizer.CleanText(row.ProductCode) + "|" + ValueNormalizer.QuantityText(row.Quantity);
        }

        private static string MatchKey(string productCode, string expirationDate, string location)
        {
            const string separator = "\u001f";
            return ValueNormalizer.CleanText(productCode) + separator
                + ValueNormalizer.CleanText(expirationDate) + separator
                + ValueNormalizer.CleanText(location);
        }

    }
}
