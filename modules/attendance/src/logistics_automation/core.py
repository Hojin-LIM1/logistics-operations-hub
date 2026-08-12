"""Pure business rules for attendance/CAPS reconciliation.

Functions in this module do not read files and do not mutate workbooks. This makes
the policy independently testable and keeps Excel-specific behavior out of the
decision layer.
"""

from __future__ import annotations

import re
from collections import defaultdict
from datetime import date, datetime, time, timedelta
from math import isfinite
from typing import Any

from .models import (
    AutomationConfig,
    CapsAggregate,
    CapsEvent,
    ManualRow,
    ProcessingSummary,
    ReportRow,
    ValidationIssue,
)

ATTENDANCE_STATUSES = {"휴무", "연차", "결근", "반차", "조퇴"}
CHECK_MARKERS = re.compile(r"^(?:[oov0]|✓|✔|○|●|◯)$", re.IGNORECASE)
CAPS_DATE_PATTERN = re.compile(r"(?:^|\D)(20\d{6})(?:\D|$)")


def parse_caps_date(file_name: str) -> date:
    """Extract the YYYYMMDD business date embedded in a CAPS filename."""

    match = CAPS_DATE_PATTERN.search(file_name)
    if not match:
        raise ValueError("CAPS 파일명에서 8자리 날짜를 찾지 못했습니다. 예: 20260722.xls")
    try:
        return datetime.strptime(match.group(1), "%Y%m%d").date()
    except ValueError as exc:
        raise ValueError(f"CAPS 파일명의 날짜가 올바르지 않습니다: {match.group(1)}") from exc


def format_sheet_date(value: date) -> str:
    return value.strftime("%m%d")


def format_caps_reference_sheet(value: date) -> str:
    return f"CAPS_{value:%Y%m%d}"


def normalize_name(value: Any, config: AutomationConfig) -> str:
    """Remove display wrappers and apply only explicitly approved aliases."""

    text = re.sub(r"\s+", "", str(value or "")).strip()
    text = text.replace(config.company_prefix, "")
    company = re.sub(r"[()\s]", "", config.company_prefix)
    wrapped = re.fullmatch(rf"{re.escape(company)}\(([^()]+)\)", text) if company else None
    normalized = wrapped.group(1) if wrapped else text
    return config.name_aliases.get(normalized, normalized)


def format_display_name(name: str, config: AutomationConfig) -> str:
    normalized = normalize_name(name, config)
    return f"{config.company_prefix}{normalized}" if normalized else ""


def normalize_time(value: Any, *, allow_status: bool = True) -> str | None:
    """Normalize a complete time value and reject ambiguous trailing text.

    Unlike the v2 fuzzy parser, this strict function does not silently accept the
    first time from values such as ``09:00/18:00``.
    """

    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value.strftime("%H:%M")
    if isinstance(value, time):
        return value.strftime("%H:%M")
    if isinstance(value, int | float) and not isinstance(value, bool):
        numeric = float(value)
        if not isfinite(numeric) or numeric < 0:
            return None
        if numeric.is_integer():
            compact = int(numeric)
            if compact in {0, 1}:
                return "00:00"
            if not 100 <= compact <= 2400:
                return None
            hour, minute = divmod(compact, 100)
            if minute > 59 or hour > 24 or (hour == 24 and minute != 0):
                return None
            return f"{hour:02d}:{minute:02d}"
        fraction = numeric % 1
        total_minutes = round(fraction * 24 * 60) % (24 * 60)
        return f"{total_minutes // 60:02d}:{total_minutes % 60:02d}"

    original = str(value).strip()
    if allow_status and original in ATTENDANCE_STATUSES:
        return original

    corrected = (
        original.replace("；", ":").replace(";", ":").replace("O", "0", 1).replace("o", "0", 1)
    )
    if corrected[:1] in {"l", "I", "|"} and corrected[1:2].isdigit():
        corrected = "1" + corrected[1:]

    next_day = corrected.startswith("+")
    body = corrected[1:].strip() if next_day else corrected
    match = re.fullmatch(r"(\d{1,2})\s*(?::|시|\.)\s*(\d{2})(?:(?::|분)\d{2})?", body)
    if not match:
        compact_match = re.fullmatch(r"(\d{1,2})(\d{2})", body)
        match = compact_match
    if not match:
        return None

    hour = int(match.group(1))
    minute = int(match.group(2))
    if minute > 59 or hour > 24 or (hour == 24 and minute != 0):
        return None
    if next_day and hour == 24:
        return None
    return f"{'+' if next_day else ''}{hour:02d}:{minute:02d}"


