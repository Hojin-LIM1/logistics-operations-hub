"""Template-preserving Excel writers for the Python v3 engine."""

from __future__ import annotations

import copy
import os
import re
import uuid
from datetime import date
from io import BytesIO
from pathlib import Path
from typing import Any, cast

from openpyxl import Workbook, load_workbook
from openpyxl.cell.cell import MergedCell
from openpyxl.drawing.image import Image as ExcelImage
from openpyxl.styles import PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.cell_range import CellRange
from openpyxl.worksheet.worksheet import Worksheet

from .core import format_caps_reference_sheet, format_sheet_date
from .models import AutomationConfig, CapsAggregate, ReportRow, ValidationIssue

PROTECTED_ROW = re.compile(r"합계|총원|서명|결재|승인")
NAME_HEADERS = {"이름", "성명", "근로자명", "사원명"}
CAPS_TARGET_ALIASES: dict[str, set[str]] = {
    "name": {"이름", "성명", "근로자명", "사원명"},
    "work_date": {"근무일자", "일자", "날짜"},
    "position": {"직급", "직종", "역할"},
    "check_in": {"출근", "출근시간"},
    "check_out": {"퇴근", "퇴근시간"},
    "fingerprint": {"지문"},
    "note": {"비고"},
    "summary": {"요약", "합계대상"},
    "caps_note": {"CAPS특이사항", "캡스특이사항", "특이사항"},
}
VALIDATION_HEADERS = [
    "구분",
    "작업자명",
    "시트명",
    "행 번호",
    "수기 값",
    "CAPS 값",
    "오류 사유",
    "조치 필요 여부",
]

YELLOW_FILL = PatternFill(fill_type="solid", fgColor="FFF200")
CATEGORY_FILLS = {
    "관리": "92D050",
    "장비/입고": "DDEBF7",
    "장비/출고": "DDEBF7",
    "장비/재고": "F4B183",
    "파트타임": "5B9BD5",
}


def _normalized(value: Any) -> str:
    return re.sub(r"[\s_./()-]+", "", str(value or "")).lower()


def _set_recalculation(workbook: Workbook) -> None:
    workbook.calculation.fullCalcOnLoad = True
    workbook.calculation.forceFullCalc = True
    workbook.calculation.calcMode = "auto"


def _replace_date_text(sheet: Worksheet, work_date: date) -> None:
    replacement = f"{work_date:%Y-%m-%d}"
    patterns = [
        re.compile(r"20\d{2}\s*[-./년]\s*\d{1,2}\s*[-./월]\s*\d{1,2}\s*일?"),
        re.compile(r"20\d{6}"),
    ]
    for row in sheet.iter_rows(min_row=1, max_row=min(sheet.max_row, 12)):
        for cell in row[:16]:
            if not isinstance(cell.value, str):
                continue
            updated = cell.value
            for pattern in patterns:
                updated = pattern.sub(replacement, updated)
            if updated != cell.value:
                cell.value = updated


def _find_attendance_panels(sheet: Worksheet) -> tuple[int, list[int]]:
    for row in range(1, min(sheet.max_row, 35) + 1):
        columns = [
            column
            for column in range(1, min(sheet.max_column, 30) + 1)
            if _normalized(sheet.cell(row, column).value)
            in {_normalized(value) for value in NAME_HEADERS}
        ]
        if columns:
            return row, columns[:2]
    raise ValueError("출근부 템플릿에서 '성명' 또는 '이름' 머리글을 찾지 못했습니다.")


def _attendance_data_end(sheet: Worksheet, header_row: int) -> int:
    upper = int(min(max(sheet.max_row, header_row + 1), header_row + 80))
    for row in range(header_row + 1, upper + 1):
        if any(
            PROTECTED_ROW.search(str(sheet.cell(row, column).value or ""))
            for column in range(1, min(sheet.max_column, 18) + 1)
        ):
            return row - 1
    return upper


def _clear_fill(cell: Any) -> None:
    cell.fill = PatternFill(fill_type=None)


