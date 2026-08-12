using System;
using System.Collections.Generic;

namespace InboundReconcile
{
    public sealed class PmsRow
    {
        public DateTime ReferenceDate { get; set; }
        public string InboundNumber { get; set; }
        public string InboundDateText { get; set; }
        public string PalletNumber { get; set; }
        public string Location { get; set; }
        public string ProductCode { get; set; }
        public string ProductName { get; set; }
        public string ExpirationDate { get; set; }
        public decimal Quantity { get; set; }
        public string SourceFile { get; set; }
        public int SourceRow { get; set; }

        public PmsRow Clone()
        {
            return (PmsRow)MemberwiseClone();
        }
    }

    public sealed class EzAdminRow
    {
        public DateTime ReferenceDate { get; set; }
        public string WorkDate { get; set; }
        public string ManagementNumber { get; set; }
        public string Supplier { get; set; }
        public string Receiver { get; set; }
        public string ProductCode { get; set; }
        public string ProductName { get; set; }
        public string InboundDate { get; set; }
        public string ManufactureDate { get; set; }
        public string ExpirationDate { get; set; }
        public string Location { get; set; }
        public decimal QuantityAfter { get; set; }
        public decimal CurrentStock { get; set; }
        public string Warehouse { get; set; }
        public string WorkType { get; set; }
        public decimal WorkQuantity { get; set; }
        public string Worker { get; set; }
        public string Memo { get; set; }
        public string SourceFile { get; set; }
        public int SourceRow { get; set; }
    }

    public sealed class ReconcileRow
    {
        public DateTime ProcessDate { get; set; }
        public string InboundDate { get; set; }
        public string Location { get; set; }
        public string ProductCode { get; set; }
        public string ProductName { get; set; }
        public string ExpirationDate { get; set; }
        public decimal PmsQuantity { get; set; }
        public decimal? EzQuantity { get; set; }
        public int? DuplicateCount { get; set; }
        public string MatchStatus { get; set; }
        public string CarryStatus { get; set; }
        public string Worker { get; set; }
        public string PmsSource { get; set; }
        public string EzSource { get; set; }
        public int PmsSourceRow { get; set; }
        public int? EzSourceRow { get; set; }
        public string Note { get; set; }
        public PmsRow SourcePms { get; set; }
    }

    public sealed class DailyResult
    {
        public DateTime Date { get; set; }
        public List<ReconcileRow> Rows { get; set; }

        public DailyResult()
        {
            Rows = new List<ReconcileRow>();
        }

        public int MatchCount { get { return Rows.FindAll(delegate(ReconcileRow x) { return x.MatchStatus == "일치"; }).Count; } }
        public int MismatchCount { get { return Rows.FindAll(delegate(ReconcileRow x) { return x.MatchStatus == "불일치"; }).Count; } }
        public int CarryCount { get { return Rows.FindAll(delegate(ReconcileRow x) { return x.CarryStatus == "이월"; }).Count; } }
        public int DuplicateGroupCount { get { return Rows.FindAll(delegate(ReconcileRow x) { return x.DuplicateCount.HasValue; }).Count; } }
    }

    public sealed class AnalysisResult
    {
        public List<DailyResult> DailyResults { get; set; }
        public List<string> LogLines { get; set; }
        public int PmsFileCount { get; set; }
        public int EzFileCount { get; set; }
        public int PmsRowCount { get; set; }
        public int EzRowCount { get; set; }

        public AnalysisResult()
        {
            DailyResults = new List<DailyResult>();
            LogLines = new List<string>();
        }

        public DailyResult GetDay(DateTime date)
        {
            return DailyResults.Find(delegate(DailyResult x) { return x.Date.Date == date.Date; });
        }
    }

    public sealed class AnalysisOptions
    {
        public string FolderPath { get; set; }
        public DateTime StartDate { get; set; }
        public DateTime EndDate { get; set; }
        public HashSet<string> AllowedWorkers { get; set; }

        public AnalysisOptions()
        {
            AllowedWorkers = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        }
    }
}