def time_to_minutes(value: str | None) -> int | None:
    if not value:
        return None
    match = re.fullmatch(r"(\+)?(\d{2}):(\d{2})", value)
    if not match:
        return None
    return (1440 if match.group(1) else 0) + int(match.group(2)) * 60 + int(match.group(3))


def times_differ(left: str | None, right: str | None, tolerance_minutes: int = 0) -> bool:
    if not left and not right:
        return False
    if not left or not right:
        return True
    left_minutes = time_to_minutes(left)
    right_minutes = time_to_minutes(right)
    if left_minutes is None or right_minutes is None:
        return left != right
    return abs(left_minutes - right_minutes) > max(0, tolerance_minutes)


def parse_schedule_range(section: str) -> tuple[str | None, str | None]:
    """Return scheduled start/end; explicit times always beat label defaults."""

    matches = re.findall(r"(\d{1,2})\s*(?::|시)\s*(\d{1,2})", section or "")
    times = [normalize_time(f"{hour}:{int(minute):02d}") for hour, minute in matches]
    times = [value for value in times if value]
    if len(times) >= 2:
        scheduled_in, scheduled_out = times[0], times[1]
        in_minutes = time_to_minutes(scheduled_in)
        out_minutes = time_to_minutes(scheduled_out)
        if (
            scheduled_out != "24:00"
            and in_minutes is not None
            and out_minutes is not None
            and out_minutes <= in_minutes
        ):
            scheduled_out = f"+{scheduled_out}"
        return scheduled_in, scheduled_out

    compact = re.sub(r"\s+", "", section or "")
    if "파트" in compact:
        return None, None
    if "석간" in compact:
        return "14:00", "22:00"
    if "야간" in compact:
        return "16:00", "+01:00"
    if "주간" in compact:
        return "09:00", "18:00"
    return None, None


def classify_position(section: str, category: str) -> str:
    if re.match(r"^(?:실제\s*)?관리자(?:$|\s|[-_/()])", section or ""):
        return "관리자"
    if "장비" in (category or ""):
        return "장비"
    if "일반" in (category or ""):
        return "일반"
    if "관리" in (category or ""):
        return "장비"
    return "미분류"


def meaningful_attendance_note(value: Any) -> str:
    tokens = [
        token.strip()
        for token in re.split(r"[\s,/]+", str(value or ""))
        if token.strip() and not CHECK_MARKERS.fullmatch(token.strip())
    ]
    return "/".join(dict.fromkeys(tokens))


def combine_notes(*values: str | None) -> str:
    tokens: list[str] = []
    for value in values:
        tokens.extend(token.strip() for token in str(value or "").split("/") if token.strip())
    return "/".join(dict.fromkeys(tokens))


def missing_caps_note(caps_in: str | None, caps_out: str | None) -> str:
    if not caps_in and not caps_out:
        return "caps 상 기록 없음"
    if not caps_in:
        return "Caps 상 출근 기록 없음"
    if not caps_out:
        return "Caps 상 퇴근 기록 없음"
    return ""


def early_late_note(
    actual_in: str | None,
    actual_out: str | None,
    scheduled_in: str | None,
    scheduled_out: str | None,
) -> str:
    adjusted_out = actual_out
    if (
        adjusted_out
        and scheduled_out
        and scheduled_out.startswith("+")
        and not adjusted_out.startswith("+")
        and adjusted_out != "24:00"
    ):
        adjusted_out = f"+{adjusted_out}"
    actual_in_minutes = time_to_minutes(actual_in)
    actual_out_minutes = time_to_minutes(adjusted_out)
    scheduled_in_minutes = time_to_minutes(scheduled_in)
    scheduled_out_minutes = time_to_minutes(scheduled_out)
    early = (
        actual_in_minutes is not None
        and scheduled_in_minutes is not None
        and actual_in_minutes < scheduled_in_minutes
    )
    late = (
        actual_out_minutes is not None
        and scheduled_out_minutes is not None
        and actual_out_minutes > scheduled_out_minutes
    )
    if early and late:
        return "조출/연장"
    if early:
        return "조출"
    if late:
        return "연장"
    return ""