def _section_key(label: str, position: str = "") -> str:
    compact = re.sub(r"\s+", "", label or "")
    if position == "관리자" or "관리자" in compact:
        return "관리자"
    if "파트" in compact:
        return "파트"
    if "석간" in compact:
        return "석간"
    if "야간" in compact:
        return "야간"
    if "주간" in compact:
        return "주간"
    return ""


def _section_slots(
    sheet: Worksheet,
    section_column: int,
    start_row: int,
    end_row: int,
) -> dict[str, list[int]]:
    slots: dict[str, list[int]] = {}
    covered_rows: set[int] = set()
    for merged in sorted(sheet.merged_cells.ranges, key=lambda item: item.min_row):
        if not (merged.min_col <= section_column <= merged.max_col):
            continue
        first = max(start_row, merged.min_row)
        last = min(end_row, merged.max_row)
        if first > last:
            continue
        key = _section_key(str(sheet.cell(merged.min_row, section_column).value or ""))
        if not key:
            continue
        rows = list(range(first, last + 1))
        slots.setdefault(key, []).extend(rows)
        covered_rows.update(rows)

    for row in range(start_row, end_row + 1):
        if row in covered_rows:
            continue
        key = _section_key(str(sheet.cell(row, section_column).value or ""))
        if key:
            slots.setdefault(key, []).append(row)
    return slots


def _allocate_attendance_rows(
    sheet: Worksheet,
    columns: dict[str, int],
    rows: list[ReportRow],
    start_row: int,
    end_row: int,
) -> list[tuple[int, ReportRow]]:
    slots = _section_slots(sheet, columns["section"], start_row, end_row)
    if not slots:
        return list(zip(range(start_row, start_row + len(rows)), rows, strict=True))

    available = {key: list(value) for key, value in slots.items()}
    assigned: list[tuple[int, ReportRow]] = []
    used_rows: set[int] = set()
    deferred: list[ReportRow] = []
    for report in rows:
        key = _section_key(report.section, report.position)
        if not key:
            deferred.append(report)
            continue
        candidates = available.get(key, [])
        if not candidates:
            raise ValueError(f"출근부 '{key}' 구역의 빈 행이 부족합니다: {report.lookup_name}")
        target_row = candidates.pop(0)
        assigned.append((target_row, report))
        used_rows.add(target_row)

    fallback_rows = [row for row in range(start_row, end_row + 1) if row not in used_rows]
    if len(deferred) > len(fallback_rows):
        raise ValueError("출근부에서 구역 미지정 작업자를 기록할 빈 행이 부족합니다.")
    assigned.extend(zip(fallback_rows, deferred, strict=False))
    return sorted(assigned, key=lambda item: item[0])


def _clone_drawings(source: Worksheet, target: Worksheet) -> None:
    """Clone images/charts that openpyxl's copy_worksheet intentionally omits."""

    source_images: list[Any] = getattr(source, "_images", [])
    for index, image in enumerate(list(source_images)):
        anchor = copy.deepcopy(image.anchor)
        width, height = image.width, image.height
        data = image._data()

        source_image = ExcelImage(BytesIO(data))
        source_image.width = width
        source_image.height = height
        source_image.anchor = copy.deepcopy(anchor)
        source_images[index] = source_image

        target_image = ExcelImage(BytesIO(data))
        target_image.width = width
        target_image.height = height
        target.add_image(target_image, copy.deepcopy(anchor))

    source_charts: list[Any] = getattr(source, "_charts", [])
    for chart in source_charts:
        target.add_chart(copy.deepcopy(chart), copy.deepcopy(chart.anchor))


