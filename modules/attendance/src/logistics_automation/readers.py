"""Input readers for reviewed OCR JSON and CAPS workbooks."""

from __future__ import annotations

import json
import math
import re
from collections.abc import Iterable
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from openpyxl import load_workbook

from .core import normalize_time
from .models import CapsEvent, IntermediateDocument

MAX_TABULAR_ROWS = 50_000
MAX_TABULAR_COLUMNS = 80

CAPS_HEADER_ALIASES: dict[str, tuple[str, ...]] = {
    "name": ("성명", "이름", "출입자", "사용자명", "사원명", "근로자명"),
    "date": ("근무일자", "출입일자", "일자", "날짜"),
    "check_in": ("출근", "출근시간", "입실", "입문", "최초출근"),
    "check_out": ("퇴근", "퇴근시간", "퇴실", "출문", "최종퇴근"),
    "event_time": ("출입시간", "발생시간", "인증시간", "시간"),
    "event_type": ("출입구분", "이벤트", "상태", "구분"),
}


def load_intermediate_document(path: Path) -> IntermediateDocument:
    """Load UTF-8 JSON and validate its complete schema before processing."""

    try:
        raw = json.loads(path.read_text(encoding="utf-8-sig"))
    except UnicodeDecodeError as exc:
        raise ValueError(f"OCR JSON은 UTF-8 형식이어야 합니다: {path.name}") from exc
    except json.JSONDecodeError as exc:
        raise ValueError(f"OCR JSON 문법 오류({exc.lineno}행): {exc.msg}") from exc
    return IntermediateDocument.model_validate(raw)


def _normalize_header(value: Any) -> str:
    return re.sub(r"[\s_./()-]+", "", str(value or "")).lower()


def _find_header(matrix: list[list[Any]]) -> tuple[int, dict[str, int]] | None:
    normalized_aliases = {
        key: {_normalize_header(alias) for alias in aliases}
        for key, aliases in CAPS_HEADER_ALIASES.items()
    }
    best: tuple[int, dict[str, int]] | None = None
    best_score = -1
    for row_index, row in enumerate(matrix[:30]):
        indexes: dict[str, int] = {}
        for column_index, value in enumerate(row):
            normalized = _normalize_header(value)
            for key, aliases in normalized_aliases.items():
                if key not in indexes and normalized in aliases:
                    indexes[key] = column_index
        score = len(indexes)
        has_time = any(key in indexes for key in ("check_in", "check_out", "event_time"))
        if "name" in indexes and has_time and score > best_score:
            best = row_index, indexes
            best_score = score
    return best


def _xlsx_matrices(path: Path) -> Iterable[tuple[str, list[list[Any]]]]:
    workbook = load_workbook(path, read_only=True, data_only=True)
    try:
        for sheet in workbook.worksheets:
            if sheet.max_row > MAX_TABULAR_ROWS:
                raise ValueError(
                    f"CAPS 시트 행 수가 안전 한도를 초과합니다: {sheet.title} ({sheet.max_row}행)"
                )
            max_column = min(sheet.max_column, MAX_TABULAR_COLUMNS)
            matrix = [
                list(row)
                for row in sheet.iter_rows(
                    min_row=1,
                    max_row=sheet.max_row,
                    min_col=1,
                    max_col=max_column,
                    values_only=True,
                )
            ]
            yield sheet.title, matrix
    finally:
        workbook.close()


def _xls_matrices(path: Path) -> Iterable[tuple[str, list[list[Any]]]]:
    try:
        import pandas as pd
    except ImportError as exc:
        raise RuntimeError("구형 .xls 처리를 위해 pandas와 xlrd를 설치해 주세요.") from exc
    try:
        excel = pd.ExcelFile(path, engine="xlrd")
    except ImportError as exc:
        raise RuntimeError("구형 .xls 처리를 위해 'pip install xlrd'를 실행해 주세요.") from exc
    for sheet_name in excel.sheet_names:
        frame = excel.parse(sheet_name=sheet_name, header=None, dtype=object)
        if len(frame.index) > MAX_TABULAR_ROWS:
            raise ValueError(
                f"CAPS 시트 행 수가 안전 한도를 초과합니다: {sheet_name} ({len(frame.index)}행)"
            )
        frame = frame.iloc[:, :MAX_TABULAR_COLUMNS]
        frame = frame.where(frame.notna(), None)
        yield str(sheet_name), frame.values.tolist()