def aggregate_caps_events(
    events: list[CapsEvent], config: AutomationConfig
) -> dict[str, CapsAggregate]:
    grouped: dict[str, list[CapsEvent]] = defaultdict(list)
    for event in events:
        name = normalize_name(event.name, config)
        if name:
            grouped[name].append(event)

    result: dict[str, CapsAggregate] = {}
    for name, rows in grouped.items():
        explicit_in = [row.check_in for row in rows if row.check_in]
        explicit_out = [row.check_out for row in rows if row.check_out]
        incoming = [
            row.event_time
            for row in rows
            if row.event_time and re.search(r"입|출근|IN", row.event_type, re.IGNORECASE)
        ]
        outgoing = [
            row.event_time
            for row in rows
            if row.event_time and re.search(r"퇴|출문|OUT", row.event_type, re.IGNORECASE)
        ]
        all_times = [row.event_time for row in rows if row.event_time]
        has_typed_events = any(
            re.search(r"입|출근|IN|퇴|출문|OUT", row.event_type, re.IGNORECASE) for row in rows
        )

        def earliest(values: list[str]) -> str | None:
            return min(values, key=lambda item: time_to_minutes(item) or 0) if values else None

        def latest(values: list[str]) -> str | None:
            return max(values, key=lambda item: time_to_minutes(item) or 0) if values else None

        result[name] = CapsAggregate(
            name=name,
            check_in=earliest(explicit_in)
            or earliest(incoming)
            or (None if has_typed_events else earliest(all_times)),
            check_out=latest(explicit_out)
            or latest(outgoing)
            or (None if has_typed_events else latest(all_times)),
            source_rows=[row.source_row for row in rows],
        )
    return result


def find_duplicate_manual_names(
    rows: list[ManualRow], config: AutomationConfig
) -> dict[str, list[int]]:
    grouped: dict[str, list[int]] = defaultdict(list)
    for row in rows:
        name = normalize_name(row.name, config)
        if name:
            grouped[name].append(row.source_row)
    return {name: source_rows for name, source_rows in grouped.items() if len(source_rows) > 1}