def _write_attendance_panel(
    sheet: Worksheet,
    header_row: int,
    name_column: int,
    rows: list[ReportRow],
    data_end: int,
) -> None:
    columns = {
        "section": name_column - 2,
        "company": name_column - 1,
        "name": name_column,
        "check_in": name_column + 1,
        "check_out": name_column + 2,
        "note": name_column + 3,
        "category": name_column + 4,
    }
    capacity = max(0, data_end - header_row)
    if len(rows) > capacity:
        raise ValueError(
            f"출근부 패널 용량이 부족합니다: 필요 {len(rows)}행 / 사용 가능 {capacity}행"
        )

    # Only data-bearing columns are cleared. Section labels and merged layout remain intact.
    for target_row in range(header_row + 1, data_end + 1):
        for key in ("company", "name", "check_in", "check_out", "note", "category"):
            cell = sheet.cell(target_row, columns[key])
            if not isinstance(cell, MergedCell):
                cell.value = None
        name_cell = sheet.cell(target_row, columns["name"])
        category_cell = sheet.cell(target_row, columns["category"])
        if not isinstance(name_cell, MergedCell):
            _clear_fill(name_cell)
        if not isinstance(category_cell, MergedCell):
            _clear_fill(category_cell)

    allocated_rows = _allocate_attendance_rows(
        sheet,
        columns,
        rows,
        header_row + 1,
        data_end,
    )
    for target_row, report in allocated_rows:
        values = {
            "company": report.company,
            "name": report.lookup_name,
            "check_in": report.manual_in,
            "check_out": report.manual_out,
            "note": report.attendance_note,
            "category": report.category,
        }
        for key, value in values.items():
            cell = sheet.cell(target_row, columns[key])
            if isinstance(cell, MergedCell):
                raise ValueError(
                    f"출근부 {target_row}행 {get_column_letter(columns[key])}열이 "
                    "예상하지 못한 병합 셀입니다."
                )
            cell.value = value

        section_cell = sheet.cell(target_row, columns["section"])
        if not isinstance(section_cell, MergedCell) and not section_cell.value:
            section_cell.value = report.section

        company_cell = sheet.cell(target_row, columns["company"])
        company_font = copy.copy(company_cell.font)
        company_font.color = "0000CC" if report.company == "한울" else "000000"
        company_cell.font = company_font  # type: ignore[assignment]
        if report.manual_highlighted:
            sheet.cell(target_row, columns["name"]).fill = copy.copy(YELLOW_FILL)

        compact_category = re.sub(r"\s+", "", report.category)
        fill_color = next(
            (color for token, color in CATEGORY_FILLS.items() if token in compact_category),
            "FFFFFF" if "일반" in compact_category else None,
        )
        if fill_color:
            sheet.cell(target_row, columns["category"]).fill = PatternFill(
                fill_type="solid", fgColor=fill_color
            )


def build_attendance_workbook(
    target_path: Path,
    rows: list[ReportRow],
    work_date: date,
    config: AutomationConfig,
) -> Workbook:
    """Copy the protected attendance template and populate the new date sheet."""

    workbook = load_workbook(target_path, data_only=False)
    sheet_name = format_sheet_date(work_date)
    if sheet_name in workbook.sheetnames:
        raise ValueError(f"출근부에 이미 같은 날짜 시트가 있습니다: {sheet_name}")
    if config.attendance_template_sheet not in workbook.sheetnames:
        raise ValueError(f"출근부 기준 시트가 없습니다: {config.attendance_template_sheet}")
    template = workbook[config.attendance_template_sheet]
    target = workbook.copy_worksheet(template)
    _clone_drawings(template, target)
    target.title = sheet_name
    current_index = workbook.index(target)
    template_index = workbook.index(template)
    workbook.move_sheet(target, offset=(template_index + 1) - current_index)

    _replace_date_text(target, work_date)
    header_row, name_columns = _find_attendance_panels(target)
    data_end = _attendance_data_end(target, header_row)
    if len(name_columns) == 1:
        _write_attendance_panel(target, header_row, name_columns[0], rows, data_end)
    else:
        left = [row for row in rows if row.panel_index == 0]
        right = [row for row in rows if row.panel_index == 1]
        _write_attendance_panel(target, header_row, name_columns[0], left, data_end)
        _write_attendance_panel(target, header_row, name_columns[1], right, data_end)
    _set_recalculation(workbook)
    return workbook


