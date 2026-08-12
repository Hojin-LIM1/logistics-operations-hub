"""Application service that coordinates validation, policy, and Excel output."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from .core import (
    aggregate_caps_events,
    build_report_rows,
    expected_work_date,
    format_caps_reference_sheet,
    format_sheet_date,
    parse_caps_date,
    summarize,
)
from .excel_writer import (
    build_attendance_workbook,
    build_caps_workbook,
    derive_output_path,
    save_outputs_transactionally,
)
from .models import ProcessingRequest, ProcessingResult
from .readers import load_intermediate_document, read_caps_events
from .run_history import append_history, input_fingerprints, new_run_id
from .security import validate_input_file


def _next_auxiliary_path(output_dir: Path, stem: str, suffix: str) -> Path:
    candidate = output_dir / f"{stem}{suffix}"
    version = 2
    while candidate.exists():
        candidate = output_dir / f"{stem}_v{version}{suffix}"
        version += 1
    return candidate


def process_attendance(request: ProcessingRequest) -> ProcessingResult:
    """Run the pipeline and publish privacy-conscious lifecycle events."""

    run_id = new_run_id()
    fingerprints = input_fingerprints(
        [
            request.manual_json,
            request.caps_file,
            request.attendance_target,
            request.caps_target,
        ]
    )
    append_history(
        run_id=run_id,
        action="PROCESS_ATTENDANCE",
        status="STARTED",
        summary="출퇴근 자동화 처리를 시작했습니다.",
        inputs=fingerprints,
    )
    try:
        result = _process_attendance_impl(request)
    except Exception as exc:
        append_history(
            run_id=run_id,
            action="PROCESS_ATTENDANCE",
            status="FAILED",
            summary=f"처리가 중단되었습니다. ({type(exc).__name__})",
        )
        raise

    append_history(
        run_id=run_id,
        action="PROCESS_ATTENDANCE",
        status="SUCCEEDED",
        summary=(
            f"처리 {result.summary.total_people}명, "
            f"검토 {result.summary.issue_count}건, 출력 2개"
        ),
    )
    return result


def _process_attendance_impl(request: ProcessingRequest) -> ProcessingResult:
    """Run the complete deterministic v3 pipeline without overwriting inputs."""

    config = request.config
    manual_json = validate_input_file(
        request.manual_json,
        allowed_extensions={".json"},
        max_file_size_mb=config.max_file_size_mb,
        inspect_ooxml=False,
    )
    caps_file = validate_input_file(
        request.caps_file,
        allowed_extensions={".xls", ".xlsx"},
        max_file_size_mb=config.max_file_size_mb,
    )
    attendance_target = validate_input_file(
        request.attendance_target,
        allowed_extensions={".xlsx"},
        max_file_size_mb=config.max_file_size_mb,
    )
    caps_target = validate_input_file(
        request.caps_target,
        allowed_extensions={".xlsx"},
        max_file_size_mb=config.max_file_size_mb,
    )

    document = load_intermediate_document(manual_json)
    active_rows = [row for row in document.workers if not row.cancelled and row.name.strip()]
    if not active_rows:
        raise ValueError("검수 JSON에 처리할 작업자가 없습니다.")
    pending = [row for row in active_rows if row.review_required]
    if pending:
        raise ValueError(
            f"OCR 검수가 완료되지 않은 작업자가 {len(pending)}명 있습니다. "
            "review_required를 확인해 주세요."
        )
    if document.review_items:
        raise ValueError(f"검수 JSON에 미해결 검토 항목이 {len(document.review_items)}개 있습니다.")

    caps_file_date = parse_caps_date(caps_file.name)
    if expected_work_date(caps_file_date) != document.work_date:
        raise ValueError(
            "근무일자와 CAPS 파일명 날짜가 일치하지 않습니다: "
            f"근무일 {document.work_date}, CAPS 파일 날짜 {caps_file_date}"
        )

    events = read_caps_events(caps_file, document.work_date)
    aggregates = aggregate_caps_events(events, config)
    report_rows, issues = build_report_rows(
        document.workers, aggregates, document.work_date, config
    )
    summary = summarize(report_rows, issues)

    output_dir = request.output_dir.expanduser().resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    attendance_output = derive_output_path(attendance_target, output_dir, document.work_date)
    caps_output = derive_output_path(caps_target, output_dir, document.work_date)
    sheet_date = format_sheet_date(document.work_date)
    intermediate_json = _next_auxiliary_path(output_dir, f"OCR_중간결과_{sheet_date}", ".json")
    execution_log = _next_auxiliary_path(output_dir, f"실행로그_{sheet_date}", ".txt")

    payload = {
        "work_date": document.work_date.isoformat(),
        "attendance_sheet": sheet_date,
        "caps_file_date": caps_file_date.isoformat(),
        "caps_report_sheet": sheet_date,
        "caps_reference_sheet": format_caps_reference_sheet(caps_file_date),
        "workers": [row.model_dump(mode="json") for row in report_rows],
        "review_items": [issue.model_dump(mode="json") for issue in issues],
        "summary": summary.model_dump(mode="json"),
    }
    intermediate_text = json.dumps(payload, ensure_ascii=False, indent=2)
    execution_text = (
        "\n".join(
            [
                "LogisticsOfficeAutomation Python v3",
                f"실행시각: {datetime.now().astimezone().isoformat(timespec='seconds')}",
                f"근무일자: {document.work_date}",
                f"CAPS 파일일자: {caps_file_date}",
                f"처리 인원: {summary.total_people}",
                f"검증 항목: {summary.issue_count}",
                f"CAPS 전용 인원: {summary.caps_only_count}",
                "개별 작업자 출퇴근 시각은 개인정보 보호를 위해 로그에 기록하지 않았습니다.",
            ]
        )
        + "\n"
    )

    attendance_workbook = build_attendance_workbook(
        attendance_target, report_rows, document.work_date, config
    )
    try:
        caps_workbook = build_caps_workbook(
            caps_target,
            report_rows,
            aggregates,
            issues,
            document.work_date,
            caps_file_date,
            config,
        )
    except Exception:
        attendance_workbook.close()
        raise
    save_outputs_transactionally(
        [
            (attendance_workbook, attendance_output),
            (caps_workbook, caps_output),
        ],
        [
            (intermediate_text, intermediate_json),
            (execution_text, execution_log),
        ],
    )

    return ProcessingResult(
        attendance_output=attendance_output,
        caps_output=caps_output,
        intermediate_json=intermediate_json,
        execution_log=execution_log,
        work_date=document.work_date,
        caps_file_date=caps_file_date,
        caps_reference_sheet=format_caps_reference_sheet(caps_file_date),
        validation_sheet=f"검증리포트_{sheet_date}",
        summary=summary,
        issues=issues,
    )