def build_report_rows(
    manual_rows: list[ManualRow],
    caps: dict[str, CapsAggregate],
    work_date: date,
    config: AutomationConfig,
) -> tuple[list[ReportRow], list[ValidationIssue]]:
    """Apply the final priority policy and produce report rows plus review issues."""

    issues: list[ValidationIssue] = []
    report_rows: list[ReportRow] = []
    manual_names: set[str] = set()

    active_rows = [row for row in manual_rows if not row.cancelled and row.name.strip()]
    duplicates = find_duplicate_manual_names(active_rows, config)
    if duplicates:
        details = ", ".join(f"{name}({rows})" for name, rows in duplicates.items())
        raise ValueError(f"수기 명단에 중복 이름이 있습니다: {details}")

    for row in active_rows:
        lookup_name = normalize_name(row.name, config)
        manual_names.add(lookup_name)
        caps_row = caps.get(lookup_name)
        manual_in = normalize_time(row.manual_in)
        manual_out = normalize_time(row.manual_out)
        if row.manual_in and manual_in is None:
            raise ValueError(
                f"수기 {row.source_row}행 출근 시간을 해석할 수 없습니다: {row.manual_in}"
            )
        if row.manual_out and manual_out is None:
            raise ValueError(
                f"수기 {row.source_row}행 퇴근 시간을 해석할 수 없습니다: {row.manual_out}"
            )

        caps_in = caps_row.check_in if caps_row else None
        caps_out = caps_row.check_out if caps_row else None
        output_in = caps_in or manual_in
        output_out = caps_out or manual_out
        position = classify_position(row.section, row.category)
        scheduled_in, scheduled_out = parse_schedule_range(row.section)
        attendance_note = combine_notes(
            meaningful_attendance_note(row.note),
            early_late_note(manual_in, manual_out, scheduled_in, scheduled_out),
        )
        caps_note = missing_caps_note(caps_in, caps_out)

        if caps_note:
            category = (
                "CAPS 기록 없음"
                if not caps_in and not caps_out
                else "CAPS 출근 기록 없음"
                if not caps_in
                else "CAPS 퇴근 기록 없음"
            )
            issues.append(
                ValidationIssue(
                    category=category,
                    name=lookup_name,
                    source_row=row.source_row,
                    manual_value=f"{manual_in or '-'}~{manual_out or '-'}",
                    caps_value=f"{caps_in or '-'}~{caps_out or '-'}",
                    detail=f"{caps_note}. CAPS에 없는 필드만 수기 시간으로 보완했습니다.",
                )
            )

        check_in_differs = bool(
            manual_in
            and caps_in
            and times_differ(manual_in, caps_in, config.time_tolerance_minutes)
        )
        check_out_differs = bool(
            manual_out
            and caps_out
            and times_differ(manual_out, caps_out, config.time_tolerance_minutes)
        )
        if check_in_differs or check_out_differs:
            issues.append(
                ValidationIssue(
                    category="수기-CAPS 시간 불일치",
                    name=lookup_name,
                    source_row=row.source_row,
                    manual_value=f"{manual_in or '-'}~{manual_out or '-'}",
                    caps_value=f"{caps_in or '-'}~{caps_out or '-'}",
                    detail="CAPS 값이 존재하는 필드는 CAPS 시간을 최종값으로 사용했습니다.",
                )
            )

        if position == "미분류":
            issues.append(
                ValidationIssue(
                    category="직급 미분류",
                    name=lookup_name,
                    source_row=row.source_row,
                    detail=f"구간 '{row.section or '공란'}', 구분 '{row.category or '공란'}'",
                )
            )

        if row.review_required or (row.ocr_confidence is not None and row.ocr_confidence < 0.85):
            issues.append(
                ValidationIssue(
                    category="OCR 검수 필요",
                    name=lookup_name,
                    source_row=row.source_row,
                    detail="검수 완료되지 않은 OCR 행입니다.",
                )
            )

        report_rows.append(
            ReportRow(
                source_row=row.source_row,
                work_date=work_date,
                display_name=format_display_name(lookup_name, config),
                lookup_name=lookup_name,
                position=position,
                section=row.section,
                category=row.category,
                company=row.company.strip() or "유진",
                manual_in=manual_in,
                manual_out=manual_out,
                caps_in=caps_in,
                caps_out=caps_out,
                output_in=output_in,
                output_out=output_out,
                attendance_note=attendance_note,
                caps_note=caps_note,
                highlighted=any(
                    normalize_name(name, config) == lookup_name for name in config.highlight_names
                ),
                manual_highlighted=row.name_yellow,
                panel_index=1 if row.side == "right" else row.panel_index,
                review_required=row.review_required,
            )
        )

    for caps_name, caps_row in caps.items():
        if caps_name not in manual_names:
            issues.append(
                ValidationIssue(
                    category="CAPS 전용 인원",
                    name=caps_name,
                    source_row=caps_row.source_rows[0] if caps_row.source_rows else 0,
                    caps_value=f"{caps_row.check_in or '-'}~{caps_row.check_out or '-'}",
                    detail="CAPS에는 있으나 수기 현황에 없어 최종 명단에는 추가하지 않았습니다.",
                )
            )

    return report_rows, issues


def summarize(rows: list[ReportRow], issues: list[ValidationIssue]) -> ProcessingSummary:
    affected_names = {issue.name for issue in issues if issue.name}
    missing_categories = {"CAPS 기록 없음", "CAPS 출근 기록 없음", "CAPS 퇴근 기록 없음"}
    return ProcessingSummary(
        total_people=len(rows),
        normal_count=sum(row.lookup_name not in affected_names for row in rows),
        issue_count=len(issues),
        missing_caps_count=sum(issue.category in missing_categories for issue in issues),
        mismatch_count=sum(issue.category == "수기-CAPS 시간 불일치" for issue in issues),
        caps_only_count=sum(issue.category == "CAPS 전용 인원" for issue in issues),
        unclassified_count=sum(issue.category == "직급 미분류" for issue in issues),
    )


def expected_work_date(caps_file_date: date) -> date:
    return caps_file_date - timedelta(days=1)