def _find_caps_header(sheet: Worksheet) -> tuple[int, dict[str, int]]:
    aliases = {
        key: {_normalized(value) for value in values} for key, values in CAPS_TARGET_ALIASES.items()
    }
    best: tuple[int, dict[str, int]] | None = None
    for row in range(1, min(sheet.max_row, 35) + 1):
        indexes: dict[str, int] = {}
        for column in range(1, min(sheet.max_column, 30) + 1):
            value = _normalized(sheet.cell(row, column).value)
            for key, accepted in aliases.items():
                if key not in indexes and value in accepted:
                    indexes[key] = column
        required = {"name", "work_date", "position", "check_in", "check_out", "summary"}
        if required.issubset(indexes) and (not best or len(indexes) > len(best[1])):
            best = row, indexes
    if not best:
        raise ValueError("CAPS 누적 템플릿에서 필수 머리글을 찾지 못했습니다.")
    return best


def _find_protected_boundary(
    sheet: Worksheet,
    start_row: int,
    name_column: int,
    summary_column: int,
) -> int | None:
    for row in range(start_row, min(sheet.max_row, start_row + 1000) + 1):
        if any(
            PROTECTED_ROW.search(str(sheet.cell(row, column).value or ""))
            for column in range(1, min(sheet.max_column, 20) + 1)
        ):
            return row
        name = sheet.cell(row, name_column).value
        summary = sheet.cell(row, summary_column).value
        if row > start_row and not str(name or "").strip() and summary not in {None, ""}:
            return row
    return None


def _assert_template_formulas_valid(sheet: Worksheet) -> None:
    errors: list[str] = []
    max_row = min(sheet.max_row, 1000)
    max_column = min(sheet.max_column, 30)
    for row in sheet.iter_rows(min_row=1, max_row=max_row, min_col=1, max_col=max_column):
        for cell in row:
            if cell.data_type == "f" and "#REF!" in str(cell.value):
                errors.append(cell.coordinate)
                if len(errors) >= 10:
                    break
        if len(errors) >= 10:
            break
    if errors:
        addresses = ", ".join(errors)
        raise ValueError(
            f"CAPS 기준 시트 '{sheet.title}'에 깨진 #REF! 수식이 있습니다: {addresses}"
        )


def _copy_row_style(sheet: Worksheet, source_row: int, target_row: int) -> None:
    for column in range(1, sheet.max_column + 1):
        source = sheet.cell(source_row, column)
        target = sheet.cell(target_row, column)
        if isinstance(source, MergedCell) or isinstance(target, MergedCell):
            continue
        if source.has_style:
            target._style = copy.copy(source._style)  # type: ignore[attr-defined]
        target.number_format = source.number_format
        target.alignment = copy.copy(source.alignment)  # type: ignore[assignment]
        target.protection = copy.copy(source.protection)  # type: ignore[assignment]
    sheet.row_dimensions[target_row].height = sheet.row_dimensions[source_row].height


def _insert_rows_preserving_merges(sheet: Worksheet, row: int, amount: int) -> None:
    affected: list[CellRange] = []
    for merged in list(sheet.merged_cells.ranges):
        if merged.max_row < row:
            continue
        affected.append(CellRange(str(merged)))
        sheet.unmerge_cells(str(merged))

    sheet.insert_rows(row, amount=amount)
    for merged in affected:
        if merged.min_row >= row:
            merged.shift(row_shift=amount)
        else:
            merged.max_row += amount
        sheet.merge_cells(str(merged))


def _choose_caps_template(workbook: Workbook, config: AutomationConfig) -> Worksheet:
    if config.caps_template_sheet:
        if config.caps_template_sheet not in workbook.sheetnames:
            raise ValueError(f"CAPS 기준 시트가 없습니다: {config.caps_template_sheet}")
        return workbook[config.caps_template_sheet]
    dated = [name for name in workbook.sheetnames if re.fullmatch(r"\d{4}", name)]
    if not dated:
        raise ValueError("CAPS 누적본에서 MMDD 형식의 기준 날짜 시트를 찾지 못했습니다.")
    return workbook[sorted(dated, reverse=True)[0]]