def _parse_work_date(value: Any) -> date | None:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, int | float) and not isinstance(value, bool):
        numeric = float(value)
        if not math.isfinite(numeric):
            return None
        # Excel's 1900 date system uses 1899-12-30 as the practical epoch.
        return date(1899, 12, 30) + timedelta(days=int(numeric))
    text = str(value).strip()
    for pattern in ("%Y-%m-%d", "%Y/%m/%d", "%Y.%m.%d", "%Y%m%d"):
        try:
            return datetime.strptime(text, pattern).date()
        except ValueError:
            continue
    match = re.search(r"(20\d{2})\D+(\d{1,2})\D+(\d{1,2})", text)
    if match:
        try:
            return date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
        except ValueError:
            return None
    return None


def _cell(row: list[Any], index: int | None) -> Any:
    return row[index] if index is not None and index < len(row) else None


def _strict_caps_time(value: Any, row_number: int, label: str) -> str | None:
    if value is None or value == "":
        return None
    normalized = normalize_time(value, allow_status=False)
    if normalized is None:
        raise ValueError(f"CAPS {row_number}행 {label} 시간을 해석할 수 없습니다: {value}")
    return normalized


def _events_from_matrix(
    matrix: list[list[Any]],
    work_date: date,
) -> tuple[list[CapsEvent], int] | None:
    found = _find_header(matrix)
    if not found:
        return None
    header_row, indexes = found
    events: list[CapsEvent] = []
    for zero_based_row, row in enumerate(matrix[header_row + 1 :], start=header_row + 1):
        source_row = zero_based_row + 1
        raw_name = _cell(row, indexes.get("name"))
        if raw_name is None or not str(raw_name).strip():
            continue
        if _normalize_header(raw_name) in {
            _normalize_header(alias) for alias in CAPS_HEADER_ALIASES["name"]
        }:
            continue

        row_date = _parse_work_date(_cell(row, indexes.get("date")))
        if "date" in indexes:
            if row_date is None:
                raise ValueError(
                    f"CAPS {source_row}행 근무일자를 해석할 수 없습니다: "
                    f"{_cell(row, indexes.get('date'))}"
                )
            if row_date != work_date:
                continue

        check_in = _strict_caps_time(_cell(row, indexes.get("check_in")), source_row, "출근")
        check_out = _strict_caps_time(_cell(row, indexes.get("check_out")), source_row, "퇴근")
        event_time = _strict_caps_time(_cell(row, indexes.get("event_time")), source_row, "출입")
        if not any((check_in, check_out, event_time)):
            continue
        events.append(
            CapsEvent(
                name=str(raw_name).strip(),
                work_date=row_date,
                check_in=check_in,
                check_out=check_out,
                event_time=event_time,
                event_type=str(_cell(row, indexes.get("event_type")) or "").strip(),
                source_row=source_row,
            )
        )
    return events, len(indexes)


def read_caps_events(path: Path, work_date: date) -> list[CapsEvent]:
    """Select the most descriptive CAPS sheet and return only the work date."""

    matrices = _xls_matrices(path) if path.suffix.lower() == ".xls" else _xlsx_matrices(path)
    candidates: list[tuple[int, str, list[CapsEvent]]] = []
    for sheet_name, matrix in matrices:
        result = _events_from_matrix(matrix, work_date)
        if result:
            events, score = result
            if events:
                candidates.append((score, sheet_name, events))
    if not candidates:
        raise ValueError(f"CAPS 파일에서 {work_date}의 유효한 출퇴근 기록을 찾지 못했습니다.")
    _, _, events = max(candidates, key=lambda item: (item[0], len(item[2])))
    return events
