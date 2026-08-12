using System;
using System.Linq;
using System.Windows.Forms;

namespace InboundReconcile
{
    internal static class Program
    {
        [STAThread]
        private static int Main(string[] args)
        {
            if (args.Any(x => string.Equals(x, "--self-test", StringComparison.OrdinalIgnoreCase)))
                return RunTracked("SELF_TEST", ExtendedTestSuite.Run);
            if (args.Any(x => string.Equals(x, "--excel-smoke", StringComparison.OrdinalIgnoreCase)))
                return RunTracked("EXCEL_SMOKE", delegate { return ExtendedTestSuite.RunExcelSmoke(args); });
            if (args.Any(x => string.Equals(x, "--stress-test", StringComparison.OrdinalIgnoreCase)))
                return RunTracked("STRESS_TEST", ExtendedTestSuite.RunStress);
            if (args.Any(x => string.Equals(x, "--pessimistic-test", StringComparison.OrdinalIgnoreCase)))
                return RunTracked("PESSIMISTIC_TEST", PessimisticTestSuite.Run);
            if (args.Any(x => string.Equals(x, "--ui-smoke", StringComparison.OrdinalIgnoreCase)))
            {
                return RunTracked("UI_SMOKE", delegate
                {
                    Application.EnableVisualStyles();
                    Application.SetCompatibleTextRenderingDefault(false);
                    using (var form = new MainForm())
                    {
                        IntPtr handle = form.Handle;
                        Console.WriteLine("UI-SMOKE PASSED: " + (handle != IntPtr.Zero));
                    }
                    return 0;
                });
            }

            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            Application.Run(new MainForm());
            return 0;
        }

        private static int RunTracked(string action, Func<int> operation)
        {
            string runId = Guid.NewGuid().ToString("N");
            RunHistoryStore.TryAppend(action, "STARTED", action + " 실행 시작", runId);
            try
            {
                int exitCode = operation();
                RunHistoryStore.TryAppend(
                    action,
                    exitCode == 0 ? "SUCCEEDED" : "FAILED",
                    action + " 종료 코드 " + exitCode,
                    runId);
                return exitCode;
            }
            catch (Exception ex)
            {
                RunHistoryStore.TryAppend(
                    action,
                    "FAILED",
                    action + " 예외 (" + ex.GetType().Name + ")",
                    runId);
                throw;
            }
        }
    }

}
