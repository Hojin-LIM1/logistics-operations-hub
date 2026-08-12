using System;
using System.Collections.Generic;
using System.IO;
using System.Text;
using System.Threading;
using System.Web.Script.Serialization;

namespace InboundReconcile
{
    internal static class RunHistoryStore
    {
        private const string MutexName = "Local\\LogisticsOperationsHubRunHistory";

        public static string HistoryDirectory
        {
            get
            {
                string configured = Environment.GetEnvironmentVariable("LOGISTICS_HISTORY_DIR");
                if (!string.IsNullOrWhiteSpace(configured)) return Path.GetFullPath(configured);
                return Path.Combine(
                    Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                    "LogisticsOperationsHub",
                    "history");
            }
        }

        public static void Append(string action, string status, string summary, string runId)
        {
            var payload = new Dictionary<string, object>
            {
                { "schema_version", 1 },
                { "event_id", Guid.NewGuid().ToString("N") },
                { "timestamp", DateTimeOffset.UtcNow.ToString("o") },
                { "run_id", runId },
                { "module", "inbound" },
                { "action", action ?? string.Empty },
                { "status", status ?? string.Empty },
                { "summary", summary ?? string.Empty },
                { "host", Environment.MachineName },
                { "app_version", "1.0.5-refactor" },
            };
            Directory.CreateDirectory(HistoryDirectory);
            string path = Path.Combine(HistoryDirectory, "inbound.jsonl");
            string line = new JavaScriptSerializer().Serialize(payload) + Environment.NewLine;

            using (var mutex = new Mutex(false, MutexName))
            {
                bool acquired = false;
                try
                {
                    acquired = mutex.WaitOne(TimeSpan.FromSeconds(3));
                    if (!acquired) throw new IOException("실행 이력 파일 잠금을 얻지 못했습니다.");
                    File.AppendAllText(path, line, new UTF8Encoding(false));
                }
                finally
                {
                    if (acquired) mutex.ReleaseMutex();
                }
            }
        }

        public static void TryAppend(string action, string status, string summary, string runId)
        {
            try { Append(action, status, summary, runId); }
            catch { }
        }
    }
}