def _write_caps_reference(
    workbook: Workbook,
    aggregates: dict[str, CapsAggregate],
    caps_file_date: date,
    config: AutomationConfig,
) -> Worksheet:
    title = format_caps_reference_sheet(caps_file_date)
    if title in workbook.sheetnames:
        raise ValueError(f"CAPS 참조 시트가 이미 존재합니다: {title}")
    sheet = cast(Worksheet, workbook.create_sheet(title))
    sheet.append(["이름", "최초 출근시간", "최종 퇴근시간"])
    for name in sorted(aggregates):
        aggregate = aggregates[name]
        sheet.append(
            [
                f"{config.company_prefix}{name}",
                aggregate.check_in,
                aggregate.check_out,
            ]
        )
    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = f"A1:C{max(sheet.max_row, 1)}"
    sheet.column_dimensions["A"].width = 24
    sheet.column_dimensions["B"].width = 16
    sheet.column_dimensions["C"].width = 16
    return sheet


def _write_validation_sheet(
    workbook: Workbook,
    issues: list[ValidationIssue],
    work_date: date,
) -> Worksheet:
    title = f"검증리포트_{format_sheet_date(work_date)}"
    if title in workbook.sheetnames:
        raise ValueError(f"검증 시트가 이미 존재합니다: {title}")
    sheet = cast(Worksheet, workbook.create_sheet(title))
    sheet.append(VALIDATION_HEADERS)
    for issue in issues:
        sheet.append(
            [
                issue.category,
                issue.name,
                issue.sheet_name,
                issue.source_row or "",
                issue.manual_value,
                issue.caps_value,
                issue.detail,
                "필요" if issue.action_required else "확인",
            ]
        )
    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = f"A1:H{max(sheet.max_row, 1)}"
    widths = [22, 18, 18, 10, 22, 22, 62, 14]
    for index, width in enumerate(widths, start=1):
        sheet.column_dimensions[get_column_letter(index)].width = width
    return sheet


def build_caps_workbook(
    target_path: Path,
    rows: list[ReportRow],
    aggregates: dict[str, CapsAggregate],
    issues: list[ValidationIssue],
    work_date: date,
    caps_file_date: date,
    config: AutomationConfig,
) -> Workbook:
    """Copy the latest CAPS report sheet and append reference/validation sheets."""

    workbook = load_workbook(target_path, data_only=False)
    report_title = format_sheet_date(work_date)
    if report_title in workbook.sheetnames:
        raise ValueError(f"CAPS 누적본에 이미 같은 날짜 시트가 있습니다: {report_title}")
    template = _choose_caps_template(workbook, config)
    _assert_template_formulas_valid(template)
    report = workbook.copy_worksheet(template)
    _clone_drawings(template, report)
    report.title = report_title
    workbook.move_sheet(report, offset=-workbook.index(report))
    header_row, columns = _find_caps_header(report)
    start_row = header_row + 1
    boundary = _find_protected_boundary(
        report,
        start_row,
        columns["name"],
        columns["summary"],
    )
    if boundary is None:
        raise ValueError(
            "CAPS 기준 시트에서 합계·서명·결재 또는 요약 행을 찾지 못해 안전하게 중단했습니다."
        )
    existing_end = boundary - 1
    capacity = max(0, existing_end - start_row + 1)
    if len(rows) > capacity:
        extra = len(rows) - capacity
        _insert_rows_preserving_merges(report, boundary, extra)
        style_source = max(start_row, boundary - 1)
        for inserted_row in range(boundary, boundary + extra):
            _copy_row_style(report, style_source, inserted_row)
        boundary += extra
        existing_end += extra

    for target_row in range(start_row, existing_end + 1):
        for column in columns.values():
            report.cell(target_row, column).value = None

    reference_title = format_caps_reference_sheet(caps_file_date)
    escaped_reference = reference_title.replace("'", "''")
    for offset, row in enumerate(rows):
        target_row = start_row + offset
        report.cell(target_row, columns["name"]).value = row.display_name
        report.cell(target_row, columns["work_date"]).value = work_date
        report.cell(target_row, columns["work_date"]).number_format = "yyyy-mm-dd"
        report.cell(target_row, columns["position"]).value = row.position

        if config.formula_mode == "xlookup" and row.caps_in:
            name_address = f"{get_column_letter(columns['name'])}{target_row}"
            report.cell(target_row, columns["check_in"]).value = (
                f"=XLOOKUP({name_address},'{escaped_reference}'!$A:$A,"
                f"'{escaped_reference}'!$B:$B,\"\")"
            )
        else:
            report.cell(target_row, columns["check_in"]).value = row.output_in

        if config.formula_mode == "xlookup" and row.caps_out:
            name_address = f"{get_column_letter(columns['name'])}{target_row}"
            report.cell(target_row, columns["check_out"]).value = (
                f"=XLOOKUP({name_address},'{escaped_reference}'!$A:$A,"
                f"'{escaped_reference}'!$C:$C,\"\")"
            )
        else:
            report.cell(target_row, columns["check_out"]).value = row.output_out

        if "fingerprint" in columns:
            report.cell(target_row, columns["fingerprint"]).value = None
        if "note" in columns:
            report.cell(target_row, columns["note"]).value = None
        report.cell(target_row, columns["summary"]).value = 1
        if "caps_note" in columns:
            report.cell(target_row, columns["caps_note"]).value = row.caps_note
        if row.highlighted:
            report.cell(target_row, columns["name"]).fill = copy.copy(YELLOW_FILL)
        else:
            _clear_fill(report.cell(target_row, columns["name"]))

    summary_column = get_column_letter(columns["summary"])
    report.cell(
        boundary, columns["summary"]
    ).value = f"=SUM({summary_column}{start_row}:{summary_column}{start_row + len(rows) - 1})"

    _write_caps_reference(workbook, aggregates, caps_file_date, config)
    _write_validation_sheet(workbook, issues, work_date)
    _set_recalculation(workbook)
    return workbook


