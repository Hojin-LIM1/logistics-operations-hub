using System;
using System.Collections.Generic;
using System.IO;
using System.Globalization;
using System.Linq;
using System.Text;
using System.Threading;
using System.Web.Script.Serialization;

namespace LogisticsUnifiedApp
{
    internal sealed class RunHistoryRecord
    {
        public string Timestamp { get; set; }
        public string RunId { get; set; }
        public string Module { get; set; }
        public string Action { get; set; }
        public string Status { get; set; }
        public string Summary { get; set; }
    }

    internal static class RunHistoryStore
    {
        private const int SchemaVersion = 1;
        private const string MutexName = "Local\\LogisticsOperationsHubRunHistory";

        public static string HistoryDirectory
        {
            get
            {
                string configured = Environment.GetEnvironmentVariable("LOGISTICS_HISTORY_DIR");
                if (!string.IsNullOrWhiteSpace(configured)) return Path.GetFullPath(configured);
                string local = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
                return Path.Combine(local, "LogisticsOperationsHub", "history");
            }
        }

        public static string Append(
            string module,
            string action,
            string status,
            string summary,
            string runId)
        {
            if (string.IsNullOrWhiteSpace(runId)) runId = Guid.NewGuid().ToString("N");
            var payload = new Dictionary<string, object>
            {
                { "schema_version", SchemaVersion },
                { "event_id", Guid.NewGuid().ToString("N") },
                { "timestamp", DateTimeOffset.UtcNow.ToString("o") },
                { "run_id", runId },
                { "module", CleanModule(module) },
                { "action", action ?? string.Empty },
                { "status", status ?? string.Empty },
                { "summary", summary ?? string.Empty },
                { "host", Environment.MachineName },
                { "app_version", "0.2.0-portfolio" },
            };
            string line = new JavaScriptSerializer().Serialize(payload);
            Directory.CreateDirectory(HistoryDirectory);
            string path = Path.Combine(HistoryDirectory, CleanModule(module) + ".jsonl");

            using (var mutex = new Mutex(false, MutexName))
            {
                bool acquired = false;
                try
                {
                    acquired = mutex.WaitOne(TimeSpan.FromSeconds(3));
                    if (!acquired) throw new IOException("실행 이력 파일 잠금을 얻지 못했습니다.");
                    File.AppendAllText(path, line + Environment.NewLine, new UTF8Encoding(false));
                }
                finally
                {
                    if (acquired) mutex.ReleaseMutex();
                }
            }
            return runId;
        }

        public static IList<RunHistoryRecord> LoadRecent(int maximum)
        {
            var records = new List<RunHistoryRecord>();
            if (!Directory.Exists(HistoryDirectory)) return records;
            var serializer = new JavaScriptSerializer();
            foreach (string path in Directory.GetFiles(HistoryDirectory, "*.jsonl"))
            {
                foreach (string line in File.ReadLines(path, Encoding.UTF8))
                {
                    if (string.IsNullOrWhiteSpace(line)) continue;
                    try
                    {
                        Dictionary<string, object> value = serializer.Deserialize<Dictionary<string, object>>(line);
                        records.Add(new RunHistoryRecord
                        {
                            Timestamp = Text(value, "timestamp"),
                            RunId = Text(value, "run_id"),
                            Module = Text(value, "module"),
                            Action = Text(value, "action"),
                            Status = Text(value, "status"),
                            Summary = Text(value, "summary"),
                        });
                    }
                    catch { }
                }
            }
            return records
                .OrderByDescending(x => TimestampValue(x.Timestamp))
                .Take(Math.Max(1, maximum))
                .ToList();
        }

        private static string Text(IDictionary<string, object> value, string key)
        {
            object item;
            return value.TryGetValue(key, out item) && item != null ? Convert.ToString(item) : string.Empty;
        }

        private static DateTimeOffset TimestampValue(string value)
        {
            DateTimeOffset timestamp;
            return DateTimeOffset.TryParse(
                value,
                CultureInfo.InvariantCulture,
                DateTimeStyles.RoundtripKind,
                out timestamp)
                ? timestamp
                : DateTimeOffset.MinValue;
        }

        private static string CleanModule(string value)
        {
            string source = string.IsNullOrWhiteSpace(value) ? "launcher" : value.Trim().ToLowerInvariant();
            var builder = new StringBuilder();
            foreach (char c in source)
            {
                if ((c >= 'a' && c <= 'z') || (c >= '0' && c <= '9') || c == '-') builder.Append(c);
            }
            return builder.Length == 0 ? "launcher" : builder.ToString();
        }
    }
}