def derive_output_path(target: Path, output_dir: Path, work_date: date) -> Path:
    """Replace a trailing (MMDD) marker and never overwrite an existing result."""

    sheet_date = format_sheet_date(work_date)
    stem = re.sub(r"\(\d{4}\)(?=[^()]*)$", f"({sheet_date})", target.stem)
    if stem == target.stem:
        stem = f"{target.stem}({sheet_date})"
    candidate = output_dir / f"{stem}.xlsx"
    version = 2
    while candidate.exists():
        candidate = output_dir / f"{stem}_v{version}.xlsx"
        version += 1
    return candidate


def save_outputs_transactionally(
    workbooks: list[tuple[Workbook, Path]],
    text_outputs: list[tuple[str, Path]],
) -> None:
    """Stage and publish every workbook/text artifact as one rollback unit."""

    staged: list[tuple[Path, Path]] = []
    published: list[Path] = []
    try:
        final_paths = [path for _, path in workbooks] + [path for _, path in text_outputs]
        existing = [final_path for final_path in final_paths if final_path.exists()]
        if existing:
            names = ", ".join(path.name for path in existing)
            raise FileExistsError(f"이미 존재하는 결과 파일은 덮어쓸 수 없습니다: {names}")
        for workbook, final_path in workbooks:
            temporary = final_path.with_name(f".{final_path.stem}.{uuid.uuid4().hex}.tmp.xlsx")
            workbook.save(temporary)
            staged.append((temporary, final_path))
        for content, final_path in text_outputs:
            temporary = final_path.with_name(
                f".{final_path.stem}.{uuid.uuid4().hex}.tmp{final_path.suffix}"
            )
            temporary.write_text(content, encoding="utf-8")
            staged.append((temporary, final_path))
        for temporary, final_path in staged:
            os.replace(temporary, final_path)
            published.append(final_path)
    except Exception:
        for final_path in reversed(published):
            if final_path.exists():
                final_path.unlink()
        raise
    finally:
        for workbook, _ in workbooks:
            workbook.close()
        for temporary, _ in staged:
            if temporary.exists():
                temporary.unlink()


def save_workbooks_transactionally(
    workbooks: list[tuple[Workbook, Path]],
) -> None:
    """Backward-compatible workbook-only transaction wrapper."""

    save_outputs_transactionally(workbooks, [])
